"""On-disk cache for compiler-internal build products.

Compiling the firescript-implemented runtime (std/internal/*.fire) to FIR is
the same work on every compiler invocation, and by far the largest fixed
cost of a compile. This module persists such products between processes,
the way CPython persists bytecode in __pycache__.

An entry is valid only for the exact compiler it was built by: the key
covers the path, size and modification time of every compiler source file
(*.py) and every standard library file (*.fire) under the firescript/
directory, plus the Python version. Any edit to the compiler or the
standard library therefore invalidates every entry.

The cache is strictly an optimization: any failure to read or write it
falls back to building the product from scratch. Set FIRESCRIPT_NO_CACHE=1
to bypass it entirely.

Determinism: a cached product is the pickled result of the same
deterministic build, so compiling with a warm cache produces byte-identical
output to compiling with a cold one.
"""

import os
import sys

_COMPILER_DIR = os.path.dirname(os.path.abspath(__file__))
_CACHE_DIR = os.path.join(_COMPILER_DIR, "__fscache__")
_FORMAT_VERSION = 1

_fingerprint = None


def _enabled() -> bool:
    return not os.environ.get("FIRESCRIPT_NO_CACHE")


def _compiler_fingerprint() -> bytes:
    """Identifies every file whose content can affect a cached product.

    Stored verbatim at the head of each entry and compared on load (no
    hashing: the listing is only a few kilobytes)."""
    global _fingerprint
    if _fingerprint is not None:
        return _fingerprint
    entries = []
    stack = [_COMPILER_DIR]
    while stack:
        directory = stack.pop()
        with os.scandir(directory) as it:
            for entry in it:
                name = entry.name
                if entry.is_dir(follow_symlinks=False):
                    if name not in ("__pycache__", "__fscache__"):
                        stack.append(entry.path)
                elif name.endswith(".py") or name.endswith(".fire"):
                    st = entry.stat()
                    entries.append((entry.path, st.st_size, st.st_mtime_ns))
    # sorted() so the key does not depend on directory enumeration order.
    entries.sort()
    # The compiler directory itself is part of the key (through the absolute
    # paths): cached products may embed absolute paths into it.
    lines = [repr((_FORMAT_VERSION, sys.version))]
    lines.extend(f"{path}|{size}|{mtime}" for path, size, mtime in entries)
    _fingerprint = ("\n".join(lines) + "\n\0").encode("utf-8")
    return _fingerprint


def _entry_path(name: str) -> str:
    return os.path.join(_CACHE_DIR, f"{name}.pkl")


def load(name: str):
    """Return the cached product `name`, or None if there is no valid entry."""
    if not _enabled():
        return None
    try:
        fingerprint = _compiler_fingerprint()
        with open(_entry_path(name), "rb") as f:
            data = f.read()
        if not data.startswith(fingerprint):
            return None
        import pickle

        return pickle.loads(memoryview(data)[len(fingerprint):])
    except Exception:  # noqa: BLE001 - a bad or missing entry is just a miss
        return None


def store(name: str, product) -> None:
    """Persist `product` as `name`. Failures are ignored."""
    if not _enabled():
        return
    try:
        import pickle

        path = _entry_path(name)
        data = _compiler_fingerprint() + pickle.dumps(product, protocol=pickle.HIGHEST_PROTOCOL)
        os.makedirs(_CACHE_DIR, exist_ok=True)
        # Write to a process-unique temporary file and rename into place, so
        # concurrent compiler invocations never observe a partial entry.
        tmp = f"{path}.{os.getpid()}.tmp"
        try:
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
        except Exception:
            # e.g. another compiler process has the entry open (Windows
            # refuses the rename): leave that entry alone and drop ours.
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
    except Exception:  # noqa: BLE001 - the cache is only an optimization
        pass
