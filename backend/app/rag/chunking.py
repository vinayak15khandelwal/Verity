"""Recursive character chunking that tracks character offsets.

Why our own: the output must map each chunk back to a page range for citations, and I want
to be able to explain every line. The algorithm is the same idea as LangChain's
RecursiveCharacterTextSplitter:

1. Split text at the coarsest separator (paragraph, then line, then sentence, then word)
   that yields pieces <= chunk_size ("atoms"). Separators stay attached to the left piece,
   so atoms are contiguous and concatenate back to the original text.
2. Greedily merge consecutive atoms into chunks up to chunk_size.
3. Start each new chunk a few atoms *back* so adjacent chunks overlap (up to `overlap`
   chars). Overlap protects facts that straddle a boundary.
"""
from bisect import bisect_right
from dataclasses import dataclass

SEPARATORS = ("\n\n", "\n", ". ", "? ", "! ", "; ", ", ", " ")


@dataclass(frozen=True)
class RawChunk:
    text: str
    start: int  # char offsets into the joined document text
    end: int


@dataclass(frozen=True)
class PageChunk:
    text: str
    page_start: int | None
    page_end: int | None


def _hard_split(start: int, end: int, size: int) -> list[tuple[int, int]]:
    return [(i, min(i + size, end)) for i in range(start, end, size)]


def _split_atoms(text: str, start: int, end: int, seps: tuple[str, ...], size: int) -> list[tuple[int, int]]:
    if end - start <= size:
        return [(start, end)]
    if not seps:
        return _hard_split(start, end, size)
    sep, rest = seps[0], seps[1:]
    pieces: list[tuple[int, int]] = []
    pos = start
    while pos < end:
        idx = text.find(sep, pos, end)
        piece_end = end if idx == -1 else idx + len(sep)
        pieces.append((pos, piece_end))
        pos = piece_end
    if len(pieces) == 1:  # this separator doesn't occur; try a finer one
        return _split_atoms(text, start, end, rest, size)
    atoms: list[tuple[int, int]] = []
    for s, e in pieces:
        atoms.extend([(s, e)] if e - s <= size else _split_atoms(text, s, e, rest, size))
    return atoms


def chunk_text(text: str, size: int, overlap: int) -> list[RawChunk]:
    if size <= 0:
        raise ValueError("chunk size must be positive")
    if overlap >= size:
        raise ValueError("overlap must be smaller than chunk size")
    if not text.strip():
        return []
    atoms = _split_atoms(text, 0, len(text), SEPARATORS, size)
    spans: list[tuple[int, int]] = []
    i = 0
    while i < len(atoms):
        j = i
        start, end = atoms[i]
        while j + 1 < len(atoms) and atoms[j + 1][1] - start <= size:
            j += 1
            end = atoms[j][1]
        spans.append((start, end))
        if j + 1 >= len(atoms):
            break
        k = j + 1  # next chunk begins at atom k, re-including trailing atoms as overlap
        while k - 1 > i and end - atoms[k - 1][0] <= overlap:
            k -= 1
        # The overlap is only useful if the next *new* atom still fits after it. Otherwise we would
        # emit a chunk made purely of already-seen text (a shrinking "staircase" of near-duplicates).
        while k <= j and atoms[j + 1][1] - atoms[k][0] > size:
            k += 1
        i = k  # k > i always and every chunk now contains atom j+1, so we always make progress
    chunks: list[RawChunk] = []
    for s, e in spans:
        piece = text[s:e]
        lead = len(piece) - len(piece.lstrip())
        stripped = piece.strip()
        if stripped:
            chunks.append(RawChunk(stripped, s + lead, s + lead + len(stripped)))
    return chunks


def chunk_pages(pages: list[str], size: int, overlap: int, is_paged: bool) -> list[PageChunk]:
    """Join pages, chunk once (so chunks may span a page break), then map offsets to pages."""
    joined = "\n\n".join(pages)
    page_starts: list[int] = []
    cursor = 0
    for page in pages:
        page_starts.append(cursor)
        cursor += len(page) + 2  # the "\n\n" joiner
    result: list[PageChunk] = []
    for raw in chunk_text(joined, size, overlap):
        if is_paged:
            ps = bisect_right(page_starts, raw.start) - 1
            pe = bisect_right(page_starts, max(raw.end - 1, raw.start)) - 1
            result.append(PageChunk(raw.text, ps + 1, pe + 1))
        else:
            result.append(PageChunk(raw.text, None, None))
    return result
