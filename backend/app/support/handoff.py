"""Extractive handoff notes. No provider call or mutation on inbox refresh."""
import re

from app.models import Conversation


def handoff(conv: Conversation) -> tuple[list[str], list[str], str | None]:
    issues, unanswered = [], []
    query = None
    for m in conv.messages:
        if m.role == "agent":
            issues.clear()
            unanswered.clear()
            query = None
        elif m.role == "user" and m.intent not in {"greeting", "thanks", "catalog"}:
            text = m.content.strip()
            if m.intent == "human_request":
                # "Connect me to an agent about my refund" contains a real issue.
                parts = re.split(r"\b(?:about|regarding|concerning)\s+|[.?!:]\s+", text, maxsplit=1, flags=re.I)
                if len(parts) < 2 or not parts[1].strip():
                    continue
                text = parts[1].strip()
            issues.append(text)
            query = text
        elif m.role == "assistant" and m.kind == "rag" and m.question:
            if m.abstained:
                unanswered.append(m.question)
            if m.question == query and m.rewritten_query:
                query = m.rewritten_query

    summary = [f"Customer issue — {issues[0][:180]}" if issues else "No specific question since the last agent reply."]
    if len(issues) > 1:
        summary.append(f"Latest detail — {issues[-1][:180]}")
    summary.append(f"Questions the assistant could not answer — {len(unanswered)}")
    return summary, unanswered, query
