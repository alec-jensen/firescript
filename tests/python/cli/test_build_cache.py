"""The on-disk build cache (`firescript/build_cache.py`): an entry is only served to the exact
compiler that wrote it, `FIRESCRIPT_NO_CACHE` bypasses it, and a compile served from the cache
produces the same binary as one that builds everything from scratch."""
from __future__ import annotations

import os
import sys

from harness import pyunit as t
from harness.config import REPO_ROOT

sys.path.insert(0, os.path.join(REPO_ROOT, "firescript"))

import build_cache  # noqa: E402


class _TempCache:
    """Points build_cache at an empty directory with a fixed compiler fingerprint."""

    def __init__(self, directory: str, fingerprint: bytes = b"compiler-A\n\0"):
        self.directory = directory
        self.fingerprint = fingerprint

    def __enter__(self):
        self._orig = (build_cache._CACHE_DIR, build_cache._fingerprint, os.environ.pop("FIRESCRIPT_NO_CACHE", None))
        build_cache._CACHE_DIR = self.directory
        build_cache._fingerprint = self.fingerprint

    def __exit__(self, *exc):
        build_cache._CACHE_DIR, build_cache._fingerprint, no_cache = self._orig
        os.environ.pop("FIRESCRIPT_NO_CACHE", None)
        if no_cache is not None:
            os.environ["FIRESCRIPT_NO_CACHE"] = no_cache


def test_entry_round_trips_and_is_rejected_for_another_compiler():
    with t.tmpdir() as tmp, _TempCache(tmp):
        t.require_eq(build_cache.load("thing"), None)
        build_cache.store("thing", {"a": [1, 2, 3]})
        t.require_eq(build_cache.load("thing"), {"a": [1, 2, 3]})
        # Any change to a compiler or standard library file changes the fingerprint.
        build_cache._fingerprint = b"compiler-B\n\0"
        t.require_eq(build_cache.load("thing"), None)


def test_no_cache_environment_variable_bypasses_the_cache():
    with t.tmpdir() as tmp, _TempCache(tmp):
        build_cache.store("thing", 1)
        os.environ["FIRESCRIPT_NO_CACHE"] = "1"
        t.require_eq(build_cache.load("thing"), None)
        build_cache.store("other", 2)
        t.require(not os.path.exists(os.path.join(tmp, "other.pkl")), "store wrote with the cache disabled")


def test_cached_and_uncached_compiles_produce_the_same_binary():
    source = (
        "import @firescript/std.io.println;\n\n"
        'name: string = "cache";\n'
        'println("hello " + name.upper());\n'
        "println(3.5f128 as string);\n"
    )
    with t.tmpdir() as tmp:
        with open(os.path.join(tmp, "prog.fire"), "w", encoding="utf-8", newline="\n") as f:
            f.write(source)
        binaries = []
        for label, no_cache in (("cached", None), ("uncached", "1")):
            saved = os.environ.pop("FIRESCRIPT_NO_CACHE", None)
            if no_cache is not None:
                os.environ["FIRESCRIPT_NO_CACHE"] = no_cache
            try:
                proc = t.run_compiler(["prog.fire", "-o", f"{label}.exe"], cwd=tmp, timeout=120.0)
            finally:
                os.environ.pop("FIRESCRIPT_NO_CACHE", None)
                if saved is not None:
                    os.environ["FIRESCRIPT_NO_CACHE"] = saved
            t.require_eq(proc.returncode, 0, proc.stdout + proc.stderr)
            with open(os.path.join(tmp, f"{label}.exe"), "rb") as f:
                binaries.append(f.read())
        t.require(binaries[0] == binaries[1], "a compile served from the build cache differs from an uncached one")
