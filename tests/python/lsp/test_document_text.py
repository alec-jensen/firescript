"""The language server keeps documents in sync incrementally, so a didChange
entry is only the edited fragment; `current_text` must give the handler the
complete current document instead (regression: diagnostics, hover and
completion were computed from the one typed character)."""
from __future__ import annotations

import os
import sys

from harness import pyunit as t
from harness.config import REPO_ROOT

sys.path.insert(0, REPO_ROOT)
sys.path.insert(0, os.path.join(REPO_ROOT, "firescript"))

from firescript.lsp.lsp_utils import current_text  # noqa: E402


class _Doc:
    def __init__(self, source: str):
        self.source = source


class _Workspace:
    def __init__(self, docs: dict):
        self._docs = docs

    def get_text_document(self, uri: str):
        return self._docs[uri]


def test_uses_the_full_workspace_text_not_the_edited_fragment():
    ws = _Workspace({"file:///a.fire": _Doc("x: int32 = 1;\nx.")})
    t.require_eq(current_text(ws, "file:///a.fire", "."), "x: int32 = 1;\nx.")


def test_falls_back_to_the_given_text_for_an_untracked_document():
    t.require_eq(current_text(_Workspace({}), "file:///missing.fire", "whole"), "whole")
