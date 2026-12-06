"""
Helpers for HTML injected through st.markdown(unsafe_allow_html=True).

Streamlit runs that string through a Markdown parser first. An HTML line
indented by 4+ spaces after a blank line becomes a code block, so the user
sees raw tags. `one_line()` removes the risk by collapsing the markup to a
single unindented line, keeping <pre> blocks verbatim.
"""

from __future__ import annotations

import re

_PRE_BLOCK = re.compile(r"(<pre\b.*?</pre>)", flags=re.DOTALL | re.IGNORECASE)


def one_line(markup: str) -> str:
    """
    Collapse markup to one line; <pre>...</pre> content is left untouched.

        >>> one_line("<div>\\n    <b>oi</b>\\n\\n</div>")
        '<div> <b>oi</b> </div>'
    """
    pieces = _PRE_BLOCK.split(markup)
    collapsed = []
    for index, piece in enumerate(pieces):
        is_pre_block = index % 2 == 1
        if is_pre_block:
            collapsed.append(piece)
        else:
            collapsed.append(" ".join(line.strip() for line in piece.splitlines() if line.strip()))
    return " ".join(part for part in collapsed if part)
