"""Retrieval over ShelfSense's business-knowledge glossary.

Used for "what does X mean?" questions. TF-IDF is plenty for a curated glossary and runs
anywhere; the interface is the same one a pgvector embedding store would implement when
tenant documents (supplier terms, SOPs) are added.
"""

from __future__ import annotations

from functools import lru_cache

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

KNOWLEDGE = [
    (
        "Safety stock",
        "Safety stock is extra inventory held to protect against uncertain demand and supplier lead times. "
        "ShelfSense computes it as z x sqrt(L x sigma_d^2 + mu_d^2 x sigma_L^2) for the chosen service level.",
    ),
    (
        "Reorder point",
        "The reorder point (ROP) is the inventory position at which to place a new order: expected demand during "
        "the supplier lead time plus safety stock.",
    ),
    ("Inventory position", "Inventory position is stock on hand plus confirmed inbound purchase orders minus committed stock."),
    ("Service level", "The service level is the target probability of not running out during a replenishment cycle. 95% is the default."),
    ("Stock coverage / days of cover", "Days of cover is how many days current stock will last at the recent average daily demand."),
    (
        "Inventory turnover",
        "Inventory turnover is annual cost of goods sold divided by average stock value. Higher means capital is recycled faster.",
    ),
    (
        "Forecast intervals P10 P50 P90",
        "P10 and P90 bound an 80% prediction interval: actual demand should fall between them about 8 times in 10. "
        "P50 is the expected demand used for ordering.",
    ),
    ("WAPE", "WAPE (weighted absolute percentage error) is total absolute forecast error divided by total actual sales. Lower is better."),
    ("MASE", "MASE compares forecast error with a seasonal-naive forecast. Below 1 means the model beats repeating last week's sales."),
    (
        "Stockout risk",
        "Stockout risk is the probability that a product runs out at a branch within 7 days, learned from past stockouts in the ledger.",
    ),
    (
        "Anomaly",
        "An anomaly is sales or stock behaviour far outside the normal seasonal pattern, such as a sudden spike, a demand collapse "
        "or stock written off without matching sales.",
    ),
    (
        "Product segments",
        "Segments group products by measured behaviour: fast movers, consistent sellers, seasonal products, slow movers, "
        "dormant products and volatile products. Each segment suggests a purchasing approach.",
    ),
    (
        "Dead stock / dormant products",
        "Dormant products have had no sales for 90 days or more. They tie up working capital and shelf space.",
    ),
    (
        "Censored demand",
        "When an item is out of stock, zero sales do not mean zero demand. ShelfSense treats those days as censored "
        "and estimates lost demand instead of learning that nobody wanted the product.",
    ),
    (
        "Branch transfers",
        "A transfer moves surplus stock from one branch to another that is short, avoiding a purchase and the supplier lead time.",
    ),
    (
        "Minimum order quantity and pack size",
        "Suggested order quantities are rounded up to the supplier's minimum order quantity and pack size.",
    ),
]


@lru_cache
def _index() -> tuple[TfidfVectorizer, object]:
    vec = TfidfVectorizer(ngram_range=(1, 2), stop_words="english", sublinear_tf=True)
    matrix = vec.fit_transform([f"{t}. {t}. {body}" for t, body in KNOWLEDGE])
    return vec, matrix


def retrieve(query: str, k: int = 2, min_score: float = 0.08) -> list[dict]:
    vec, matrix = _index()
    scores = cosine_similarity(vec.transform([query]), matrix)[0]
    order = scores.argsort()[::-1][:k]
    return [
        {"title": KNOWLEDGE[i][0], "text": KNOWLEDGE[i][1], "score": round(float(scores[i]), 3)} for i in order if scores[i] >= min_score
    ]
