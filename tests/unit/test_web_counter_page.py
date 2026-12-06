"""AppTest coverage for the "Balcão" page: kiosk, call panel and counter."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from civis.counter.queue import PRIORITY_PREFERRED
from civis.web.views.counter import QUEUE_KEY, SERVING_KEY

_REPO_ROOT = Path(__file__).resolve().parents[2]
_APP_PATH = _REPO_ROOT / "src" / "civis" / "web" / "app.py"
_VIEWS_DIR = _REPO_ROOT / "src" / "civis" / "web" / "views"


@pytest.fixture()
def counter() -> AppTest:
    at = AppTest.from_file(str(_APP_PATH))
    at.switch_page(str(_VIEWS_DIR / "counter.py"))
    at.run()
    assert not at.exception, at.exception
    return at


def _markdown(at: AppTest) -> str:
    return " ".join(m.value for m in at.markdown)


def test_page_opens_with_a_lived_in_queue(counter: AppTest) -> None:
    assert any("Balcão de atendimento" in t.value for t in counter.title)
    assert len(counter.session_state[QUEUE_KEY].waiting()) == 5
    assert "Painel de chamada" in _markdown(counter)


def test_kiosk_prints_a_ticket(counter: AppTest) -> None:
    counter.button(key="kiosk_take").click().run()
    markdown = _markdown(counter)
    assert "SUA SENHA" in markdown
    assert len(counter.session_state[QUEUE_KEY].waiting()) == 6


def test_calling_serves_preferential_tickets_first(counter: AppTest) -> None:
    queue = counter.session_state[QUEUE_KEY]
    expected_first = queue.waiting()[0]
    counter.button(key="counter_call_next").click().run()
    serving_code = counter.session_state[SERVING_KEY]
    assert serving_code == expected_first.code
    if any(t.priority == PRIORITY_PREFERRED for t in queue.tickets):
        assert serving_code.startswith("P-")
    # The panel now shows the called ticket and the counter offers both channels.
    assert serving_code in _markdown(counter)
    assert any(b.key == "counter_serve_chat" for b in counter.button)


def test_simulated_arrivals_grow_the_queue(counter: AppTest) -> None:
    counter.button(key="kiosk_simulate").click().run()
    assert len(counter.session_state[QUEUE_KEY].waiting()) == 8
