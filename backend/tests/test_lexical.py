import pytest

from app.rag.lexical import Bm25Index, query_terms, tokenize


def test_tokenize_lowercases_drops_stopwords_and_folds_plurals():
    assert tokenize("How do I get Refunds for the Tents?") == ["get", "refund", "tent"]
    assert tokenize("batteries and boxes, glass") == ["battery", "boxe", "glass"]  # crude folding is deliberate
    assert tokenize("Error E-4412!") == ["error", "e", "4412"]


def test_query_terms_are_unique_and_ordered():
    assert query_terms("refund refunds the refund policy") == ["refund", "policy"]


def make():
    rows = [("a", "refund policy: refunds take seven days to process"),
            ("b", "shipping policy: standard shipping takes five days"),
            ("c", "error code E-4412 means the pump overheated"),
            ("d", " ".join(["filler"] * 200) + " refund")]
    return Bm25Index().build(rows)


def test_rarer_terms_and_better_matches_rank_first():
    idx = make()
    assert idx.search("E-4412", 3)[0][0] == "c"
    assert [cid for cid, _ in idx.search("refund policy", 4)][:2] == ["a", "b"] or idx.search("refund policy", 4)[0][0] == "a"
    assert idx.search("refund", 4)[0][0] == "a", "short chunk with repeated term beats a long chunk mentioning it once"


def test_unknown_terms_and_empty_queries_return_nothing():
    idx = make()
    assert idx.search("volcano iceland", 5) == [] and idx.search("the and of", 5) == [] and idx.search("", 5) == []
    assert Bm25Index().build([]).search("anything", 3) == []


def test_scores_are_positive_and_sorted_and_respect_top_n():
    res = make().search("shipping policy refund", 2)
    assert len(res) == 2 and res[0][1] >= res[1][1] > 0


def test_coverage_is_the_fraction_of_query_terms_present():
    idx = make()
    assert idx.coverage(query_terms("pump overheated"), "c") == 1.0
    assert idx.coverage(query_terms("pump volcano"), "c") == 0.5
    assert idx.coverage([], "c") == 0.0 and idx.coverage(["pump"], "missing") == 0.0
