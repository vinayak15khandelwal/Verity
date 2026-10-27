"""Heuristic frustration score in [0, 1].

This is a transparent, rule-based signal, NOT a trained sentiment model. Each cue adds weight; the
score is capped at 1. It exists so a clearly upset customer reaches a human quickly. Its precision and
recall have not been measured (Part 3 evaluates it on a labelled set), and it can be fooled in both
directions: sarcasm, polite anger, or someone quoting a policy that contains these words.
"""
import re

_STRONG = re.compile(
    r"\b(useless|worthless|terrible|awful|horrible|ridiculous|unacceptable|furious|angry|frustrat\w*|"
    r"fed up|sick of|waste of (my )?time|hate|pathetic|incompetent|scam|worst)\b", re.I)
_MODERATE = re.compile(
    r"\b(not helpful|doesn'?t help|did(n'?t| not) help|still (not|no|doesn'?t|can'?t)|again and again|"
    r"nothing works|wrong answer|stupid|useless bot|already (told|said|asked)|for the (second|third|\w+) time|"
    r"you (don'?t|do not) (understand|listen))\b", re.I)
_PUNCT = re.compile(r"(!{2,}|\?{3,}|\?!|!\?)")


def frustration_score(text: str) -> float:
    score = 0.0
    if _STRONG.search(text):
        score += 0.6
    if _MODERATE.search(text):
        score += 0.35
    if _PUNCT.search(text):
        score += 0.2
    letters = [c for c in text if c.isalpha()]
    if len(letters) >= 12 and sum(c.isupper() for c in letters) / len(letters) > 0.7:
        score += 0.2  # SHOUTING
    return round(min(score, 1.0), 2)
