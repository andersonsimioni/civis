"""
"Balcão" page: a physical registry office in one screen.

Kiosk (citizen takes a ticket) -> waiting-room call panel -> counter (the
trainee calls the next ticket and serves it by chat or by voice). The queue
logic lives in civis.counter.queue; this module only draws it. The citizen
behind a ticket is a real scenario, but the counter shows only the service
and priority — a real clerk does not know who is a fraudster either.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta
from html import escape
from pathlib import Path

import streamlit as st

from civis.counter.chime import chime_wav
from civis.counter.queue import (
    PRIORITY_LABELS,
    PRIORITY_NORMAL,
    PRIORITY_PREFERRED,
    QueueState,
    Ticket,
    call_next,
    issue_ticket,
    pick_scenario,
)
from civis.scenarios.categories import CANONICAL_CATEGORIES, CATEGORY_ICONS, CATEGORY_LABELS
from civis.scenarios.discovery import ScenarioCard, discover_scenarios
from civis.web.markup import one_line
from civis.web.state import PENDING_START_KEY
from civis.web.voice_link import voice_session_url, warm_up_voice_gateway

SCENARIOS_DIR = Path("data/scenarios")
COUNTER_NUMBER = 1
OFFICE_NAME = "1º Ofício de Registro Civil · Florianópolis (fictício)"
# Citizens already waiting when the page first opens, and how long ago they
# arrived (minutes) — gives the panel a lived-in look from the first second.
INITIAL_ARRIVALS_MIN_AGO = (17, 11, 8, 4, 1)
PREFERRED_SHARE = 0.3       # ~30% of simulated arrivals are preferential
ARRIVALS_PER_CLICK = 3
# Above this wait the counter warns the clerk the citizen may arrive annoyed.
LONG_WAIT_MINUTES = 15

QUEUE_KEY = "civis.counter.queue"
PRINTED_KEY = "civis.counter.printed_ticket"
SERVING_KEY = "civis.counter.serving_ticket"
CHIME_KEY = "civis.counter.play_chime"
RNG_KEY = "civis.counter.rng"


def render() -> None:
    st.title("Balcão de atendimento")
    st.caption(
        "Simule o cartório físico: o cidadão retira a senha no totem, o painel chama "
        "e você atende no guichê — por chat ou por voz."
    )
    cards = discover_scenarios(SCENARIOS_DIR)
    if not cards:
        st.info("Nenhum cenário em data/scenarios/ — não há quem atender.")
        return
    warm_up_voice_gateway()
    queue = _queue(cards)
    now = datetime.now()

    _render_call_panel(queue, now)
    kiosk_col, counter_col = st.columns([1, 1.25], gap="large")
    with kiosk_col:
        _render_kiosk(queue, cards, now)
    with counter_col:
        _render_counter(queue, now)
        _render_waiting_list(queue, now)


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------


def _rng() -> random.Random:
    if RNG_KEY not in st.session_state:
        st.session_state[RNG_KEY] = random.Random()
    return st.session_state[RNG_KEY]


def _queue(cards: list[ScenarioCard]) -> QueueState:
    if QUEUE_KEY not in st.session_state:
        queue = QueueState()
        now = datetime.now()
        for minutes_ago in INITIAL_ARRIVALS_MIN_AGO:
            _simulate_arrival(queue, cards, now - timedelta(minutes=minutes_ago))
        st.session_state[QUEUE_KEY] = queue
    return st.session_state[QUEUE_KEY]


def _simulate_arrival(queue: QueueState, cards: list[ScenarioCard], when: datetime) -> Ticket:
    rng = _rng()
    priority = PRIORITY_PREFERRED if rng.random() < PREFERRED_SHARE else PRIORITY_NORMAL
    card = pick_scenario(cards, category=None, priority=priority, rng=rng)
    return issue_ticket(
        queue, priority=priority, category=card.category, scenario_id=card.scenario_id, now=when
    )


def _ticket_by_code(queue: QueueState, code: str | None) -> Ticket | None:
    return next((t for t in queue.tickets if t.code == code), None)


def _service_label(category: str) -> str:
    return f"{CATEGORY_ICONS.get(category, '📄')} {CATEGORY_LABELS.get(category, category)}"


# ---------------------------------------------------------------------------
# Waiting-room call panel
# ---------------------------------------------------------------------------


def _render_call_panel(queue: QueueState, now: datetime) -> None:
    history = queue.called()
    current = history[0] if history else None
    previous = "".join(
        f"<div class='civis-panel-prev'><b>{escape(t.code)}</b>"
        f"<span>Guichê {t.counter_number:02d}</span></div>"
        for t in history[1:]
    ) or "<div class='civis-panel-prev empty'>—</div>"
    code = escape(current.code) if current else "— — —"
    counter = f"{current.counter_number:02d}" if current else "--"
    service = (
        escape(_service_label(current.category)) if current else "Aguardando a primeira chamada"
    )
    st.markdown(
        one_line(f"""
        <section class="civis-panel" aria-live="assertive" aria-label="Painel de chamada">
          <div class="civis-panel-top"><span>{escape(OFFICE_NAME)}</span>
            <span class="civis-panel-clock">{now:%H:%M}</span></div>
          <div class="civis-panel-main">
            <div><div class="civis-panel-label">Senha</div>
              <div class="civis-panel-code">{code}</div>
              <div class="civis-panel-service">{service}</div></div>
            <div class="civis-panel-counter"><div class="civis-panel-label">Guichê</div>
              <div class="civis-panel-code small">{counter}</div></div>
          </div>
          <div class="civis-panel-history"><div class="civis-panel-label">Últimas chamadas</div>
            <div class="civis-panel-prev-row">{previous}</div></div>
        </section>
        """),
        unsafe_allow_html=True,
    )
    if st.session_state.pop(CHIME_KEY, False):
        # The player is hidden by CSS (.st-key-counter_chime); only the sound matters.
        with st.container(key="counter_chime"):
            st.audio(chime_wav(), format="audio/wav", autoplay=True)


# ---------------------------------------------------------------------------
# Kiosk (citizen side)
# ---------------------------------------------------------------------------


def _render_kiosk(queue: QueueState, cards: list[ScenarioCard], now: datetime) -> None:
    with st.container(border=True, key="counter_kiosk"):
        st.markdown(
            one_line("""
            <div class="civis-kiosk-head"><div class="civis-kiosk-kicker">Totem de senhas</div>
              <div class="civis-kiosk-title">Bem-vindo! Retire sua senha</div></div>
            """),
            unsafe_allow_html=True,
        )
        categories = [c for c in CANONICAL_CATEGORIES if any(card.category == c for card in cards)]
        category = st.selectbox(
            "Qual serviço?", categories, format_func=_service_label, key="kiosk_category"
        )
        priority = st.radio(
            "Atendimento",
            [PRIORITY_NORMAL, PRIORITY_PREFERRED],
            format_func=lambda p: PRIORITY_LABELS[p],
            horizontal=True,
            key="kiosk_priority",
            help=(
                "Preferencial (Lei nº 10.048/2000): pessoas com 60 anos ou mais, gestantes, "
                "lactantes, pessoas com criança de colo e pessoas com deficiência."
            ),
        )
        take = st.button(
            "🎫 Retirar senha", key="kiosk_take", type="primary", use_container_width=True
        )
        if take:
            card = pick_scenario(cards, category=category, priority=priority, rng=_rng())
            ticket = issue_ticket(
                queue, priority=priority, category=category,
                scenario_id=card.scenario_id, now=now,
            )
            st.session_state[PRINTED_KEY] = ticket.code
        printed = _ticket_by_code(queue, st.session_state.get(PRINTED_KEY))
        if printed is not None:
            waiting = queue.waiting()
            ahead = waiting.index(printed) if printed in waiting else 0
            st.markdown(one_line(_ticket_html(printed, ahead)), unsafe_allow_html=True)
        simulate = st.button(
            "👥 Simular chegada de cidadãos", key="kiosk_simulate", use_container_width=True
        )
        if simulate:
            for _ in range(ARRIVALS_PER_CLICK):
                _simulate_arrival(queue, cards, now)
            st.toast(f"{ARRIVALS_PER_CLICK} cidadãos chegaram e retiraram senha.", icon="👥")


def _ticket_html(ticket: Ticket, ahead: int) -> str:
    status = (
        f"Chamada no guichê {ticket.counter_number:02d}"
        if ticket.called_at
        else f"{ahead} pessoa(s) na sua frente"
    )
    return f"""
    <div class="civis-ticket" role="img" aria-label="Senha {escape(ticket.code)}">
      <div class="civis-ticket-office">{escape(OFFICE_NAME)}</div>
      <div class="civis-ticket-label">SUA SENHA</div>
      <div class="civis-ticket-code">{escape(ticket.code)}</div>
      <div class="civis-ticket-kind">{escape(PRIORITY_LABELS[ticket.priority])} ·
        {escape(_service_label(ticket.category))}</div>
      <div class="civis-ticket-meta">{ticket.issued_at:%d/%m/%Y %H:%M} · {escape(status)}</div>
      <div class="civis-ticket-foot">Aguarde ser chamado no painel · documento fictício</div>
    </div>
    """


# ---------------------------------------------------------------------------
# Counter (trainee side)
# ---------------------------------------------------------------------------


def _render_counter(queue: QueueState, now: datetime) -> None:
    with st.container(border=True, key="counter_desk"):
        waiting_count = len(queue.waiting())
        st.markdown(
            one_line(f"""
            <div class="civis-desk-head"><div><div class="civis-kiosk-kicker">Guichê
              {COUNTER_NUMBER:02d} · você</div>
              <div class="civis-kiosk-title">Atendimento ao público</div></div>
              <div class="civis-desk-count"><b>{waiting_count}</b><span>na fila</span></div></div>
            """),
            unsafe_allow_html=True,
        )
        if st.button(
            "📣 Chamar próxima senha",
            key="counter_call_next",
            type="primary",
            use_container_width=True,
            disabled=waiting_count == 0,
        ):
            ticket = call_next(queue, counter_number=COUNTER_NUMBER, now=now)
            if ticket is not None:
                st.session_state[SERVING_KEY] = ticket.code
                st.session_state[CHIME_KEY] = True
                st.rerun()

        serving = _ticket_by_code(queue, st.session_state.get(SERVING_KEY))
        if serving is None:
            st.caption("Ninguém no guichê. Chame a próxima senha para começar.")
            return
        st.markdown(
            one_line(f"""
            <div class="civis-serving">
              <div class="civis-serving-code">{escape(serving.code)}</div>
              <div><div class="civis-serving-title">{escape(_service_label(serving.category))}</div>
                <div class="civis-serving-meta">{escape(PRIORITY_LABELS[serving.priority])} ·
                esperou {serving.wait_minutes(now)} min na fila</div></div>
            </div>
            """),
            unsafe_allow_html=True,
        )
        chat_col, voice_col = st.columns(2, gap="small")
        with chat_col:
            if st.button("💬 Atender por chat", key="counter_serve_chat", use_container_width=True):
                st.session_state[PENDING_START_KEY] = {
                    "scenario_id": serving.scenario_id,
                    "ticket_code": serving.code,
                }
                st.session_state.pop(SERVING_KEY, None)
                st.switch_page("views/new_session.py")
        with voice_col:
            st.link_button(
                "🎙️ Atender por voz",
                voice_session_url(serving.scenario_id, ticket_code=serving.code),
                use_container_width=True,
            )
        if serving.wait_minutes(now) >= LONG_WAIT_MINUTES:
            st.caption("⚠️ Esse cidadão esperou bastante — ele pode chegar impaciente.")


def _render_waiting_list(queue: QueueState, now: datetime) -> None:
    waiting = queue.waiting()
    st.markdown("<div class='civis-kiosk-kicker' style='margin-top:1rem'>Fila de espera</div>",
                unsafe_allow_html=True)
    if not waiting:
        st.markdown("<div class='civis-empty'>Fila vazia.</div>", unsafe_allow_html=True)
        return
    rows = "".join(
        f"<div class='civis-queue-row'><span class='civis-queue-code"
        f"{' pref' if t.priority == PRIORITY_PREFERRED else ''}'>{escape(t.code)}</span>"
        f"<span class='civis-queue-service'>{escape(_service_label(t.category))}</span>"
        f"<span class='civis-queue-wait'>{t.wait_minutes(now)} min</span></div>"
        for t in waiting
    )
    st.markdown(f"<div class='civis-queue'>{rows}</div>", unsafe_allow_html=True)


render()
