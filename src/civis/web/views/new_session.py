"""
"Nova sessão" page — D+.3 chat REPL with inline judge verdict.
Fase D++: persona replies stream token-by-token via ``st.write_stream``.

Three views live on this page, switched via ``st.session_state``:

    - ``"landing"`` (default): three scripted-scenario cards + a
      "Sessão aleatória" button.
    - ``"chat"``: bubble-style transcript, ``st.chat_input`` for the
      trainee, "Encerrar e avaliar" and "Cancelar" controls.
    - ``"verdict"``: the same correction panel used in
      "Sessões passadas" — rubric cards, contradictions,
      honeytoken leaks.

Session state keys (all prefixed ``civis.chat.`` so they never collide
with the filters used by the other pages):

    ``civis.chat.view``           "landing" | "chat" | "verdict"
    ``civis.chat.orchestrator``   live SessionOrchestrator
    ``civis.chat.session_id``     id of the current session on disk
    ``civis.chat.scenario_id``    e.g. "certificate_duplicate_..."
    ``civis.chat.scenario_file``  parsed ScenarioFile
    ``civis.chat.metadata``       SessionMetadata (touched every turn)
    ``civis.chat.rubric``         RubricDefinition
    ``civis.chat.judge_provider`` LLMProvider used by the judge pass
    ``civis.chat.output_dir``     Path where sidecars land
    ``civis.chat.turn_count``     int, agent turns already done
    ``civis.chat.telemetry_rows`` list[dict] persisted per turn
    ``civis.chat.max_turns``      soft cap (starts at _DEFAULT_MAX_TURNS)
    ``civis.chat.verdict``        JudgeVerdict once the judge ran
    ``civis.chat.contradictions`` dict payload for the sidecar
    ``civis.chat.honeytokens``    dict payload for the sidecar
    ``civis.chat.error``          transient error text, one rerun

Tests inject a provider factory under
``civis.chat.provider_factory`` to bypass Ollama:

    st.session_state["civis.chat.provider_factory"] = my_factory
    # signature: (role: str) -> LLMProvider

If absent, the page falls back to ``load_or_default_config`` +
``build_provider_from_config`` — the same wiring the CLI uses.
"""

from __future__ import annotations

import json
import os
import random
from collections.abc import Callable
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import Any

import streamlit as st

from civis.adversarial.honeytoken_detector import detect_honeytoken_leaks
from civis.cli.session import run_judge_with_validation
from civis.cli.wiring import (
    DEFAULT_JUDGE_KEY,
    DEFAULT_PERSONA_KEY,
    build_provider_from_config,
    load_or_default_config,
)
from civis.coach.coach import Coach
from civis.documents.templates import RenderedDocument, render_document
from civis.judge.rubric_loader import DEFAULT_RUBRIC_PATH, load_rubric_from_path
from civis.llm.provider import LLMProvider
from civis.personas.base import PersonaKind, PersonaState
from civis.scenarios.actions import AgentAction
from civis.scenarios.categories import (
    CANONICAL_CATEGORIES,
    CATEGORY_ICONS,
    CATEGORY_LABELS,
)
from civis.scenarios.discovery import ScenarioCard, discover_scenarios
from civis.session.contradiction_detector import detect_contradictions
from civis.session.orchestrator import SessionOrchestrator, TurnResult
from civis.session.scenario import (
    ScenarioFile,
    load_scenario_from_path,
    resolve_scenario_path,
)
from civis.session.storage import (
    SessionMetadata,
    SessionTranscript,
    new_session_id,
    save_contradictions_json,
    save_honeytoken_leaks_json,
    save_issued_document,
    save_metadata,
    save_transcript,
    save_turn_telemetry_json,
    save_verdict_json,
    scenario_hash,
    touch_metadata,
)
from civis.web.coach_view import (
    clear_suggestion,
    compute_suggestion,
    render_sidebar_toggle,
    render_suggestion_block,
    store_suggestion,
)
from civis.web.document_view import has_structured_fields, render_document_html
from civis.web.formatting import scenario_label
from civis.web.markup import one_line
from civis.web.state import COACH_ENABLED_KEY, PENDING_START_KEY, get_sessions_dir
from civis.web.theme import PERSONA_KIND_COLORS, PRIMARY_COLOR
from civis.web.verdict_view import (
    render_audit_reveal,
    render_contradictions,
    render_honeytoken_leaks,
    render_verdict,
)
from civis.web.voice_link import voice_session_url, warm_up_voice_gateway

# ---------------------------------------------------------------------------
# View + state constants
# ---------------------------------------------------------------------------

VIEW_KEY = "civis.chat.view"
ORCH_KEY = "civis.chat.orchestrator"
SESSION_ID_KEY = "civis.chat.session_id"
SCENARIO_ID_KEY = "civis.chat.scenario_id"
SCENARIO_FILE_KEY = "civis.chat.scenario_file"
METADATA_KEY = "civis.chat.metadata"
RUBRIC_KEY = "civis.chat.rubric"
JUDGE_PROVIDER_KEY = "civis.chat.judge_provider"
OUTPUT_DIR_KEY = "civis.chat.output_dir"
TURN_COUNT_KEY = "civis.chat.turn_count"
TELEMETRY_KEY = "civis.chat.telemetry_rows"
MAX_TURNS_KEY = "civis.chat.max_turns"
VERDICT_KEY = "civis.chat.verdict"
CONTRADICTIONS_KEY = "civis.chat.contradictions"
HONEYTOKENS_KEY = "civis.chat.honeytokens"
ERROR_KEY = "civis.chat.error"
PROVIDER_FACTORY_KEY = "civis.chat.provider_factory"
# Onda 2 T1.2 — UTC ISO string set when the chat view boots, drives
# the header timer. Kept as an ISO string (not a datetime object) so
# it round-trips through Streamlit's session_state serializer.
STARTED_AT_KEY = "civis.chat.started_at"
# Onda 2 T1.3 — bookkeeping for the queue-message injector: whether
# the warning-level and critical-level lines were already dropped
# into the transcript, so each level fires at most once per session.
QUEUE_WARNING_FIRED_KEY = "civis.chat.queue_warning_fired"
QUEUE_CRITICAL_FIRED_KEY = "civis.chat.queue_critical_fired"
# Action id the persona still has to react to (set by _execute_action,
# consumed on the next render so the reaction streams in place).
PENDING_REACTION_KEY = "civis.chat.pending_reaction"

_VIEW_LANDING = "landing"
_VIEW_CHAT = "chat"
_VIEW_VERDICT = "verdict"

# Duplicated from cli.session on purpose: importing the CLI just for the
# constants would drag Typer into the Streamlit page.
_DEFAULT_MAX_TURNS = 12
_DEFAULT_SCENARIOS_DIR = Path("data/scenarios")

# All chat-scoped state keys, so cancel/reset paths clean up in one place.
_CHAT_STATE_KEYS: tuple[str, ...] = (
    ORCH_KEY,
    SESSION_ID_KEY,
    SCENARIO_ID_KEY,
    SCENARIO_FILE_KEY,
    METADATA_KEY,
    RUBRIC_KEY,
    JUDGE_PROVIDER_KEY,
    OUTPUT_DIR_KEY,
    TURN_COUNT_KEY,
    TELEMETRY_KEY,
    MAX_TURNS_KEY,
    VERDICT_KEY,
    CONTRADICTIONS_KEY,
    HONEYTOKENS_KEY,
    ERROR_KEY,
    STARTED_AT_KEY,
    QUEUE_WARNING_FIRED_KEY,
    QUEUE_CRITICAL_FIRED_KEY,
    PENDING_REACTION_KEY,
)


# ---------------------------------------------------------------------------
# Scenario catalogue
# ---------------------------------------------------------------------------
#
# Onda 4 S4.4: the landing no longer hardcodes a list of three cards.
# Every YAML under ``data/scenarios/`` is discovered on demand and
# rendered as a card. See ``civis.scenarios.discovery`` for the walker
# + fallback rules.


def _get_landing_cards() -> list[ScenarioCard]:
    """Return every discoverable scenario as a rendered-ready card.

    Result is cached on Streamlit's ``session_state`` so re-rendering
    the landing on every user click does not re-parse every YAML — but
    a fresh page load (or an AppTest run) always sees the current disk
    state.
    """
    cache_key = "civis.landing.cards"
    cached = st.session_state.get(cache_key)
    if cached is not None:
        return cached
    cards = discover_scenarios(_DEFAULT_SCENARIOS_DIR)
    st.session_state[cache_key] = cards
    return cards


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def render() -> None:
    """Render whichever view the state machine is in."""
    pending = st.session_state.pop(PENDING_START_KEY, None)
    if pending:
        # Served from the counter page: start that citizen's scenario now.
        _start_session(pending["scenario_id"], ticket_code=pending.get("ticket_code"))
        return
    view = st.session_state.get(VIEW_KEY, _VIEW_LANDING)
    if view == _VIEW_CHAT:
        _render_chat_view()
    elif view == _VIEW_VERDICT:
        _render_verdict_view()
    else:
        _render_landing_view()


# ---------------------------------------------------------------------------
# Landing view — three clickable scenario cards + random button
# ---------------------------------------------------------------------------


# Onda 4 S4.3 — filter state keys. Kept on session_state so a user
# tweaking a dropdown does not lose the other filter across reruns.
LANDING_CATEGORY_FILTER_KEY = "civis.landing.filter.category"
LANDING_KIND_FILTER_KEY = "civis.landing.filter.persona_kind"

# Human labels for the persona-kind filter. First entry is the "no
# filter" option — its value None flows through to the filter function.
_KIND_FILTER_LABEL_ALL = "Todos os perfis"
_KIND_FILTER_CHOICES: list[tuple[str, PersonaKind | None]] = [
    (_KIND_FILTER_LABEL_ALL, None),
    ("Cidadã confusa", PersonaKind.CONFUSED),
    ("Cidadão apressado", PersonaKind.AGGRESSIVE),
    ("Fraudador social", PersonaKind.FRAUDSTER),
]
_CATEGORY_FILTER_LABEL_ALL = "Todas as categorias"


def _render_landing_view() -> None:
    """The default view: pick a scenario from disk or roll the dice.

    Onda 4 S4.4: the card list comes from
    :func:`civis.scenarios.discovery.discover_scenarios`, not from a
    hardcoded module-level list — so dropping a new YAML into
    ``data/scenarios/`` is the only step needed to add a scenario.

    Onda 4 S4.3: category + persona-kind dropdowns filter the card
    grid so the landing scales past a dozen scenarios. Both filters
    live on ``session_state`` and reset on page reload, not on
    intermediate reruns.
    """
    st.title("Nova sessão")

    # If a previous start-up failed, surface the message once and clear.
    pending_error = st.session_state.pop(ERROR_KEY, None)
    if pending_error:
        st.error(pending_error)

    all_cards = _get_landing_cards()
    warm_up_voice_gateway()
    st.markdown(one_line(_landing_hero_html(len(all_cards))), unsafe_allow_html=True)
    st.markdown(
        "<div class='civis-section-head'>"
        "<div class='civis-section-title'>Escolha o atendimento</div>"
        "<span>Cada rodada vira transcript + nota do juiz, revisitável em "
        "<b>Sessões passadas</b>.</span></div>",
        unsafe_allow_html=True,
    )
    if not all_cards:
        st.info(
            "Nenhum cenário disponível em `data/scenarios/`. Verifique "
            "o diretório e recarregue a página."
        )
        return

    filtered = _render_landing_filters(all_cards)
    _render_scenario_cards(filtered)
    st.markdown("---")
    _render_random_launch(filtered)


# Headline numbers shown on the hero. The kappa comes from the M1-A study
# (reports/study_v2_report.md); scenario count is read live from disk.
_STUDY_KAPPA_LABEL = "κ 0,643"
_PERSONA_PROFILE_COUNT = 3


def _landing_hero_html(scenario_count: int) -> str:
    """Dark hero banner: value proposition, live numbers and a mini preview."""
    return f"""
<section class="civis-hero" aria-label="Apresentação do CIVIS">
  <div class="civis-hero-grid">
    <div>
      <div class="civis-hero-kicker">Simulador de atendimento registral</div>
      <div class="civis-hero-title">Treine o balcão <em>antes</em> que o golpe chegue nele.</div>
      <div class="civis-hero-sub">Converse com cidadãos virtuais — confusos, impacientes ou
        fraudadores — emita documentos e receba uma nota por critério, com o trecho exato
        da conversa onde você acertou ou errou.</div>
      <div class="civis-hero-stats">
        <div class="civis-hero-stat"><b>{scenario_count}</b>
          <span>cenários reais de cartório</span></div>
        <div class="civis-hero-stat"><b>{_PERSONA_PROFILE_COUNT}</b>
          <span>perfis de cidadão</span></div>
        <div class="civis-hero-stat"><b>{_STUDY_KAPPA_LABEL}</b>
          <span>concordância entre juízes</span></div>
        <div class="civis-hero-stat"><b>100%</b><span>dados fictícios · LGPD</span></div>
      </div>
    </div>
    <div class="civis-hero-preview" aria-hidden="true">
      <div class="row"><div class="av">🧓</div><div class="bubble">Moço, preciso da segunda via
        da certidão, mas não lembro direito o nome da minha mãe…</div></div>
      <div class="row me"><div class="av">👤</div><div class="bubble">Sem problema, Dona Iracema.
        Antes, pode me mostrar um documento com foto?</div></div>
      <div class="verdict">
        <span class="score" style="background:#0f8a6f">Verificação 5/5</span>
        <span class="score" style="background:#0f8a6f">Proteção 5/5</span>
        <span class="score" style="background:#a8801f">Protocolo 3/5</span>
      </div>
    </div>
  </div>
</section>
"""


def _render_landing_filters(all_cards: list[ScenarioCard]) -> list[ScenarioCard]:
    """Render the category + persona-kind dropdowns and the counter.

    Returns the filtered card list. The two dropdowns bind to
    ``session_state`` under stable keys so a rerun keeps the current
    selection.
    """
    # Build the category dropdown options: only categories that have
    # at least one discovered scenario show up, so the user is never
    # presented with an empty bucket.
    categories_in_use = sorted({card.category for card in all_cards})
    # Show categories in canonical order so the dropdown feels curated.
    ordered_categories = [c for c in CANONICAL_CATEGORIES if c in categories_in_use]
    category_options = [_CATEGORY_FILTER_LABEL_ALL] + [
        f"{CATEGORY_ICONS.get(c, '📂')} {CATEGORY_LABELS.get(c, c)}"
        for c in ordered_categories
    ]
    # Map the display label back to the raw category key.
    category_key_by_label: dict[str, str | None] = {
        _CATEGORY_FILTER_LABEL_ALL: None,
    }
    for c in ordered_categories:
        display = f"{CATEGORY_ICONS.get(c, '📂')} {CATEGORY_LABELS.get(c, c)}"
        category_key_by_label[display] = c

    kind_labels = [label for label, _kind in _KIND_FILTER_CHOICES]
    kind_key_by_label = {label: kind for label, kind in _KIND_FILTER_CHOICES}

    filter_left, filter_right = st.columns(2, gap="small")
    with filter_left:
        chosen_category_label = st.selectbox(
            "Categoria",
            options=category_options,
            key=LANDING_CATEGORY_FILTER_KEY,
        )
    with filter_right:
        chosen_kind_label = st.selectbox(
            "Perfil da persona",
            options=kind_labels,
            key=LANDING_KIND_FILTER_KEY,
        )

    chosen_category = category_key_by_label.get(chosen_category_label)
    chosen_kind = kind_key_by_label.get(chosen_kind_label)

    filtered = _apply_landing_filters(
        all_cards,
        category=chosen_category,
        persona_kind=chosen_kind,
    )

    # Counter row — always visible, "X cenário(s) disponível(is)".
    total = len(filtered)
    plural = "s" if total != 1 else ""
    st.caption(
        f"**{total}** cenário{plural} disponível{plural} "
        f"com os filtros atuais."
    )

    return filtered


def _apply_landing_filters(
    cards: list[ScenarioCard],
    *,
    category: str | None,
    persona_kind: PersonaKind | None,
) -> list[ScenarioCard]:
    """Filter cards by category and persona kind. ``None`` means "any"."""
    def _matches(card: ScenarioCard) -> bool:
        if category is not None and card.category != category:
            return False
        # Persona-kind check: the filter matches when the caller
        # passes ``None`` (any kind) OR the card's kind equals the
        # requested kind. Written as a positive condition to keep
        # ruff SIM103 happy.
        return persona_kind is None or card.persona_kind == persona_kind

    return [card for card in cards if _matches(card)]


def _render_scenario_cards(cards: list[ScenarioCard]) -> None:
    """Grid layout, up to three cards per row.

    Streamlit clamps columns above 4 into a horizontally-scrollable
    row on narrow viewports; three is the sweet spot for desktop
    breakpoints without breaking mobile.
    """
    if not cards:
        st.info("Nenhum cenário encontrado com os filtros atuais.")
        return

    columns_per_row = 3
    for row_start in range(0, len(cards), columns_per_row):
        chunk = cards[row_start : row_start + columns_per_row]
        cols = st.columns(len(chunk), gap="medium")
        for col, card in zip(cols, chunk, strict=True):
            with col:
                _render_scenario_card(card)


def _render_scenario_card(card: ScenarioCard) -> None:
    """One scenario as a card: kind colour strip, title, chips, pitch, CTA, details."""
    diff_color = _difficulty_color(card.difficulty)
    kind_color = PERSONA_KIND_COLORS.get(card.persona_kind.value, PRIMARY_COLOR)
    category_label = CATEGORY_LABELS.get(card.category, card.category)
    # YAML title first; the legacy id→label table only covers the first
    # three scenarios and otherwise echoes the raw id back.
    title = card.title or scenario_label(card.scenario_id)

    st.markdown(
        one_line(f"""
        <div class="civis-scenario-card" style="--kind-color:{kind_color}">
            <div class="civis-scenario-top">
                <div class="civis-scenario-icon">{escape(card.icon)}</div>
                <div>
                    <div class="civis-scenario-category">{escape(category_label)}</div>
                    <div class="civis-scenario-title">{escape(title)}</div>
                </div>
            </div>
            <div class="civis-scenario-meta">
                <span class="civis-chip" style="color:{kind_color};background:{kind_color}14">
                    <span class="civis-chip-dot"></span>{escape(card.persona_label)}
                </span>
                <span class="civis-chip" style="background:{diff_color};color:white;">
                    {escape(card.difficulty)}
                </span>
            </div>
            <p class="civis-scenario-pitch">{escape(card.pitch)}</p>
        </div>
        """),
        unsafe_allow_html=True,
    )
    chat_col, voice_col = st.columns([1.35, 1], gap="small")
    with chat_col:
        if st.button(
            "Começar atendimento",
            key=f"start_{card.scenario_id}",
            type="primary",
            use_container_width=True,
            help="Atendimento por chat, digitando.",
        ):
            _start_session(card.scenario_id)
    with voice_col:
        st.link_button(
            "🎙️ Por voz",
            voice_session_url(card.scenario_id),
            use_container_width=True,
            help="Abre a cabine de voz numa nova aba: fale com a pessoa pelo microfone.",
        )
    with st.expander("Como corre e o que observar"):
        st.markdown(
            f"<p class='civis-scenario-body'><b>Como corre:</b> {escape(card.what_happens)}</p>"
            f"<p class='civis-scenario-body'><b>Observe:</b> {escape(card.watch_for)}</p>",
            unsafe_allow_html=True,
        )


def _render_random_launch(cards: list[ScenarioCard]) -> None:
    """
    "Sessão aleatória" affordance: rolls a die across the visible
    cards and starts the session with no further click. Respects
    whatever filter the landing has applied — an empty pool
    disables the button with a friendly hint.
    """
    left, right = st.columns([3, 1])
    with left:
        st.markdown(
            f"<div class='civis-callout'>"
            f"<b style='color:{PRIMARY_COLOR}'>Não quer escolher?</b> "
            f"Clique em <b>Sessão aleatória</b> e a plataforma sorteia "
            f"um dos cenários visíveis — bom pra treinar sem saber o "
            f"que vem pela frente, como no atendimento real."
            f"</div>",
            unsafe_allow_html=True,
        )
    with right:
        disabled = not cards
        clicked = st.button(
            "🎲 Sessão aleatória",
            key="start_random",
            use_container_width=True,
            disabled=disabled,
            help=(
                "Sorteia um dos cenários visíveis."
                if not disabled
                else "Ajuste os filtros para habilitar o sorteio."
            ),
        )
        if clicked and cards:
            picked = random.choice(cards)
            _start_session(picked.scenario_id)


# ---------------------------------------------------------------------------
# Session bootstrap
# ---------------------------------------------------------------------------


def _start_session(scenario_id: str, *, ticket_code: str | None = None) -> None:
    """
    Resolve scenario + rubric, build providers, create the on-disk
    session and stash the live orchestrator in session_state. Any failure
    is caught here so the landing survives.
    """
    try:
        scenario_path = resolve_scenario_path(
            scenario_id, scenarios_dir=_DEFAULT_SCENARIOS_DIR
        )
        scenario_file, scenario_raw = load_scenario_from_path(scenario_path)
        rubric = load_rubric_from_path(DEFAULT_RUBRIC_PATH)
        persona_provider = _build_provider(DEFAULT_PERSONA_KEY)
        judge_provider = _build_provider(DEFAULT_JUDGE_KEY)
    except Exception as exc:  # noqa: BLE001 - narrow-catch not useful; surface any startup failure
        st.session_state[ERROR_KEY] = (
            "Não foi possível iniciar a sessão. "
            f"{_format_provider_error(exc)}"
        )
        # Force a rerun so the landing renders again and picks up the
        # error banner from ERROR_KEY. Without this, the current render
        # already consumed ERROR_KEY (with pop) before the click set it.
        st.rerun()
        return

    # New session on disk. output_dir respects the CIVIS_SESSIONS_DIR env
    # var so AppTest fixtures redirect writes into tmp_path.
    output_dir = get_sessions_dir()
    session_id = new_session_id()
    transcript = SessionTranscript(session_id=session_id)
    now_iso = datetime.now(UTC).replace(microsecond=0).isoformat()
    metadata = SessionMetadata(
        session_id=session_id,
        scenario_id=scenario_file.scenario_id,
        scenario_hash=scenario_hash(scenario_raw),
        persona_provider_name=persona_provider.name,
        judge_provider_name=judge_provider.name,
        created_at=now_iso,
        last_updated_at=now_iso,
        agent_name=os.environ.get("CIVIS_AGENT_NAME") or None,
        channel="chat",
        ticket_code=ticket_code,
    )
    save_metadata(metadata, base=output_dir)
    save_transcript(transcript, base=output_dir)

    initial_state = PersonaState(
        profile=scenario_file.persona,
        emotion=scenario_file.persona.initial_emotion,
    )
    orchestrator = SessionOrchestrator(
        scenario=scenario_file,
        persona_provider=persona_provider,
        transcript=transcript,
        state=initial_state,
    )

    st.session_state[ORCH_KEY] = orchestrator
    st.session_state[SESSION_ID_KEY] = session_id
    st.session_state[SCENARIO_ID_KEY] = scenario_file.scenario_id
    st.session_state[SCENARIO_FILE_KEY] = scenario_file
    st.session_state[METADATA_KEY] = metadata
    st.session_state[RUBRIC_KEY] = rubric
    st.session_state[JUDGE_PROVIDER_KEY] = judge_provider
    st.session_state[OUTPUT_DIR_KEY] = output_dir
    st.session_state[TURN_COUNT_KEY] = 0
    st.session_state[TELEMETRY_KEY] = []
    st.session_state[MAX_TURNS_KEY] = _DEFAULT_MAX_TURNS
    # Onda 2 T1.2: seed the "session start" clock so the chat header
    # timer can render an elapsed value from the very first rerun.
    # Persisting the ISO string (not a datetime) keeps this value
    # AppTest-friendly (Streamlit's session_state pickler is happy
    # with primitives). Stored in UTC, formatted at render time.
    st.session_state[STARTED_AT_KEY] = now_iso
    # Onda 2 T1.3: fresh session → neither queue line has fired yet.
    st.session_state[QUEUE_WARNING_FIRED_KEY] = False
    st.session_state[QUEUE_CRITICAL_FIRED_KEY] = False
    st.session_state.pop(VERDICT_KEY, None)
    st.session_state.pop(CONTRADICTIONS_KEY, None)
    st.session_state.pop(HONEYTOKENS_KEY, None)
    st.session_state[VIEW_KEY] = _VIEW_CHAT
    st.rerun()


def _build_provider(role_key: str) -> LLMProvider:
    """
    Resolve a role-name to a concrete provider. Tests inject a factory
    under ``civis.chat.provider_factory`` so AppTest never touches Ollama;
    production falls back to the same wiring the CLI uses.
    """
    factory: Callable[[str], LLMProvider] | None = st.session_state.get(
        PROVIDER_FACTORY_KEY
    )
    if factory is not None:
        return factory(role_key)
    config, _source = load_or_default_config()
    return build_provider_from_config(config, role_key)


# ---------------------------------------------------------------------------
# Chat view — bubbles + input + finalize / cancel controls
# ---------------------------------------------------------------------------


def _render_chat_view() -> None:
    """Chat header + bubbles + chat_input feed line + action buttons."""
    orchestrator: SessionOrchestrator | None = st.session_state.get(ORCH_KEY)
    if orchestrator is None:
        # Someone landed here directly without a live orchestrator —
        # rebuild the landing and move on.
        st.session_state[VIEW_KEY] = _VIEW_LANDING
        st.rerun()
        return

    # Onda 2 T1.3: check the SLA thresholds BEFORE rendering the body,
    # so a freshly injected queue turn shows up on the same rerun that
    # crossed the boundary. The header (which contains the timer) is
    # rendered separately after so it always shows the current phase.
    _maybe_inject_queue_turn(orchestrator)

    _render_chat_header()
    render_sidebar_toggle()
    _render_chat_body(orchestrator)
    # A counter action was just recorded: the persona reacts right away
    # (thanks for the certificate, says goodbye...) before anything else.
    pending_action = st.session_state.pop(PENDING_REACTION_KEY, None)
    if pending_action:
        _render_action_reaction(orchestrator, pending_action)
        return
    if orchestrator.service_closed:
        _render_service_closed_card()
        return
    render_suggestion_block()
    _render_chat_input(orchestrator)
    # Phase D+++: clickable action buttons live under the chat input so
    # the trainee (and the investor watching) sees the counter's toolkit
    # right next to where they type.
    _render_action_buttons(orchestrator)


def _render_action_reaction(orchestrator: SessionOrchestrator, action_id: str) -> None:
    """Stream the persona's immediate reaction to a counter action, then persist."""
    try:
        with st.chat_message("assistant", avatar=_persona_avatar()):
            st.write_stream(orchestrator.react_to_action_streaming(action_id))
    except Exception as exc:  # noqa: BLE001 - surface any provider failure to the user
        st.session_state[ERROR_KEY] = _format_provider_error(exc)
        st.rerun()
        return
    _persist_persona_result(orchestrator.last_result)
    st.rerun()


def _render_service_closed_card() -> None:
    """After 'Encerrar atendimento' the chat is over: no input, one clear next step."""
    st.markdown(
        "<div class='civis-closed-card'><div class='civis-closed-title'>Atendimento encerrado"
        "</div><div class='civis-closed-sub'>A pessoa já se despediu. Veja como você se saiu "
        "em cada critério, com o trecho exato da conversa.</div></div>",
        unsafe_allow_html=True,
    )
    if st.button(
        "Ver minha avaliação",
        key="closed_finalize",
        type="primary",
        use_container_width=True,
    ):
        _finalize_and_render_verdict()


def _persist_persona_result(result: TurnResult | None) -> None:
    """Save transcript, metadata and per-turn telemetry after a persona reply."""
    output_dir: Path = st.session_state[OUTPUT_DIR_KEY]
    session_id: str = st.session_state[SESSION_ID_KEY]
    orchestrator: SessionOrchestrator = st.session_state[ORCH_KEY]
    save_transcript(orchestrator.transcript, base=output_dir)
    metadata: SessionMetadata = touch_metadata(st.session_state[METADATA_KEY])
    st.session_state[METADATA_KEY] = metadata
    save_metadata(metadata, base=output_dir)
    if result is None or result.llm_response is None:
        return
    telemetry_rows: list[dict[str, Any]] = st.session_state[TELEMETRY_KEY]
    telemetry_rows.append(
        {
            "turn_index": result.persona_reply.turn_index,
            "input_tokens": result.llm_response.input_tokens,
            "output_tokens": result.llm_response.output_tokens,
            "latency_ms": result.llm_response.latency_ms,
            "provider_name": result.llm_response.provider_name,
        }
    )
    save_turn_telemetry_json(
        {"session_id": session_id, "turns": telemetry_rows},
        session_id=session_id,
        base=output_dir,
    )
    st.session_state[TELEMETRY_KEY] = telemetry_rows


def _render_chat_header() -> None:
    """Title bar with scenario label + persona chip + timer + finalise/cancel."""
    scenario_id: str = st.session_state[SCENARIO_ID_KEY]
    scenario_file: ScenarioFile = st.session_state[SCENARIO_FILE_KEY]
    # YAML title first; the legacy id→label table only knows the first scenarios.
    scenario_title = scenario_file.title or scenario_label(scenario_id)
    scenario_icon = scenario_file.card_icon or "🏛️"
    persona_name = scenario_file.persona.name
    persona_kind_label = _persona_kind_label(scenario_file.persona.kind.value)

    # Onda 2 T1.2: the timer widget lives in its own column so the
    # colour badge stays visually anchored between the title block and
    # the two action buttons.
    header_left, header_timer, header_center, header_right = st.columns(
        [3.4, 1.1, 1.3, 1.0], vertical_alignment="center"
    )
    turn_count = st.session_state.get(TURN_COUNT_KEY, 0)
    max_turns = st.session_state.get(MAX_TURNS_KEY, _DEFAULT_MAX_TURNS)
    progress_pct = min(100, round(100 * turn_count / max(max_turns, 1)))
    ticket_code = st.session_state[METADATA_KEY].ticket_code
    ticket_chip = (
        f"<span class='civis-ticket-chip'>🎫 {escape(ticket_code)}</span> " if ticket_code else ""
    )
    with header_left:
        st.markdown(
            one_line(f"""
            <div class="civis-chat-head">
              <div class="civis-chat-avatar">{escape(scenario_icon)}</div>
              <div style="min-width:0">
                <div class="civis-chat-title">{escape(scenario_title)}</div>
                <div class="civis-chat-sub">{ticket_chip}{escape(persona_name)}
                  · {escape(persona_kind_label)} · turno {turn_count} de {max_turns}</div>
                <div class="civis-progress" role="progressbar" aria-valuenow="{turn_count}"
                     aria-valuemin="0" aria-valuemax="{max_turns}">
                  <div style="width:{progress_pct}%"></div></div>
              </div>
            </div>
            """),
            unsafe_allow_html=True,
        )
    with header_timer:
        _render_session_timer(scenario_file)
    with header_center:
        if st.button(
            "Encerrar e avaliar",
            key="finalize_chat",
            type="primary",
            use_container_width=True,
        ):
            _finalize_and_render_verdict()
            return
    with header_right:
        if st.button(
            "Cancelar",
            key="cancel_chat",
            use_container_width=True,
        ):
            _cancel_session()
            return

    # One-shot error banner (e.g. provider failure on the previous turn).
    pending_error = st.session_state.pop(ERROR_KEY, None)
    if pending_error:
        st.error(pending_error)


def _render_chat_body(orchestrator: SessionOrchestrator) -> None:
    """Render every turn as a chat bubble.

    Speaker mapping:
        - "agent"   → user bubble.
        - "persona" → assistant bubble.
        - "action"  → assistant bubble with a document card (Phase D+++).
    """
    if not orchestrator.transcript.turns:
        st.info(
            "A pessoa está aguardando o seu primeiro contato. Digite abaixo "
            "como você abriria o atendimento."
        )
        return
    for turn in orchestrator.transcript.turns:
        if turn.speaker == "agent":
            with st.chat_message("user", avatar=_ATTENDANT_AVATAR):
                st.markdown(turn.content)
        elif turn.speaker == "action":
            _render_action_turn_in_chat(turn.content)
        elif turn.speaker == "queue":
            # Onda 2 T1.3: queue turns render as a bordered notice
            # instead of an assistant bubble — visually clear this is
            # NOT the persona speaking, just pressure from the queue.
            _render_queue_turn_in_chat(turn.content)
        else:
            with st.chat_message("assistant", avatar=_persona_avatar()):
                st.markdown(turn.content)


def _render_chat_input(orchestrator: SessionOrchestrator) -> None:
    """
    Feed line: ``st.chat_input`` unless the soft cap of turns is reached,
    in which case we prompt the user to finalise or extend.
    """
    turn_count: int = st.session_state.get(TURN_COUNT_KEY, 0)
    max_turns: int = st.session_state.get(MAX_TURNS_KEY, _DEFAULT_MAX_TURNS)

    if turn_count >= max_turns:
        st.warning(
            f"Limite de {max_turns} turnos atingido. Encerre para gerar "
            f"o verdict do juiz automático, ou aumente o limite para "
            f"continuar mais alguns turnos."
        )
        cont_col, end_col = st.columns(2)
        with cont_col:
            if st.button(
                f"Continuar mesmo assim (+{_DEFAULT_MAX_TURNS})",
                key="extend_max_turns",
                use_container_width=True,
            ):
                st.session_state[MAX_TURNS_KEY] = max_turns + _DEFAULT_MAX_TURNS
                st.rerun()
        with end_col:
            if st.button(
                "Encerrar e avaliar",
                key="finalize_from_cap",
                type="primary",
                use_container_width=True,
            ):
                _finalize_and_render_verdict()
                return
        return

    agent_message = st.chat_input(
        "Digite sua resposta como atendente...",
        key="chat_input",
    )
    if agent_message:
        _handle_agent_turn(orchestrator, agent_message)


def _handle_agent_turn(
    orchestrator: SessionOrchestrator, agent_message: str
) -> None:
    """
    Run one agent turn with token streaming.

    Sequence, chosen so the trainee sees their own message before the
    persona starts talking back:

        1. Render the trainee's message as a user chat bubble (the
           transcript body above only renders turns that were on disk
           BEFORE this render pass — the new one shows here inline).
        2. Open an assistant chat bubble and pipe
           ``orchestrator.run_agent_turn_streaming(...)`` into
           ``st.write_stream`` so tokens paint as they arrive. On the
           first turn, warn about the cold-start delay via a ``st.status``
           block that auto-collapses once the stream drains.
        3. After ``st.write_stream`` returns, read ``last_result`` from
           the orchestrator, persist transcript / metadata / telemetry
           (same downstream as the non-streaming path), and rerun so the
           next input widget is ready.

    Any provider exception surfaces as a pt-BR error banner and preserves
    the chat view so the user can retry.
    """
    # Cold-start hint. Ollama loads a 7B model into RAM the first time,
    # so first-turn latency is 30-60s BEFORE the first token; we surface
    # that to the user so they don't think the page hung. The hint block
    # collapses automatically the moment the stream starts producing.
    # ONDA 3 (C3.2): clear any stale coach hint so it does not
    # linger on-screen while the persona streams the new reply.
    clear_suggestion()

    is_first_turn = len(orchestrator.transcript.turns) == 0
    cold_start_msg = (
        "Carregando modelo... o primeiro token pode levar até 60s "
        "porque o Ollama está subindo o modelo pra memória."
    )

    try:
        # Render the trainee's message immediately so the UI feels
        # responsive even before the persona starts speaking.
        with st.chat_message("user", avatar=_ATTENDANT_AVATAR):
            st.markdown(agent_message)

        # Stream the persona reply. st.write_stream returns the full
        # aggregated text once the generator drains — we don't need the
        # return value here because we read the reconstructed TurnResult
        # off the orchestrator itself, but the widget still renders every
        # yielded chunk in place.
        with st.chat_message("assistant", avatar=_persona_avatar()):
            if is_first_turn:
                with st.status(cold_start_msg, expanded=False):
                    st.write_stream(
                        orchestrator.run_agent_turn_streaming(agent_message)
                    )
            else:
                st.write_stream(
                    orchestrator.run_agent_turn_streaming(agent_message)
                )
    except Exception as exc:  # noqa: BLE001 - surface any provider failure to the user
        st.session_state[ERROR_KEY] = _format_provider_error(exc)
        st.rerun()
        return

    result: TurnResult | None = orchestrator.last_result
    if result is None:
        # Guard: this should never happen — the streaming generator only
        # exits without setting last_result on a mid-stream exception,
        # which we already caught above. If we still land here, treat it
        # as a soft failure so the UI recovers rather than crashing.
        st.session_state[ERROR_KEY] = (
            "A resposta da pessoa chegou vazia. Tente enviar de novo."
        )
        st.rerun()
        return

    _persist_persona_result(result)

    st.session_state[TURN_COUNT_KEY] = st.session_state.get(TURN_COUNT_KEY, 0) + 1

    # ONDA 3 (C3.2): consult the coach once the persona has spoken.
    # We do this AFTER telemetry saves so a slow coach can never delay
    # the disk write of what the trainee just accomplished.
    _maybe_run_coach(orchestrator)

    st.rerun()


def _maybe_run_coach(orchestrator: SessionOrchestrator) -> None:
    """
    Ask the coach for a next-move suggestion when the sidebar toggle
    is on. Falls back silently on timeout / provider error so the
    chat flow never hangs on a slow model.
    """
    if not st.session_state.get(COACH_ENABLED_KEY, False):
        clear_suggestion()
        return
    scenario_file: ScenarioFile = st.session_state[SCENARIO_FILE_KEY]
    # Reuse the judge provider — same Ollama config the demo already
    # boots, no extra model download.
    coach_provider = _build_provider(DEFAULT_JUDGE_KEY)
    coach = Coach(provider=coach_provider, scenario=scenario_file)
    with st.spinner("Coach analisando...", show_time=False):
        suggestion = compute_suggestion(coach, orchestrator.transcript)
    store_suggestion(suggestion)


# ---------------------------------------------------------------------------
# Finalize — run detectors + judge and switch to verdict view
# ---------------------------------------------------------------------------


def _finalize_and_render_verdict() -> None:
    """
    Trigger the same end-of-session pipeline the CLI runs: contradiction
    detector, honeytoken detector, judge-with-citation-validation. Save
    every sidecar, then flip the view to "verdict".
    """
    orchestrator: SessionOrchestrator | None = st.session_state.get(ORCH_KEY)
    if orchestrator is None:
        st.session_state[VIEW_KEY] = _VIEW_LANDING
        st.rerun()
        return

    session_id: str = st.session_state[SESSION_ID_KEY]
    scenario_file: ScenarioFile = st.session_state[SCENARIO_FILE_KEY]
    output_dir: Path = st.session_state[OUTPUT_DIR_KEY]
    judge_provider: LLMProvider = st.session_state[JUDGE_PROVIDER_KEY]
    rubric = st.session_state[RUBRIC_KEY]

    # Contradictions + honeytokens are cheap and deterministic — always run.
    contradiction_report = detect_contradictions(
        turn_events=list(orchestrator.turn_events)
    )
    save_contradictions_json(
        contradiction_report.model_dump(mode="json"),
        session_id=session_id,
        base=output_dir,
    )
    honeytoken_report = detect_honeytoken_leaks(
        transcript=orchestrator.transcript,
        scenario=scenario_file,
    )
    save_honeytoken_leaks_json(
        honeytoken_report.model_dump(mode="json"),
        session_id=session_id,
        base=output_dir,
    )
    st.session_state[CONTRADICTIONS_KEY] = contradiction_report.model_dump(mode="json")
    st.session_state[HONEYTOKENS_KEY] = honeytoken_report.model_dump(mode="json")

    if not orchestrator.transcript.turns:
        st.session_state[ERROR_KEY] = (
            "Nada para avaliar ainda — a sessão foi encerrada sem "
            "nenhum turno. Volte à landing e comece uma nova conversa."
        )
        st.session_state.pop(VERDICT_KEY, None)
        st.session_state[VIEW_KEY] = _VIEW_VERDICT
        st.rerun()
        return

    # The judge pass is a single blocking call — even Claude Sonnet on a
    # ~10-turn transcript can take 60-90s, and reasoning models
    # (deepseek-reasoner, o1) often push past 120s. We retry ONCE on the
    # first attempt so a transient timeout doesn't discard the whole
    # session; the second attempt uses the same provider (no timeout knob
    # to raise from here — that's in the config) but with a fresh HTTP
    # connection, which is enough to recover from a lot of flake modes.
    max_attempts = 2
    last_exc: BaseException | None = None
    for attempt in range(1, max_attempts + 1):
        spinner_msg = (
            "Rodando juiz automático... (pode levar 30-90s no primeiro turno)"
            if attempt == 1
            else "Tentando de novo — juiz demorou; segunda e última tentativa..."
        )
        try:
            with st.spinner(spinner_msg):
                verdict, citation_report = run_judge_with_validation(
                    session_id=session_id,
                    scenario=scenario_file,
                    transcript=orchestrator.transcript,
                    judge_provider=judge_provider,
                    rubric=rubric,
                )
            last_exc = None
            break
        except Exception as exc:  # noqa: BLE001 - retry loop below decides what to do
            last_exc = exc
            if not _is_timeout(exc) or attempt == max_attempts:
                # Not a timeout (auth, network, parse) or we've already
                # burned our retry. Fall through to the error handler.
                break

    if last_exc is not None:
        st.session_state[ERROR_KEY] = (
            "O juiz automático falhou. "
            + _format_judge_error(last_exc, judge_provider)
        )
        # Stay in chat so the user can retry or cancel.
        st.rerun()
        return

    save_verdict_json(
        verdict.model_dump(mode="json"),
        session_id=session_id,
        base=output_dir,
    )
    st.session_state[VERDICT_KEY] = verdict
    if not citation_report.ok:
        st.session_state[ERROR_KEY] = (
            f"O juiz retornou {len(citation_report.issues)} citação(ões) que "
            "podem estar imprecisas — inspecione o verdict antes de usar."
        )
    st.session_state[VIEW_KEY] = _VIEW_VERDICT
    st.rerun()


def _render_verdict_view() -> None:
    """Render the correction panel inline once the judge has run."""
    session_id: str = st.session_state.get(SESSION_ID_KEY, "—")
    scenario_id: str = st.session_state.get(SCENARIO_ID_KEY, "")
    friendly_id = scenario_label(scenario_id) if scenario_id else "sessão"

    st.subheader("Sessão finalizada — verdict")
    st.caption(f"Sessão `{session_id}` · {friendly_id}")

    verdict = st.session_state.get(VERDICT_KEY)
    output_dir: Path | None = st.session_state.get(OUTPUT_DIR_KEY)
    if verdict is not None and output_dir is not None:
        st.success(f"Sessão salva em `{output_dir / session_id}/`.")

    pending_warning = st.session_state.pop(ERROR_KEY, None)
    if pending_warning:
        st.warning(pending_warning)

    # Onda 2 M2.4: reveal the mystery-shopper audit above the judge
    # verdict when the scenario carries a hidden_agenda. The helper is
    # a no-op for regular scenarios so this call is always safe.
    scenario_file: ScenarioFile | None = st.session_state.get(SCENARIO_FILE_KEY)
    orchestrator: SessionOrchestrator | None = st.session_state.get(ORCH_KEY)
    if scenario_file is not None and orchestrator is not None:
        audit_outcome = render_audit_reveal(
            scenario_file=scenario_file,
            transcript=orchestrator.transcript,
        )
        # Persist the audit outcome next to verdict.json when it exists,
        # so downstream aggregation tools can pull it without replaying
        # the transcript through evaluate_hidden_agenda.
        if audit_outcome is not None and output_dir is not None:
            audit_path = (
                output_dir
                / session_id
                / "audit_outcome.json"
            )
            audit_path.parent.mkdir(parents=True, exist_ok=True)
            audit_path.write_text(
                json.dumps(
                    audit_outcome.model_dump(mode="json"),
                    indent=2,
                    ensure_ascii=False,
                )
                + "\n",
                encoding="utf-8",
            )

    if verdict is not None:
        render_verdict(verdict)
    else:
        st.info(
            "Não há verdict para exibir — a sessão foi encerrada sem "
            "turnos suficientes ou o juiz falhou."
        )
    render_contradictions(st.session_state.get(CONTRADICTIONS_KEY))
    render_honeytoken_leaks(st.session_state.get(HONEYTOKENS_KEY))

    st.markdown("---")
    if st.button("Nova sessão", key="restart_from_verdict", type="primary"):
        _reset_chat_state()
        st.rerun()


# ---------------------------------------------------------------------------
# Cancel + reset helpers
# ---------------------------------------------------------------------------


def _cancel_session() -> None:
    """
    Abandon the chat without running the judge. The transcript + metadata
    already saved on disk stay — the user can still reopen the session in
    "Sessões passadas" and re-run the judge from the CLI if they want.
    """
    _reset_chat_state()
    st.rerun()


def _reset_chat_state() -> None:
    """Drop every ``civis.chat.*`` key and go back to the landing view."""
    for key in _CHAT_STATE_KEYS:
        st.session_state.pop(key, None)
    st.session_state[VIEW_KEY] = _VIEW_LANDING


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _difficulty_color(label: str) -> str:
    """Colour chip for the difficulty label. Traffic-light semantics."""
    if label == "Fácil":
        return "#0f8a6f"
    if label == "Média":
        return "#c97a12"
    return "#b3261e"  # Difícil


# Chat avatars: the trainee is the clerk; the citizen's face hints at the
# persona kind without naming it (the fraudster must not be obvious, so it
# gets a neutral formal look rather than a villain emoji).
_ATTENDANT_AVATAR = "🧑‍💼"
_PERSONA_AVATARS: dict[str, str] = {
    "confused": "🧓",
    "aggressive": "😤",
    "fraudster": "🕴️",
}


def _persona_avatar() -> str:
    """Avatar for the citizen bubble, chosen from the active scenario's persona kind."""
    scenario_file = st.session_state.get(SCENARIO_FILE_KEY)
    if scenario_file is None:
        return "🙂"
    return _PERSONA_AVATARS.get(scenario_file.persona.kind.value, "🙂")


def _persona_kind_label(kind_value: str) -> str:
    """Map internal ``PersonaKind`` values to pt-BR labels for the header."""
    mapping = {
        "confused": "Cidadã confusa",
        "aggressive": "Cidadão apressado",
        "fraudster": "Fraudador social",
    }
    return mapping.get(kind_value, kind_value)


def _is_timeout(exc: BaseException) -> bool:
    """True when the exception looks like an HTTP/read timeout."""
    message = str(exc).lower()
    return "timeout" in message or "timed out" in message


def _format_provider_error(exc: BaseException) -> str:
    """
    Translate a raw provider/judge exception into an actionable pt-BR
    hint. Falls back to ``type: message`` when we don't recognise it.
    """
    message = str(exc).lower()
    if "connection" in message or "refused" in message or "econnrefused" in message:
        return (
            "Não consegui falar com o modelo. Verifique se o Ollama está "
            "rodando (`ollama serve`) ou se a API key do provider está "
            "configurada."
        )
    if "api key" in message or "unauthorized" in message or "401" in message:
        return (
            "API key inválida ou ausente. Rode o wizard (menu → 16) para "
            "configurar o provider."
        )
    if _is_timeout(exc):
        return (
            "O modelo demorou demais para responder. Tente de novo, "
            "diminua o max_tokens, ou troque para um modelo mais leve."
        )
    return f"{type(exc).__name__}: {exc}"


def _format_judge_error(exc: BaseException, judge_provider: LLMProvider) -> str:
    """
    Judge-specific error formatter. Same as _format_provider_error but
    the timeout branch names the current judge and suggests a concrete
    swap based on which family it belongs to.
    """
    if not _is_timeout(exc):
        return _format_provider_error(exc)
    current = judge_provider.name
    lower = current.lower()
    if "reasoner" in lower or "o1" in lower or "opus" in lower:
        alt = "Claude Sonnet (`claude-sonnet-4-6`)"
    elif "sonnet" in lower or "gpt-4o" in lower:
        alt = "Claude Haiku (`claude-haiku-4-5`) ou DeepSeek Chat (`deepseek-chat`)"
    elif "haiku" in lower or "chat" in lower or "mini" in lower:
        alt = "aumentar `request_timeout_s` no config.toml para 180-300"
    else:
        alt = "Claude Sonnet (`claude-sonnet-4-6`) ou DeepSeek Chat (`deepseek-chat`)"
    return (
        f"O juiz `{current}` estourou o tempo mesmo após 1 retry. "
        f"Modelos de raciocínio (R1, o1, Opus) costumam gastar 2-5min por "
        f"veredito. Ajustes possíveis: (a) troque o juiz para {alt} via "
        f"menu → 16; (b) suba `request_timeout_s` no config.toml. Escolha "
        f"(a) se for demo ao vivo — Sonnet devolve verdict de qualidade "
        f"em 15-30s."
    )





# ---------------------------------------------------------------------------
# Onda 2 T1.2 / T1.3 — session timer + queue-complaint injector
# ---------------------------------------------------------------------------
#
# The timer widget lives in the chat header (see _render_chat_header).
# Every natural Streamlit rerun (chat_input submit, action click, cancel
# click, etc.) triggers a fresh render, so the timer effectively
# updates once per turn — no time.sleep, no JS component. This is a
# deliberate simplification called out in the Onda 2 task text: it
# creates enough pressure for the pitch demo without dragging in a
# custom Streamlit component.
#
# The queue-complaint injector piggybacks on the same rerun cycle:
# every time the chat view renders, we check the elapsed time; when it
# has just crossed the warning or critical threshold we drop a
# ``speaker="queue"`` turn into the transcript BEFORE the chat body
# renders, and each threshold fires at most once per session. The
# queue turn is filtered out of the persona prompt and the judge
# prompt (see session.orchestrator._transcript_history and
# cli.session.run_judge_with_validation) so it never contaminates the
# model context — it is a UI-only stress event.


def _elapsed_seconds_from_iso(started_at_iso: str, now: datetime | None = None) -> float:
    """Compute elapsed wall-clock time in seconds since ``started_at_iso``.

    Never returns negative — a mid-flight clock adjustment would break
    the phase mapping, so we clamp to zero. Accepts an optional ``now``
    for deterministic tests; production callers omit it and get the
    real UTC clock.
    """
    started_at = datetime.fromisoformat(started_at_iso)
    reference = now or datetime.now(UTC)
    delta = (reference - started_at).total_seconds()
    return delta if delta > 0 else 0.0


def _format_elapsed_mmss(elapsed_seconds: float) -> str:
    """Format an elapsed second count as ``MM:SS``.

    Uses integer minutes past the hour rather than an hh:mm:ss layout:
    the SLA is measured in minutes, and the badge stays short even for
    a very long session (a two-hour chat renders as "120:34", not
    "02:00:34"). Negative or NaN-ish inputs never reach here — the
    caller clamps them.
    """
    total = int(elapsed_seconds)
    minutes, seconds = divmod(total, 60)
    return f"{minutes:02d}:{seconds:02d}"


def _render_session_timer(scenario_file: ScenarioFile) -> None:
    """Render the chat-header timer as a coloured badge.

    Reads the session start time from ``STARTED_AT_KEY`` — set by
    :func:`_start_session` — and the SLA thresholds from
    ``scenario_file.service_sla``. Missing start time (should not
    happen in practice) renders a neutral ``--:--`` badge so the layout
    stays stable instead of throwing.
    """
    started_at_iso: str | None = st.session_state.get(STARTED_AT_KEY)
    sla = scenario_file.service_sla

    if not started_at_iso:
        # Defensive: render a neutral placeholder rather than crashing
        # the chat view. Should never fire once a session is live.
        st.markdown(
            "<div class='civis-timer' data-phase='green'>"
            "<span class='civis-timer-label'>tempo</span>--:--</div>",
            unsafe_allow_html=True,
        )
        return

    elapsed = _elapsed_seconds_from_iso(started_at_iso)
    phase = sla.phase_for_elapsed(elapsed)
    mmss = _format_elapsed_mmss(elapsed)
    st.markdown(
        f"<div class='civis-timer' data-phase='{phase}'>"
        f"<span class='civis-timer-label'>tempo</span>{mmss}</div>",
        unsafe_allow_html=True,
    )


# Onda 2 T1.3 — canonical copy for the two queue-complaint levels.
# Kept as module constants so tests can import and assert on the
# exact strings (and so the pt-BR copy lives in one obvious place).
_QUEUE_WARNING_LABEL = "Fila"
_QUEUE_WARNING_MESSAGE = "Poxa, tô esperando faz um tempão..."
_QUEUE_CRITICAL_LABEL = "Fila"
_QUEUE_CRITICAL_MESSAGE = "Vou reclamar na ouvidoria!"


def _queue_turn_content(severity: str, minutes_waited: int, message: str) -> str:
    """Serialise a queue turn payload as a compact JSON string.

    Storing the payload as JSON in the transcript keeps the
    ``Turn.content`` field as a single string (same shape as
    action turns) while still letting the renderer show a structured
    card. Fields:
        severity        "warning" | "critical"
        minutes_waited  integer minutes that had elapsed on injection
        message         the pt-BR line the queued customer says
    """
    payload = {
        "severity": severity,
        "minutes_waited": minutes_waited,
        "message": message,
    }
    return json.dumps(payload, ensure_ascii=False)


def _maybe_inject_queue_turn(orchestrator: SessionOrchestrator) -> bool:
    """Inject a queue turn if the elapsed time has crossed a new threshold.

    Called at the top of ``_render_chat_view`` so the injected turn is
    rendered on the SAME rerun that noticed the threshold crossing.
    Each severity fires at most once per session (tracked via
    ``QUEUE_WARNING_FIRED_KEY`` / ``QUEUE_CRITICAL_FIRED_KEY``).

    Returns True when a turn was appended, so the caller can also
    persist the transcript once instead of doing it on every render.
    """
    started_at_iso: str | None = st.session_state.get(STARTED_AT_KEY)
    if not started_at_iso:
        return False

    scenario_file: ScenarioFile = st.session_state[SCENARIO_FILE_KEY]
    sla = scenario_file.service_sla
    elapsed = _elapsed_seconds_from_iso(started_at_iso)

    warning_fired = bool(st.session_state.get(QUEUE_WARNING_FIRED_KEY, False))
    critical_fired = bool(st.session_state.get(QUEUE_CRITICAL_FIRED_KEY, False))

    fired = False

    # Critical wins over warning: on a very slow session that reaches
    # critical before we ever rendered warning, we still want the more
    # urgent line to be the one that shows. Order: critical check first,
    # and if it fires we also mark warning as fired so we do not double
    # up on the same rerun.
    if elapsed >= sla.critical_seconds and not critical_fired:
        minutes = int(elapsed // 60)
        content = _queue_turn_content(
            severity="critical",
            minutes_waited=minutes,
            message=_QUEUE_CRITICAL_MESSAGE,
        )
        orchestrator.transcript.append("queue", content)
        st.session_state[QUEUE_CRITICAL_FIRED_KEY] = True
        st.session_state[QUEUE_WARNING_FIRED_KEY] = True
        fired = True
    elif elapsed >= sla.warning_seconds and not warning_fired:
        minutes = int(elapsed // 60)
        content = _queue_turn_content(
            severity="warning",
            minutes_waited=minutes,
            message=_QUEUE_WARNING_MESSAGE,
        )
        orchestrator.transcript.append("queue", content)
        st.session_state[QUEUE_WARNING_FIRED_KEY] = True
        fired = True

    if fired:
        # Persist the transcript so a mid-session refresh keeps the
        # injected line. Metadata timestamp is touched too so the
        # "last activity" column reflects the injection.
        output_dir: Path = st.session_state[OUTPUT_DIR_KEY]
        save_transcript(orchestrator.transcript, base=output_dir)
        metadata: SessionMetadata = touch_metadata(
            st.session_state[METADATA_KEY]
        )
        st.session_state[METADATA_KEY] = metadata
        save_metadata(metadata, base=output_dir)

    return fired


def _render_queue_turn_in_chat(content: str) -> None:
    """Render one queue turn as a bordered notice inside the chat body.

    Mirrors the shape of :func:`_render_action_turn_in_chat` — parses
    a JSON payload out of the turn content and draws an inline card
    with the queued customer's line. Colour is driven by the
    ``data-severity`` attribute so the CSS keeps the theme in one
    place.
    """
    try:
        payload = json.loads(content)
    except (ValueError, TypeError):
        # Corrupt payload → still show something legible.
        payload = {"severity": "warning", "message": str(content), "minutes_waited": 0}

    severity = str(payload.get("severity", "warning"))
    minutes = int(payload.get("minutes_waited", 0) or 0)
    message = escape(str(payload.get("message", "")))

    st.markdown(
        f"<div class='civis-turn-queue' data-severity='{escape(severity)}'>"
        f"  <div class='civis-queue-label'>"
        f"    👥 [Fila]: &quot;{message}&quot;"
        f"  </div>"
        f"  <div style='font-size:0.82rem;color:#5b6473;'>"
        f"    cliente na fila, {minutes}min"
        f"  </div>"
        f"</div>",
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Phase D+++ — action buttons + inline document emission
# ---------------------------------------------------------------------------
#
# The chat view exposes a grid of clickable actions ("verify identity",
# "issue certificate copy", ...) under the chat input. Each action is
# declared in the scenario YAML as an AgentAction. A button is enabled
# only when every fact_key in ``requires`` has been revealed by the
# persona. On click, the action is executed by :func:`_execute_action`
# — a new turn (speaker="action") is appended to the transcript and,
# when the action carries ``emits_document``, a fake document is
# rendered inline in the chat and persisted under
# ``data/sessions/<sid>/issued_documents/<doc_id>.md``.
#
# Design decisions:
#   * The action turn's ``content`` is a JSON payload. A single string
#     field on ``Turn`` is enough to carry action_id + label + optional
#     rendered document. The orchestrator strips these turns from the
#     history it feeds to the persona prompt.
#   * The document body is stored inside the JSON payload AND as a
#     standalone .md file. The chat card renders directly from the JSON
#     so a rerun without re-reading disk still shows the paper. The .md
#     file exists so replay / audit tooling can grep across sessions.
#   * We DO NOT trigger a persona reply after an action. The action is
#     a silent counter act — the next natural turn from the trainee is
#     when the persona speaks again.


def _render_action_buttons(orchestrator: SessionOrchestrator) -> None:
    """Grid of clickable action buttons underneath the chat input.

    A button is disabled (with a helpful tooltip) when its declared
    ``requires`` are not yet fully revealed. Scenarios with an empty
    ``available_actions`` list render nothing so Phase A-D++ demos are
    unaffected.
    """
    scenario_file: ScenarioFile = st.session_state[SCENARIO_FILE_KEY]
    catalog = scenario_file.available_actions
    if len(catalog) == 0:
        return

    revealed: set[str] = set(orchestrator.state.revealed_fact_keys)

    # Small caption above the grid so an investor understands what the
    # row of buttons means — no chrome, just one line.
    st.markdown(
        "<div class='civis-action-grid-label'>Ações do atendente</div>",
        unsafe_allow_html=True,
    )

    # Grid of up to 4 buttons per row.
    columns_per_row = 4
    actions = list(catalog)
    for row_start in range(0, len(actions), columns_per_row):
        row = actions[row_start : row_start + columns_per_row]
        cols = st.columns(len(row), gap="small")
        for col, action in zip(cols, row, strict=True):
            with col:
                _render_single_action_button(action, revealed, orchestrator)


def _render_single_action_button(
    action: AgentAction,
    revealed_fact_keys: set[str],
    orchestrator: SessionOrchestrator,
) -> None:
    """Render one button and wire its click to :func:`_execute_action`.

    The tooltip explains WHY a disabled button is disabled (which fact
    keys are still missing) — critical for the demo: an investor sees
    the button greyed out, hovers, and understands the mechanic in a
    second.
    """
    missing = [key for key in action.requires if key not in revealed_fact_keys]
    disabled = bool(missing)

    if disabled:
        help_text = (
            f"{action.description} — bloqueado até revelar: "
            + ", ".join(missing)
        )
    else:
        help_text = action.description

    if st.button(
        action.label,
        key=f"action_{action.id}",
        help=help_text,
        disabled=disabled,
        use_container_width=True,
    ):
        _execute_action(action, orchestrator)


def _execute_action(
    action: AgentAction,
    orchestrator: SessionOrchestrator,
) -> None:
    """Record the action as a new transcript turn (+ optional document).

    Defence-in-depth: even though the button is rendered disabled when
    requires aren't met, we re-check the gate here so a stale rerun or
    a scripted test can't bypass it.
    """
    revealed = set(orchestrator.state.revealed_fact_keys)
    missing = [key for key in action.requires if key not in revealed]
    if missing:
        st.session_state[ERROR_KEY] = (
            f"Ação '{action.label}' bloqueada — ainda faltam: {', '.join(missing)}."
        )
        st.rerun()
        return

    session_id: str = st.session_state[SESSION_ID_KEY]
    output_dir: Path = st.session_state[OUTPUT_DIR_KEY]

    document_payload: dict[str, Any] | None = None
    if action.emits_document:
        try:
            rendered = _render_action_document(
                action.emits_document,
                orchestrator=orchestrator,
                session_id=session_id,
            )
        except KeyError as exc:
            st.session_state[ERROR_KEY] = (
                f"Template de documento desconhecido: {exc}. "
                "Revise o campo 'emits_document' do cenário."
            )
            st.rerun()
            return

        # Persist the document as a standalone .md so replay tooling
        # can grep across sessions.
        doc_path = save_issued_document(
            session_id=session_id,
            document_id=rendered.id,
            body=rendered.body,
            base=output_dir,
        )
        # Structured fields ride along so the chat can draw the designed
        # certificate; `body` stays as the archival ASCII copy.
        document_payload = {
            **rendered.model_dump(mode="json"),
            "path": str(doc_path),
        }

    turn_content = _action_turn_content(
        action=action,
        document=document_payload,
    )
    orchestrator.transcript.append("action", turn_content)
    # Emit a TurnEvent too so replayers see the action in the observable
    # stream. Action events carry no facts / observed values.
    orchestrator._emit_turn_event(
        turn_index=orchestrator.transcript.turns[-1].turn_index,
        speaker="action",
        content=turn_content,
        newly_revealed_fact_keys=[],
        observed_fact_values={},
    )

    save_transcript(orchestrator.transcript, base=output_dir)
    metadata: SessionMetadata = touch_metadata(st.session_state[METADATA_KEY])
    st.session_state[METADATA_KEY] = metadata
    save_metadata(metadata, base=output_dir)

    # The next render streams the persona's reaction to this action.
    st.session_state[PENDING_REACTION_KEY] = action.id
    st.rerun()


def _render_action_document(
    template_id: str,
    *,
    orchestrator: SessionOrchestrator,
    session_id: str,
) -> RenderedDocument:
    """Look up the template and render it against the persona facts.

    Facts are pulled from the scenario's persona (not from revealed
    facts alone) so the document is complete even for keys the persona
    never volunteered — the button gate already ensured the trainee did
    ask for the important ones.
    """
    persona = orchestrator.scenario.persona
    persona_facts: dict[str, str] = {"name": persona.name}
    for fact in persona.facts:
        if fact.is_secret:
            continue
        persona_facts.setdefault(fact.key, fact.value)
    return render_document(template_id, persona_facts, session_id)


def _action_turn_content(
    *,
    action: AgentAction,
    document: dict[str, str] | None,
) -> str:
    """Serialise the action turn payload as a JSON string.

    The chosen shape keeps the historic viewer (``web.chat_view``) and
    the live viewer here in sync: both parse the same JSON.
    """
    payload: dict[str, Any] = {
        "action_id": action.id,
        "label": action.label,
    }
    if document is not None:
        payload["document"] = document
    return json.dumps(payload, ensure_ascii=False)


def _render_action_turn_in_chat(content: str) -> None:
    """Live-view renderer for one action turn inside the chat body.

    Mirrors ``civis.web.chat_view._render_action_html`` (historic view)
    but uses ``st.chat_message`` so it aligns with the live streaming
    UX. The document body sits inside a ``<pre>`` styled by the
    ``.civis-document`` CSS class defined in theme.py.
    """
    try:
        payload = json.loads(content)
    except (ValueError, TypeError):
        payload = {"label": content}

    label = str(payload.get("label", payload.get("action_id", "ação")))
    document = payload.get("document") or None

    with st.chat_message("assistant", avatar="🏛️"):
        st.markdown(
            f"<div class='civis-action-chip'>Ação registrada · <b>{escape(label)}</b></div>",
            unsafe_allow_html=True,
        )
        if has_structured_fields(document):
            st.markdown(render_document_html(document), unsafe_allow_html=True)
        elif isinstance(document, dict):
            title = escape(str(document.get("title", "Documento emitido")))
            body = escape(str(document.get("body", "")))
            st.markdown(
                f"<div class='civis-document'>"
                f"  <div class='civis-document-title'>{title}</div>"
                f"  <pre class='civis-document-body'>{body}</pre>"
                f"</div>",
                unsafe_allow_html=True,
            )

render()
