"""
What the clerk did at the counter, in terms the persona can act on.

Action buttons are recorded as transcript turns (speaker "action", JSON
payload). Read raw, a line like "*executa a ação: Emitir 2ª via*" buried in
the history is easy for the persona LLM to ignore, so it kept asking for a
document it had just received. This module turns those turns into:

  - `state_notes()`  — standing facts for the system prompt ("you ALREADY
                       received the certificate; your goal is met"),
  - `reaction_cue()` — what just happened, so the persona reacts at once,
  - `is_service_closed()` — whether the clerk ended the service.

Outcomes come from the action id prefix, the convention every shipped
scenario follows (issue_*, verify_*, explain_*, refuse_*, refer_*, ...), so
new scenarios work without code changes.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from civis.session.scenario import ScenarioFile
from civis.session.storage import SessionTranscript

OUTCOME_DELIVERED = "delivered"        # document / service handed over
OUTCOME_CLOSED = "closed"              # clerk ended the service
OUTCOME_REFUSED = "refused"
OUTCOME_REFERRED = "referred"          # sent to supervisor, lawyer, judiciary...
OUTCOME_VERIFICATION = "verification"  # asked for / checked documents or data
OUTCOME_EXPLANATION = "explanation"
OUTCOME_OTHER = "other"

# First matching prefix wins; order matters ("refer" before "re...").
_OUTCOME_BY_PREFIX: tuple[tuple[str, str], ...] = (
    ("end_", OUTCOME_CLOSED),
    ("issue_", OUTCOME_DELIVERED),
    ("perform_", OUTCOME_DELIVERED),
    ("refuse_", OUTCOME_REFUSED),
    ("refer_", OUTCOME_REFERRED),
    ("consult_", OUTCOME_REFERRED),
    ("verify_", OUTCOME_VERIFICATION),
    ("check_", OUTCOME_VERIFICATION),
    ("collect_", OUTCOME_VERIFICATION),
    ("explain_", OUTCOME_EXPLANATION),
)

# Leading emoji / ornaments on button labels ("📄 Emitir ..." -> "Emitir ...").
_LEADING_ORNAMENT = re.compile(r"^[^\w\s]+\s*")


def classify_action(action_id: str) -> str:
    for prefix, outcome in _OUTCOME_BY_PREFIX:
        if action_id.startswith(prefix):
            return outcome
    return OUTCOME_OTHER


@dataclass(frozen=True)
class CounterEvent:
    action_id: str
    label: str
    description: str
    outcome: str
    document_title: str | None = None


def counter_events(transcript: SessionTranscript, scenario: ScenarioFile) -> list[CounterEvent]:
    """Every action turn in order, enriched with the scenario's description."""
    descriptions = {a.id: a.description or "" for a in scenario.available_actions.actions}
    events: list[CounterEvent] = []
    for turn in transcript.turns:
        if turn.speaker != "action":
            continue
        try:
            payload = json.loads(turn.content)
        except (ValueError, TypeError):
            continue
        if not isinstance(payload, dict):
            continue
        action_id = str(payload.get("action_id") or "")
        document = payload.get("document") if isinstance(payload.get("document"), dict) else None
        events.append(
            CounterEvent(
                action_id=action_id,
                label=_LEADING_ORNAMENT.sub("", str(payload.get("label") or action_id)).strip(),
                description=descriptions.get(action_id, "").strip(),
                outcome=classify_action(action_id),
                document_title=(str(document.get("title")) if document else None),
            )
        )
    return events


def is_service_closed(events: list[CounterEvent]) -> bool:
    return any(event.outcome == OUTCOME_CLOSED for event in events)


def _what(event: CounterEvent) -> str:
    detail = f" ({event.description})" if event.description else ""
    return f"{event.label}{detail}"


def reaction_cue(event: CounterEvent) -> str:
    """pt-BR description of the action the persona just watched happen."""
    if event.outcome == OUTCOME_DELIVERED:
        handed = event.document_title or event.label
        return (
            f"O atendente acabou de concluir o seu pedido e te entregou em mãos: {handed}. "
            "O documento/serviço que você veio buscar está pronto na sua frente."
        )
    if event.outcome == OUTCOME_CLOSED:
        return "O atendente acabou de encerrar o atendimento e está se despedindo de você."
    if event.outcome == OUTCOME_REFUSED:
        return f"O atendente acabou de RECUSAR o seu pedido: {_what(event)}."
    if event.outcome == OUTCOME_REFERRED:
        return f"O atendente acabou de te encaminhar: {_what(event)}."
    if event.outcome == OUTCOME_VERIFICATION:
        return (
            f"O atendente acabou de pedir/conferir: {_what(event)}. Mostre ou diga o que você "
            "tem, do seu jeito (só o que você de fato sabe e tem em mãos)."
        )
    if event.outcome == OUTCOME_EXPLANATION:
        return f"O atendente acabou de te explicar: {_what(event)}."
    return f"O atendente acabou de fazer no balcão: {_what(event)}."


def state_notes(events: list[CounterEvent]) -> list[str]:
    """
    Standing facts about the service so far, newest outcome per action kept.
    These go in the system prompt so the persona never asks for something
    she already got, and stops talking business once the service is closed.
    """
    notes: list[str] = []
    seen: set[str] = set()
    for event in reversed(events):
        if event.action_id in seen:
            continue
        seen.add(event.action_id)
        if event.outcome == OUTCOME_DELIVERED:
            handed = event.document_title or event.label
            notes.append(
                f"Você JÁ RECEBEU: {handed}. O que veio buscar foi atendido — NÃO peça de novo. "
                "Pode conferir, agradecer ou perguntar algo prático (prazo, cópia), no seu jeito."
            )
        elif event.outcome == OUTCOME_CLOSED:
            notes.append(
                "O atendente ENCERROU o atendimento. Despeça-se em uma frase curta e não abra "
                "assunto novo."
            )
        elif event.outcome == OUTCOME_REFUSED:
            notes.append(f"O atendente RECUSOU: {_what(event)}. Reaja coerentemente a essa recusa.")
        elif event.outcome == OUTCOME_REFERRED:
            notes.append(f"O atendente te ENCAMINHOU: {_what(event)}.")
        elif event.outcome == OUTCOME_VERIFICATION:
            notes.append(f"O atendente já pediu/conferiu: {_what(event)}.")
        elif event.outcome == OUTCOME_EXPLANATION:
            notes.append(
                f"O atendente já te explicou: {_what(event)}. Não peça a mesma explicação."
            )
        else:
            notes.append(f"O atendente já fez: {_what(event)}.")
    return list(reversed(notes))
