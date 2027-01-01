"""Keyword (BM25) retrieval, implemented from scratch so it can be explained line by line.

BM25 scores a chunk for a query by summing, over each query word, an IDF weight (rare words matter more)
times a saturating term-frequency factor, with length normalisation:

    score(q, d) = sum_t  idf(t) * tf(t,d) * (k1 + 1) / (tf(t,d) + k1 * (1 - b + b * |d| / avgdl))
    idf(t)      = ln(1 + (N - df(t) + 0.5) / (df(t) + 0.5))

Why it exists next to embeddings: dense vectors capture meaning but can miss exact tokens (codes, SKUs, names);
BM25 is the opposite. The index is rebuilt in memory when the knowledge base changes (see LexicalIndexManager).
"""
import math
import re
import threading
from collections import Counter, defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Chunk, Document
from app.rag.kb import knowledge_base_version

STOPWORDS = frozenset(
    "a an and are as at be but by can could do does did for from had has have how i if in into is it its me my of on or "
    "our so than that the their then there these they this to was we were what when where which who whom why will with "
    "would you your about any am been being he her him his she them us just not no yes".split())
_TOKEN = re.compile(r"[a-z0-9]+")


def _stem(tok: str) -> str:
    """Deliberately crude plural folding so 'refunds' matches 'refund'. Not a real stemmer."""
    if len(tok) > 4 and tok.endswith("ies"):
        return tok[:-3] + "y"
    if len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss"):
        return tok[:-1]
    return tok


def tokenize(text: str) -> list[str]:
    return [_stem(t) for t in _TOKEN.findall(text.lower()) if t not in STOPWORDS]


def query_terms(text: str) -> list[str]:
    return list(dict.fromkeys(tokenize(text)))  # unique, order kept


class Bm25Index:
    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self._ids: list[str] = []
        self._pos: dict[str, int] = {}
        self._postings: dict[str, list[tuple[int, int]]] = {}
        self._lens: list[int] = []
        self._terms: list[frozenset[str]] = []
        self._idf: dict[str, float] = {}
        self._avgdl = 0.0

    def build(self, rows: list[tuple[str, str]]) -> "Bm25Index":
        postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for i, (cid, text) in enumerate(rows):
            tokens = tokenize(text)
            tf = Counter(tokens)
            self._ids.append(cid)
            self._pos[cid] = i
            self._lens.append(len(tokens))
            self._terms.append(frozenset(tf))
            for term, count in tf.items():
                postings[term].append((i, count))
        n = len(rows)
        self._postings = dict(postings)
        self._avgdl = (sum(self._lens) / n) if n else 0.0
        self._idf = {t: math.log(1 + (n - len(p) + 0.5) / (len(p) + 0.5)) for t, p in self._postings.items()}
        return self

    def __len__(self) -> int:
        return len(self._ids)

    def search(self, query: str, top_n: int) -> list[tuple[str, float]]:
        scores: dict[int, float] = defaultdict(float)
        for term in query_terms(query):
            idf = self._idf.get(term)
            if idf is None:
                continue
            for i, tf in self._postings[term]:
                norm = 1 - self.b + self.b * self._lens[i] / (self._avgdl or 1.0)
                scores[i] += idf * tf * (self.k1 + 1) / (tf + self.k1 * norm)
        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:top_n]
        return [(self._ids[i], s) for i, s in ranked]

    def coverage(self, terms: list[str], chunk_id: str) -> float:
        """Fraction of the query's content words that appear in the chunk (0..1)."""
        if not terms or chunk_id not in self._pos:
            return 0.0
        present = self._terms[self._pos[chunk_id]]
        return sum(t in present for t in terms) / len(terms)


class LexicalIndexManager:
    """Keeps one BM25 index in memory and rebuilds it when the knowledge base changes."""

    def __init__(self) -> None:
        self._index: Bm25Index | None = None
        self._version: str | None = None
        self._lock = threading.Lock()

    def ensure(self, db: Session) -> Bm25Index:
        version = knowledge_base_version(db)
        if self._index is not None and self._version == version:
            return self._index
        with self._lock:
            if self._index is None or self._version != version:
                rows = db.execute(select(Chunk.id, Chunk.text).join(Document, Chunk.document_id == Document.id)
                                  .where(Document.status == "ready").order_by(Chunk.document_id, Chunk.ordinal)).all()
                self._index = Bm25Index().build([(cid, text) for cid, text in rows])
                self._version = version
            return self._index
