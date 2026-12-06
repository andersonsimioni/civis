"""
Ticket queue of a simulated registry office (kiosk -> waiting room -> counter).

Pure logic, no UI, so the call order is testable:
  - tickets are "N-001" (normal) or "P-001" (preferencial);
  - preferential tickets are always called first (Lei nº 10.048/2000 gives
    priority to people aged 60+, pregnant or nursing women, people with
    children in arms and people with disabilities); within a lane, first
    come, first served;
  - every ticket is bound to a scenario, so calling it starts a training
    session with that citizen.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime

from civis.personas.base import PersonaKind
from civis.scenarios.discovery import ScenarioCard

PRIORITY_NORMAL = "N"
PRIORITY_PREFERRED = "P"
PRIORITY_LABELS = {PRIORITY_NORMAL: "Normal", PRIORITY_PREFERRED: "Preferencial"}
# How many recent calls the waiting-room panel keeps on screen.
CALL_HISTORY_SIZE = 4


@dataclass
class Ticket:
    code: str
    priority: str
    category: str
    scenario_id: str
    issued_at: datetime
    called_at: datetime | None = None
    counter_number: int | None = None

    def wait_minutes(self, now: datetime) -> int:
        """Whole minutes waited until it was called (or until `now`)."""
        end = self.called_at or now
        return max(0, int((end - self.issued_at).total_seconds() // 60))


@dataclass
class QueueState:
    tickets: list[Ticket] = field(default_factory=list)
    issued_count: dict[str, int] = field(
        default_factory=lambda: {PRIORITY_NORMAL: 0, PRIORITY_PREFERRED: 0}
    )

    def waiting(self) -> list[Ticket]:
        """Tickets not yet called, in the order they will be called."""
        pending = [t for t in self.tickets if t.called_at is None]
        return sorted(pending, key=lambda t: (t.priority != PRIORITY_PREFERRED, t.issued_at))

    def called(self) -> list[Ticket]:
        """Most recent calls first."""
        done = [t for t in self.tickets if t.called_at is not None]
        return sorted(done, key=lambda t: t.called_at, reverse=True)[:CALL_HISTORY_SIZE]


def issue_ticket(
    state: QueueState,
    *,
    priority: str,
    category: str,
    scenario_id: str,
    now: datetime,
) -> Ticket:
    """Print the next ticket of a lane, e.g. the 7th preferential is 'P-007'."""
    if priority not in PRIORITY_LABELS:
        raise ValueError(f"Prioridade desconhecida: {priority!r} (use 'N' ou 'P').")
    state.issued_count[priority] += 1
    ticket = Ticket(
        code=f"{priority}-{state.issued_count[priority]:03d}",
        priority=priority,
        category=category,
        scenario_id=scenario_id,
        issued_at=now,
    )
    state.tickets.append(ticket)
    return ticket


def call_next(state: QueueState, *, counter_number: int, now: datetime) -> Ticket | None:
    """Call the next ticket (preferential first) to a counter; None if nobody waits."""
    waiting = state.waiting()
    if not waiting:
        return None
    ticket = waiting[0]
    ticket.called_at = now
    ticket.counter_number = counter_number
    return ticket


def pick_scenario(
    cards: list[ScenarioCard],
    *,
    category: str | None,
    priority: str,
    rng: random.Random,
) -> ScenarioCard:
    """
    Choose which citizen holds a ticket. Preferential tickets favour the
    elderly-confused persona (the typical 60+ case); everything else is
    drawn from the category, falling back to any scenario.
    """
    pool = [c for c in cards if category is None or c.category == category] or list(cards)
    if priority == PRIORITY_PREFERRED:
        elderly = [c for c in pool if c.persona_kind == PersonaKind.CONFUSED]
        pool = elderly or pool
    return rng.choice(pool)
