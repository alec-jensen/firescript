#!/usr/bin/env python3
"""Lint and review tracker for the firescript Language Specification.

See README.md ("Conventions") for the format this enforces. Pure standard library.

    python docs/spec/check.py                 lint + review summary per chapter
    python docs/spec/check.py --unreviewed    list rules awaiting (or invalidated) review
    python docs/spec/check.py --term WORD     every rule mentioning WORD
    python docs/spec/check.py --tbd           every open TBD
    python docs/spec/check.py --verify ID...  record owner verification
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

RULE_LINE = re.compile(r"^r\[([^\]]*)\]\s*$")
RULE_ID = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*\.\d+$")
DEF_LINE = re.compile(r"^d\[([^\]]*)\]\s*$")
REF = re.compile(r"\[\[([^\]|]+)(?:\|[^\]]*)?\]\]")
FENCE = re.compile(r"^```(.*)$")
EXAMPLE_INFO = re.compile(r"^firescript (valid|invalid FS-([A-Z]+-\d{4}|TBD))$")
CODE = re.compile(r"FS-([A-Z]+-\d{4}|TBD)")
KEYWORD = re.compile(r"\b(MUST NOT|MUST|SHOULD NOT|SHOULD|MAY)\b")
SECTIONS = ("Syntax", "Legality", "Static semantics", "Dynamic semantics", "Notes")
RULE_SECTIONS = ("Syntax", "Legality", "Static semantics", "Dynamic semantics")
FORBIDDEN_DYNAMIC = re.compile(r"compile-time error|\brejected\b|ill-formed", re.I)
FORBIDDEN_WORDS = re.compile(r"\b(undefined|unspecified)\b", re.I)


@dataclass
class Rule:
    id: str
    file: str
    line: int
    section: str
    lines: list[str] = field(default_factory=list)  # raw lines of the block, ID line excluded
    examples: int = 0
    example_codes: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(self.lines).strip()

    @property
    def hash(self) -> str:
        norm = " ".join(self.text.split())
        return hashlib.sha256(norm.encode()).hexdigest()[:12]

    def prose(self) -> str:
        """Rule text with fenced code removed."""
        return "\n".join(strip_fences(self.lines))


def strip_fences(lines: list[str]) -> list[str]:
    out, inside = [], False
    for ln in lines:
        if FENCE.match(ln):
            inside = not inside
            continue
        if not inside:
            out.append(ln)
    return out


class Spec:
    def __init__(self, root: Path):
        self.root = root
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.rules: dict[str, Rule] = {}
        self.order: list[str] = []
        self.loose: list[tuple[str, int, str]] = []  # prose lines outside any rule
        self.terms: dict[str, str] = {}
        self.code_owner: dict[str, str] = {}
        self.areas: list[str] = []
        self.chapters = sorted(root.glob("[0-9][0-9]-*.md"))
        self.parse_glossary()
        for ch in self.chapters:
            self.parse_chapter(ch)
        self.lint()

    def err(self, where: str, msg: str) -> None:
        self.errors.append(f"{where}: {msg}")

    def warn(self, where: str, msg: str) -> None:
        self.warnings.append(f"{where}: {msg}")

    # ---------------------------------------------------------------- parsing
    def parse_glossary(self) -> None:
        path = self.root / "glossary.md"
        if not path.exists():
            self.err("glossary.md", "missing")
            return
        cur = None
        for n, ln in enumerate(path.read_text().splitlines(), 1):
            if ln.startswith("areas:"):
                self.areas = [w.strip() for w in ln[len("areas:"):].split(",") if w.strip()]
                continue
            m = DEF_LINE.match(ln)
            if m:
                cur = m.group(1).strip()
                if cur in self.terms:
                    self.err(f"glossary.md:{n}", f"term '{cur}' defined twice")
                self.terms[cur] = ""
            elif cur and ln.strip() and not ln.startswith("#"):
                self.terms[cur] += ln.strip() + " "

    def parse_chapter(self, path: Path) -> None:
        section = ""
        rule: Rule | None = None
        in_fence = False
        fence_info = ""
        name = path.name
        for n, ln in enumerate(path.read_text().splitlines(), 1):
            f = FENCE.match(ln)
            if f:
                if not in_fence:
                    in_fence, fence_info = True, f.group(1).strip()
                    if rule is not None and fence_info.startswith("firescript"):
                        em = EXAMPLE_INFO.match(fence_info)
                        if em:
                            rule.examples += 1
                            if em.group(2):
                                rule.example_codes.append("FS-" + em.group(2))
                        else:
                            self.err(f"{name}:{n}", f"bad example label '{fence_info}'")
                else:
                    in_fence = False
                if rule is not None:
                    rule.lines.append(ln)
                continue
            if in_fence:
                if rule is not None:
                    rule.lines.append(ln)
                continue
            h = re.match(r"^(#+)\s+(.*)$", ln)
            if h:
                rule = None
                if len(h.group(1)) == 4:
                    section = h.group(2).strip()
                    if section not in SECTIONS:
                        self.err(f"{name}:{n}", f"unknown subsection '{section}' (expected {', '.join(SECTIONS)})")
                elif len(h.group(1)) < 4:
                    section = ""
                continue
            m = RULE_LINE.match(ln)
            if m:
                rid = m.group(1).strip()
                if not RULE_ID.match(rid):
                    self.err(f"{name}:{n}", f"malformed rule id '{rid}'")
                if rid in self.rules:
                    self.err(f"{name}:{n}", f"duplicate rule id '{rid}' (first at {self.rules[rid].file}:{self.rules[rid].line})")
                rule = Rule(rid, name, n, section)
                if section not in RULE_SECTIONS:
                    self.err(f"{name}:{n}", f"rule '{rid}' is outside a rule subsection (Syntax/Legality/Static semantics/Dynamic semantics) (in '{section or 'no subsection'}')")
                if rid not in self.rules:
                    self.rules[rid] = rule
                    self.order.append(rid)
                continue
            if rule is not None:
                rule.lines.append(ln)
            else:
                self.loose.append((name, n, ln))
        if in_fence:
            self.err(name, "unterminated code fence")

    # ------------------------------------------------------------------ lint
    def lint(self) -> None:
        for rid in self.order:
            r = self.rules[rid]
            where = f"{r.file}:{r.line} [{rid}]"
            prose = r.prose()
            if not r.text:
                self.err(where, "empty rule")
                continue
            if r.section == "Legality" and not KEYWORD.search(prose):
                self.err(where, "no normative keyword (MUST/SHOULD/MAY...)")
            codes = [m.group(0) for m in CODE.finditer(prose)]
            if r.section == "Legality":
                if len(codes) != 1:
                    self.err(where, f"Legality rule must state exactly one diagnostic code (FS-AREA-NNNN or FS-TBD), found {len(codes)}")
                for c in codes:
                    if c == "FS-TBD":
                        self.warn(where, "diagnostic code not yet allocated (FS-TBD)")
                        continue
                    area = c.split("-")[1]
                    if self.areas and area not in self.areas:
                        self.err(where, f"unknown code area '{area}' in {c} (see glossary.md 'areas:')")
                    if c in self.code_owner:
                        self.err(where, f"code {c} already belongs to r[{self.code_owner[c]}] (one code per rule, never shared)")
                    else:
                        self.code_owner[c] = rid
            elif codes:
                self.err(where, "diagnostic codes belong only in Legality rules")
            if re.search(r"\bFSC-", prose):
                self.err(where, "FSC-* codes are compiler-internal and have no place in the spec")
            if r.section == "Dynamic semantics" and FORBIDDEN_DYNAMIC.search(prose):
                self.err(where, "Dynamic semantics rule talks about compile-time rejection (belongs in Legality)")
            for line in strip_fences(r.lines):
                if FORBIDDEN_WORDS.search(line) and "IMPL-DEFINED" not in line:
                    self.err(where, "'undefined'/'unspecified' is not allowed; the fls has no undefined behavior")
            for ref in REF.findall(prose):
                if ref not in self.rules and ref not in self.terms:
                    self.err(where, f"dangling reference [[{ref}]]")
            if r.examples == 0 and r.section == "Legality":
                self.warn(where, "no example")
            unlinked = re.sub(r"`[^`]*`|\*\*TBD:\*\*.*", "", REF.sub("", prose), flags=re.S)
            for t in self.terms:
                if re.search(rf"(?<![-\w]){re.escape(t)}(?![-\w])", unlinked):
                    self.warn(where, f"defined term '{t}' used without a [[link]]")
        for rid in self.order:
            r = self.rules[rid]
            for c in r.example_codes:
                if c != "FS-TBD" and c not in self.code_owner:
                    self.err(f"{r.file}:{r.line} [{rid}]", f"example refers to unallocated code {c}")
        for name, n, ln in self.loose:  # prose outside rules (headings are not included)
            for ref in REF.findall(ln):
                if ref not in self.rules and ref not in self.terms:
                    self.err(f"{name}:{n}", f"dangling reference [[{ref}]]")

    # ---------------------------------------------------------------- review
    def ledger_path(self) -> Path:
        return self.root / "review.json"

    def ledger(self) -> dict:
        try:
            return json.loads(self.ledger_path().read_text())
        except (OSError, ValueError):
            return {}

    def status(self, rid: str, led: dict) -> str:
        e = led.get(rid)
        if e is None:
            return "unreviewed"
        return "verified" if e["hash"] == self.rules[rid].hash else "stale"


def tbds(rule: Rule) -> list[str]:
    found = re.findall(r"\*\*TBD:\*\*.*?(?=\n\s*\n|\Z)", rule.text, flags=re.S)
    return [" ".join(t.split()) for t in found]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dir", default=str(Path(__file__).parent), help="spec directory (default: this one)")
    ap.add_argument("--unreviewed", action="store_true")
    ap.add_argument("--term")
    ap.add_argument("--tbd", action="store_true")
    ap.add_argument("--verify", nargs="+", metavar="ID")
    ap.add_argument("--warnings", action="store_true", help="also print warnings")
    a = ap.parse_args()

    spec = Spec(Path(a.dir))
    led = spec.ledger()

    if a.verify:
        bad = [i for i in a.verify if i not in spec.rules]
        if bad:
            print("unknown rule id(s): " + ", ".join(bad), file=sys.stderr)
            return 2
        today = datetime.date.today().isoformat()
        for i in a.verify:
            led[i] = {"hash": spec.rules[i].hash, "date": today}
        spec.ledger_path().write_text(json.dumps(led, indent=2, sort_keys=True) + "\n")
        print(f"verified {len(a.verify)} rule(s)")
        return 0

    if a.term:
        pat = re.compile(rf"\b{re.escape(a.term)}", re.I)
        hits = [spec.rules[i] for i in spec.order if pat.search(spec.rules[i].prose())]
        for r in hits:
            print(f"--- r[{r.id}]  ({r.file}, {r.section}, {spec.status(r.id, led)})")
            print(r.prose().strip())
        print(f"\n{len(hits)} rule(s) mention '{a.term}'")
        return 0

    if a.tbd:
        n = 0
        for i in spec.order:
            for t in tbds(spec.rules[i]):
                print(f"r[{i}]  {t}")
                n += 1
        for name, ln_no, ln in spec.loose:
            for t in re.findall(r"\*\*TBD:\*\*[^\n]*", ln):
                print(f"{name}:{ln_no}  {t}")
                n += 1
        print(f"\n{n} open TBD(s)")
        return 0

    if a.unreviewed:
        for i in spec.order:
            s = spec.status(i, led)
            if s != "verified":
                print(f"{s:10} r[{i}]  ({spec.rules[i].file})")
        return 0

    for e in spec.errors:
        print("error:   " + e)
    if a.warnings:
        for w in spec.warnings:
            print("warning: " + w)

    print(f"\n{'chapter':28} {'rules':>5} {'verified':>8} {'unreviewed':>10} {'stale':>5} {'TBD':>4}")
    total = [0, 0, 0, 0, 0]
    for ch in spec.chapters:
        ids = [i for i in spec.order if spec.rules[i].file == ch.name]
        st = [spec.status(i, led) for i in ids]
        row = [len(ids), st.count("verified"), st.count("unreviewed"), st.count("stale"), sum(len(tbds(spec.rules[i])) for i in ids) + sum(len(re.findall(r'\*\*TBD:\*\*', l)) for nm, _, l in spec.loose if nm == ch.name)]
        total = [x + y for x, y in zip(total, row)]
        print(f"{ch.name:28} {row[0]:>5} {row[1]:>8} {row[2]:>10} {row[3]:>5} {row[4]:>4}")
    print(f"{'total':28} " + " ".join(f"{x:>{w}}" for x, w in zip(total, (5, 8, 10, 5, 4))))
    print(f"\n{len(spec.errors)} error(s), {len(spec.warnings)} warning(s)" + ("" if a.warnings else " (use --warnings)"))
    return 1 if spec.errors else 0


if __name__ == "__main__":
    sys.exit(main())
