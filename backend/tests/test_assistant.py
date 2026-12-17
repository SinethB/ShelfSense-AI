from app.ai.assistant import classify, grounded
from app.ai.retrieval import retrieve


def test_intent_classification():
    assert classify("Which products are likely to run out this week?", False) == "stockout_risks"
    assert classify("What should I reorder?", False) == "reorder_suggestions"
    assert classify("Why is my inventory value increasing?", False) == "inventory_value_change"
    assert classify("Which products are tying up my working capital?", False) == "slow_movers"
    assert classify("Any unusual sales spikes?", False) == "unusual_demand"
    assert classify("Compare my branches", False) == "branch_comparison"
    assert classify("What is safety stock?", False) == "knowledge"
    assert classify("Explain the forecast", True) == "explain_forecast"


def test_grounding_rejects_invented_numbers():
    evidence = '{"sales_value": 1250000.0, "change_pct": 18.2}'
    template = "Sales 1,250,000 (+18.2%)"
    assert grounded("Sales were LKR 1,250,000, up 18% on last month.", evidence, template)
    assert not grounded("Sales were LKR 1,250,000 and you will sell 4,321 units next month.", evidence, template)


def test_retrieval_finds_glossary_entries():
    assert retrieve("what is safety stock")[0]["title"] == "Safety stock"
    assert retrieve("how is the reorder point calculated")[0]["title"] == "Reorder point"
