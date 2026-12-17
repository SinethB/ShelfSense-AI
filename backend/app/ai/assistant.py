"""AI business advisor.

Flow: question -> intent classifier -> approved analytical tool(s) -> evidence -> answer.

* The intent classifier is deterministic and auditable (weighted keyword patterns).
* Answers are written by an LLM *only* when one is configured; the model receives the
  evidence JSON and strict instructions, and its output is then checked: every number in
  the answer must appear in the evidence. If the check fails (or no LLM is configured),
  a deterministic template answer is used instead. Figures are therefore never invented.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass

import httpx
from sqlalchemy.orm import Session

from app.ai import tools
from app.ai.retrieval import retrieve
from app.core.config import get_settings
from app.core.logging import get_logger

log = get_logger(__name__)

INTENTS: dict[str, list[tuple[str, float]]] = {
    "inventory_value_change": [(r"inventory value|stock value|capital|tied up|increas|why .*inventory", 2), (r"inventory|stock", 0.5)],
    "stockout_risks": [(r"run out|stock ?out|out of stock|shortage|likely to (run|finish)", 3), (r"risk", 1)],
    "reorder_suggestions": [(r"reorder|re-order|what should i (order|buy)|purchase|replenish|order", 2.5)],
    "slow_movers": [(r"slow|dead stock|dormant|not selling|liquidat|working capital", 2.5)],
    "unusual_demand": [(r"unusual|anomal|spike|strange|sudden|odd|unexpected|shrink|missing stock", 3)],
    "sales_summary": [(r"sales|revenue|perform|how (are|is) (we|business)|turnover", 2)],
    "branch_comparison": [(r"branch|outlet|store|compare|location", 2.5)],
    "explain_forecast": [(r"forecast|predict|demand for|expected demand|why .*(forecast|demand)", 2)],
    "segment_overview": [(r"segment|cluster|categor(y|ies) of products|product behaviou?r", 3)],
    "weekly_summary": [(r"weekly|summary|summari[sz]e|overview|brief|report", 2.5)],
    "knowledge": [(r"what (is|does|are)|meaning|define|explain (what|the term)|how do you calculate", 2.5)],
}
SUGGESTIONS = [
    "Which products are likely to run out this week?",
    "What should I reorder?",
    "Why is my inventory value increasing?",
    "Which products are tying up my working capital?",
    "Give me this week's business summary",
    "Compare my branches",
]


@dataclass
class AssistantAnswer:
    intent: str
    answer: str
    evidence: list[dict]
    generated_by: str
    suggestions: list[str]


def classify(question: str, has_sku: bool) -> str:
    q = question.lower()
    scores = {k: sum(w for pat, w in pats if re.search(pat, q)) for k, pats in INTENTS.items()}
    if has_sku:
        scores["explain_forecast"] += 2
    best = max(scores, key=scores.get)  # type: ignore[arg-type]
    return best if scores[best] > 0 else "weekly_summary"


def gather(db: Session, bid: uuid.UUID, intent: str, question: str, sku: str | None) -> list[tools.Evidence]:
    if intent == "inventory_value_change":
        return [tools.inventory_value_change(db, bid), tools.slow_movers(db, bid, 5)]
    if intent == "stockout_risks":
        return [tools.stockout_risks(db, bid)]
    if intent == "reorder_suggestions":
        return [tools.reorder_suggestions(db, bid)]
    if intent == "slow_movers":
        return [tools.slow_movers(db, bid)]
    if intent == "unusual_demand":
        return [tools.unusual_demand(db, bid)]
    if intent == "sales_summary":
        days = 7 if "week" in question.lower() else 30
        return [tools.sales_summary(db, bid, days)]
    if intent == "branch_comparison":
        return [tools.branch_comparison(db, bid)]
    if intent == "explain_forecast" and sku:
        return [tools.explain_forecast(db, bid, sku)]
    if intent == "segment_overview":
        return [tools.segment_overview(db, bid)]
    if intent == "knowledge":
        docs = retrieve(question)
        return [tools.Evidence("knowledge", d["title"], "n/a", "glossary", {}, [{"text": d["text"]}]) for d in docs]
    return tools.weekly_summary(db, bid)


# ------------------------------------------------------------------------------------------
# Deterministic answers
# ------------------------------------------------------------------------------------------
def _money(v: float | None, cur: str) -> str:
    return "n/a" if v is None else f"{cur} {v:,.0f}"


def _pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v:+.1f}%"


def template_answer(evs: list[tools.Evidence], cur: str) -> str:
    parts: list[str] = []
    for e in evs:
        f, rows = e.figures, e.rows
        if e.tool == "sales_summary":
            parts.append(
                f"**Sales ({e.period}):** {_money(f['sales_value'], cur)} from {f['invoices']:,} invoices, "
                f"{_pct(f['change_pct'])} versus the previous period ({_money(f['previous_period_sales'], cur)})."
            )
            if rows:
                parts.append("Top categories: " + ", ".join(f"{r['category']} ({_money(r['sales_value'], cur)})" for r in rows[:3]) + ".")
        elif e.tool == "inventory_value_change":
            parts.append(
                f"**Inventory value ({e.period}):** {_money(f['stock_value_now'], cur)} now versus {_money(f['stock_value_before'], cur)} "
                f"({_pct(f['change_pct'])})."
            )
            moves = {r["movement"]: r["value"] for r in rows if "movement" in r}
            if moves:
                parts.append(
                    f"Purchases received added {_money(moves.get('purchase_receipt', 0), cur)} at cost, while sales removed "
                    f"{_money(abs(moves.get('sale', 0)), cur)}."
                )
            cats = [r for r in rows if "category" in r and r["net_value_added"] > 0]
            if cats:
                parts.append(
                    "Stock grew most in " + ", ".join(f"{r['category']} ({_money(r['net_value_added'], cur)})" for r in cats) + "."
                )
            if f.get("slow_or_dormant_skus"):
                parts.append(f"{f['slow_or_dormant_skus']} products are classed as slow or dormant.")
        elif e.tool == "stockout_risks":
            parts.append(
                f"**Stockout risk ({e.period}):** {f['critical']} critical (already out), "
                f"{f['high']} high and {f['medium']} medium-risk items."
            )
            for r in rows[:6]:
                cover = f", ~{r['days_of_cover']} days of cover" if r["days_of_cover"] is not None else ""
                parts.append(f"- {r['sku']} ({r['name']}) at {r['branch']}: {r['probability']:.0%} chance, stock {r['stock']:g}{cover}")
        elif e.tool == "reorder_suggestions":
            parts.append(
                f"**Replenishment:** {f['reorder_count']} reorders pending (est. {_money(f['working_capital_required'], cur)}) "
                f"and {f['transfer_count']} branch transfers."
            )
            for r in rows[:6]:
                if r["type"] == "transfer":
                    parts.append(f"- Transfer {r['quantity']:g} {r['unit']} of {r['sku']} to {r['branch']}")
                else:
                    parts.append(
                        f"- Order {r['quantity']:g} {r['unit']} of {r['sku']} for {r['branch']} "
                        f"by {r['order_by']} ({_money(r['estimated_cost'], cur)})"
                    )
        elif e.tool == "slow_movers":
            parts.append(
                f"**Slow-moving stock:** {_money(f['capital_in_slow_stock'], cur)} of working capital sits in slow or dormant products."
            )
            for r in rows[:6]:
                parts.append(
                    f"- {r['sku']} ({r['segment']}): {_money(r['stock_value'], cur)}, last sale {r['days_since_last_sale']:.0f} days ago"
                )
        elif e.tool == "unusual_demand":
            parts.append(f"**Unusual events:** {f['open_anomalies']} open anomalies.")
            parts.extend(f"- {r['detail']}" for r in rows[:5])
        elif e.tool == "branch_comparison":
            parts.append(f"**Branches ({e.period}):**")
            for r in rows:
                ratio = f", stock = {r['stock_to_monthly_sales']}x monthly sales" if r["stock_to_monthly_sales"] is not None else ""
                parts.append(
                    f"- {r['branch']} {r['name']}: sales {_money(r['sales_value'], cur)}, stock {_money(r['stock_value'], cur)}{ratio}"
                )
        elif e.tool == "explain_forecast":
            if not rows:
                parts.append("No forecast is stored for that product yet. Run the intelligence pipeline first.")
            for r in rows:
                n7 = r.get("next_7_days")
                rng = f" Next 7 days: about {n7[0]:g} units (80% range {n7[1]:g}-{n7[2]:g})." if n7 else ""
                parts.append(f"**{r['sku']} at {r['branch']}:** {r['explanation']}{rng}")
        elif e.tool == "segment_overview":
            parts.append("**Product segments:** " + ", ".join(f"{k}: {v}" for k, v in f.items()) + ".")
        elif e.tool == "knowledge":
            parts.append(f"**{e.title}:** {rows[0]['text']}")
    if not parts:
        parts.append("I couldn't find data for that yet. Import sales and stock data, then run the intelligence pipeline.")
    action = recommended_action(evs)
    if action:
        parts.append(f"\n**Recommended action:** {action}")
    return "\n".join(parts)


def recommended_action(evs: list[tools.Evidence]) -> str | None:
    by = {e.tool: e for e in evs}
    if "stockout_risks" in by and (by["stockout_risks"].figures.get("critical", 0) + by["stockout_risks"].figures.get("high", 0)):
        return "Approve the replenishment suggestions for the high-risk items first; they are sorted by priority."
    if "slow_movers" in by and by["slow_movers"].rows:
        return "Pause re-ordering the listed slow movers and consider promotions or transfers to clear them."
    if "reorder_suggestions" in by and by["reorder_suggestions"].figures.get("reorder_count"):
        return "Review and approve the reorder list; each suggestion shows its reorder point and safety-stock calculation."
    if "unusual_demand" in by and by["unusual_demand"].rows:
        return "Verify the flagged stock write-offs and check whether the demand spikes were one-off bulk orders."
    return None


# ------------------------------------------------------------------------------------------
# Optional LLM phrasing with a grounding check
# ------------------------------------------------------------------------------------------
SYSTEM_PROMPT = (
    "You are ShelfSense, an inventory advisor for a Sri Lankan hardware retailer. Answer ONLY from the JSON evidence. "
    "Never invent or estimate numbers; copy figures exactly as given (you may round money to whole numbers). "
    "State the period and scope. Be concise (under 160 words), use plain business language, and end with one "
    "'Recommended action:' line grounded in the evidence. If the evidence is empty, say what data is missing."
)
_NUM = re.compile(r"(?<![A-Za-z])-?\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> set[float]:
    out = set()
    for m in _NUM.findall(text):
        try:
            out.add(round(abs(float(m.replace(",", ""))), 0))
        except ValueError:
            continue
    return out


def grounded(answer: str, evidence_json: str, template: str) -> bool:
    fractions = {round(float(m) * 100, 0) for m in re.findall(r"(?<![\d.])0\.\d+", evidence_json)}  # 0.82 -> 82%
    allowed = _numbers(evidence_json) | _numbers(template) | fractions | {0.0, 1.0, 7.0, 14.0, 30.0, 80.0, 95.0, 100.0}
    allowed |= {a + d for a in list(allowed) for d in (-1.0, 1.0)}  # tolerate rounding
    return _numbers(answer) <= allowed


def llm_answer(question: str, evs: list[tools.Evidence], template: str) -> str | None:
    s = get_settings()
    if not s.llm_enabled:
        return None
    evidence_json = json.dumps([e.to_dict() for e in evs], default=str)[:12000]
    try:
        resp = httpx.post(
            f"{s.llm_api_base.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {s.llm_api_key}"} if s.llm_api_key else {},
            json={
                "model": s.llm_model,
                "temperature": 0.1,
                "max_tokens": 450,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": f"Question: {question}\n\nEvidence JSON:\n{evidence_json}"},
                ],
            },
            timeout=s.llm_timeout_seconds,
        )
        resp.raise_for_status()
        text = resp.json()["choices"][0]["message"]["content"].strip()
    except Exception as exc:
        log.warning("llm_unavailable", error=type(exc).__name__)
        return None
    if not grounded(text, evidence_json, template):
        log.warning("llm_answer_rejected_ungrounded")
        return None
    return text


def answer(db: Session, bid: uuid.UUID, question: str, currency: str = "LKR") -> AssistantAnswer:
    sku = tools.find_sku(db, bid, question)
    intent = classify(question, sku is not None)
    evs = gather(db, bid, intent, question, sku)
    template = template_answer(evs, currency)
    text = llm_answer(question, evs, template)
    return AssistantAnswer(
        intent=intent,
        answer=text or template,
        evidence=[e.to_dict() for e in evs],
        generated_by="llm" if text else "template",
        suggestions=[q for q in SUGGESTIONS if q.lower() != question.lower()][:4],
    )
