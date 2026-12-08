"""Tester for chunking av lange transkripsjoner før LLM-oppsummering."""
from app.summary_llm import split_text_for_summary


def test_short_text_is_single_part():
    assert split_text_for_summary("Kort tekst.", 1000) == ["Kort tekst."]


def test_empty_text_returns_empty_list():
    assert split_text_for_summary("", 1000) == []
    assert split_text_for_summary("   \n  ", 1000) == []


def test_splits_on_paragraph_boundaries():
    text = "\n\n".join(f"Avsnitt {i} " + "ord " * 20 for i in range(10))
    deler = split_text_for_summary(text, 300)
    assert len(deler) > 1
    for del_ in deler:
        assert len(del_) <= 300


def test_no_content_lost():
    text = "\n\n".join(f"Avsnitt {i} " + "ord " * 20 for i in range(10))
    deler = split_text_for_summary(text, 300)
    # Alle avsnittene skal finnes i noe av delene
    for i in range(10):
        assert any(f"Avsnitt {i}" in d for d in deler)


def test_long_word_without_boundaries():
    # Ekstrem tilfelle: én lang setning uten linjeskift
    text = "ord " * 5000
    deler = split_text_for_summary(text.strip(), 200)
    assert len(deler) > 1
    for d in deler:
        assert len(d) <= 200
