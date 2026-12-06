"""Kiosk ticket queue: numbering, legal priority order, scenario binding."""

from __future__ import annotations

import random
from datetime import datetime, timedelta

import pytest

from civis.counter.queue import (
    PRIORITY_NORMAL,
    PRIORITY_PREFERRED,
    QueueState,
    call_next,
    issue_ticket,
    pick_scenario,
)
from civis.personas.base import PersonaKind
from civis.scenarios.discovery import ScenarioCard

T0 = datetime(2026, 11, 10, 9, 0)


def _issue(state: QueueState, priority: str, minutes: int) -> str:
    return issue_ticket(
        state, priority=priority, category="nascimento", scenario_id="s",
        now=T0 + timedelta(minutes=minutes),
    ).code


def test_codes_are_numbered_per_lane() -> None:
    state = QueueState()
    assert _issue(state, PRIORITY_NORMAL, 0) == "N-001"
    assert _issue(state, PRIORITY_NORMAL, 1) == "N-002"
    assert _issue(state, PRIORITY_PREFERRED, 2) == "P-001"


def test_preferential_is_called_first_then_arrival_order() -> None:
    state = QueueState()
    _issue(state, PRIORITY_NORMAL, 0)       # N-001 arrived first
    _issue(state, PRIORITY_PREFERRED, 5)    # P-001 arrived later
    _issue(state, PRIORITY_NORMAL, 1)       # N-002
    later = T0 + timedelta(minutes=10)
    order = [call_next(state, counter_number=1, now=later).code for _ in range(3)]
    assert order == ["P-001", "N-001", "N-002"]
    assert call_next(state, counter_number=1, now=T0) is None


def test_wait_minutes_freezes_when_called() -> None:
    state = QueueState()
    _issue(state, PRIORITY_NORMAL, 0)
    ticket = call_next(state, counter_number=2, now=T0 + timedelta(minutes=12, seconds=40))
    assert ticket.counter_number == 2
    assert ticket.wait_minutes(T0 + timedelta(hours=3)) == 12


def test_call_history_is_most_recent_first_and_capped() -> None:
    state = QueueState()
    for minute in range(6):
        _issue(state, PRIORITY_NORMAL, minute)
    for minute in range(6):
        call_next(state, counter_number=1, now=T0 + timedelta(minutes=10 + minute))
    history = [t.code for t in state.called()]
    assert history == ["N-006", "N-005", "N-004", "N-003"]


def test_unknown_priority_is_rejected() -> None:
    with pytest.raises(ValueError, match="Prioridade"):
        issue_ticket(QueueState(), priority="X", category="c", scenario_id="s", now=T0)


def _card(scenario_id: str, category: str, kind: PersonaKind) -> ScenarioCard:
    return ScenarioCard(
        scenario_id=scenario_id, title=scenario_id, category=category, persona_kind=kind,
        persona_label="x", difficulty="Fácil", icon="📄", pitch="", what_happens="", watch_for="",
    )


def test_preferential_ticket_favours_elderly_persona_in_category() -> None:
    cards = [
        _card("rg_aggressive", "nascimento", PersonaKind.AGGRESSIVE),
        _card("cert_confused", "nascimento", PersonaKind.CONFUSED),
        _card("obito", "obito", PersonaKind.CONFUSED),
    ]
    rng = random.Random(0)
    picks = {
        pick_scenario(
            cards, category="nascimento", priority=PRIORITY_PREFERRED, rng=rng
        ).scenario_id
        for _ in range(20)
    }
    assert picks == {"cert_confused"}


def test_empty_category_falls_back_to_any_scenario() -> None:
    cards = [_card("only", "casamento", PersonaKind.AGGRESSIVE)]
    picked = pick_scenario(cards, category="obito", priority=PRIORITY_NORMAL, rng=random.Random(1))
    assert picked.scenario_id == "only"
