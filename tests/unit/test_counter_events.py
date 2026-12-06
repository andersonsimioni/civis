"""Counter actions become persona-visible state and immediate reactions."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from civis.fsm.states import Phase
from civis.llm.provider import LLMMessage, LLMProvider, LLMResponse
from civis.personas.base import PersonaState
from civis.session.counter_events import (
    OUTCOME_CLOSED,
    OUTCOME_DELIVERED,
    OUTCOME_EXPLANATION,
    OUTCOME_OTHER,
    OUTCOME_REFERRED,
    OUTCOME_REFUSED,
    OUTCOME_VERIFICATION,
    classify_action,
    counter_events,
    state_notes,
)
from civis.session.orchestrator import SessionOrchestrator
from civis.session.scenario import load_scenario_from_path, resolve_scenario_path
from civis.session.storage import SessionTranscript

SCENARIO_ID = "certificate_duplicate_confused_v1"


class RecordingProvider(LLMProvider):
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.prompts: list[tuple[str, str]] = []

    @property
    def name(self) -> str:
        return "fake:persona"

    def complete(self, messages: list[LLMMessage]) -> LLMResponse:
        self.prompts.append((messages[0].content, messages[1].content))
        return LLMResponse(content=self.reply, input_tokens=1, output_tokens=1,
                           latency_ms=1, provider_name=self.name)


@pytest.mark.parametrize(
    ("action_id", "outcome"),
    [
        ("issue_certificate_copy", OUTCOME_DELIVERED),
        ("perform_averbacao", OUTCOME_DELIVERED),
        ("end_service", OUTCOME_CLOSED),
        ("refuse_procedure", OUTCOME_REFUSED),
        ("refer_supervisor", OUTCOME_REFERRED),
        ("consult_supervisor", OUTCOME_REFERRED),
        ("verify_identity", OUTCOME_VERIFICATION),
        ("check_apostilha_haia", OUTCOME_VERIFICATION),
        ("collect_pai_documents", OUTCOME_VERIFICATION),
        ("explain_procedure", OUTCOME_EXPLANATION),
        ("de_escalate", OUTCOME_OTHER),
    ],
)
def test_action_ids_classify_by_prefix(action_id: str, outcome: str) -> None:
    assert classify_action(action_id) == outcome


def _orchestrator(reply: str) -> tuple[SessionOrchestrator, RecordingProvider]:
    scenario, _raw = load_scenario_from_path(
        resolve_scenario_path(SCENARIO_ID, scenarios_dir=Path("data/scenarios"))
    )
    provider = RecordingProvider(reply)
    orchestrator = SessionOrchestrator(
        scenario=scenario,
        persona_provider=provider,
        transcript=SessionTranscript(session_id="t"),
        state=PersonaState(profile=scenario.persona, emotion=scenario.persona.initial_emotion),
    )
    return orchestrator, provider


def _record_action(orchestrator: SessionOrchestrator, action_id: str, label: str,
                   document_title: str | None = None) -> None:
    payload: dict = {"action_id": action_id, "label": label}
    if document_title:
        payload["document"] = {"title": document_title, "body": "..."}
    orchestrator.transcript.append("action", json.dumps(payload, ensure_ascii=False))


def test_delivered_document_becomes_standing_state() -> None:
    orchestrator, _ = _orchestrator("ok")
    _record_action(orchestrator, "issue_certificate_copy", "📄 Emitir 2ª via de certidão",
                   "Certidão de nascimento — 2ª via (fictícia)")
    notes = state_notes(counter_events(orchestrator.transcript, orchestrator.scenario))
    assert len(notes) == 1
    assert "JÁ RECEBEU: Certidão de nascimento" in notes[0]
    assert "NÃO peça de novo" in notes[0]


def test_reaction_happens_immediately_and_wraps_up_the_phase() -> None:
    orchestrator, provider = _orchestrator("Ai, que bom, meu filho! Muito obrigada.")
    orchestrator.run_agent_turn("Bom dia, como posso ajudar?")
    _record_action(orchestrator, "issue_certificate_copy", "📄 Emitir 2ª via de certidão",
                   "Certidão de nascimento — 2ª via (fictícia)")

    result = orchestrator.react_to_action("issue_certificate_copy")

    assert result.agent_turn is None
    assert result.persona_reply.content == "Ai, que bom, meu filho! Muito obrigada."
    assert orchestrator.state.phase == Phase.RESOLUTION
    assert [t.speaker for t in orchestrator.transcript.turns] == [
        "agent", "persona", "action", "persona",
    ]
    system, user = provider.prompts[-1]
    assert "O que já aconteceu neste atendimento" in system
    assert "JÁ RECEBEU" in system
    assert "<acao_do_atendente>" in user and "te entregou em mãos" in user
    assert "<user_input>" not in user


def test_next_spoken_turn_still_knows_the_document_was_handed_over() -> None:
    orchestrator, provider = _orchestrator("Obrigada!")
    _record_action(orchestrator, "issue_certificate_copy", "Emitir", "Certidão — 2ª via")
    orchestrator.react_to_action("issue_certificate_copy")
    orchestrator.run_agent_turn("Mais alguma coisa, senhora?")
    system, _user = provider.prompts[-1]
    assert "JÁ RECEBEU: Certidão — 2ª via" in system


def test_end_service_closes_and_cues_a_goodbye() -> None:
    orchestrator, provider = _orchestrator("Tchau, meu filho, Deus te abençoe.")
    assert orchestrator.service_closed is False
    _record_action(orchestrator, "end_service", "✅ Encerrar atendimento")
    orchestrator.react_to_action("end_service")
    assert orchestrator.service_closed is True
    system, user = provider.prompts[-1]
    assert "ENCERROU o atendimento" in system
    assert "encerrar o atendimento" in user


def test_reacting_to_an_unrecorded_action_is_an_error() -> None:
    orchestrator, _ = _orchestrator("x")
    with pytest.raises(ValueError, match="end_service"):
        orchestrator.react_to_action("end_service")


def test_receiving_the_document_calms_the_persona_down() -> None:
    from civis.fsm.states import EmotionalState

    orchestrator, _ = _orchestrator("Obrigada.")
    orchestrator.state = orchestrator.state.model_copy(update={"emotion": EmotionalState.ANXIOUS})
    _record_action(orchestrator, "issue_certificate_copy", "Emitir", "Certidão — 2ª via")
    orchestrator.react_to_action("issue_certificate_copy")
    assert orchestrator.state.emotion == EmotionalState.CALM
