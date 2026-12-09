"""The documentation site only shows pages that mkdocs.yml's navigation lists,
so a page left out is effectively unpublished (regression: Collections, Enums,
Match, Text and others were never shown, and Benchmarks pointed nowhere)."""
from __future__ import annotations

import os
import re

from harness import pyunit as t
from harness.config import REPO_ROOT

_DOCS = os.path.join(REPO_ROOT, "docs")
# Not part of the published site's navigation.
_UNLISTED_DIRECTORIES = ("internal", "spec")


def _navigation_entries() -> set:
    with open(os.path.join(REPO_ROOT, "mkdocs.yml"), "r", encoding="utf-8") as f:
        config = f.read()
    nav = config[config.index("\nnav:") + 1 :]
    # The nav block ends at the next top-level key.
    end = re.search(r"\n(?=\S)", nav)
    if end:
        nav = nav[: end.start()]
    return set(re.findall(r":\s+(\S+\.md)", nav))


def _user_facing_pages() -> list:
    pages = []
    for directory, subdirs, files in os.walk(_DOCS):
        if directory == _DOCS:
            subdirs[:] = [d for d in subdirs if d not in _UNLISTED_DIRECTORIES]
        subdirs.sort()
        for name in sorted(files):
            if name.endswith(".md"):
                pages.append(os.path.relpath(os.path.join(directory, name), _DOCS).replace(os.sep, "/"))
    return pages


def test_every_user_facing_page_is_in_the_navigation():
    listed = _navigation_entries()
    t.require_eq([page for page in _user_facing_pages() if page not in listed], [])


def test_every_navigation_entry_points_at_a_page():
    missing = sorted(e for e in _navigation_entries() if not os.path.isfile(os.path.join(_DOCS, e)))
    t.require_eq(missing, [])
