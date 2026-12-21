import bisect
import functools
import os


def safe_relpath(path: str, start: str | None = None) -> str:
    """os.path.relpath, falling back to the input path if it can't be made
    relative (e.g. Windows ValueError when path and start are on different
    drives). Used only for cosmetic display paths in error messages."""
    try:
        return os.path.relpath(path, start)
    except ValueError:
        return path


@functools.lru_cache(maxsize=32)
def _line_starts(file: str) -> list[int]:
    return [0] + [i + 1 for i, char in enumerate(file) if char == "\n"]


@functools.lru_cache(maxsize=32)
def _lines(file: str) -> list[str]:
    return file.splitlines()


def get_line_and_coumn_from_index(file: str, index: int) -> tuple[int, int]:
    # An index past the end reads as the end of the file.
    index = max(0, min(index, len(file)))
    starts = _line_starts(file)
    line = bisect.bisect_right(starts, index)
    return line, index - starts[line - 1] + 1


def get_line(file: str, line: int) -> str:
    return _lines(file)[line - 1]
