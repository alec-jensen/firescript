"""Seeded corpus mutation.

Case `i` of master seed `s` depends only on (s, i, corpus contents): never on
scheduling, parallelism, or hash/dict/set iteration order. The corpus is an
explicitly sorted list and every random choice is made from a list."""
from __future__ import annotations

import os
import random
import re
from dataclasses import dataclass

from harness import seeds

TOKEN_RE = re.compile(
    r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|\w+|\s+"
    r"|==|!=|<=|>=|&&|\|\||\+\+|--|\*\*|\+=|-=|->|=>|.",
    re.S,
)
_EXPECT_RE = re.compile(r"/\*\s*EXPECT.*?\*/", re.S)

TYPES = [
    "int8", "int32", "int64", "uint8", "uint64", "float32", "float64",
    "float128", "string", "bool", "char", "void",
]
INTERESTING = [
    "{", "}", "(", ")", "[", "]", "<", ">", ",", ";", ".", ":", "?", "&", "&mut ", "=", "+", "-", "**",
    "as", "break", "class", "const", "continue", "enum", "fn", "import", "match", "move ",
    "new", "null", "return", "super", "this", "unique ", "yield", "interface", "implements", "where",
    "int32", "string", "void", "float128", "T", "<int32>", "[0]", ".copy()", "generator<int32>",
    "0", "-1", "9999999999999999999999", "1e999", "'a'", '""', "directive enable_drops;",
]
CHARS = list("{}()[]<>\"'\\;,.:?!&|^~+-*/%=_#@$` \t\n\r0123456789abcxyzXYZ") + [
    "\0", "\x0b", "\x0c", "\x7f", "\u00e9", "\u2028", "\ufeff", "\U0001f600",
]
HUGE = [
    "9" * 40, "9" * 5000, "1e99999", "0." + "1" * 5000, "2147483648", "-9223372036854775809i64",
    '"' + "a" * 100000 + '"', "a" * 20000, "1e400f32", "340282366920938463463374607431768211456u64",
    "'\\x'", '"\\q"',
]
HUGE_TEMPLATES = [
    "int32 z = %s;", "int64 z = %s;", "float64 z = %s;", "float128 z = %s;", "[int32] z = [%s];",
    "int32 z = 1 ** %s;", "int32 z = 1 / (%s - %s);", "string z = %s;", "int32 %s = 1;",
    "[int32] a = [1]; int32 z = a[%s];", "const int32 K = %s; int32 z = K * K;",
]
DEPTHS = [20, 60, 200, 1000, 5000]


def _nest(rng: random.Random) -> str:
    d = rng.choice(DEPTHS)
    return rng.choice([
        "int32 z = " + "(" * d + "1" + ")" * d + ";",
        "int32 z = " + "1 + " * d + "1;",
        "bool z = " + "!" * d + "true;",
        "if (true) { " * d + "}" * d,
        "[int32] z = " + "[" * d + "]" * d + ";",
        "int32 z = " + "-" * d + "1;",
        "int32 z = 1" + " as int32" * d + ";",
        "if (true) {} " + "else if (true) {} " * d,
        "Box<" * d + "int32" + ">" * d + " z;",
        "int32 z = " + "f(" * d + "1" + ")" * d + ";",
        "string z = " + '"a" + ' * d + '"a";',
    ])


@dataclass
class FuzzCase:
    index: int
    origin: str  # corpus-relative posix path the mutant is derived from
    kind: str
    text: str


def load_corpus(root: str) -> list[tuple[str, str]]:
    """(relative posix path, source without EXPECT blocks), sorted by path."""
    found = []
    for dirpath, _dirs, names in os.walk(root):
        for name in names:
            if name.endswith(".fire"):
                path = os.path.join(dirpath, name)
                found.append((os.path.relpath(path, root).replace(os.sep, "/"), path))
    corpus = []
    for rel, path in sorted(found):
        with open(path, "r", encoding="utf-8") as f:
            corpus.append((rel, _EXPECT_RE.sub("", f.read())))
    return corpus


def _significant(tokens: list[str]) -> list[int]:
    return [i for i, t in enumerate(tokens) if not t.isspace() and not t.startswith(("//", "/*"))]


def _chars(rng, text, corpus):
    s = list(text)
    for _ in range(rng.choice([1, 1, 2, 4])):
        op = rng.choice(["del", "ins", "rep", "swap"])
        i = rng.randrange(len(s) + 1)
        if op == "ins" or i >= len(s):
            s.insert(i, rng.choice(CHARS))
        elif op == "del":
            del s[i:i + rng.choice([1, 1, 2, 8])]
        elif op == "rep":
            s[i] = rng.choice(CHARS)
        else:
            j = rng.randrange(len(s))
            s[i], s[j] = s[j], s[i]
    return "".join(s)


def _tokens(rng, text, corpus):
    t = TOKEN_RE.findall(text)
    for _ in range(rng.choice([1, 1, 1, 2, 3])):
        idx = _significant(t)
        if not idx:
            t.append(rng.choice(INTERESTING))
            continue
        op = rng.choice(["del", "dup", "swap", "rep", "rep", "ident", "ident", "type", "type"])
        i = rng.choice(idx)
        if op == "del":
            del t[i]
        elif op == "dup":
            t.insert(i, t[i] + " ")
        elif op == "swap":
            j = rng.choice(idx)
            t[i], t[j] = t[j], t[i]
        elif op == "rep":
            t[i] = rng.choice(INTERESTING)
        elif op == "ident":
            names = [k for k in idx if t[k][0].isalpha() or t[k][0] == "_"]
            if names:
                t[rng.choice(names)] = t[rng.choice(names)]
        else:
            types = [k for k in idx if t[k] in TYPES]
            if types:
                t[rng.choice(types)] = rng.choice(TYPES + ["[int32]", "int32?", "int32[]"])
    return "".join(t)


def _lines(rng, text, corpus):
    lines = text.split("\n")
    for _ in range(rng.choice([1, 1, 2, 3])):
        op = rng.choice(["del", "dup", "move", "insert", "insert", "replace", "foreign"])
        p = rng.randrange(len(lines) + 1)
        own = [line for line in lines if line.strip()] or [""]
        if op == "del":
            del lines[p:p + 1]
        elif op == "dup":
            lines.insert(p, rng.choice(own))
        elif op == "move" and lines:
            line = lines.pop(rng.randrange(len(lines)))
            lines.insert(min(p, len(lines)), line)
        elif op == "insert":
            lines.insert(p, rng.choice(own))
        elif op == "replace":
            lines[p:p + 1] = [rng.choice(own)]
        else:
            other = rng.choice(corpus)[1].split("\n")
            lines.insert(p, rng.choice([line for line in other if line.strip()] or [""]))
    return "\n".join(lines)


def _splice(rng, text, corpus):
    t = TOKEN_RE.findall(text)
    other = TOKEN_RE.findall(rng.choice(corpus)[1])
    a = rng.randrange(len(other) + 1)
    segment = other[a:a + rng.randint(2, 60)]
    i = rng.randrange(len(t) + 1)
    t[i:i + rng.choice([0, 0, 1, 5, 30])] = [" "] + segment + [" "]
    return "".join(t)


def _truncate(rng, text, corpus):
    return text[:rng.randrange(len(text) + 1)]


def _deep(rng, text, corpus):
    return text + "\n" + _nest(rng) + "\n"


def _huge(rng, text, corpus):
    return text + "\n" + rng.choice(HUGE_TEMPLATES).replace("%s", rng.choice(HUGE)) + "\n"


MUTATORS = [
    ("chars", _chars, 12),
    ("tokens", _tokens, 45),
    ("lines", _lines, 22),
    ("splice", _splice, 10),
    ("truncate", _truncate, 5),
    ("deep", _deep, 3),
    ("huge", _huge, 3),
]


def generate(master_seed: str, index: int, corpus: list[tuple[str, str]]) -> FuzzCase:
    rng = random.Random(seeds.derive(master_seed, "fuzz", str(index)))
    origin, text = rng.choice(corpus)
    weights = [w for _, _, w in MUTATORS]
    applied = []
    for _ in range(rng.choice([1, 1, 1, 1, 2, 2, 3])):
        name, mutator, _weight = rng.choices(MUTATORS, weights)[0]
        text = mutator(rng, text, corpus)
        applied.append(name)
    return FuzzCase(index=index, origin=origin, kind="+".join(applied), text=text)
