"""
"Gestão" (Supervisor Dashboard) page — ONDA 3, D2.2.

Aggregates every session on disk into KPIs, per-criterion breakdowns
and short ranking tables so a supervisor can spot which attendants
need retraining and which sessions to review.

Layout:

    Row 1 — four ``st.metric`` cards (KPIs).
    Row 2 — bar chart of mean score by rubric criterion.
    Row 3 — line chart of sessions per day.
    Row 4 — two-column layout: worst sessions | best sessions.
             Each table row carries an 'Abrir' button that stores the
             session id in ``SELECTED_SESSION_KEY`` and switches to
             the "Sessões passadas" drill-down.

Design notes:
    - Every widget is native Streamlit — no Altair / Plotly / matplotlib
      and no pandas either (charts consume plain ``dict[str, list]``,
      matching what :mod:`civis.web.views.metrics` already does).
    - Empty state (no sessions) shows a friendly copy instead of a
      barrage of zero cards.
    - Clicking a session in the ranking tables reuses the same state
      key ``past_sessions.py`` reads, so the two pages stay in sync
      without any extra wiring.
"""

from __future__ import annotations

from html import escape

import altair as alt
import streamlit as st

from civis.web.charts import style_chart
from civis.web.formatting import (
    criterion_label,
    format_session_datetime,
    scenario_label,
)
from civis.web.markup import one_line
from civis.web.state import SELECTED_SESSION_KEY, get_sessions_dir
from civis.web.supervisor import (
    SessionRanking,
    SupervisorMetrics,
    compute_supervisor_metrics,
)
from civis.web.theme import ACCENT_COLOR, PRIMARY_COLOR, score_color

# Rubric scale upper bound (data/rubrics/counter_v1.yaml scores 0-5).
RUBRIC_MAX_SCORE = 5


def render() -> None:
    """Render the supervisor dashboard."""
    st.title("Painel do supervisor")
    st.caption(
        "Agrega todas as sessões salvas em disco. Cada bloco cruza "
        "atendentes, cenários e critérios — clique num item das tabelas "
        "para abrir a sessão em detalhe."
    )

    metrics = compute_supervisor_metrics(get_sessions_dir())

    if metrics.total_sessions == 0:
        _render_empty_state()
        return

    _render_kpis(metrics)
    st.markdown("---")

    _render_criterion_chart(metrics)
    st.markdown("---")

    _render_sessions_over_time(metrics)
    st.markdown("---")

    _render_ranking_tables(metrics)


# ---------------------------------------------------------------------------
# Empty state
# ---------------------------------------------------------------------------


def _render_empty_state() -> None:
    """Copy shown when no session has been recorded yet."""
    st.markdown(
        '<div class="civis-empty">'
        "Nenhuma sessão registrada ainda. Rode uma sessão em "
        "<b>Nova sessão</b> ou pelo CLI (<code>civis session</code>) "
        "para começar a alimentar o painel."
        "</div>",
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# KPI row
# ---------------------------------------------------------------------------


def _render_kpis(metrics: SupervisorMetrics) -> None:
    """Four top-level st.metric cards: sessions, agents, mean score, kappa placeholder."""
    cols = st.columns(4)
    cols[0].metric("Total de sessões", metrics.total_sessions)
    cols[1].metric("Atendentes únicos", metrics.unique_agents)
    cols[2].metric(
        "Nota média",
        _format_mean_score(metrics.mean_score),
        help="Média das notas médias por sessão, considerando apenas sessões com juiz.",
    )
    # Kappa placeholder — the hybrid M1 study is scheduled for the
    # window 20/10-01/12 (roadmap). Until then, show a dash rather
    # than a fake number.
    cols[3].metric(
        "Kappa (M1)",
        "—",
        help=(
            "Índice de concordância inter-modelo. Preenchido após a "
            "janela de estudo M1 (20/10-01/12)."
        ),
    )


def _format_mean_score(value: float | None) -> str:
    """Human-friendly rendering for the mean-score KPI card."""
    if value is None:
        return "—"
    return f"{value:.2f}"


# ---------------------------------------------------------------------------
# Row 2: bar chart of scores by criterion
# ---------------------------------------------------------------------------


def _render_criterion_chart(metrics: SupervisorMetrics) -> None:
    """
    Horizontal bars, one per rubric criterion, on the fixed 0-5 rubric
    scale and coloured by the same ramp as the verdict badges, so a glance
    says which competence is weakest across the team.
    """
    st.subheader("Nota média por critério")
    rows = [
        {
            "Critério": criterion_label(key),
            "Nota média": round(value, 2),
            "cor": score_color(round(value)),
        }
        for key, value in metrics.score_distribution.items()
    ]
    bars = (
        alt.Chart(alt.Data(values=rows))
        .mark_bar(cornerRadiusEnd=6, height=26)
        .encode(
            x=alt.X(
                "Nota média:Q",
                scale=alt.Scale(domain=[0, RUBRIC_MAX_SCORE]),
                axis=alt.Axis(tickCount=RUBRIC_MAX_SCORE, grid=True, title=None),
            ),
            y=alt.Y("Critério:N", sort="-x", axis=alt.Axis(title=None, labelLimit=220)),
            color=alt.Color("cor:N", scale=None, legend=None),
            tooltip=["Critério:N", "Nota média:Q"],
        )
    )
    labels = bars.mark_text(align="left", dx=6, fontWeight="bold", color="#11264a").encode(
        text=alt.Text("Nota média:Q", format=".2f")
    )
    st.altair_chart(
        style_chart(bars + labels, height=40 * max(len(rows), 1) + 30),
        use_container_width=True,
    )


# ---------------------------------------------------------------------------
# Row 3: sessions per day
# ---------------------------------------------------------------------------


def _render_sessions_over_time(metrics: SupervisorMetrics) -> None:
    """Sessions created per day, on a real date axis (area + line + points)."""
    st.subheader("Sessões ao longo do tempo")
    if not metrics.sessions_over_time:
        st.caption("Sem dados temporais registrados.")
        return
    rows = [
        {"Dia": day.isoformat(), "Sessões": count}
        for day, count in metrics.sessions_over_time
    ]
    base = alt.Chart(alt.Data(values=rows)).encode(
        x=alt.X("Dia:T", axis=alt.Axis(title=None, format="%d/%m", labelAngle=0)),
        y=alt.Y("Sessões:Q", axis=alt.Axis(title=None, tickMinStep=1)),
        tooltip=[alt.Tooltip("Dia:T", format="%d/%m/%Y"), "Sessões:Q"],
    )
    area = base.mark_area(
        interpolate="monotone",
        color=alt.Gradient(
            gradient="linear",
            stops=[
                alt.GradientStop(color="rgba(27,58,107,0.28)", offset=0),
                alt.GradientStop(color="rgba(27,58,107,0.02)", offset=1),
            ],
            x1=1, x2=1, y1=0, y2=1,
        ),
    )
    line = base.mark_line(interpolate="monotone", color=PRIMARY_COLOR, strokeWidth=2.5)
    points = base.mark_circle(size=60, color=ACCENT_COLOR)
    st.altair_chart(style_chart(area + line + points, height=240), use_container_width=True)
    st.caption(f"Período: {rows[0]['Dia']} → {rows[-1]['Dia']}")


# ---------------------------------------------------------------------------
# Row 4: ranking tables
# ---------------------------------------------------------------------------


def _render_ranking_tables(metrics: SupervisorMetrics) -> None:
    """Two side-by-side tables — worst and best sessions."""
    st.subheader("Rankings")
    left, right = st.columns(2)
    with left:
        st.markdown("**Piores sessões**")
        _render_ranking_rows(
            metrics.worst_sessions,
            key_prefix="worst",
            empty_message="Sem sessões avaliadas ainda.",
        )
    with right:
        st.markdown("**Melhores sessões**")
        _render_ranking_rows(
            metrics.best_sessions,
            key_prefix="best",
            empty_message="Sem sessões avaliadas ainda.",
        )


def _render_ranking_rows(
    rows: list[SessionRanking],
    *,
    key_prefix: str,
    empty_message: str,
) -> None:
    """
    Render one ranking table. Each row is a compact
    ``session_id · cenário · atendente · nota · data · Abrir``
    layout using ``st.columns`` so the 'Abrir' button lives on the
    right side.
    """
    if not rows:
        st.caption(empty_message)
        return
    for row in rows:
        score_out_of_five = round(row.average_score, 1)
        info_col, button_col = st.columns([5, 1], vertical_alignment="center")
        info_col.markdown(
            one_line(f"""
            <div class="civis-rank-row">
              <span class="civis-score-badge"
                    style="background:{score_color(round(row.average_score))}">
                {score_out_of_five:.1f}</span>
              <div>
                <div class="civis-rank-title">{escape(scenario_label(row.scenario_id))}</div>
                <div class="civis-rank-meta">{escape(row.agent_name)} ·
                  {escape(format_session_datetime(row.created_at))} ·
                  <code>{escape(row.session_id)}</code></div>
              </div>
            </div>
            """),
            unsafe_allow_html=True,
        )
        if button_col.button(
            "Abrir",
            key=f"supervisor_{key_prefix}_open_{row.session_id}",
            use_container_width=True,
        ):
            # Reuse the same key that the past-sessions page reads so
            # the drill-down opens on the referenced session.
            st.session_state[SELECTED_SESSION_KEY] = row.session_id
            st.switch_page("views/past_sessions.py")


render()
