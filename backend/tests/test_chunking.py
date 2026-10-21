import pytest

from app.rag.chunking import chunk_pages, chunk_text


def test_short_text_is_single_chunk():
    chunks = chunk_text("Hello world.", 200, 20)
    assert [c.text for c in chunks] == ["Hello world."]


def test_empty_and_whitespace_text_yield_no_chunks():
    assert chunk_text("", 100, 10) == []
    assert chunk_text("  \n\n  ", 100, 10) == []


def test_chunks_respect_size_and_offsets_match_source():
    text = ("This is a sentence about refunds. Another sentence follows it. " * 8 + "\n\n") * 6
    chunks = chunk_text(text, 250, 50)
    assert len(chunks) > 3
    for c in chunks:
        assert len(c.text) <= 250
        assert text[c.start:c.end] == c.text


def test_adjacent_chunks_overlap_and_cover_everything():
    text = " ".join(f"word{i}" for i in range(400))
    chunks = chunk_text(text, 200, 40)
    for a, b in zip(chunks, chunks[1:]):
        assert b.start < a.end, "chunks should overlap"
        assert b.start > a.start, "chunks must make progress"
    assert chunks[0].start == 0 and chunks[-1].end == len(text)
    covered = set()
    for c in chunks:
        covered.update(range(c.start, c.end))
    assert covered >= {i for i, ch in enumerate(text) if not ch.isspace()}


def test_token_longer_than_chunk_is_hard_split():
    chunks = chunk_text("x" * 1000, 300, 30)
    assert len(chunks) >= 4 and all(len(c.text) <= 300 for c in chunks)


def test_invalid_parameters():
    with pytest.raises(ValueError):
        chunk_text("abc", 100, 100)
    with pytest.raises(ValueError):
        chunk_text("abc", 0, 0)


def test_page_mapping_including_chunk_spanning_a_page_break():
    pages = ["Intro paragraph one.\n\nSecond paragraph here.", "Third paragraph here.\n\nFourth paragraph."]
    spanning = chunk_pages(pages, 200, 20, is_paged=True)
    assert len(spanning) == 1 and (spanning[0].page_start, spanning[0].page_end) == (1, 2)
    separate = chunk_pages(["alpha " * 60, "beta " * 60], 300, 40, is_paged=True)
    assert separate[0].page_start == 1 and separate[-1].page_end == 2


def test_regression_no_staircase_of_overlap_only_chunks():
    # A page whose next atom can't fit alongside the overlap used to yield shrinking tail duplicates.
    chunks = chunk_text(("alpha " * 60) + "\n\n" + ("beta " * 60), 300, 40)
    assert all(b.end > a.end for a, b in zip(chunks, chunks[1:])), "every chunk must add new text"
    assert len(chunks) <= 3


def test_unpaged_documents_have_no_page_numbers():
    chunks = chunk_pages(["just some text " * 40], 200, 20, is_paged=False)
    assert all(c.page_start is None and c.page_end is None for c in chunks)
