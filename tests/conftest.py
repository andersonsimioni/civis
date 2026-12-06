"""
Suite-wide test configuration.

AppTest's default per-run timeout is 3 s. The full app (theme, navigation,
scenario discovery) fits comfortably on an idle machine but crossed 3 s when
the box was busy, which made ~1 in 5 suite runs fail on a random web test.
A 15 s ceiling keeps genuinely hung scripts failing while removing the flake.
"""

from __future__ import annotations

import pytest
from streamlit.testing.v1 import AppTest

APPTEST_TIMEOUT_S = 15.0


@pytest.fixture(autouse=True)
def _generous_apptest_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    original = AppTest.from_file.__func__

    def from_file(cls, script_path, *, default_timeout: float = APPTEST_TIMEOUT_S):
        return original(cls, script_path, default_timeout=max(default_timeout, APPTEST_TIMEOUT_S))

    monkeypatch.setattr(AppTest, "from_file", classmethod(from_file))
