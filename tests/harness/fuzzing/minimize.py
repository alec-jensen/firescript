"""Delta debugging (Zeller's ddmin) over lines, then over tokens."""
from __future__ import annotations

from harness.fuzzing.mutate import TOKEN_RE


class Budget:
    """Caps how many candidates a minimization may try."""

    def __init__(self, predicate, max_checks: int):
        self.predicate = predicate
        self.remaining = max_checks

    def __call__(self, text: str) -> bool:
        if self.remaining <= 0:
            return False
        self.remaining -= 1
        return self.predicate(text)


def ddmin(items: list, still_fails) -> list:
    """Smallest sublist found for which `still_fails` holds; `items` must."""
    chunks = 2
    while len(items) >= 2:
        size = max(1, len(items) // chunks)
        start, reduced = 0, False
        while start < len(items):
            candidate = items[:start] + items[start + size:]
            if candidate and still_fails(candidate):
                items, reduced = candidate, True
            else:
                start += size
        if reduced:
            chunks = max(2, chunks - 1)
        elif size == 1:
            break
        else:
            chunks = min(len(items), chunks * 2)
    return items


def minimize(text: str, predicate, max_checks: int = 600) -> str:
    """A smaller text for which `predicate` still holds (`text` itself if
    nothing smaller was found within the budget)."""
    check = Budget(predicate, max_checks)
    lines = ddmin(text.split("\n"), lambda parts: check("\n".join(parts)))
    tokens = ddmin(TOKEN_RE.findall("\n".join(lines)), lambda parts: check("".join(parts)))
    return "".join(tokens)
