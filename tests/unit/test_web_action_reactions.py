"""
Chat page: counter actions get an immediate persona reaction, and ending the
service closes the chat (no more input, one clear "see my evaluation" step).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from civis.llm.provider import LLMMessage, LLMProvider, LLMResponse

_REPO_ROOT = Path(__file__).resolve().parents[2]
_APP_PATH = _REPO_ROOT / "src" / "civis" / "web" / "app.py"
_VIEWS_DIR = _REPO_ROOT / "src" / "civis" / "web" / "views"
SCENARIO_ID = "certificate_duplicate_confused_v1"
THANKS = "Ai, que bom, meu filho! Muito obrigada pela certidão."
GOODBYE = "Tchau, meu filho, Deus te abençoe."


class _ScriptedPersona(LLMProvider):
    """Answers with the next scripted line and keeps every prompt it saw."""

    def __init__(self, replies: list[str]) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    @property
    def name(self) -> str:
        return "fake-persona"

    def complete(self, messages: list[LLMMessage]) -> LLMResponse:
        self.prompts.append(messages[-1].content)
        content = self.replies.pop(0) if self.replies else "..."
        return LLMResponse(content=content, input_tokens=1, output_tokens=1,
                           latency_ms=1, provider_name=self.name)


@pytest.fixture()
def chat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[AppTest, _ScriptedPersona]:
    monkeypatch.setenv("CIVIS_SESSIONS_DIR", str(tmp_path))
    persona = _ScriptedPersona([THANKS, GOODBYE])
    at = AppTest.from_file(str(_APP_PATH))
    at.switch_page(str(_VIEWS_DIR / "new_session.py"))
    at.session_state["civis.chat.provider_factory"] = (
        lambda role: persona if role == "persona" else _ScriptedPersona(["{}"])
    )
    at.run()
    at.button(key=f"start_{SCENARIO_ID}").click().run()
    return at, persona


def _speakers(at: AppTest) -> list[str]:
    return [t.speaker for t in at.session_state["civis.chat.orchestrator"].transcript.turns]


def test_issuing_the_certificate_gets_an_immediate_thank_you(chat) -> None:
    at, persona = chat
    orchestrator = at.session_state["civis.chat.orchestrator"]
    orchestrator.state = orchestrator.state.model_copy(
        update={"revealed_fact_keys": {"birth_date", "mother_name"}}
    )
    at.run()  # re-render so the certificate button unlocks, as it would in the browser
    at.button(key="action_issue_certificate_copy").click().run()

    assert _speakers(at) == ["action", "persona"]
    assert orchestrator.transcript.turns[-1].content == THANKS
    assert "<acao_do_atendente>" in persona.prompts[-1]
    assert "te entregou em mãos" in persona.prompts[-1]
    # The chat keeps going after a delivery: input and actions still there.
    assert len(at.chat_input) == 1


def test_ending_the_service_says_goodbye_and_closes_the_chat(chat) -> None:
    at, _persona = chat
    at.button(key="action_end_service").click().run()

    assert _speakers(at) == ["action", "persona"]
    assert len(at.chat_input) == 0
    assert any(b.key == "closed_finalize" for b in at.button)
    assert not any(b.key and b.key.startswith("action_") for b in at.button)
    assert "Atendimento encerrado" in " ".join(m.value for m in at.markdown)
