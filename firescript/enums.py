from enum import Enum, auto


class NodeTypes(Enum):
    # Members are singletons compared by identity, so the identity hash is
    # correct, and unlike Enum.__hash__ (a Python-level method) it costs
    # nothing: node types are looked up in sets and dicts on every AST node
    # in every pass.
    __hash__ = object.__hash__

    ROOT = "Root"
    DIRECTIVE = "Directive"
    IMPORT_STATEMENT = "ImportStatement"
    IF_STATEMENT = "IfStatement"
    ELIF_STATEMENT = "ElifStatement"
    ELSE_STATEMENT = "ElseStatement"
    WHILE_STATEMENT = "WhileStatement"
    FOR_STATEMENT = "ForStatement"
    FOR_IN_STATEMENT = "ForInStatement"
    BREAK_STATEMENT = "BreakStatement"
    CONTINUE_STATEMENT = "ContinueStatement"
    VARIABLE_DECLARATION = "VariableDeclaration"
    VARIABLE_ASSIGNMENT = "VariableAssignment"
    BINARY_EXPRESSION = "BinaryExpression"
    EQUALITY_EXPRESSION = "EqualityExpression"
    RELATIONAL_EXPRESSION = "RelationalExpression"
    LITERAL = "Literal"
    IDENTIFIER = "Identifier"
    FUNCTION_CALL = "FunctionCall"
    SCOPE = "Scope"
    ARRAY_LITERAL = "ArrayLiteral"
    ARRAY_ACCESS = "ArrayAccess"
    METHOD_CALL = "MethodCall"
    COMPOUND_ASSIGNMENT = "CompoundAssignment"
    UNARY_EXPRESSION = "UnaryExpression"
    FUNCTION_DEFINITION = "FunctionDefinition"
    PARAMETER = "Parameter"
    RETURN_STATEMENT = "ReturnStatement"
    CLASS_DEFINITION = "ClassDefinition"
    CLASS_FIELD = "ClassField"
    FIELD_ACCESS = "FieldAccess"
    ASSIGNMENT = "Assignment"
    CLASS_METHOD_DEFINITION = "ClassMethodDefinition"
    TYPE_METHOD_CALL = "TypeMethodCall"
    CONSTRUCTOR_CALL = "ConstructorCall"
    CAST_EXPRESSION = "CastExpression"
    SUPER_CALL = "SuperCall"
    GENERATOR_DEFINITION = "GeneratorDefinition"
    YIELD_STATEMENT = "YieldStatement"
    INTERFACE_DEFINITION = "InterfaceDefinition"
    INTERFACE_METHOD = "InterfaceMethod"
    ENUM_DEFINITION = "EnumDefinition"
    ENUM_VARIANT = "EnumVariant"
    ENUM_VARIANT_CONSTRUCT = "EnumVariantConstruct"
    MATCH_EXPRESSION = "MatchExpression"
    MATCH_ARM = "MatchArm"


class CompilerDirective(Enum):
    __hash__ = object.__hash__  # identity hash, see NodeTypes

    ENABLE_SYSCALLS = "enable_syscalls"
    ENABLE_DROPS = "enable_drops"
    ENABLE_LOWLEVEL_STDOUT = "enable_lowlevel_stdout"
    ENABLE_PROCESS_ARGS = "enable_process_args"
    ENABLE_LOWLEVEL_RUNTIME = "enable_lowlevel_runtime"
    ENABLE_BUILTIN_METHODS = "enable_builtin_methods"
    ENABLE_WRAPPING_ARITHMETIC = "enable_wrapping_arithmetic"
