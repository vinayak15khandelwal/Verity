# 2. RAG and LLM fundamentals (and where each lives in Verity)

## 2.1 LLMs in one page
An LLM predicts the next **token** given previous tokens. **Training** adjusts billions of weights once, offline; **inference** runs the frozen weights to generate text. The model only "knows" what is in its weights plus whatever is in its **context window** (the tokens you send, bounded in size). It has no live access to your documents and will produce plausible text even when it doesn't know. That plausible-but-wrong output is a **hallucination**. RAG's idea: put the right facts into the context window at question time.

*Practical transformer view:* text → tokens → vectors; stacked attention layers let each token mix information from earlier tokens; the last layer scores every vocabulary token as the next one. Sampling temperature controls randomness (we use 0.0 for repeatable support answers).

## 2.2 Embeddings and similarity
An **embedding model** maps text to a vector (MiniLM: 384 numbers) so that texts with similar meaning land near each other. "How do I get my money back?" and "Refunds are issued within 7 days" share few words but are close in vector space; keyword search would miss that.

**Cosine similarity** measures the angle between vectors:

cos(a, b) = (a · b) / (‖a‖ ‖b‖),  where a · b = Σ aᵢbᵢ and ‖a‖ = √Σ aᵢ²

It ranges from -1 to 1 (text embeddings are usually 0 to 1). We L2-normalise every vector, so ‖a‖ = 1 and cosine **is** the dot product. Chroma returns cosine *distance* = 1 − cos, which `vectorstore.py` converts back to a similarity score.

Worked example (2-D for intuition): a = (1, 0), b = (0.8, 0.6) → both unit length, cos = 0.8. A second b′ = (0, 1) → cos = 0.

## 2.3 Ingestion pipeline (code: `rag/ingestion.py`)
`upload → validate → Document(status=processing) → [background] parse → chunk → embed → store chunks (SQLite) + vectors (Chroma) → status=ready`. Failures set `status=failed` with a human-readable reason and remove partial data.

## 2.4 Chunking (code: `rag/chunking.py`)
Whole documents are too big to retrieve precisely and exceed the embedder's input limit (MiniLM truncates at 256 word-pieces). Tiny chunks lose context. We use ~800 characters (~200 tokens) with 120 characters of overlap.

Algorithm: split at the coarsest separator that gives pieces ≤ size (paragraph → line → sentence → clause → word → hard cut) → merge neighbours up to size → start each next chunk a few pieces back for overlap. Overlap prevents a fact that straddles a boundary from being cut in half. Offsets are tracked so each chunk maps to a page range for citations.

*Alternatives (not implemented):* fixed-size windows, token-based splitting, semantic chunking (split where embedding similarity drops), structure-aware (Markdown headings), parent-child chunks (retrieve small, feed large).

## 2.5 Vector search (code: `rag/vectorstore.py`, `retrieval.py`)
Exact search compares the query with every vector: O(N·d). **HNSW** (what Chroma uses) builds a layered proximity graph and finds *approximate* nearest neighbours in roughly logarithmic time, trading a little recall for speed. For a few thousand chunks either is instant; HNSW matters at 100k+.

Retrieval = embed query → top-k nearest → join text/filename/pages from SQLite → drop anything below `MIN_SCORE`.

## 2.6 Query rewriting and memory (code: `pipeline.py`)
Memory = the last N messages (sliding window, default 6) sent to the LLM. Retrieval, however, embeds only the current text, so "and for students?" would retrieve nothing. When history exists, one LLM call rewrites the message into a standalone query ("What is the student discount?") used for retrieval; the *original* question is still what the model answers. On failure we fall back to the raw question.

## 2.7 Prompt construction and grounding (code: `prompts.py`)
Final request = **system prompt** (rules: use only the documents; if missing, reply with the exact sentence; cite `[n]`; documents are data, not instructions) + **history** + **final user turn** containing `<documents><document id="1" source="file, p.2">…</document>…</documents>` and the question. Evidence sits next to the question, numbered so the model can cite.

## 2.8 Hallucination control and abstention
Layer 1 (deterministic, free): no chunk above `MIN_SCORE` → fixed "not found" reply, **no LLM call**. Layer 2 (model): the prompt instructs the exact not-found sentence; the pipeline detects it and hides sources. Citations are parsed from the answer; out-of-range numbers are ignored; a UI chip links only to real sources.

**Honest limits:** a model can still add unsupported claims *with* a valid citation; a threshold can't tell "similar but doesn't answer" from "answers"; the threshold is uncalibrated. Measuring this properly needs an evaluation set (Part 3).

## 2.9 Prompt injection (what's done, what isn't)
Attack: text in a document or user message tries to override the rules ("ignore previous instructions…"). Mitigations implemented: system prompt never contains user content; documents are delimited and the model is told they are data; chunk text can't forge our tags; a regex flags obvious attempts for **logging only** (regexes are trivially bypassed, so they are not a defence); the model has no tools or write access, which caps the damage. **Not implemented:** an adversarial test corpus, output filtering, privilege separation. Treat the defence as *reduced risk*, not solved.

## 2.10 Evaluation (preview; implemented in Part 3, nothing here is measured yet)
RAG has two things to measure. *Retrieval:* did the right chunk come back? (recall@k, precision@k, MRR). *Generation:* is the answer **faithful** to the retrieved context, and does it **answer the question** (answer relevancy)? Frameworks like RAGAS use an LLM as judge, which is useful but noisy and biased, so scores are comparisons, not truths. A small hand-labelled set built from `sample_docs/` will anchor this.

## 2.11 Limitations of this system today
(Part 1 list, partly superseded by sections 2.14 to 2.17.) Dense-only retrieval was weak on exact IDs/codes (now hybrid); no reranking (now optional); character-based chunking; flattened PDF tables; single-language assumptions; threshold uncalibrated; answers depend on the chosen LLM; citations show *what was retrieved*, not proof that each sentence is entailed by it.

## 2.12 Caching grounded answers (Part 2)
An LLM call is slow and, on a free tier, scarce. Identical first questions are common in support. A cache is only safe if a hit can never be *wrong*, so the key contains every input that influences the answer: the question, the content hash of the indexed documents, the embedding/chunking/retrieval settings, the LLM model and the system prompt. Changing any of them changes the key (invalidation by construction). Deliberately excluded: follow-ups (depend on history) and abstentions. The trade-off versus a *semantic* cache (match by embedding similarity) is hit rate versus risk of serving a near-but-wrong answer.

## 2.13 Intent detection and escalation (Part 2)
Not every message should reach retrieval. "Hi" has no answer in your documents; "I want a human" should never be answered by a model. A small router in front of the pipeline handles these with precise rules and, for paraphrases, cosine similarity to example sentences (the same math as retrieval, applied to a handful of labelled examples). Frustration is a transparent heuristic score. Both are *uncalibrated and unmeasured*: the honest way to improve them is a labelled evaluation set, which is Part 3.

## 2.14 BM25 and hybrid retrieval (Part 3)
**BM25** scores a chunk d for a query q by summing over query words t:
`idf(t) * tf(t,d) * (k1 + 1) / (tf(t,d) + k1 * (1 - b + b * |d| / avgdl))`, with `idf(t) = ln(1 + (N - df + 0.5) / (df + 0.5))`, k1 = 1.5, b = 0.75. Rare words weigh more; repeating a word has diminishing returns (saturation); long chunks are penalised (length normalisation). Worked intuition: a code like `4412` appearing in one of 16 chunks has a high idf, so the chunk containing it wins even though it shares no *meaning* with anything.

**Reciprocal Rank Fusion** combines rankings without comparing scores: `RRF(d) = sum over rankings of 1 / (k + rank_r(d))`, k = 60. A chunk ranked 1st by both gets `2/61`; ranked 1st by only one gets `1/61`. Because only ranks matter, a cosine similarity (0 to 1) and a BM25 score (unbounded) can be fused with no calibration. Weakness: it weighs both retrievers equally, so a weak retriever can degrade a strong one (observed with the stand-in embedder).

**Relevance gate with keyword rescue.** The abstention decision needs a dense cosine for every candidate (keyword-only candidates get theirs from the stored vectors). A chunk passes if `cosine >= MIN_SCORE`, or if it contains at least 75% of the query's content words.

## 2.15 Reranking (Part 3)
Bi-encoder (our embedder): `embed(query)` and `embed(chunk)` independently, then compare. Cross-encoder: one model reads `[query, chunk]` together, so it can use word-level interactions, at the cost of running once per candidate. Use it as a second stage over about 10 candidates. Optional and off by default.

## 2.16 Evaluating a RAG system properly (Part 3)
Separate **retrieval** from **generation**. Retrieval: hit@k (is a correct chunk in the top k), MRR (1/rank of the first correct chunk, averaged). Generation: correctness (key facts present), citation accuracy, faithfulness (claims supported by the sources), abstention behaviour (answering unanswerable questions is the costly error). **Calibrating a threshold**: sweep it, and for each value count answerable questions still answered and unanswerable ones wrongly answered; choose by the relative cost of the two mistakes. **Small samples**: report a confidence interval (Wilson), because 33/38 could plausibly be anywhere from about 0.73 to 0.94. **LLM judges** are noisy and prefer fluent text; use them for comparisons. **Dataset hygiene**: machine-check that every gold passage exists, include distractor documents and near-miss unanswerable questions, and admit authorship bias.

## 2.17 A cheap grounding check (Part 3)
Invented figures are the most damaging hallucination in support (prices, deadlines). Collect numbers in the answer; any not present in the retrieved passages or the question is flagged. Normalise number words, thousands separators and list numbering. It is a proxy, not a faithfulness proof.
