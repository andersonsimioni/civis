"""
Designed rendering of the fictional documents the trainee "issues".

`render_document_html(payload)` turns the document dict stored in an
action turn into a self-contained HTML/SVG certificate: cream paper,
guilloche frame, a fictional CIVIS crest, typeset record fields, a
signature and an ink stamp.

Deliberate constraint: nothing here imitates a real official template.
No national coat of arms, no CNJ/CRC layout, no real security features.
The crest and stamp are CIVIS's own artwork, and the "DOCUMENTO FICTÍCIO"
watermark crosses the whole sheet, so a screenshot cannot pass for a
real certificate while still reading as a serious registry document.

Older transcripts only carry the ASCII `body`; for those the caller falls
back to the monospace block (see `has_structured_fields`).
"""

from __future__ import annotations

import hashlib
from html import escape
from pathlib import Path
from typing import Any

from civis.web.markup import one_line

# Verification grid drawn in the footer: GRID_CELLS x GRID_CELLS squares
# derived from a hash of the document id. It is decorative and labelled
# as fictional; it encodes nothing a scanner could read.
GRID_CELLS = 11
GRID_CELL_PX = 5

_CREST_SVG = """
<svg viewBox="0 0 120 120" width="84" height="84" aria-hidden="true">
  <defs>
    <linearGradient id="civisCrestGold" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#d9b65a"/><stop offset="1" stop-color="#a8801f"/>
    </linearGradient>
  </defs>
  <circle cx="60" cy="60" r="56" fill="none" stroke="url(#civisCrestGold)" stroke-width="2.5"/>
  <circle cx="60" cy="60" r="49" fill="none" stroke="#1b3a6b"
          stroke-width="1" stroke-dasharray="2 3"/>
  <!-- laurel branches -->
  <g fill="#1b3a6b" opacity=".85">
    <path d="M28 82c-6-10-7-22-2-33l3 1c-4 10-4 21 2 31z"/>
    <ellipse cx="25" cy="74" rx="5" ry="2.4" transform="rotate(-55 25 74)"/>
    <ellipse cx="23" cy="64" rx="5" ry="2.4" transform="rotate(-75 23 64)"/>
    <ellipse cx="24" cy="54" rx="5" ry="2.4" transform="rotate(-100 24 54)"/>
    <ellipse cx="32" cy="80" rx="5" ry="2.4" transform="rotate(-20 32 80)"/>
    <ellipse cx="29" cy="70" rx="5" ry="2.4" transform="rotate(-30 29 70)"/>
    <path d="M92 82c6-10 7-22 2-33l-3 1c4 10 4 21-2 31z"/>
    <ellipse cx="95" cy="74" rx="5" ry="2.4" transform="rotate(55 95 74)"/>
    <ellipse cx="97" cy="64" rx="5" ry="2.4" transform="rotate(75 97 64)"/>
    <ellipse cx="96" cy="54" rx="5" ry="2.4" transform="rotate(100 96 54)"/>
    <ellipse cx="88" cy="80" rx="5" ry="2.4" transform="rotate(20 88 80)"/>
    <ellipse cx="91" cy="70" rx="5" ry="2.4" transform="rotate(30 91 70)"/>
  </g>
  <!-- registry building: pediment + columns + base -->
  <g fill="#1b3a6b">
    <path d="M38 50 L60 36 L82 50 Z"/>
    <rect x="40" y="52" width="40" height="3"/>
    <rect x="43" y="57" width="4" height="20"/><rect x="51" y="57" width="4" height="20"/>
    <rect x="65" y="57" width="4" height="20"/><rect x="73" y="57" width="4" height="20"/>
    <rect x="38" y="79" width="44" height="4"/>
  </g>
  <circle cx="60" cy="45" r="3" fill="url(#civisCrestGold)"/>
  <text x="60" y="98" text-anchor="middle" font-family="Georgia,serif" font-size="9"
        letter-spacing="2.5" fill="#1b3a6b">CIVIS</text>
</svg>
"""

_STAMP_SVG = """
<svg viewBox="0 0 140 140" width="118" height="118" aria-hidden="true">
  <defs>
    <path id="civisStampArc" d="M70 70 m-50 0 a50 50 0 1 1 100 0 a50 50 0 1 1 -100 0"/>
  </defs>
  <g fill="none" stroke="#9b2c2c" stroke-opacity=".78">
    <circle cx="70" cy="70" r="62" stroke-width="3"/>
    <circle cx="70" cy="70" r="40" stroke-width="1.5"/>
  </g>
  <text font-family="Georgia,serif" font-size="11" letter-spacing="3"
        fill="#9b2c2c" fill-opacity=".8">
    <textPath href="#civisStampArc">REGISTRO CIVIL FICTÍCIO · TREINAMENTO CIVIS ·</textPath>
  </text>
  <text x="70" y="66" text-anchor="middle" font-family="Georgia,serif" font-size="13"
        font-weight="700" fill="#9b2c2c" fill-opacity=".85">CONFERE</text>
  <text x="70" y="82" text-anchor="middle" font-family="Georgia,serif" font-size="9"
        fill="#9b2c2c" fill-opacity=".8">SEM VALIDADE</text>
</svg>
"""

_DOCUMENT_CSS = (
    "<style>\n"
    + (Path(__file__).resolve().parent / "assets" / "document.css").read_text(encoding="utf-8")
    + "</style>"
)


def has_structured_fields(document: dict[str, Any] | None) -> bool:
    """True when the payload carries the structured copy needed for the designed view."""
    return bool(document) and bool(document.get("fields"))


def _verification_grid_svg(document_id: str) -> str:
    """Deterministic decorative grid from the document id (same id → same pattern)."""
    digest = hashlib.sha256(document_id.encode("utf-8")).digest()
    bits = "".join(f"{byte:08b}" for byte in digest)
    size_px = GRID_CELLS * GRID_CELL_PX
    cells = []
    for row in range(GRID_CELLS):
        for col in range(GRID_CELLS):
            # Corner finder squares make it read as a code at a glance.
            in_corner = (row < 3 and col < 3) or (row < 3 and col >= GRID_CELLS - 3) or (
                row >= GRID_CELLS - 3 and col < 3
            )
            on = in_corner or bits[(row * GRID_CELLS + col) % len(bits)] == "1"
            if on:
                cells.append(
                    f'<rect x="{col * GRID_CELL_PX}" y="{row * GRID_CELL_PX}" '
                    f'width="{GRID_CELL_PX}" height="{GRID_CELL_PX}"/>'
                )
    return (
        f'<svg viewBox="0 0 {size_px} {size_px}" width="{size_px}" height="{size_px}" '
        f'aria-hidden="true"><g fill="#1b3a6b">{"".join(cells)}</g></svg>'
    )


def render_document_html(document: dict[str, Any]) -> str:
    """Return the full certificate markup (styles included) for one document payload."""
    doc_id = escape(str(document.get("id", "FIC-DOC")))
    heading = escape(str(document.get("heading") or document.get("title") or "Documento"))
    issuer_lines = [escape(str(line)) for line in document.get("issuer_lines") or []]
    attestation = escape(str(document.get("attestation") or ""))
    issued_at = escape(str(document.get("issued_at") or ""))
    session_id = escape(str(document.get("session_id") or ""))
    signed_by = escape(str(document.get("signed_by") or "Servidor CIVIS-DEMO"))

    field_rows = "".join(
        f'<div class="civis-paper-field"><dt>{escape(str(label))}</dt>'
        f"<dd>{escape(str(value))}</dd></div>"
        for label, value in document.get("fields") or []
    )
    issuer_html = "".join(f"<div>{line}</div>" for line in issuer_lines)
    watermark_rows = "".join(
        "<div>Documento fictício · treinamento CIVIS · sem validade</div>" for _ in range(9)
    )

    markup = f"""{_DOCUMENT_CSS}
<div class="civis-paper-wrap">
  <article class="civis-paper" aria-label="{heading} — documento fictício de treinamento">
    <div class="civis-paper-watermark" aria-hidden="true">{watermark_rows}</div>
    <div class="civis-paper-frame">
      <header class="civis-paper-head">
        {_CREST_SVG}
        <div class="civis-paper-issuer">{issuer_html}</div>
        <div class="civis-paper-no">Nº do documento<b>{doc_id}</b>Emitido em {issued_at}</div>
      </header>
      <div class="civis-paper-title">
        <div class="civis-paper-heading">{heading}</div><span>2ª via</span>
      </div>
      <p class="civis-paper-attest">{attestation}</p>
      <dl class="civis-paper-fields">{field_rows}</dl>
      <footer class="civis-paper-foot">
        <div class="civis-paper-verify">
          {_verification_grid_svg(str(document.get("id", "")))}
          <div>Código de verificação <b>fictício</b><br>Sessão de treino<br>
          <span style="font-family:'JetBrains Mono',Consolas,monospace">{session_id}</span></div>
        </div>
        <div class="civis-paper-stamp">{_STAMP_SVG}</div>
        <div class="civis-paper-sign">
          <div class="sig">{signed_by.replace("Servidor ", "")}</div>
          <div class="line">{signed_by}</div>
          <div class="role">Oficial de registro · fictício</div>
        </div>
      </footer>
      <div class="civis-paper-disclaimer">DOCUMENTO FICTÍCIO — emitido pela plataforma CIVIS
      para treinamento de atendentes. Não tem validade jurídica ou fiscal.</div>
    </div>
  </article>
</div>
"""
    return one_line(markup)
