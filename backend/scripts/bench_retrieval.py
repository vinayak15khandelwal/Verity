"""Retrieval micro-benchmark: how do the vector search and the keyword search scale with the number of chunks?

Measures ONLY Chroma HNSW search and the in-memory BM25 search, on synthetic chunks with random unit vectors. It does NOT
include the query-embedding step (running MiniLM on a CPU), the database join, the LLM or the network, and the numbers
depend on this machine, so treat them as a scaling indication, not a service-level figure.

    python scripts/bench_retrieval.py 1000 10000 30000
"""
import math
import os
import random
import statistics
import sys
import tempfile
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app.rag.lexical import Bm25Index  # noqa: E402
from app.rag.vectorstore import ChromaVectorStore  # noqa: E402

rng = random.Random(7)
VOCAB = [f"w{i}" for i in range(5000)]
WEIGHTS = [1 / (i + 1) for i in range(len(VOCAB))]  # Zipf-like word frequencies, like natural text


def pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, math.ceil(q * len(xs)) - 1)]


def run(n: int, queries: int = 200) -> None:
    texts = [" ".join(rng.choices(VOCAB, WEIGHTS, k=120)) for _ in range(n)]  # ~800 characters each
    ids = [f"c{i}" for i in range(n)]
    t0 = time.perf_counter()
    index = Bm25Index().build(list(zip(ids, texts)))
    bm25_build = time.perf_counter() - t0
    vecs = np.random.default_rng(1).normal(size=(n, 384)).astype(np.float32)
    vecs /= np.linalg.norm(vecs, axis=1, keepdims=True)
    store = ChromaVectorStore(tempfile.mkdtemp(), f"bench_{n}")
    t0 = time.perf_counter()
    for i in range(0, n, 4000):
        store.add(ids[i:i + 4000], "doc", vecs[i:i + 4000])
    chroma_build = time.perf_counter() - t0
    qtexts = [" ".join(rng.choices(VOCAB, WEIGHTS, k=6)) for _ in range(queries)]
    qvecs = np.random.default_rng(2).normal(size=(queries, 384)).astype(np.float32)
    qvecs /= np.linalg.norm(qvecs, axis=1, keepdims=True)
    dense, lex = [], []
    for q, v in zip(qtexts, qvecs):
        t0 = time.perf_counter(); store.search(v, 15); dense.append((time.perf_counter() - t0) * 1000)
        t0 = time.perf_counter(); index.search(q, 15); lex.append((time.perf_counter() - t0) * 1000)
    print(f"| {n:>6} | {chroma_build:6.1f} s | {pct(dense, .5):6.2f} | {pct(dense, .95):6.2f} | {bm25_build:6.2f} s | "
          f"{pct(lex, .5):6.2f} | {pct(lex, .95):6.2f} |", flush=True)


if __name__ == "__main__":
    sizes = [int(a) for a in sys.argv[1:]] or [1000, 10000]
    print(f"CPU cores: {os.cpu_count()}, queries per size: 200, top_n: 15, 384-d vectors, ~120 words per chunk")
    print("|  chunks | Chroma build | dense p50 ms | dense p95 ms | BM25 build | BM25 p50 ms | BM25 p95 ms |")
    print("|---|---|---|---|---|---|---|")
    for n in sizes:
        run(n)
