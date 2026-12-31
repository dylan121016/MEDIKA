"""Turn per-token tags into clean character spans. Pure Python, no model libraries.

Token classifiers tag sub-word pieces. Measured on our synthetic set, the stock "simple"
grouping split words ("Creatinine" came back as "C", "rea", "tin", "ine") and only 40% of
found spans matched the gold span exactly. These helpers group pieces into whole words and
whole mentions, so spans are usable as record titles.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass


@dataclass
class Token:
    index: int  # position in the token sequence (adjacent tokens differ by 1)
    tag: str  # "B-DISEASE", "I-DISEASE", or a bare type
    start: int
    end: int
    score: float


@dataclass
class Span:
    start: int
    end: int
    type: str
    score: float

    def text(self, source: str) -> str:
        return source[self.start:self.end]


def _is_word_char(c: str) -> bool:
    return c.isalnum() or c in "'’"


def expand_to_words(text: str, start: int, end: int) -> tuple[int, int]:
    """Grow a span to whole words: a tagged piece "rea" inside "Creatinine" becomes the word."""
    while start > 0 and _is_word_char(text[start - 1]) and _is_word_char(text[start]):
        start -= 1
    while end < len(text) and _is_word_char(text[end]) and end > 0 and _is_word_char(text[end - 1]):
        end += 1
    # trim spaces and punctuation that sneak in at the edges
    while start < end and not text[start].isalnum():
        start += 1
    while end > start and not (text[end - 1].isalnum() or text[end - 1] in ")'’"):
        end -= 1
    return start, end


def group_tokens(text: str, tokens: Iterable[Token]) -> list[Span]:
    """Group BIO-tagged tokens (O tokens already dropped) into spans.

    A token continues the current span when it is the very next token, has the same type,
    and either is tagged I- or touches the previous piece with no space between (a later
    piece of the same word, whatever its tag says).
    """
    spans: list[Span] = []
    scores: list[list[float]] = []
    prev: Token | None = None
    for tok in sorted(tokens, key=lambda t: t.index):
        prefix, _, kind = tok.tag.partition("-") if tok.tag[:2] in ("B-", "I-") else ("B", "", tok.tag)
        kind = kind or tok.tag
        contiguous = prev is not None and tok.index == prev.index + 1 and spans and spans[-1].type == kind
        touching = contiguous and prev is not None and tok.start <= prev.end
        if contiguous and (prefix == "I" or touching):
            spans[-1].end = max(spans[-1].end, tok.end)
            scores[-1].append(tok.score)
        else:
            spans.append(Span(tok.start, tok.end, kind, tok.score))
            scores.append([tok.score])
        prev = tok
    out: list[Span] = []
    for sp, sc in zip(spans, scores):
        s, e = expand_to_words(text, sp.start, sp.end)
        if e <= s:
            continue
        out.append(Span(s, e, sp.type, sum(sc) / len(sc)))
    return merge_overlaps(out)


def merge_overlaps(spans: Sequence[Span]) -> list[Span]:
    """Merge spans of the same type that overlap or touch after word expansion."""
    out: list[Span] = []
    for sp in sorted(spans, key=lambda s: (s.type, s.start, -s.end)):
        last = out[-1] if out else None
        if last and last.type == sp.type and sp.start <= last.end:
            last.end = max(last.end, sp.end)
            last.score = max(last.score, sp.score)
        else:
            out.append(Span(sp.start, sp.end, sp.type, sp.score))
    return sorted(out, key=lambda s: (s.start, s.end))


def chunks(text: str, max_chars: int = 1200) -> list[tuple[int, str]]:
    """Split long text into pieces of at most ``max_chars`` on line or sentence breaks,
    returning (offset, piece). Encoders read at most 512 tokens; 1,200 characters of
    English clinical text stay well under that."""
    out: list[tuple[int, str]] = []
    pos = 0
    n = len(text)
    while pos < n:
        end = min(n, pos + max_chars)
        if end < n:
            window = text[pos:end]
            cut = max(window.rfind("\n"), window.rfind(". "), window.rfind("; "))
            if cut > max_chars // 3:
                end = pos + cut + 1
            else:
                sp = window.rfind(" ")
                if sp > max_chars // 3:
                    end = pos + sp + 1
        out.append((pos, text[pos:end]))
        pos = end
    return out
