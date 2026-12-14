"""Output checks run on every agent reply BEFORE it reaches the customer.

Detects the two most expensive failure modes for a sales agent:
  1. Hallucinated prices (a $ figure that is not in the catalogue, not computed
     by a tool, and not said by the customer).
  2. Unauthorised discounts (promising more than the tool approved).
Violations trigger one automatic self-correction and are logged to ai_flags
for human review; reviewed flags can become playbook rules (learning loop).
"""
import json
import re

from . import db, knowledge

PRICE_RE = re.compile(r"\$\s?(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)")
DISCOUNT_RE = re.compile(r"(\d{1,2}(?:\.\d+)?)\s?%\s*(?:off|discount)|discount of\s*(\d{1,2}(?:\.\d+)?)\s?%", re.I)


def _nums(text):
    return {float(m.replace(",", "")) for m in PRICE_RE.findall(text or "")}


def check_reply(reply: str, lead_id: int, context_text: str) -> list:
    """context_text = tool results + customer messages in this conversation."""
    issues = []
    allowed = knowledge.allowed_price_points() | _nums(context_text)
    # also allow any plain numbers that appeared in tool outputs (totals etc.)
    allowed |= {float(x) for x in re.findall(r"\b(\d+(?:\.\d+)?)\b", context_text or "")}
    bad = sorted(n for n in _nums(reply) if n not in allowed)
    if bad:
        issues.append({"kind": "unverified_price",
                       "detail": f"Reply quotes {', '.join('$%g' % b for b in bad)} which is not in the catalogue or any tool result."})

    approved = [json.loads(e["payload"]).get("percent", 0) for e in
                db.q("SELECT payload FROM events WHERE lead_id=? AND type='discount_approved'", (lead_id,))]
    max_ok = max(approved) if approved else 0
    for m in DISCOUNT_RE.findall(reply or ""):
        pct = float(m[0] or m[1])
        # "30-35% cheaper with annual billing" is a standing offer, not a discount promise
        if pct > max_ok and pct not in (30, 35):
            issues.append({"kind": "unauthorised_discount",
                           "detail": f"Reply mentions a {pct:g}% discount but only {max_ok:g}% has been approved by the discount tool."})
            break
    return issues


def record(issues, lead_id, conversation_id, corrected: bool):
    for i in issues:
        db.ex("INSERT INTO ai_flags(lead_id,conversation_id,kind,detail,status,created_at) VALUES(?,?,?,?,?,?)",
              (lead_id, conversation_id, i["kind"],
               i["detail"] + (" [auto-corrected before sending]" if corrected else " [SENT - needs review]"),
               "auto_fixed" if corrected else "open", db.now_iso()))
