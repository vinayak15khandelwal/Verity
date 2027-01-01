"""Intent classification: cheap rules first, embedding similarity as a backup.

Intents: greeting | thanks | catalog | human_request | question (default; goes to the RAG pipeline).

* Social messages (greeting/thanks) are matched ONLY when the whole short message is social, so
  "hi, how do I reset my password?" still goes to retrieval.
* Requests for a human are matched by verb-phrase rules (so "what are customer service hours?" does
  NOT escalate), with example-sentence similarity catching paraphrases the rules miss.
Catalog queries match the whole message before the embedding fallback.
"""
import re
from dataclasses import dataclass

import numpy as np

from app.rag.embeddings import Embedder

GREETING = re.compile(
    r"^(hi|hello|hey|hiya|howdy|greetings|good\s+(morning|afternoon|evening))"
    r"(\s+(there|team|bot|verity|everyone|all))?[\s,!.]*$", re.I)
THANKS = re.compile(
    r"^((ok(ay)?|great|perfect|cool|awesome)[\s,!.]*)?(thanks|thank\s+you|thx|ty|cheers|much\s+appreciated|that\s+helps|that\s+helped)"
    r"(\s+(a\s+lot|so\s+much|very\s+much|again|bye))?[\s,!.]*$", re.I)

CATALOG = re.compile(
    r"(?:please )?(?:(?:what|which) (?:documents|docs|topics|files|subjects|policies) "
    r"(?:(?:do|can) you (?:have|cover|support|access)|are available|are indexed|are in (?:the|your) library)"
    r"|what can you (?:help me with|help with|answer|do)|what do you (?:cover|know about)"
    r"|(?:list|show)(?: me)?(?: all)?(?: the| your| available| indexed)? (?:topics|documents|docs|files)"
    r"|show me the topic “.{1,255}”|(?:topics|catalog|document list))(?: please)?[?!.]*", re.I,
)

_HUMAN_RULES = [
    re.compile(r"\b(talk|speak|chat)\s+(to|with)\s+(a\s+|an\s+|the\s+)?(someone|somebody|human|person|agent|representative|manager|supervisor|real\s+person|live\s+agent)\b", re.I),
    re.compile(r"\b(connect|transfer|escalate|forward|put|get|let)\s+me\b.{0,25}\b(human|person|agent|representative|manager|supervisor|someone)\b", re.I),
    re.compile(r"\b(want|need|prefer|would\s+like)\b.{0,25}\b(human|real\s+person|live\s+agent|representative|an\s+agent|a\s+person|manager|supervisor)\b", re.I),
    re.compile(r"^\s*(human|agent|representative|operator)\s*[!.?]*\s*$", re.I),
]

HUMAN_EXAMPLES = [
    "I want to talk to a human",
    "connect me to a real person",
    "can I speak to an agent please",
    "I need a human to help me with this",
    "transfer me to a customer support representative",
    "get me a live agent",
    "is there someone I can talk to about my problem",
    "let me speak with your manager",
]


@dataclass(frozen=True)
class IntentResult:
    intent: str   # greeting | thanks | catalog | human_request | question
    method: str   # rule | embedding | default
    score: float = 1.0


class IntentClassifier:
    def __init__(self, embedder: Embedder, min_score: float):
        self._embedder = embedder
        self._min_score = min_score
        self._human_vecs: np.ndarray = embedder.embed_documents(HUMAN_EXAMPLES)

    def classify(self, text: str) -> IntentResult:
        stripped = text.strip()
        if CATALOG.fullmatch(" ".join(stripped.split())):
            return IntentResult("catalog", "rule")
        if len(stripped.split()) <= 6:
            if GREETING.match(stripped):
                return IntentResult("greeting", "rule")
            if THANKS.match(stripped):
                return IntentResult("thanks", "rule")
        if any(rule.search(stripped) for rule in _HUMAN_RULES):
            return IntentResult("human_request", "rule")
        sim = float(np.max(self._human_vecs @ self._embedder.embed_query(stripped)))
        if sim >= self._min_score:
            return IntentResult("human_request", "embedding", round(sim, 3))
        return IntentResult("question", "default", round(sim, 3))
