"""A deterministic, cheap check for one kind of hallucination that matters a lot in support: invented figures.

If an answer states a number (days, prices, percentages, sizes) that appears nowhere in the retrieved passages or
the customer's own question, the number is flagged so the UI can ask the customer to verify it.

This is a PROXY, not proof of faithfulness. It cannot catch wrong words, wrong attributions or a correct number
attached to the wrong claim. It can raise false alarms when the model legitimately computes ("45 days" -> "6 weeks").
Number words (one..twenty, tens) are normalised to digits on both sides so "five" in a document matches "5".
"""
import re

_CITATION = re.compile(r"\[\d+(?:\s*,\s*\d+)*\]")
_LIST_MARKER = re.compile(r"(?m)^\s*\d+[.)]\s+")
_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*")
_WORDS = {w: str(i) for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen twenty".split())}
_WORDS.update({"thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70", "eighty": "80", "ninety": "90",
               "hundred": "100"})
_WORD_RE = re.compile(r"\b(" + "|".join(_WORDS) + r")\b", re.I)


def _numbers(text: str, *, strip_markers: bool = False) -> list[str]:
    text = _CITATION.sub(" ", text)
    if strip_markers:
        text = _LIST_MARKER.sub("", text)
    text = _WORD_RE.sub(lambda m: _WORDS[m.group(1).lower()], text)
    return [n.replace(",", "") for n in _NUMBER.findall(text)]


def unsupported_numbers(answer: str, allowed_texts: list[str]) -> list[str]:
    """Numbers in `answer` that occur in none of `allowed_texts` (retrieved passages + the question)."""
    allowed = set(_numbers(" ".join(allowed_texts)))
    seen: dict[str, None] = {}
    for n in _numbers(answer, strip_markers=True):
        if n not in allowed:
            seen.setdefault(n)
    return list(seen)
