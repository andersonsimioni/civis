"""
Framework-free live training session: start, talk, act, finalize.

The Streamlit chat keeps its own session_state-bound flow; this module is
the same pipeline without any UI dependency, so the voice gateway (and any
future front end) drives the identical FSM, fact gating, document issuing,
detectors and judge. Every artefact lands in the same session folder layout,
so voice sessions show up in "Sessões passadas" exactly like chat ones.

Usage:
    live = start_live_session("certificate_duplicate_confused_v1",
                              persona_provider=p, judge_provider=j,
                              output_dir=Path("data/sessions"), channel="voice")
    result = live.orchestrator.run_agent_turn("Bom dia!")
    record_persona_turn(live, result)
    execute_action(live, "verify_identity")
    outcome = finalize_session(live)
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from civis.adversarial.honeytoken_detector import detect_honeytoken_leaks
from civis.cli.session import run_judge_with_validation
from civis.documents.templates import render_document
from civis.judge.rubric_loader import DEFAULT_RUBRIC_PATH, load_rubric_from_path
from civis.llm.provider import LLMProvider
from civis.personas.base import PersonaState
from civis.scenarios.actions import AgentAction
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

DEFAULT_SCENARIOS_DIR = Path("data/scenarios")
DEFAULT_MAX_TURNS = 12
# Judge calls on reasoning models can exceed the HTTP timeout once; one retry
# with a fresh connection recovers most transient failures.
JUDGE_MAX_ATTEMPTS = 2


class ActionLockedError(RuntimeError):
    """Raised when an action's required facts have not been revealed yet."""

    def __init__(self, action: AgentAction, missing: list[str]) -> None:
        super().__init__(f"Ação '{action.label}' bloqueada — ainda faltam: {', '.join(missing)}.")
        self.action = action
        self.missing = missing


class UnknownActionError(KeyError):
    """Raised when the scenario declares no action with the requested id."""


@dataclass
class LiveSession:
    """Everything one running session needs, independent of any UI."""

    session_id: str
    scenario: ScenarioFile
    orchestrator: SessionOrchestrator
    metadata: SessionMetadata
    judge_provider: LLMProvider
    rubric: Any
    output_dir: Path
    max_turns: int = DEFAULT_MAX_TURNS
    started_at: float = field(default_factory=time.monotonic)
    telemetry_rows: list[dict[str, Any]] = field(default_factory=list)

    @property
    def persona_turn_count(self) -> int:
        return sum(1 for turn in self.orchestrator.transcript.turns if turn.speaker == "persona")


@dataclass
class FinalizeOutcome:
    """Result of the end-of-session pipeline."""

    verdict: dict[str, Any] | None
    contradictions: dict[str, Any]
    honeytokens: dict[str, Any]
    error: str | None = None


def start_live_session(
    scenario_id: str,
    *,
    persona_provider: LLMProvider,
    judge_provider: LLMProvider,
    output_dir: Path,
    scenarios_dir: Path = DEFAULT_SCENARIOS_DIR,
    channel: str = "chat",
    agent_name: str | None = None,
    ticket_code: str | None = None,
    session_id: str | None = None,
) -> LiveSession:
    """Load the scenario, create the on-disk session and the orchestrator."""
    scenario_path = resolve_scenario_path(scenario_id, scenarios_dir=scenarios_dir)
    scenario_file, scenario_raw = load_scenario_from_path(scenario_path)
    rubric = load_rubric_from_path(DEFAULT_RUBRIC_PATH)

    session_id = session_id or new_session_id()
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
        agent_name=agent_name,
        channel=channel,
        ticket_code=ticket_code,
    )
    save_metadata(metadata, base=output_dir)
    save_transcript(transcript, base=output_dir)

    orchestrator = SessionOrchestrator(
        scenario=scenario_file,
        persona_provider=persona_provider,
        transcript=transcript,
        state=PersonaState(
            profile=scenario_file.persona,
            emotion=scenario_file.persona.initial_emotion,
        ),
    )
    return LiveSession(
        session_id=session_id,
        scenario=scenario_file,
        orchestrator=orchestrator,
        metadata=metadata,
        judge_provider=judge_provider,
        rubric=rubric,
        output_dir=output_dir,
    )


def record_persona_turn(
    live: LiveSession,
    result: TurnResult | None,
    extra: dict[str, Any] | None = None,
) -> None:
    """
    Persist transcript, metadata timestamp and per-turn telemetry after a turn.
    `extra` adds channel-specific fields to the telemetry row (the voice
    gateway records stt_ms / first_audio_ms / reply_ms there).
    """
    save_transcript(live.orchestrator.transcript, base=live.output_dir)
    live.metadata = touch_metadata(live.metadata)
    save_metadata(live.metadata, base=live.output_dir)
    if result is None or result.llm_response is None:
        return
    live.telemetry_rows.append(
        {
            "turn_index": result.persona_reply.turn_index,
            "input_tokens": result.llm_response.input_tokens,
            "output_tokens": result.llm_response.output_tokens,
            "latency_ms": result.llm_response.latency_ms,
            "provider_name": result.llm_response.provider_name,
            **(extra or {}),
        }
    )
    save_turn_telemetry_json(
        {"session_id": live.session_id, "turns": live.telemetry_rows},
        session_id=live.session_id,
        base=live.output_dir,
    )


def action_states(live: LiveSession) -> list[dict[str, Any]]:
    """Every scenario action with its lock state, for rendering buttons."""
    revealed = set(live.orchestrator.state.revealed_fact_keys)
    states = []
    for action in live.scenario.available_actions.actions:
        missing = [key for key in action.requires if key not in revealed]
        states.append(
            {
                "id": action.id,
                "label": action.label,
                "description": action.description,
                "locked": bool(missing),
                "missing": missing,
                "emits_document": bool(action.emits_document),
            }
        )
    return states


def execute_action(live: LiveSession, action_id: str) -> dict[str, Any]:
    """
    Record one counter action (and its issued document, if any) as a turn.

    Returns the action payload stored in the transcript. Raises
    UnknownActionError or ActionLockedError; nothing is written then.
    """
    action = next(
        (a for a in live.scenario.available_actions.actions if a.id == action_id), None
    )
    if action is None:
        raise UnknownActionError(action_id)
    revealed = set(live.orchestrator.state.revealed_fact_keys)
    missing = [key for key in action.requires if key not in revealed]
    if missing:
        raise ActionLockedError(action, missing)

    payload: dict[str, Any] = {"action_id": action.id, "label": action.label}
    if action.emits_document:
        persona = live.scenario.persona
        persona_facts: dict[str, str] = {"name": persona.name}
        for fact in persona.facts:
            if not fact.is_secret:
                persona_facts.setdefault(fact.key, fact.value)
        rendered = render_document(action.emits_document, persona_facts, live.session_id)
        doc_path = save_issued_document(
            session_id=live.session_id,
            document_id=rendered.id,
            body=rendered.body,
            base=live.output_dir,
        )
        payload["document"] = {**rendered.model_dump(mode="json"), "path": str(doc_path)}

    content = json.dumps(payload, ensure_ascii=False)
    live.orchestrator.transcript.append("action", content)
    live.orchestrator._emit_turn_event(
        turn_index=live.orchestrator.transcript.turns[-1].turn_index,
        speaker="action",
        content=content,
        newly_revealed_fact_keys=[],
        observed_fact_values={},
    )
    record_persona_turn(live, None)
    return payload


def finalize_session(live: LiveSession) -> FinalizeOutcome:
    """Run detectors and the judge, save every sidecar, return the outcome."""
    contradictions = detect_contradictions(
        turn_events=list(live.orchestrator.turn_events)
    ).model_dump(mode="json")
    save_contradictions_json(contradictions, session_id=live.session_id, base=live.output_dir)
    honeytokens = detect_honeytoken_leaks(
        transcript=live.orchestrator.transcript, scenario=live.scenario
    ).model_dump(mode="json")
    save_honeytoken_leaks_json(honeytokens, session_id=live.session_id, base=live.output_dir)

    if not live.orchestrator.transcript.turns:
        return FinalizeOutcome(None, contradictions, honeytokens, error="Sessão sem turnos.")

    last_error: BaseException | None = None
    for attempt in range(1, JUDGE_MAX_ATTEMPTS + 1):
        try:
            verdict, _citations = run_judge_with_validation(
                session_id=live.session_id,
                scenario=live.scenario,
                transcript=live.orchestrator.transcript,
                judge_provider=live.judge_provider,
                rubric=live.rubric,
            )
        except Exception as exc:  # noqa: BLE001 - any judge failure is reported, not raised
            last_error = exc
            is_timeout = "timeout" in str(exc).lower() or "timed out" in str(exc).lower()
            if not is_timeout or attempt == JUDGE_MAX_ATTEMPTS:
                break
            continue
        verdict_payload = verdict.model_dump(mode="json")
        save_verdict_json(verdict_payload, session_id=live.session_id, base=live.output_dir)
        return FinalizeOutcome(verdict_payload, contradictions, honeytokens)

    return FinalizeOutcome(
        None,
        contradictions,
        honeytokens,
        error=f"O juiz automático falhou: {last_error}",
    )
