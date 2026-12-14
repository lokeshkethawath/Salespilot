"""Product catalogue + knowledge retrieval.

Retrieval is lexical TF-IDF over ~30 chunks. For a knowledge base this small,
embeddings add cost, latency and a network dependency without measurable
accuracy gain (see docs/MODEL_SELECTION.md). The catalogue is re-read from disk
on every call, so pricing changes take effect immediately.
"""
import json
import math
import re
from collections import Counter

from . import config

_STOP = set("a an the and or of to in for on with is are be it this that what which how do does can i we our you your my me".split())


def load_products() -> dict:
    with open(config.PRODUCTS_FILE, encoding="utf-8") as f:
        return json.load(f)


def save_products(data: dict):
    with open(config.PRODUCTS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def get_plan(plan_id: str):
    plan_id = (plan_id or "").strip().lower()
    for p in load_products()["plans"]:
        if p["id"] == plan_id or p["name"].lower() == plan_id:
            return p
    return None


def _tokens(text):
    return [t for t in re.findall(r"[a-z0-9$]+", text.lower()) if t not in _STOP]


def _chunks():
    out = []
    for path in sorted(config.KB_DIR.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        for sec in re.split(r"\n## ", text):
            sec = sec.strip().lstrip("# ")
            if sec and "\n" in sec:
                title, body = sec.split("\n", 1)
                out.append({"title": title.strip(), "text": body.strip()})
    prod = load_products()
    for p in prod["plans"]:
        out.append({
            "title": f"{p['name']} plan",
            "text": (f"{p['name']}: ${p['price_annual']}/user/month billed annually, ${p['price_monthly']}/user/month billed monthly. "
                     f"Best for: {p['best_for']} Features: {', '.join(p['key_features'])}. Limits: {', '.join(p['limits']) or 'none'}."),
        })
    for c in prod["competitors"]:
        out.append({
            "title": f"Competitor: {c['name']}",
            "text": f"{c['name']} list prices: {c['list_prices']}. Where they win: {c['where_they_win']} Where Zoho CRM wins: {c['where_we_win']}",
        })
    d = prod["discount_policy"]
    out.append({"title": "Discount policy", "text": f"{d['agent_discount_conditions']} {d['above_limit']} Standing offers: {' '.join(d['standing_offers'])}"})
    return out


def search(query: str, k: int = 4):
    chunks = _chunks()
    docs = [_tokens(c["title"] + " " + c["text"]) for c in chunks]
    n = len(docs)
    df = Counter(t for d in docs for t in set(d))
    qt = _tokens(query)
    scored = []
    for c, d in zip(chunks, docs):
        tf = Counter(d)
        title_toks = set(_tokens(c["title"]))
        s = 0.0
        for t in qt:
            if t in tf:
                idf = math.log((n + 1) / (df[t] + 0.5))
                s += (1 + math.log(tf[t])) * idf * (2.0 if t in title_toks else 1.0)
        if s > 0:
            scored.append((s, c))
    scored.sort(key=lambda x: -x[0])
    return [c for _, c in scored[:k]]


def allowed_price_points() -> set:
    """Every dollar figure the agent may legitimately quote (used to detect
    hallucinated prices). Includes competitor figures and per-user totals are
    checked separately."""
    prod = load_products()
    pts = set()
    for p in prod["plans"]:
        pts.update({float(p["price_annual"]), float(p["price_monthly"])})
    for c in prod["competitors"]:
        pts.update(float(x) for x in re.findall(r"\$(\d+(?:\.\d+)?)", c["list_prices"]))
    return pts
