"""
CIVIS Streamlit app — entry point.

Run:

    streamlit run src/civis/web/app.py

Layout: `st.navigation` groups the four top-level pages under a single
sidebar. `st.set_page_config` runs once here so every page inherits the
same tab title, favicon, wide layout and menu items.

Pages live as standalone Python files under civis/web/views/. Each file
defines a `render()` function AND calls it at module level, so that:

    - `AppTest.switch_page("civis/web/views/about.py")` works.
    - Importing the module in a unit test also renders — this only
      matters when running against a Streamlit context, so it costs
      nothing outside AppTest.
"""

from __future__ import annotations

from pathlib import Path

import streamlit as st

from civis.web.markup import one_line
from civis.web.theme import (
    APP_TAGLINE,
    APP_TITLE,
    apply_page_config,
    inject_base_css,
)

# Resolved absolute paths — Streamlit's st.Page accepts absolute paths;
# using __file__ makes the app runnable from any working directory
# (`streamlit run src/civis/web/app.py` from repo root or from anywhere).
_PAGES_DIR = Path(__file__).resolve().parent / "views"


_ASSETS_DIR = Path(__file__).resolve().parent / "assets"


def _sidebar_header() -> None:
    """
    Brand mark at the very top of the sidebar (st.logo renders above the
    navigation tree) plus a compact status card with the study headline,
    so a visitor sees what the product is and that it is validated.
    """
    st.logo(
        str(_ASSETS_DIR / "civis_logo.svg"),
        size="large",
        icon_image=str(_ASSETS_DIR / "civis_mark.svg"),
    )
    st.sidebar.markdown(
        one_line(f"""
        <div class="civis-side-card">
            <div class="brand">{APP_TITLE}</div>
            <div class="tag">{APP_TAGLINE}</div>
            <div class="kpi"><span>Concordância entre juízes</span><b>κ 0,643</b></div>
        </div>
        """),
        unsafe_allow_html=True,
    )


def _sidebar_footer() -> None:
    """Attribution and version footer at the bottom of the sidebar."""
    st.sidebar.markdown("---")
    st.sidebar.caption(
        "Projeto acadêmico · UFSC INE5448  \n"
        "Anderson Simioni Assunção · 2026"
    )


def _build_navigation() -> st.navigation:
    """
    Page modules live in views/, not pages/: Streamlit 1.6x still scans a
    pages/ folder next to the entry script for its legacy multipage router,
    and a deep link like /about then ran the page alone, without this
    app's CSS or navigation. URL paths equal the file stems, which is
    what AppTest.switch_page() matches on before the first run.

    Wire the four top-level pages. Order matters: 'Nova sessão' comes
    first because it's what the trainee opens by default; 'Sobre' closes
    so an investor can drift into it after the demo.
    """
    return st.navigation(
        [
            st.Page(
                _PAGES_DIR / "new_session.py",
                title="Nova sessão",
                icon="🎬",
                url_path="new_session",
                default=True,
            ),
            st.Page(
                _PAGES_DIR / "counter.py",
                title="Balcão (totem)",
                icon="🎫",
                url_path="counter",
            ),
            st.Page(
                _PAGES_DIR / "past_sessions.py",
                title="Sessões passadas",
                icon="🗂️",
                url_path="past_sessions",
            ),
            st.Page(
                _PAGES_DIR / "supervisor.py",
                title="Gestão",
                icon="🧭",
                url_path="supervisor",
            ),
            st.Page(
                _PAGES_DIR / "metrics.py",
                title="Métricas",
                icon="📊",
                url_path="metrics",
            ),
            st.Page(
                _PAGES_DIR / "about.py",
                title="Sobre",
                icon="ℹ️",
                url_path="about",
            ),
        ]
    )


def main() -> None:
    """Application bootstrap. Idempotent — safe to call from AppTest."""
    apply_page_config()
    inject_base_css()
    _sidebar_header()
    _build_navigation().run()
    _sidebar_footer()


main()
