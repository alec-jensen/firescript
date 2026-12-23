"""Parse every example of the specification with the grammar in 02-grammar.md.

    python docs/spec/check_grammar.py        # report examples the grammar treats wrongly

A `valid` example must parse. An `invalid` one must parse too, since it breaks a rule of
another chapter, unless its code is in SYNTAX_CODES or NOT_IN_GRAMMAR.
The recognizer explores every alternative, so the order of alternatives does not matter.
"""
import glob
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TYPES = {"int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64",
         "float32", "float64", "float128", "bool", "char", "string"}
CONTEXTUAL = {"held"}
# Areas whose errors are about text or syntax, so their invalid examples need not parse.
SYNTAX_CODES = ("FS-LEX-", "FS-SYN-")
# Rules that forbid something the grammar has no form for.
NOT_IN_GRAMMAR = {
    "FS-DECL-0034": "an interface method with a body",
    "FS-DECL-0035": "a field in an interface",
    "FS-DECL-0051": "a statement at the top level",
    "FS-EXPR-0009": "an assignment as an expression",
    "FS-MOD-0006": "an import inside a function",
    "FS-TYPE-0011": "a reference to a reference",
    "FS-TYPE-0018": "void as the type of a variable",
}

TOKEN = re.compile(r'''
    (?P<skip>\s+|//[^\n]*)
  | (?P<STRING>[rf]?"""(?:\\.|[^\\])*?"""|f"(?:\{\{|\}\}|\{[^{}]*\}|\\.|[^"\\{}])*"|r?"(?:\\.|[^"\\\n])*")
  | (?P<CHAR>'(?:\\u\{\w+\}|\\.|[^'\\])')
  | (?P<NUMBER>0[xXoObB][\w]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?(?:[iuf]\d+)?)
  | (?P<word>[A-Za-z_]\w*)
  | (?P<op>\*\*=|<<=|\*\*|\+\+|--|\+=|-=|\*=|/=|%=|&=|\|=|\^=|==|!=|<=|&&|\|\||<<|->|[-+*/%=<>!&|^~.,;:?@()\[\]{}])
''', re.X | re.S)


def strip_block_comments(text):
    out, depth, i = [], 0, 0
    while i < len(text):
        two = text[i:i + 2]
        if two == "/*":
            depth, i = depth + 1, i + 2
        elif two == "*/" and depth:
            depth, i = depth - 1, i + 2
        else:
            out.append(text[i] if not depth else " ")
            i += 1
    return "".join(out)


def tokenize(text, keywords):
    """[(kind, text, position)]. A `>` is always a token of its own; `>>`, `>=` and
    `>>=` are matched as adjacent tokens."""
    text, tokens, i = strip_block_comments(text), [], 0
    while i < len(text):
        m = TOKEN.match(text, i)
        if not m:
            return None
        kind, value = m.lastgroup, m.group()
        if kind == "word":
            kind = "TYPENAME" if value in TYPES else "op" if value in keywords or value == "_" else "NAME"
        if kind != "skip":
            tokens.append((kind, value, i))
        i = m.end()
    return tokens


def parse_grammar(text):
    source = "\n".join(re.findall(r"```ebnf\n(.*?)```", text, re.S))
    toks = re.findall(r"'[^']+'|,\.\.|[A-Za-z_]+|[=;|\[\]{}()]", source)
    rules, pos = {}, 0

    def alt():
        nonlocal pos
        options = [seq()]
        while toks[pos] == "|":
            pos += 1
            options.append(seq())
        return ("alt", options) if len(options) > 1 else options[0]

    def seq():
        nonlocal pos
        items = []
        while toks[pos] not in ("|", ";", "]", "}", ")"):
            t = toks[pos]
            pos += 1
            if t in "[{(":
                inner = alt()
                pos += 1
                item = {"[": ("opt", inner), "{": ("rep", inner), "(": inner}[t]
            elif t[0] == "'":
                item = ("tok", t[1:-1])
            else:
                item = ("kind", t) if t.isupper() else ("rule", t)
            if toks[pos] == ",..":
                pos += 1
                item = ("seq", [item, ("rep", ("seq", [("tok", ","), item])), ("opt", ("tok", ","))])
            items.append(item)
        return ("seq", items)

    while pos < len(toks):
        name = toks[pos]
        assert toks[pos + 1] == "=", (name, toks[pos:pos + 4])
        assert name not in rules, f"{name} is defined twice"
        pos += 2
        rules[name] = alt()
        pos += 1
    used = set()

    def walk(node):
        if node[0] == "rule":
            used.add(node[1])
        elif node[0] in ("seq", "alt"):
            for child in node[1]:
                walk(child)
        elif node[0] in ("opt", "rep"):
            walk(node[1])

    for body in rules.values():
        walk(body)
    missing, unused = used - set(rules), set(rules) - used - {"module"}
    assert not missing and not unused, f"undefined: {sorted(missing)}, unused: {sorted(unused)}"
    return rules


class Recognizer:
    def __init__(self, rules, tokens):
        self.rules, self.tokens, self.memo, self.furthest = rules, tokens, {}, 0

    def ends(self, node, i):
        op, arg = node
        if op == "rule":
            key = (arg, i)
            if key not in self.memo:
                self.memo[key] = frozenset()
                self.memo[key] = frozenset(self.ends(self.rules[arg], i))
            return self.memo[key]
        if op == "tok":
            j = i
            parts = [arg] if ">" not in arg or arg in (">", "->") else re.findall(r">|=", arg)
            for n, part in enumerate(parts):
                if j >= len(self.tokens) or self.tokens[j][1] != part or self.tokens[j][0] not in ("op", "NAME"):
                    return set()
                if self.tokens[j][0] == "NAME" and part not in CONTEXTUAL:
                    return set()
                if n and self.tokens[j][2] != self.tokens[j - 1][2] + 1:
                    return set()
                j += 1
            self.furthest = max(self.furthest, j)
            return {j}
        if op == "kind":
            if i < len(self.tokens) and self.tokens[i][0] == arg:
                self.furthest = max(self.furthest, i + 1)
                return {i + 1}
            return set()
        if op == "alt":
            return set().union(*(self.ends(o, i) for o in arg))
        if op == "opt":
            return {i} | set(self.ends(arg, i))
        if op == "seq":
            here = {i}
            for item in arg:
                here = set().union(*(self.ends(item, j) for j in here)) if here else here
            return here
        seen, todo = {i}, [i]  # rep
        while todo:
            for j in self.ends(arg, todo.pop()):
                if j not in seen:
                    seen.add(j)
                    todo.append(j)
        return seen


# What an example may be: a file, a run of declarations and statements, or class members.
STARTS = [("rule", "module"),
          ("rep", ("alt", [("rule", "import"), ("rule", "statement"),
                           ("seq", [("opt", ("tok", "export")), ("rule", "declaration")]), ("rule", "member")]))]


def parses(rules, tokens, starts=STARTS):
    best = 0
    for start in starts:
        r = Recognizer(rules, tokens)
        if len(tokens) in r.ends(start, 0):
            return True, 0
        best = max(best, r.furthest)
    return False, best


def main():
    sys.setrecursionlimit(20000)
    with open(os.path.join(HERE, "02-grammar.md"), encoding="utf-8") as f:
        rules = parse_grammar(f.read())
    with open(os.path.join(HERE, "01-lexical.md"), encoding="utf-8") as f:
        lexical = f.read()
    listed = lexical[lexical.index("r[lex.key.1]"):lexical.index("#### Legality", lexical.index("r[lex.key.2]"))]
    keywords = set(re.findall(r"`([A-Za-z]\w*)`", listed)) - TYPES
    with open(os.path.join(HERE, "02-grammar.md"), encoding="utf-8") as f:
        words = set(re.findall(r"'([A-Za-z]+)'", "\n".join(re.findall(r"```ebnf\n(.*?)```", f.read(), re.S))))
    problems = [f"01-lexical.md: '{w}' is used by the grammar but is not a keyword"
                for w in sorted(words - keywords - CONTEXTUAL)]
    count = 0
    for path in sorted(glob.glob(os.path.join(HERE, "*.md"))):
        with open(path, encoding="utf-8") as f:
            text = f.read()
        for m in re.finditer(r"```firescript(?: (valid|invalid) ?(\S*))?\n(.*?)```", text, re.S):
            verdict, code, body = m.groups()
            if verdict == "invalid" and code.startswith(SYNTAX_CODES):
                continue
            count += 1
            tokens = tokenize(body.replace("{ ... }", "{ }"), keywords)
            # A snippet may hold bare statements; only a whole file can show that they are not allowed.
            starts = STARTS[:1] if code == "FS-DECL-0051" else STARTS
            ok, at = (False, 0) if tokens is None else parses(rules, tokens, starts)
            expected = code not in NOT_IN_GRAMMAR
            if ok != expected:
                line = text.count("\n", 0, m.start()) + 2
                near = "cannot be divided into tokens" if tokens is None else (
                    "parses, but should not" if ok else
                    f"stops at `{' '.join(t[1] for t in tokens[max(0, at - 4):at + 2])}`")
                problems.append(f"{os.path.basename(path)}:{line} {code or 'valid'}: {near}")
    print("\n".join(problems))
    print(f"{count} examples, {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
