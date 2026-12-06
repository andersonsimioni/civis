"""
Shared Altair chart helpers for the CIVIS pages.

`st.bar_chart` re-sorts categorical axes alphabetically, which scrambled
ordered buckets such as the latency histogram ('6s+' landed second). These
helpers keep the caller's dict order and apply the brand look in one place.
"""

from __future__ import annotations

import altair as alt
import streamlit as st

from civis.web.theme import PRIMARY_COLOR

# Default bar thickness for horizontal charts, in px; the chart height grows
# with the number of rows so labels never overlap.
HORIZONTAL_ROW_HEIGHT_PX = 34
HORIZONTAL_PADDING_PX = 30


def style_chart(chart: alt.TopLevelMixin, *, height: int) -> alt.TopLevelMixin:
    """Brand look: transparent background, Inter labels, soft warm grid."""
    return (
        chart.properties(height=height)
        .configure(background="transparent", font="Inter")
        .configure_view(strokeWidth=0)
        .configure_axis(
            labelColor="#5d6675",
            labelFontSize=12,
            titleColor="#5d6675",
            gridColor="#ece7db",
            domainColor="#d6cfbf",
            tickColor="#d6cfbf",
        )
    )


def render_ordered_bar_chart(
    data: dict[str, float],
    *,
    value_label: str,
    color: str = PRIMARY_COLOR,
    horizontal: bool = False,
    height: int = 230,
    value_format: str = "d",
) -> None:
    """
    Bar chart that keeps the dict's key order on the category axis.

    Example: {"0-500ms": 3, "500-1000ms": 9, "6s+": 1} renders left to right
    in exactly that order, with value labels on each bar.
    """
    rows = [{"categoria": label, "valor": value} for label, value in data.items()]
    order = list(data.keys())
    category = alt.Y if horizontal else alt.X
    value = alt.X if horizontal else alt.Y
    category_axis = alt.Axis(title=None, labelAngle=0, labelLimit=240)
    bars = (
        alt.Chart(alt.Data(values=rows))
        .mark_bar(color=color, cornerRadiusEnd=5)
        .encode(
            category("categoria:N", sort=order, axis=category_axis),
            value("valor:Q", axis=alt.Axis(title=None)),
            tooltip=[
                alt.Tooltip("categoria:N", title="Faixa"),
                alt.Tooltip("valor:Q", title=value_label, format=value_format),
            ],
        )
    )
    labels = bars.mark_text(
        dx=6 if horizontal else 0,
        dy=0 if horizontal else -7,
        align="left" if horizontal else "center",
        fontWeight="bold",
        color="#11264a",
    ).encode(text=alt.Text("valor:Q", format=value_format))
    if horizontal:
        height = HORIZONTAL_ROW_HEIGHT_PX * max(len(rows), 1) + HORIZONTAL_PADDING_PX
    st.altair_chart(style_chart(bars + labels, height=height), use_container_width=True)
