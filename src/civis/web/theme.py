"""
Design system for the CIVIS Streamlit app: tokens, page config and global CSS.

Direction: "modern registry office". Institutional navy + seal gold over
warm paper, a display serif for headings (Fraunces) and Inter for UI.
Every page calls `inject_base_css()` once (via app.py); page modules only
emit semantic classes (`civis-*`) and never hard-code colours.
"""

from __future__ import annotations

from pathlib import Path

# ---------------------------------------------------------------------------
# Identity
# ---------------------------------------------------------------------------
APP_TITLE = "CIVIS"
APP_TAGLINE = "Cidadão virtual para treinamento de atendimento"
APP_ICON = "🏛️"

# ---------------------------------------------------------------------------
# Colour tokens (names kept stable: other modules import some of them)
# ---------------------------------------------------------------------------
PRIMARY_COLOR = "#1b3a6b"        # institutional navy
PRIMARY_COLOR_SOFT = "#e8edf6"   # navy tint for chips / user bubbles
PRIMARY_COLOR_DEEP = "#11264a"   # hover / headings
ACCENT_COLOR = "#a8801f"         # seal gold
ACCENT_COLOR_SOFT = "#f6eed6"
SIDEBAR_BG = "#0b1628"
NEUTRAL_BG = "#f6f4ee"           # warm paper
NEUTRAL_TEXT = "#141b26"
NEUTRAL_SUBTLE = "#5d6675"
BORDER_COLOR = "#e4dfd3"
HIGHLIGHT_COLOR = "#fff1b8"      # citation flash
POSITIVE_COLOR = "#0f8a6f"
WARNING_COLOR = "#b7791f"
DANGER_COLOR = "#b3261e"

# Persona-kind accent colours, used as the top strip of scenario cards.
PERSONA_KIND_COLORS: dict[str, str] = {
    "confused": "#0f8a6f",
    "aggressive": "#c97a12",
    "fraudster": "#b3261e",
}

# Global stylesheet lives in assets/civis.css (plain CSS, easier to edit than
# an f-string). Its :root block mirrors the colour tokens above; change both.
_ASSETS_DIR = Path(__file__).resolve().parent / "assets"
BASE_CSS = (
    "<style>\n" + (_ASSETS_DIR / "civis.css").read_text(encoding="utf-8") + "</style>"
)


# Score-to-colour ramp used by the verdict badges: 0-2 red-ish, 3 amber, 4-5 green.
SCORE_COLORS: dict[int, str] = {
    0: "#b3261e",
    1: "#c2410c",
    2: "#c97a12",
    3: "#a8801f",
    4: "#2f8a5b",
    5: "#0f8a6f",
}


def score_color(score: int) -> str:
    """Return the badge colour for a rubric score in [0, 5]."""
    return SCORE_COLORS.get(int(score), "#666")


def apply_page_config(page_title: str | None = None) -> None:
    """
    Apply st.set_page_config with product identity. Safe to call from any
    page: `page_title` overrides the browser-tab title while the sidebar
    label continues to come from st.navigation.
    """
    import streamlit as st

    st.set_page_config(
        page_title=page_title or APP_TITLE,
        page_icon=APP_ICON,
        layout="wide",
        # "auto": open on desktop, collapsed on phones so it does not cover the page.
        initial_sidebar_state="auto",
        menu_items={
            "About": (
                f"{APP_TITLE} — {APP_TAGLINE}. Simulador de cidadão virtual para "
                "treinamento de atendentes de balcão registral."
            ),
        },
    )


def inject_base_css() -> None:
    """Inject the shared CSS block once per page render."""
    import streamlit as st

    st.markdown(BASE_CSS, unsafe_allow_html=True)
