import pytest

from app.rag.grounding import unsupported_numbers as un
from tests.conftest import REFUND_Q


def test_numbers_present_in_sources_are_fine_and_invented_ones_are_flagged():
    ctx = ["Refunds are processed within 5 to 7 business days. Express shipping costs 15 dollars."]
    assert un("Refunds take 5 to 7 business days [1].", ctx) == []
    assert un("Refunds take 10 business days [1].", ctx) == ["10"]
    assert un("Express costs 15 dollars, standard costs 6.95.", ctx) == ["6.95"]


def test_number_words_match_digits_in_either_direction():
    assert un("It takes 5 days.", ["Delivery takes five days."]) == []
    assert un("It takes five days.", ["Delivery takes 5 days."]) == []
    assert un("It takes twenty days.", ["Delivery takes 5 days."]) == ["20"]


def test_thousands_separators_and_decimals_are_normalised():
    assert un("The fly is rated 1,500 mm.", ["waterproofing rated to 1500 millimeters"]) == []
    assert un("Weight is 4.2 pounds.", ["Packed weight is 4.2 pounds"]) == []
    assert un("Weight is 4.3 pounds.", ["Packed weight is 4.2 pounds"]) == ["4.3"]


def test_citation_markers_and_list_numbering_are_not_counted_as_claims():
    answer = "Steps:\n1. Open Orders [1]\n2. Press Start a return [1, 2]\n3) Print the label [3]"
    assert un(answer, ["Open Orders, press Start a return, print the label."]) == []


def test_numbers_that_come_from_the_customers_own_question_are_allowed():
    assert un("No: the window is 45 days, so day 60 is too late.", ["You can return items within 45 days."]) == ["60"]
    assert un("No: the window is 45 days, so day 60 is too late.", ["You can return items within 45 days.", "can I return after 60 days?"]) == []


def test_each_flagged_number_is_reported_once_in_order_of_appearance():
    assert un("It costs 99, then 12, then 99 again.", ["nothing numeric here"]) == ["99", "12"]


def test_no_numbers_no_flags():
    assert un("Use the Orders page.", ["anything"]) == []


# ---- end to end through the pipeline ----
def chat(c, q="How many business days until refunds are processed to my original payment method?"):
    return c.post("/api/chat", json={"message": q}).json()


def test_pipeline_flags_invented_figures_and_persists_the_flag(loaded, llm):
    llm.answer = "Refunds take 99 business days [1]."
    body = chat(loaded)
    assert body["unsupported_numbers"] == ["99"]
    detail = loaded.get(f"/api/conversations/{body['conversation_id']}").json()
    assert detail["messages"][-1]["grounding_flags"] == {"unsupported_numbers": ["99"]}
    stats = loaded.get("/api/admin/stats", headers=__import__("tests.conftest", fromlist=["ADMIN"]).ADMIN).json()
    assert stats["answers"]["flagged_numbers"] == 1


def test_pipeline_does_not_flag_correct_figures(loaded, llm):
    llm.answer = "Refunds are processed within 5 to 7 business days [1]."
    body = chat(loaded)
    assert body["unsupported_numbers"] == []
    assert loaded.get(f"/api/conversations/{body['conversation_id']}").json()["messages"][-1]["grounding_flags"] is None


def test_flag_survives_a_cache_hit(loaded, llm):
    llm.answer = "Refunds take 99 business days [1]."
    first, second = chat(loaded), chat(loaded)
    assert second["cached"] is True and second["unsupported_numbers"] == first["unsupported_numbers"] == ["99"]


def test_done_event_reports_stage_timings(loaded):
    from tests.conftest import parse_sse
    events = parse_sse(loaded.post("/api/chat/stream", json={"message": REFUND_Q}).text)
    timings = events[-1][1]["timings"]
    assert {"rewrite_ms", "retrieval_ms", "first_token_ms", "generation_ms"} <= set(timings)
    assert all(isinstance(v, int) and v >= 0 for v in timings.values())
