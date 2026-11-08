import pytest

from app.rag.embeddings import HashEmbedder
from app.support.frustration import frustration_score
from app.support.intents import IntentClassifier


@pytest.fixture(scope="module")
def classifier():
    return IntentClassifier(HashEmbedder(), 0.72)


@pytest.mark.parametrize("text,intent", [
    ("hi", "greeting"), ("Hello there!", "greeting"), ("good morning", "greeting"), ("hey team", "greeting"),
    ("thanks", "thanks"), ("Thank you so much!", "thanks"), ("ok thanks", "thanks"), ("that helps", "thanks"),
    ("I want to talk to a human", "human_request"), ("get me a live agent", "human_request"),
    ("please connect me to a real person", "human_request"), ("Can I speak to someone about my refund", "human_request"),
    ("I need a manager", "human_request"), ("agent", "human_request"),
    # must NOT be hijacked by the social / escalation rules:
    ("hi, how do I reset my password?", "question"), ("thanks but that doesn't answer my question", "question"),
    ("what are customer service hours?", "question"), ("How do refunds work?", "question"),
    ("does the agent app support dark mode", "question"), ("hello", "greeting"),
])
def test_intent_rules(classifier, text, intent):
    assert classifier.classify(text).intent == intent


def test_long_message_starting_with_greeting_is_a_question(classifier):
    assert classifier.classify("hello I have a long question about how returns work for tents").intent == "question"


def test_embedding_similarity_backs_up_the_rules():
    # No rule matches this, but it is (nearly) an example sentence, so similarity catches it.
    c = IntentClassifier(HashEmbedder(), 0.72)
    r = c.classify("is there someone I can talk to about my problem please")
    assert r.intent == "human_request" and r.method in ("rule", "embedding")
    assert IntentClassifier(HashEmbedder(), 0.99).classify("someone I could talk to regarding trouble").intent == "question"


@pytest.mark.parametrize("text,low,high", [
    ("How long do refunds take?", 0.0, 0.0),
    ("this is useless!!!", 0.6, 1.0),
    ("YOU ARE THE WORST BOT EVER", 0.6, 1.0),
    ("I'm so frustrated with this", 0.6, 1.0),
    ("still not working, you don't understand", 0.3, 0.59),
    ("thanks, that was helpful", 0.0, 0.0),
])
def test_frustration_score_ranges(text, low, high):
    assert low <= frustration_score(text) <= high


def test_frustration_is_capped_and_deterministic():
    nasty = "THIS IS USELESS!!! WORST SCAM EVER, still not working, wrong answer???"
    assert frustration_score(nasty) == 1.0 == frustration_score(nasty)
