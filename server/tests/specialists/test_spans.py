"""Grouping sub-word tags into whole-word spans, and chunking long text."""

from medika.specialists.spans import Span, Token, chunks, expand_to_words, group_tokens, merge_overlaps


def test_pieces_tagged_b_inside_one_word_join():
    text = "Creatinine 1.4 mg/dL"
    toks = [Token(1, "B-CHEM", 0, 1, 0.9), Token(2, "B-CHEM", 1, 4, 0.8),
            Token(3, "B-CHEM", 4, 7, 0.8), Token(4, "B-CHEM", 7, 10, 0.9)]
    spans = group_tokens(text, toks)
    assert [(s.text(text), s.type) for s in spans] == [("Creatinine", "CHEM")]


def test_i_tag_continues_across_a_space_but_b_starts_a_new_span():
    text = "atrial fibrillation and COPD"
    toks = [Token(1, "B-DISEASE", 0, 6, 0.9), Token(2, "I-DISEASE", 7, 19, 0.9),
            Token(4, "B-DISEASE", 24, 28, 0.9)]
    assert [s.text(text) for s in group_tokens(text, toks)] == ["atrial fibrillation", "COPD"]


def test_non_adjacent_tokens_do_not_join():
    text = "fever and cough"
    toks = [Token(1, "B-DISEASE", 0, 5, 0.9), Token(3, "I-DISEASE", 10, 15, 0.9)]
    assert [s.text(text) for s in group_tokens(text, toks)] == ["fever", "cough"]


def test_expand_to_words_and_trim_punctuation():
    text = "Gave him zyrtec, then slept."
    assert expand_to_words(text, 10, 13) == (9, 15)
    assert text[slice(*expand_to_words(text, 8, 16))] == "zyrtec"


def test_merge_overlaps_same_type_only():
    spans = [Span(0, 5, "A", 0.5), Span(3, 9, "A", 0.9), Span(3, 9, "B", 0.4)]
    out = merge_overlaps(spans)
    assert [(s.start, s.end, s.type) for s in out] == [(0, 9, "A"), (3, 9, "B")]


def test_chunks_cover_text_exactly_and_respect_limit():
    text = ("Sentence number %d is about asthma. " * 200) % tuple(range(200))
    parts = chunks(text, max_chars=500)
    assert "".join(p for _, p in parts) == text
    assert all(len(p) <= 500 for _, p in parts)
    assert all(text[o:o + len(p)] == p for o, p in parts)
