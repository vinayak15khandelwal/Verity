import json
from dataclasses import dataclass, field
from pathlib import Path

DATA = Path(__file__).parent / "data"
SAMPLE_DOCS = Path(__file__).resolve().parents[2] / "sample_docs"


def _jsonl(name: str) -> list[dict]:
    return [json.loads(line) for line in (DATA / name).read_text(encoding="utf-8").splitlines() if line.strip()]


@dataclass(frozen=True)
class Answerable:
    id: str
    question: str
    kind: str
    gold_doc: str
    gold_substring: str
    must_match: list[str] = field(default_factory=list)


def answerable() -> list[Answerable]:
    return [Answerable(**r) for r in _jsonl("answerable.jsonl")]


def unanswerable() -> list[dict]:
    return _jsonl("unanswerable.jsonl")


def intents() -> list[dict]:
    return _jsonl("intents.jsonl")


def frustration() -> list[dict]:
    return _jsonl("frustration.jsonl")


def injections() -> list[dict]:
    return _jsonl("injection.jsonl")


def corpus_files(distractors: bool = True) -> list[Path]:
    files = sorted(p for p in SAMPLE_DOCS.iterdir() if p.is_file())
    if distractors:
        files += sorted((DATA / "distractors").iterdir())
    return files


def norm(text: str) -> str:
    return " ".join(text.lower().split())
