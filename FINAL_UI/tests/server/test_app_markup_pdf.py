"""'Download the Engineering Markup as a PDF': headers, content, honest unavailable states (plan: docs/product/engineering-markup-pdf-plan.md)."""
import hashlib
import sys
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pymupdf = pytest.importorskip("pymupdf")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_app_markup import SESSION, _setup, appmod, client, em  # noqa: E402


def _url(part):
    return f"/api/parts/{SESSION}/{part}/engineering-markup.pdf"


def _text(pdf_bytes):
    d = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    return d, "\n".join(p.get_text() for p in d)


def test_download_is_an_attachment_named_after_the_part_with_a_provenance_footer():
    out, orig, m = _setup("ZZPD1")
    stored = next(out.glob("*_engineering_markup.pdf"))
    before = hashlib.sha256(stored.read_bytes()).hexdigest()
    r = client.get(_url("ZZPD1") + "?download=true")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF-")
    assert r.headers["content-disposition"] == 'attachment; filename="ZZPD1_engineering_markup.pdf"'
    assert r.headers["cache-control"] == "no-store" and r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["etag"] == f'"{m["generation_key"]}"'
    d, text = _text(r.content)
    assert len(d) >= 3                                   # 2 marked drawing pages + the findings report
    assert "PRELIMINARY / FOR REVIEW" in text and "ZZPD1" in text and "run_a" in text and "Page 1 of" in text
    assert "M6 X 1 - 12 DEEP" in text                    # the drawing content survives
    assert "Engineering markup report" in text           # the appended findings report is included
    assert d.metadata["title"] == "Engineering markup - ZZPD1"
    for banned in (str(out), ":\\", "/Users", "OPENAI", "sk-"):
        assert banned not in text and banned not in str(d.metadata)
    assert hashlib.sha256(stored.read_bytes()).hexdigest() == before     # the stored artifact is never modified


def test_without_download_the_same_pdf_is_inline():
    _setup("ZZPD2")
    r = client.get(_url("ZZPD2"))
    assert r.status_code == 200 and r.headers["content-disposition"].startswith("inline; ")
    assert 'filename="ZZPD2_engineering_markup.pdf"' in r.headers["content-disposition"]


def test_each_footer_page_keeps_the_drawing_and_adds_a_strip():
    out, orig, m = _setup("ZZPD3")
    stored = pymupdf.open(next(out.glob("*_engineering_markup.pdf")))
    d, _ = _text(client.get(_url("ZZPD3") + "?download=true").content)
    assert len(d) == len(stored)
    for a, b in zip(stored, d):
        assert b.rect.width == pytest.approx(a.rect.width) and b.rect.height > a.rect.height     # a footer strip, same width


@pytest.mark.parametrize("part,kw,why", [("ZZPD4", {"findings": False}, "no engineering flags")])
def test_no_flags_means_404_with_the_reason_not_an_empty_pdf(part, kw, why):
    _setup(part, **kw)
    r = client.get(_url(part) + "?download=true")
    assert r.status_code == 404 and why in r.json()["detail"] and not r.content.startswith(b"%PDF")


def test_failed_stale_and_unknown_say_why(monkeypatch):
    out, orig, _ = _setup("ZZPD5")
    monkeypatch.setattr(em, "render_marked_pdf", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    em.finalize_markup(out, orig, run_id="run_b", part="ZZPD5")
    r = client.get(_url("ZZPD5") + "?download=true")
    assert r.status_code == 404 and "MARKUP_GENERATION_FAILED" in r.json()["detail"] and "flags are still listed" in r.json()["detail"]
    monkeypatch.undo()
    out, orig, _ = _setup("ZZPD6")
    orig.write_bytes(orig.read_bytes() + b"\n% revised")
    r = client.get(_url("ZZPD6") + "?download=true")
    assert r.status_code == 404 and "different revision" in r.json()["detail"]
    assert client.get(_url("NOPE") + "?download=true").status_code == 404


def test_a_part_name_with_odd_characters_gets_a_safe_filename():
    assert em.pdf_filename("SB10009 SHT 3") == "SB10009_SHT_3_engineering_markup.pdf"
    assert em.pdf_filename("../../x") == "x_engineering_markup.pdf"
    assert em.pdf_filename("") == "part_engineering_markup.pdf"
    assert em.pdf_filename('a"b' + chr(92) + 'c') == "a_b_c_engineering_markup.pdf"


def test_a_corrupt_stored_pdf_is_a_clear_500_and_nothing_is_downloaded():
    out, orig, _ = _setup("ZZPD7")
    stored = next(out.glob("*_engineering_markup.pdf"))
    stored.write_bytes(b"%PDF-1.4 not really a pdf")
    r = client.get(_url("ZZPD7") + "?download=true")
    assert r.status_code == 500 and "could not be prepared" in r.json()["detail"] and not r.content.startswith(b"%PDF")
