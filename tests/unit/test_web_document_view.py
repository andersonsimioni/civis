"""Designed certificate markup: must survive Streamlit's Markdown parser."""

from civis.documents.templates import render_birth_certificate
from civis.web.document_view import has_structured_fields, render_document_html


def _payload() -> dict:
    doc = render_birth_certificate(
        {
            "name": "Iracema da Silva",
            "birth_date": "12 de março de 1954",
            "birth_place": "Florianópolis/SC",
            "mother_name": "Maria das Graças Silva",
        },
        "test-session",
    )
    return doc.model_dump(mode="json")


def test_markup_is_a_single_unindented_line() -> None:
    # Regression: indented lines after a block break were parsed by Markdown
    # as a code block, so users saw raw HTML tags inside the certificate.
    html = render_document_html(_payload())
    assert "\n" not in html
    assert not html.startswith(" ")


def test_markup_carries_fields_and_fictional_disclaimer() -> None:
    html = render_document_html(_payload())
    assert "Maria das Graças Silva" in html
    assert "CERTIDÃO DE NASCIMENTO" in html
    assert "DOCUMENTO FICTÍCIO" in html


def test_values_are_html_escaped() -> None:
    payload = _payload()
    payload["fields"] = [["Nome", "<script>alert(1)</script>"]]
    html = render_document_html(payload)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_structured_fields_detection() -> None:
    assert has_structured_fields(_payload())
    assert not has_structured_fields({"title": "x", "body": "ascii"})
    assert not has_structured_fields(None)
