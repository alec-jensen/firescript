import logging
from typing import List, Tuple, Dict, Optional

from enums import NodeTypes
from parser import ASTNode
from utils.type_utils import is_owned as _is_owned_registered


DROP_DIRECTIVE_NAME = "enable_drops"

# Call-site signature types
# Maps function/constructor/method name to list of is_borrowed per parameter (excluding receiver)
_SigMap = Dict[str, List[bool]]


def _collect_signatures(ast: ASTNode) -> Tuple[_SigMap, _SigMap, Dict[str, _SigMap], Dict[str, Dict[str, Optional[str]]]]:
    """Walk the AST and return (func_sigs, ctor_sigs, method_sigs, method_return_types).

    func_sigs:   {func_name: [is_borrowed, ...]}
    ctor_sigs:   {class_name: [is_borrowed, ...]}  (constructor params, excl. receiver)
    method_sigs: {class_name: {method_name: [is_borrowed, ...]}}  (excl. receiver)
    method_return_types: {class_name: {method_name: return_type}}
    """
    func_sigs: _SigMap = {}
    ctor_sigs: _SigMap = {}
    method_sigs: Dict[str, _SigMap] = {}
    method_return_types: Dict[str, Dict[str, Optional[str]]] = {}

    def _param_flags(children) -> List[bool]:
        return [
            getattr(c, "is_borrowed", False)
            for c in children
            if c.node_type == NodeTypes.PARAMETER and not getattr(c, "is_receiver", False)
        ]

    def walk(node: ASTNode) -> None:
        if node.node_type == NodeTypes.FUNCTION_DEFINITION:
            func_sigs[node.name] = _param_flags(node.children)
        elif node.node_type == NodeTypes.CLASS_DEFINITION:
            method_sigs.setdefault(node.name, {})
            method_return_types.setdefault(node.name, {})
            for child in node.children:
                if child.node_type == NodeTypes.CLASS_METHOD_DEFINITION:
                    flags = _param_flags(child.children)
                    if getattr(child, "is_constructor", False):
                        ctor_sigs[node.name] = flags
                    else:
                        method_sigs[node.name][child.name] = flags
                        method_return_types[node.name][child.name] = child.return_type
        for c in (node.children or []):
            if c is not None:
                walk(c)

    walk(ast)
    return func_sigs, ctor_sigs, method_sigs, method_return_types


_REFERENCING_NODE_TYPES = frozenset(
    (NodeTypes.IDENTIFIER, NodeTypes.VARIABLE_ASSIGNMENT, NodeTypes.COMPOUND_ASSIGNMENT)
)
_DECLARING_NODE_TYPES = frozenset((NodeTypes.VARIABLE_DECLARATION, NodeTypes.PARAMETER))


def function_free_names(root: ASTNode) -> set:
    """Names that `root` (a function/method/generator/class definition)
    reads or assigns without declaring them itself: parameters, local
    declarations, for-in variables and match-arm bindings are its own."""
    referenced: set = set()
    declared: set = set()
    stack = [root]
    while stack:
        node = stack.pop()
        if node is None:
            continue
        nt = node.node_type
        if nt in _REFERENCING_NODE_TYPES:
            if node.name:
                referenced.add(node.name)
        elif nt in _DECLARING_NODE_TYPES:
            if node.name:
                declared.add(node.name)
        elif nt == NodeTypes.MATCH_ARM:
            for binding in getattr(node, "bindings", None) or []:
                for part in binding if isinstance(binding, (tuple, list)) else (binding,):
                    if isinstance(part, str):
                        declared.add(part)
        stack.extend(node.children or [])
    return referenced - declared


def promoted_global_decls(ast: ASTNode) -> list:
    """Top-level non-const variable declarations that become module-level
    variables (static storage, initialized by the entry function, never
    implicitly dropped): every one when the program defines its own `main()`,
    otherwise those some function/method/generator body refers to. The single
    source of truth shared by the drop-inserting preprocessor and
    ast_to_fir.py's module-level variable lowering -- they must agree."""
    has_user_main = any(
        c.node_type == NodeTypes.FUNCTION_DEFINITION and c.name == "main" for c in ast.children
    )
    free_names: set = set()
    if not has_user_main:
        for child in ast.children:
            if child.node_type in (
                NodeTypes.FUNCTION_DEFINITION,
                NodeTypes.GENERATOR_DEFINITION,
                NodeTypes.CLASS_DEFINITION,
            ):
                free_names |= function_free_names(child)
    promoted = []
    for child in ast.children:
        if child.node_type != NodeTypes.VARIABLE_DECLARATION or getattr(child, "is_const", False):
            continue
        if (child.var_type or "int32").startswith("generator<"):
            continue
        if has_user_main or child.name in free_names:
            promoted.append(child)
    return promoted


def _make_identifier(name: str, var_type: str | None, is_array: bool) -> ASTNode:
    return ASTNode(
        NodeTypes.IDENTIFIER,
        None,
        name,
        [],
        0,
        var_type,
        False,
        False,
        var_type,
        is_array,
        is_array,
    )


def _make_drop_call(name: str, var_type: str | None, is_array: bool) -> ASTNode:
    ident = _make_identifier(name, var_type, is_array)
    call = ASTNode(NodeTypes.FUNCTION_CALL, None, "__drop", [ident], 0)
    return call


def _collect_directive(ast: ASTNode) -> bool:
    for child in ast.children:
        if child.node_type == NodeTypes.DIRECTIVE and child.name == DROP_DIRECTIVE_NAME:
            return True
    return False


def _ensure_drop_directive(ast: ASTNode):
    if not _collect_directive(ast):
        ast.children.insert(0, ASTNode(NodeTypes.DIRECTIVE, None, DROP_DIRECTIVE_NAME, [], 0))


def _definitely_terminates(node: Optional[ASTNode]) -> bool:
    """Return True if this node definitely exits current control flow
    (return/break/continue on every path). Mirrors
    semantic_analyzer.py::SemanticAnalyzer._definitely_terminates -- kept as
    a separate, structural-only copy here since this module has no access
    to that analyzer's per-binding state, just the raw AST."""
    if node is None:
        return False
    if node.node_type in (NodeTypes.RETURN_STATEMENT, NodeTypes.BREAK_STATEMENT, NodeTypes.CONTINUE_STATEMENT):
        return True
    if node.node_type == NodeTypes.SCOPE:
        return any(_definitely_terminates(c) for c in node.children)
    if node.node_type == NodeTypes.IF_STATEMENT:
        if len(node.children) < 2:
            return False
        then_branch = node.children[1]
        else_branch = node.children[2] if len(node.children) > 2 else None
        if else_branch is None:
            return False
        return _definitely_terminates(then_branch) and _definitely_terminates(else_branch)
    return False


def enable_and_insert_drops(ast: ASTNode) -> ASTNode:
    """
    Enable drop insertion via a directive and transform the AST by inserting
    explicit drop() calls at the end of each scope and on every early exit
    (return/break/continue) for owned variables, in reverse declaration order
    (value.drop.2-5): a value lives until the end of its scope, not its last use.
    """
    _ensure_drop_directive(ast)

    # Collect function/constructor/method signatures for move tracking
    func_sigs, ctor_sigs, method_sigs, method_return_types = _collect_signatures(ast)

    # Whether a value needs ownership tracking (auto-drop) is derived per type from the
    # merged AST's classes (ownership_kind.py): a class instantiation is tracked unless it is
    # trivially copyable.
    from ownership_kind import install_for_ast

    install_for_ast(ast)
    is_owned = _is_owned_registered

    # Module-level variables live in static storage for the whole program (see
    # promoted_global_decls) and are dropped at normal program end in reverse declaration order
    # (value.drop.10): with a user `main()` by main's own exits (its outermost frame), otherwise
    # by the top-level script code like any other top-level binding. `const`s are never dropped.
    has_user_main = any(
        c.node_type == NodeTypes.FUNCTION_DEFINITION and c.name == "main" for c in ast.children
    )
    promoted_globals = promoted_global_decls(ast)
    const_global_names: set = {
        child.name
        for child in ast.children
        if child.node_type == NodeTypes.VARIABLE_DECLARATION and getattr(child, "is_const", False)
    }
    static_global_names: set = const_global_names | (
        {decl.name for decl in promoted_globals} if has_user_main else set()
    )

    # Names that are (or were, before a move) dropped at scope exit, and the scope_stack frame
    # each was last moved out of (so a reassignment can track the variable again).
    tracked_names: set = set()
    moved_from: Dict[str, int] = {}

    # Type parameters of the generic function or class being processed: a by-value parameter of
    # such a type is owned by the callee (and dropped there) like any other.
    type_param_stack: List[set] = [set()]

    # Each scope (for Owned locals): list of (name, var_type, is_array)
    scope_stack: List[List[Tuple[str, Optional[str], bool]]] = [[]]
    # Variable maps for lookup: stack of dicts name -> (var_type, is_array, origin)
    # origin in {"local", "param", "global"}
    var_maps: List[Dict[str, Tuple[Optional[str], bool, str]]] = [dict()]
    # Stack of scope depths at loop body entry — used by break/continue to know
    # how many frames to drain.
    loop_boundaries: List[int] = []
    # Per enclosing loop, the names still held at each of its `break`s.
    loop_breaks: List[List[set]] = []

    def _return_transferred_identifiers(expr: Optional[ASTNode]) -> set[str]:
        """Names within a return expression whose ownership is actually transferred out: the
        bare returned identifier (an implicit move, value.move.7) and any `move x` operand.
        Every other identifier the expression reads is copied or borrowed, so it is still
        owned here and is dropped after the returned value has been built."""
        if expr is None:
            return set()
        if expr.node_type == NodeTypes.IDENTIFIER:
            return {expr.name} if expr.name else set()

        transferred: set[str] = set()

        def walk(node: Optional[ASTNode]) -> None:
            if node is None:
                return
            if node.node_type == NodeTypes.IDENTIFIER and getattr(node, "is_explicit_move", False):
                transferred.add(node.name)
            for c in node.children or []:
                walk(c)

        walk(expr)
        return transferred

    def _drops_for_frames(frames: List[List[Tuple[str, Optional[str], bool]]]) -> List[ASTNode]:
        """Drop calls for the given scope frames: innermost frame first, each frame in reverse
        declaration order (value.drop.3, value.drop.5)."""
        drops: List[ASTNode] = []
        for frame in reversed(frames):
            for nm, vt, ia in reversed(frame):
                drops.append(_make_drop_call(nm, vt, ia))
        return drops

    def is_dropped_type(vt: Optional[str], ia: bool) -> bool:
        """Whether a binding of this type is dropped by its owner: an Owned type, or a
        by-value parameter of a type-parameter type (whose concrete type may be Owned), or a
        generator object (it owns its frame: live locals and argument copies)."""
        if vt is not None and not ia and vt.startswith("generator<"):
            return True
        return is_owned(vt, ia) or (vt in type_param_stack[-1] and not ia)

    def _remove_from_scope_stack(name: str) -> None:
        """Remove a variable from the scope_stack (it was moved, so no drop needed)."""
        for index in range(len(scope_stack) - 1, -1, -1):
            frame = scope_stack[index]
            for i, (nm, vt, ia) in enumerate(frame):
                if nm == name:
                    frame.pop(i)
                    moved_from[name] = index
                    return

    def _is_tracked(name: str) -> bool:
        return any(nm == name for frame in scope_stack for nm, _vt, _ia in frame)

    def _retrack(name: str, vt: Optional[str], ia: bool) -> None:
        """A moved variable got a new value: it is dropped at scope exit again."""
        index = moved_from.get(name, len(scope_stack) - 1)
        if index >= len(scope_stack):
            index = len(scope_stack) - 1
        scope_stack[index].append((name, vt, ia))

    def _move_source_identifier(rhs: Optional[ASTNode]) -> None:
        """If `rhs` is a bare identifier naming an owned local, it is being moved
        (e.g. `Point p2 = p1;` or `p2 = p1;`); remove it from the scope_stack so it
        is not dropped — ownership has transferred to the destination."""
        if rhs is None or rhs.node_type != NodeTypes.IDENTIFIER:
            return
        for frame in reversed(var_maps):
            if rhs.name in frame:
                vt, ia, origin = frame[rhs.name]
                if is_dropped_type(vt, ia):
                    _remove_from_scope_stack(rhs.name)
                return

    def process_node(node: ASTNode) -> ASTNode:
        # `move x`: an explicit transfer, wherever it appears (call argument, initializer,
        # assignment, return operand). x stops being tracked for scope-exit dropping.
        if node.node_type == NodeTypes.IDENTIFIER and getattr(node, "is_explicit_move", False):
            _move_source_identifier(node)
            return node

        # Variable declaration: track owned locals by name
        if node.node_type == NodeTypes.VARIABLE_DECLARATION:
            if is_dropped_type(node.var_type, node.is_array) and not (
                len(var_maps) == 1 and node.name in static_global_names
            ):
                scope_stack[-1].append((node.name, node.var_type, node.is_array))
                tracked_names.add(node.name)
            if var_maps:
                var_maps[-1][node.name] = (node.var_type, node.is_array, "local")
            new_children = []
            for c in node.children:
                new_children.append(process_node(c) if c is not None else None)
            node.children = new_children
            # A bare-identifier initializer is copied, not moved (only `move x`, handled when
            # the identifier itself is processed, transfers ownership).
            return node

        # General assignment (field/array/identifier target, e.g. `this.field = param;`): a
        # bare-identifier right-hand side is copied into the target, so the source stays
        # tracked and is dropped normally; only `move x` transfers it.
        if node.node_type == NodeTypes.ASSIGNMENT:
            new_children = []
            for c in node.children:
                new_children.append(process_node(c) if c is not None else None)
            node.children = new_children
            return node

        # Variable assignment: drop old value if assigning to an Owned local
        if node.node_type == NodeTypes.VARIABLE_ASSIGNMENT:
            target = node.name
            sym: Optional[Tuple[Optional[str], bool, str]] = None
            for frame in reversed(var_maps):
                if target in frame:
                    sym = frame[target]
                    break
            new_children = []
            for c in node.children:
                new_children.append(process_node(c) if c is not None else None)
            node.children = new_children
            if sym is not None:
                vt, ia, origin = sym
                if is_dropped_type(vt, ia):
                    if target in tracked_names and not _is_tracked(target):
                        # The variable was moved out earlier (`move x`): there is no old value
                        # to drop, and the new one is owned (and dropped) from here on.
                        _retrack(target, vt, ia)
                        return node
                    wrap = ASTNode(NodeTypes.SCOPE, node.token, "scope", [], node.index)
                    wrap.children.append(_make_drop_call(target, vt, ia))
                    wrap.children.append(node)
                    return wrap
            elif var_maps and target not in var_maps[-1]:
                # No prior declaration anywhere in scope: this
                # `target = expr;` is itself the (type-inferred) implicit
                # declaration -- e.g. script-style top-level `v1 =
                # Vec2(3, 4);` with no type annotation. Register it the
                # same way an explicit VARIABLE_DECLARATION would so it
                # gets auto-dropped, but only when the RHS's class is
                # staticly known here (a bare constructor call) -- general
                # RHS type inference isn't available before semantic
                # analysis runs. Without this, an owned value bound only
                # through this implicit-declaration form was never tracked
                # at all and always leaked (FIRV-O3).
                rhs = node.children[0] if node.children else None
                inferred_class: Optional[str] = None
                if rhs is not None and rhs.node_type == NodeTypes.CONSTRUCTOR_CALL:
                    inferred_class = rhs.name
                elif rhs is not None and rhs.node_type == NodeTypes.FUNCTION_CALL and rhs.name in ctor_sigs:
                    inferred_class = rhs.name
                elif rhs is not None and rhs.node_type == NodeTypes.METHOD_CALL and rhs.children:
                    receiver = rhs.children[0]
                    receiver_class: Optional[str] = None
                    if receiver.node_type == NodeTypes.CONSTRUCTOR_CALL:
                        receiver_class = receiver.name
                    elif receiver.node_type == NodeTypes.FUNCTION_CALL and receiver.name in ctor_sigs:
                        receiver_class = receiver.name
                    elif receiver.node_type == NodeTypes.IDENTIFIER:
                        for frame in reversed(var_maps):
                            if receiver.name in frame:
                                receiver_class = frame[receiver.name][0]
                                break
                    if receiver_class is not None:
                        inferred_class = method_return_types.get(receiver_class, {}).get(rhs.name)
                if inferred_class is not None and is_owned(inferred_class, False):
                    var_maps[-1][target] = (inferred_class, False, "local")
                    scope_stack[-1].append((target, inferred_class, False))
                    tracked_names.add(target)
            return node

        # Function/method definition: process body
        if node.node_type in (NodeTypes.FUNCTION_DEFINITION, NodeTypes.CLASS_METHOD_DEFINITION, NodeTypes.GENERATOR_DEFINITION):
            new_kids = []
            var_maps.append(dict())
            saved_tracked = set(tracked_names)
            tracked_names.clear()
            type_param_stack.append(
                type_param_stack[-1] | set(getattr(node, "type_params", None) or [])
            )
            # Isolate scope_stack so returns inside the function don't drain outer scopes
            saved_scope_stack = scope_stack.copy()
            saved_loop_boundaries = loop_boundaries.copy()
            scope_stack.clear()
            loop_boundaries.clear()
            if (
                has_user_main
                and node.node_type == NodeTypes.FUNCTION_DEFINITION
                and node.name == "main"
                and len(var_maps) == 2
            ):
                # The program's entry: its exits are normal program end, which drops the
                # module-level variables after main's own locals and parameters.
                scope_stack.append([
                    (decl.name, decl.var_type, decl.is_array)
                    for decl in promoted_globals
                    if is_owned(decl.var_type, decl.is_array)
                ])
            scope_stack.append([])
            is_constructor = bool(getattr(node, "is_constructor", False))
            for c in node.children[:-1]:
                if c.node_type == NodeTypes.PARAMETER:
                    var_maps[-1][c.name] = (c.var_type, c.is_array, "param")
                    new_kids.append(c)
                    # An own-mode (non-borrowed) Owned parameter is the
                    # callee's responsibility to drop, exactly like a
                    # local -- register it the same way so the normal
                    # scope-exit/return/break/continue drop machinery
                    # covers it too. Without this, a function that never
                    # explicitly consumes its own owned parameter silently
                    # leaked it (FIRV-O3).
                    #
                    # A constructor's `this` receiver is exempt even when
                    # written `owned this`: ast_to_fir.py's _convert_method
                    # drops it from the actual FIR signature and always
                    # allocates its own fresh `this`, which it implicitly
                    # returns at the end of the constructor. Registering it
                    # here would insert a drop for a value that synthesized
                    # return is about to read again -- a use-after-drop.
                    is_ctor_this_receiver = (
                        is_constructor
                        and getattr(c, "is_receiver", False)
                        and c.name == "this"
                    )
                    if (
                        not is_ctor_this_receiver
                        and not getattr(c, "is_borrowed", False)
                        and (
                            is_owned(c.var_type, c.is_array)
                            or (c.var_type in type_param_stack[-1] and not c.is_array)
                        )
                    ):
                        scope_stack[-1].append((c.name, c.var_type, c.is_array))
                        tracked_names.add(c.name)
            body = node.children[-1] if node.children else None
            if body is not None:
                processed_body = process_node(body)
                # Whatever remains in the params frame after processing
                # the body is what no return/break/continue path already
                # dropped -- i.e. control can fall off the end of the
                # function while still owning that parameter. Append
                # trailing drops the same way a SCOPE appends its own
                # (see the SCOPE handler above); an already-terminating
                # body (every path returns) leaves this frame empty, so
                # this is a no-op in that case.
                processed_body.children.extend(_drops_for_frames(scope_stack))
                new_kids.append(processed_body)
            node.children = new_kids
            scope_stack.clear()
            scope_stack.extend(saved_scope_stack)
            loop_boundaries.clear()
            loop_boundaries.extend(saved_loop_boundaries)
            var_maps.pop()
            type_param_stack.pop()
            tracked_names.clear()
            tracked_names.update(saved_tracked)
            return node

        # Scope: push new frame, process children, append its drops at the end
        if node.node_type == NodeTypes.SCOPE:
            for child in node.children:
                if child.node_type == NodeTypes.MATCH_EXPRESSION:
                    child.is_statement_match = True
            scope_stack.append([])
            var_maps.append(dict())
            new_children = []
            for c in node.children:
                new_children.append(process_node(c))
            # Drop this frame's owned locals at the end of the scope, in reverse declaration
            # order (value.drop.2, value.drop.3).
            node.children = new_children + _drops_for_frames([scope_stack[-1]])
            scope_stack.pop()
            for declared in var_maps.pop():
                tracked_names.discard(declared)
            return node

        # Return: leaving every active scope drops every owned binding still held, innermost
        # scope first and each scope in reverse declaration order (value.drop.5), *after* the
        # return value has been evaluated -- the value may read them, and a guard must outlive
        # the whole function body. A transferred binding (the bare returned identifier, an
        # implicit move, or a `move x` operand) is not dropped. ast_to_fir.py's RETURN_STATEMENT
        # conversion emits `post_return_drop_names` in order once the value is built; a bare
        # `return;` has nothing to evaluate, so its drops simply precede it.
        if node.node_type == NodeTypes.RETURN_STATEMENT:
            wrap = ASTNode(NodeTypes.SCOPE, node.token, "scope", [], node.index)
            expr = node.children[0] if node.children else None
            if expr is not None:
                transferred = _return_transferred_identifiers(expr)
                post_drop_names = [
                    call.children[0].name
                    for call in _drops_for_frames(scope_stack)
                    if call.children[0].name not in transferred
                ]
                if post_drop_names:
                    setattr(node, "post_return_drop_names", post_drop_names)
            else:
                wrap.children.extend(_drops_for_frames(scope_stack))
            wrap.children.append(node)
            # NOTE: do NOT clear the scope_stack frames here (see the
            # identical note on Break/Continue below). scope_stack frames
            # for outer scopes are shared, mutable list objects visible to
            # every sibling branch (e.g. both arms of an if/elif/else, or
            # code after the if entirely) -- clearing them here previously
            # made every *later* return/scope-exit in the function believe
            # already-handled-on-this-one-path variables needed no drop at
            # all, silently leaking them on every other path (FIRV-O3).
            # A return is terminal, so no other statement in *this* block
            # follows it; any apparent "extra" drop this leaves for a
            # provably-unreachable join point downstream (e.g. both arms
            # of an if/else already returned) lands in a block
            # ast_to_fir.py's _seal_open_blocks prunes as unreachable.
            return wrap

        # If/elif/else: process the condition against the real (shared) scope
        # -- it always evaluates -- then fork scope_stack per arm so a move
        # inside only one branch doesn't corrupt tracking for its sibling or
        # for code after the whole statement. `_move_source_identifier`/
        # `_apply_move_semantics` record a move by removing the moved name
        # from whichever frame it's declared in; since frames are the same
        # shared, mutable list objects visible to every arm, processing arms
        # sequentially against one shared scope_stack made a move real on
        # only one path look like it happened on every path -- either
        # leaking an outer variable neither arm actually consumed on the
        # untaken path (FIRV-O3) or, once the reconciliation below started
        # correctly noticing the variable is still needed on the other arm,
        # double-dropping it there instead (FIRV-O2), because a single
        # trailing drop placed after the whole if/else runs on *every* path
        # reaching the join, including the one that already moved it.
        # A terminating arm (return/break/continue on every path) is a dead
        # end for anything past the if -- it already drained its own
        # scope_stack contents via the Return/Break/Continue handling above,
        # so it's excluded from reconciliation entirely, matching
        # semantic_analyzer.py's analogous if/else ownership merge.
        if node.node_type == NodeTypes.IF_STATEMENT:
            if not node.children:
                return node
            condition = process_node(node.children[0])
            then_branch = node.children[1] if len(node.children) > 1 else None
            else_branch = node.children[2] if len(node.children) > 2 else None

            baseline = [list(frame) for frame in scope_stack]

            def _run_arm(branch: Optional[ASTNode]):
                if branch is None:
                    return None, baseline, False
                scope_stack.clear()
                scope_stack.extend([list(frame) for frame in baseline])
                processed = process_node(branch)
                frames = [list(frame) for frame in scope_stack]
                return processed, frames, _definitely_terminates(branch)

            processed_then, then_frames, then_terminates = _run_arm(then_branch)
            processed_else, else_frames, else_terminates = _run_arm(else_branch)
            then_live = not then_terminates
            else_live = not else_terminates

            merged = [list(frame) for frame in baseline]
            for i in range(len(baseline)):
                for nm, vt, ia in baseline[i]:
                    then_has = any(n2 == nm for n2, _, _ in then_frames[i])
                    else_has = any(n2 == nm for n2, _, _ in else_frames[i])
                    then_moved_live = then_live and not then_has
                    else_moved_live = else_live and not else_has
                    if not (then_moved_live or else_moved_live):
                        continue  # untouched on every live path -- keep tracking as-is
                    if then_moved_live and else_moved_live:
                        # Consumed on every live path -- fully handled already.
                        merged[i] = [t for t in merged[i] if t[0] != nm]
                        continue
                    # Mixed: consumed on one live path, not the other. Insert
                    # an explicit drop directly at the tail of whichever live
                    # arm(s) still hold it -- a shared trailing drop after
                    # the whole if-statement can't be correct for only one
                    # of two diverging paths.
                    if then_live and then_has:
                        processed_then.children.append(_make_drop_call(nm, vt, ia))
                    if else_live and else_has:
                        if processed_else is None:
                            # No else branch: synthesize an empty one so the
                            # drop still runs on the (implicit) false path.
                            processed_else = ASTNode(NodeTypes.SCOPE, node.token, "scope", [], node.index)
                        processed_else.children.append(_make_drop_call(nm, vt, ia))
                    merged[i] = [t for t in merged[i] if t[0] != nm]

            scope_stack.clear()
            scope_stack.extend(merged)

            new_children = [condition]
            if processed_then is not None:
                new_children.append(processed_then)
            if processed_else is not None:
                new_children.append(processed_else)
            node.children = new_children
            return node

        # Match: like if/else, fork the scope stack per arm so a move inside one arm does
        # not end the tracking for the others, and drop at the end of the arms that keep a
        # value some other arm moved.
        if node.node_type == NodeTypes.MATCH_EXPRESSION and node.children:
            node.children[0] = process_node(node.children[0])
            baseline = [list(frame) for frame in scope_stack]
            arms = []  # (arm, frames after it, terminates)
            for arm in node.children[1:]:
                scope_stack.clear()
                scope_stack.extend([list(frame) for frame in baseline])
                arm.children = [process_node(c) for c in arm.children]
                body = arm.children[0] if arm.children else None
                arms.append((arm, [list(frame) for frame in scope_stack], _definitely_terminates(body)))
            merged = [list(frame) for frame in baseline]
            for i in range(len(baseline)):
                for nm, vt, ia in baseline[i]:
                    holds = [
                        (arm, any(n2 == nm for n2, _, _ in frames[i]))
                        for arm, frames, terminates in arms if not terminates
                    ]
                    if all(has for _arm, has in holds):
                        continue
                    merged[i] = [t for t in merged[i] if t[0] != nm]
                    for arm, has in holds:
                        if not has:
                            continue
                        body = arm.children[0]
                        if body.node_type != NodeTypes.SCOPE:
                            if not getattr(node, "is_statement_match", False):
                                node.unreconciled_move = nm  # reported by the semantic analyzer
                                continue
                            body = ASTNode(NodeTypes.SCOPE, body.token, "scope", [body], body.index)
                            body.parent = arm
                            arm.children[0] = body
                        body.children.append(_make_drop_call(nm, vt, ia))
            scope_stack.clear()
            scope_stack.extend(merged)
            return node

        # Break/Continue: drop all owned vars in scopes between here and the loop boundary
        if node.node_type in (NodeTypes.BREAK_STATEMENT, NodeTypes.CONTINUE_STATEMENT):
            wrap = ASTNode(NodeTypes.SCOPE, node.token, "scope", [], node.index)
            if loop_boundaries:
                boundary = loop_boundaries[-1]
                # Drain all frames from innermost back to (and including) the loop body frame
                frames_to_drain = scope_stack[boundary:]
                wrap.children.extend(_drops_for_frames(frames_to_drain))
            elif scope_stack:
                # Fallback: no recorded loop boundary — drain innermost scope only
                wrap.children.extend(_drops_for_frames([scope_stack[-1]]))
            wrap.children.append(node)
            if node.node_type == NodeTypes.BREAK_STATEMENT and loop_breaks:
                loop_breaks[-1].append({nm for frame in scope_stack for nm, _vt, _ia in frame})
            # NOTE: do NOT clear the scope_stack frames here. Break/continue only
            # exits one iteration/the loop — other iterations (or the fallthrough path
            # for break) still need the scope-exit drops. The registry-based
            # firescript_free is safe against double-free (registry_remove is a no-op
            # for already-freed pointers), so any redundant scope-exit drop is harmless.
            return wrap

        # Loop statements: record loop boundary before processing body
        if node.node_type in (NodeTypes.WHILE_STATEMENT, NodeTypes.FOR_STATEMENT, NodeTypes.FOR_IN_STATEMENT):
            loop_boundaries.append(len(scope_stack))
            loop_breaks.append([])
            held_before = {nm for frame in scope_stack for nm, _vt, _ia in frame}
            new_children = []
            for idx, c in enumerate(node.children):
                if c is None:
                    new_children.append(None)
                elif node.node_type == NodeTypes.FOR_IN_STATEMENT and idx == 0:
                    # The loop variable declaration: don't track in scope_stack.
                    # Codegen manages it (stack-allocated per iteration).
                    new_children.append(c)
                else:
                    new_children.append(process_node(c))
            node.children = new_children
            loop_boundaries.pop()
            breaks = loop_breaks.pop()
            condition = node.children[0] if node.node_type == NodeTypes.WHILE_STATEMENT else None
            if condition is not None and condition.node_type == NodeTypes.LITERAL and condition.name == "true":
                # The only way out is a `break`: a value moved before every one of them
                # is gone after the loop.
                for name in sorted(held_before):
                    if breaks and all(name not in held for held in breaks):
                        _remove_from_scope_stack(name)
            return node

        # Explicit user-written drop(x): consumes x here, same as any other
        # move, so it must stop being tracked for automatic scope-exit
        # dropping. Previously masked by scope_stack being one shared,
        # unforked list across if/else arms -- a sibling branch's unrelated
        # move of the same name coincidentally cleared tracking before this
        # ever mattered. Forking scope_stack per arm (see the IF_STATEMENT
        # handler above) exposed this as a real gap: an explicit drop(x) in
        # one arm was invisible to tracking, so the other arm still
        # "having" x looked like a genuine mixed-consumption case, and the
        # reconciliation logic inserted a second, redundant drop right next
        # to the user's own explicit one (FIRV-O2, double-drop).
        if node.node_type == NodeTypes.FUNCTION_CALL and node.name == "__drop":
            new_children = [process_node(c) if c is not None else None for c in node.children]
            node.children = new_children
            target = new_children[0] if new_children else None
            if target is not None and target.node_type == NodeTypes.IDENTIFIER:
                for frame in reversed(var_maps):
                    if target.name in frame:
                        vt, ia, origin = frame[target.name]
                        if is_dropped_type(vt, ia):
                            _remove_from_scope_stack(target.name)
                        break
            return node

        # Call sites, `this.super(args)` and enum variant construction: a by-value argument that
        # is a bare identifier is copied into the callee, so the caller keeps (and drops) its
        # own; only a `move x` argument (handled when the identifier itself is processed)
        # hands ownership over. Nothing here to track beyond the arguments themselves.

        # A class: its methods see the class's type parameters
        if node.node_type == NodeTypes.CLASS_DEFINITION:
            type_param_stack.append(type_param_stack[-1] | set(getattr(node, "type_params", None) or []))
            new_children = []
            for c in node.children:
                new_children.append(process_node(c) if c is not None else None)
            node.children = new_children
            type_param_stack.pop()
            return node

        # Other nodes: recurse into children
        new_children = []
        for c in node.children:
            new_children.append(process_node(c) if c is not None else None)
        node.children = new_children
        return node

    # Treat root like a scope for top-level declarations
    scope_stack = [[]]
    var_maps = [dict()]
    new_root_children = []
    for child in ast.children:
        if child.node_type == NodeTypes.MATCH_EXPRESSION:
            child.is_statement_match = True
        new_root_children.append(process_node(child))
    # Drop top-level owned vars at the end of the program, in reverse declaration order
    # (value.drop.10).
    ast.children = new_root_children + _drops_for_frames([scope_stack[-1]])

    return ast
