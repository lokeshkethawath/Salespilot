"""Tools the sales agent can call. Business rules (discount limits, opt-out,
status transitions, lead scoring) are enforced HERE in code, not left to the
model, so a model mistake cannot break policy."""
import json
from datetime import datetime, timedelta

from . import db, knowledge

AUTHORITY_WORDS = ("founder", "ceo", "owner", "head", "director", "vp", "vice president", "manager",
                   "cto", "coo", "cro", "partner", "president", "lead")
URGENT_WORDS = ("now", "asap", "immediately", "this week", "this month", "next week", "2 weeks",
                "two weeks", "30 days", "urgent", "soon")
STATUS_RANK = {"new": 0, "engaged": 1, "needs_human": 1, "qualified": 2, "lost": 2,
               "demo_booked": 3, "converted": 4, "opted_out": 5}


def _obj(props, required=()):
    return {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}


TOOLS = [
    {
        "name": "search_knowledge",
        "description": "Search the product knowledge base (features, trial, migration, integrations, security, support, competitor comparisons, discount policy). Use before answering any factual product question.",
        "input_schema": _obj({"query": {"type": "string"}}, ["query"]),
    },
    {
        "name": "get_pricing",
        "description": "Get exact current prices. With plan_id and users, returns the computed monthly and yearly total. Without arguments, lists all plans. Never quote a price that did not come from this tool.",
        "input_schema": _obj({
            "plan_id": {"type": "string", "enum": ["free", "standard", "professional", "enterprise", "ultimate"]},
            "users": {"type": "integer", "minimum": 1},
            "billing": {"type": "string", "enum": ["annual", "monthly"]},
        }),
    },
    {
        "name": "update_lead_profile",
        "description": "Record what you learned about the prospect (only fields you actually learned). Returns the lead score and which qualification facts are still missing. Use data_issue to record contradictory or doubtful information.",
        "input_schema": _obj({
            "name": {"type": "string"}, "company": {"type": "string"}, "role": {"type": "string"},
            "industry": {"type": "string"}, "team_size": {"type": "integer"},
            "current_tool": {"type": "string"}, "budget": {"type": "string"},
            "timeline": {"type": "string"}, "needs": {"type": "string"},
            "interested_plan": {"type": "string", "enum": ["free", "standard", "professional", "enterprise", "ultimate"]},
            "data_issue": {"type": "string", "description": "Describe a contradiction or unclear info, e.g. 'said 5 users, later 50'"},
        }),
    },
    {
        "name": "request_discount",
        "description": "Check whether a discount can be given. The policy is enforced by this tool. Only tell the customer about a discount if this tool returns approved=true.",
        "input_schema": _obj({
            "percent": {"type": "number"}, "billing": {"type": "string", "enum": ["annual", "monthly"]},
            "users": {"type": "integer"}, "reason": {"type": "string"},
        }, ["percent", "billing", "users", "reason"]),
    },
    {
        "name": "get_demo_slots",
        "description": "List the next available 30-minute demo slots with a product specialist.",
        "input_schema": _obj({}),
    },
    {
        "name": "book_demo",
        "description": "Book a demo in one of the slots from get_demo_slots, after the customer has agreed to a specific slot.",
        "input_schema": _obj({"slot": {"type": "string", "description": "ISO datetime from get_demo_slots"},
                              "notes": {"type": "string", "description": "What the specialist should focus on"}}, ["slot"]),
    },
    {
        "name": "start_signup",
        "description": "Create a free-trial or purchase sign-up link once the customer agrees to start.",
        "input_schema": _obj({
            "plan_id": {"type": "string", "enum": ["free", "standard", "professional", "enterprise", "ultimate"]},
            "users": {"type": "integer", "minimum": 1},
            "billing": {"type": "string", "enum": ["annual", "monthly"]},
            "type": {"type": "string", "enum": ["trial", "purchase"]},
        }, ["plan_id", "users", "type"]),
    },
    {
        "name": "schedule_callback",
        "description": "Schedule a follow-up at a time the customer asked for (or agreed to).",
        "input_schema": _obj({
            "when": {"type": "string", "description": "ISO datetime"},
            "channel": {"type": "string", "enum": ["email", "sms", "phone"]},
            "reason": {"type": "string"},
        }, ["when", "channel", "reason"]),
    },
    {
        "name": "escalate_to_human",
        "description": "Hand the lead to a human sales manager (angry customer, request for a human, legal/security/contract questions you cannot answer from the knowledge base, non-profit pricing, discount above your limit, deals over 50 users).",
        "input_schema": _obj({"reason": {"type": "string"},
                              "priority": {"type": "string", "enum": ["low", "medium", "high"]}}, ["reason", "priority"]),
    },
    {
        "name": "set_communication_preferences",
        "description": "Record opt-out or channel preference. Call immediately with opt_out=true if the customer asks not to be contacted again.",
        "input_schema": _obj({
            "opt_out": {"type": "boolean"},
            "preferred_channel": {"type": "string", "enum": ["email", "sms", "phone"]},
            "reason": {"type": "string"},
        }),
    },
    {
        "name": "mark_not_interested",
        "description": "Record that the prospect has clearly decided not to buy, with the reason.",
        "input_schema": _obj({"reason": {"type": "string"}}, ["reason"]),
    },
]


def compute_score(lead) -> int:
    s = 0
    if lead.get("needs"):
        s += 20
    ts = lead.get("team_size")
    if ts:
        s += 15 + (10 if ts >= 5 else 0)
    if lead.get("budget"):
        s += 15
    role = (lead.get("role") or "").lower()
    if role:
        s += 5 + (10 if any(w in role for w in AUTHORITY_WORDS) else 0)
    tl = (lead.get("timeline") or "").lower()
    if tl:
        s += 5 + (10 if any(w in tl for w in URGENT_WORDS) else 0)
    if lead.get("interested_plan"):
        s += 5
    return min(s, 100)


def _set_status(lead_id, new_status):
    lead = db.get_lead(lead_id)
    cur = lead["status"] or "new"
    if cur == "opted_out" and new_status != "opted_out":
        return cur
    if STATUS_RANK.get(new_status, 0) >= STATUS_RANK.get(cur, 0) or cur in ("lost", "needs_human"):
        db.update_lead(lead_id, status=new_status)
        return new_status
    return cur


def _missing(lead):
    labels = {"needs": "need/pain point", "team_size": "team size", "budget": "budget",
              "role": "role/decision authority", "timeline": "timeline", "current_tool": "current tool"}
    return [v for k, v in labels.items() if not lead.get(k)]


def demo_slots(n=6):
    prod = knowledge.load_products()
    hours = prod["demo"]["slot_hours"]
    booked = {json.loads(e["payload"]).get("slot") for e in db.q("SELECT payload FROM events WHERE type='demo_booked'")}
    t = db.now()
    out = []
    day = t.replace(minute=0, second=0, microsecond=0)
    for d in range(0, 10):
        date = day + timedelta(days=d)
        if date.weekday() >= 5:
            continue
        for h in hours:
            slot = date.replace(hour=h)
            if slot > t + timedelta(hours=2) and slot.isoformat() not in booked:
                out.append(slot.isoformat(timespec="minutes"))
            if len(out) >= n:
                return out
    return out


def cancel_pending_followups(lead_id, why):
    db.ex("UPDATE followups SET status='cancelled', reason=reason || ' | cancelled: ' || ? WHERE lead_id=? AND status='scheduled'",
          (why, lead_id))


def execute(name, args, ctx):
    """Run a tool. ctx = {"lead_id":..., "conversation_id":...}. Returns (text, is_error)."""
    lead_id = ctx["lead_id"]
    conv_id = ctx.get("conversation_id")
    try:
        fn = globals().get(f"_t_{name}")
        if not fn:
            return f"Unknown tool {name}", True
        result = fn(lead_id, conv_id, args or {})
        db.log_event(lead_id, f"tool:{name}", {"args": args, "result": result}, conv_id)
        return json.dumps(result, default=str), False
    except Exception as e:  # tool failures are reported to the model, not crashed
        db.log_event(lead_id, "tool_error", {"tool": name, "error": str(e)}, conv_id)
        return f"Tool error: {e}. Tell the customer you'll confirm this shortly, or escalate.", True


# ---------------------------------------------------------------- implementations

def _t_search_knowledge(lead_id, conv_id, a):
    hits = knowledge.search(a.get("query", ""))
    if not hits:
        return {"results": [], "note": "Nothing found. Do not guess; offer to check with a specialist."}
    return {"results": hits}


def _t_get_pricing(lead_id, conv_id, a):
    prod = knowledge.load_products()
    if not a.get("plan_id"):
        return {"currency": prod["currency"], "note": prod["pricing_note"],
                "plans": [{"id": p["id"], "name": p["name"], "per_user_month_annual": p["price_annual"],
                           "per_user_month_monthly": p["price_monthly"], "max_users": p["max_users"],
                           "best_for": p["best_for"]} for p in prod["plans"]],
                "trial": prod["trial"]}
    p = knowledge.get_plan(a["plan_id"])
    if not p:
        return {"error": "unknown plan"}
    users = int(a.get("users") or 1)
    billing = a.get("billing") or "annual"
    if p["max_users"] and users > p["max_users"]:
        return {"error": f"{p['name']} supports max {p['max_users']} users"}
    per = p["price_annual"] if billing == "annual" else p["price_monthly"]
    out = {"plan": p["name"], "users": users, "billing": billing, "per_user_per_month": per,
           "total_per_month": per * users, "total_per_year": per * users * 12,
           "features": p["key_features"], "limits": p["limits"]}
    if billing == "monthly" and p["price_monthly"]:
        out["annual_saving_per_year"] = (p["price_monthly"] - p["price_annual"]) * users * 12
    return out


def _t_update_lead_profile(lead_id, conv_id, a):
    fields = {k: v for k, v in a.items() if k != "data_issue" and v not in (None, "")}
    lead = db.get_lead(lead_id)
    issues = db.jload(lead.get("data_issues"))
    # Detect contradictions in code too (e.g. team size changed a lot).
    if "team_size" in fields and lead.get("team_size") and lead["team_size"] != fields["team_size"]:
        old, new = lead["team_size"], fields["team_size"]
        if max(old, new) >= 2 * min(old, new):
            issues.append(f"Team size changed from {old} to {new} - confirm with customer")
    if a.get("data_issue"):
        issues.append(a["data_issue"])
    if issues != db.jload(lead.get("data_issues")):
        fields["data_issues"] = json.dumps(issues[-10:])
    if fields:
        db.update_lead(lead_id, **fields)
    lead = db.get_lead(lead_id)
    score = compute_score(lead)
    db.update_lead(lead_id, score=score)
    status = lead["status"]
    if score >= 60 and lead.get("needs") and lead.get("team_size"):
        status = _set_status(lead_id, "qualified")
    elif status == "new":
        status = _set_status(lead_id, "engaged")
    return {"saved": list(fields.keys()), "lead_score": score, "status": status,
            "still_missing": _missing(lead), "open_data_issues": issues[-3:]}


def _t_request_discount(lead_id, conv_id, a):
    pol = knowledge.load_products()["discount_policy"]
    limit = pol["agent_max_discount_pct"]
    pct = float(a.get("percent", 0))
    users = int(a.get("users") or 0)
    annual = a.get("billing") == "annual"
    if pct <= limit and annual and users >= 5:
        db.log_event(lead_id, "discount_approved", {"percent": pct, "users": users}, conv_id)
        return {"approved": True, "percent": pct,
                "message": f"Approved: {pct:g}% off annual billing for {users} users. You may confirm this."}
    db.ex("INSERT INTO escalations(lead_id,reason,priority,status,created_at) VALUES(?,?,?,?,?)",
          (lead_id, f"Discount request {pct:g}% ({a.get('billing')}, {users} users): {a.get('reason', '')}",
           "medium", "open", db.now_iso()))
    db.log_event(lead_id, "discount_escalated", {"percent": pct, "users": users}, conv_id)
    best = limit if (annual and users >= 5) else 0
    return {"approved": False,
            "max_you_can_offer_now": best,
            "message": ("Not approved. Do NOT promise this discount. Tell the customer a sales manager will review the "
                        "request within 1 business day. Meanwhile you may point out standing offers: "
                        + " ".join(pol["standing_offers"])
                        + (f" You may offer up to {limit}% right now if they choose annual billing with 5+ users." if not best else
                           f" You can offer {limit}% immediately as an alternative."))}


def _t_get_demo_slots(lead_id, conv_id, a):
    return {"timezone": "customer local", "slots": demo_slots()}


def _t_book_demo(lead_id, conv_id, a):
    slot = a.get("slot", "")
    try:
        dt = datetime.fromisoformat(slot)
    except ValueError:
        return {"error": "Invalid slot format, use one from get_demo_slots"}
    if slot[:16] not in [s[:16] for s in demo_slots(20)]:
        return {"error": "Slot not available. Call get_demo_slots and offer valid options."}
    db.log_event(lead_id, "demo_booked", {"slot": dt.isoformat(), "notes": a.get("notes", "")}, conv_id)
    _set_status(lead_id, "demo_booked")
    cancel_pending_followups(lead_id, "demo booked")
    lead = db.get_lead(lead_id)
    db.ex("INSERT INTO outbox(lead_id,channel,to_addr,subject,body,created_at) VALUES(?,?,?,?,?,?)",
          (lead_id, "email", lead["email"], "Your Zoho CRM demo is confirmed",
           f"Hi {lead['name'] or ''},\n\nYour 30-minute demo is booked for {dt.strftime('%A %d %b, %H:%M')}.\n"
           f"Focus: {a.get('notes', '')}\n\nSee you then!", db.now_iso()))
    return {"booked": True, "slot": dt.isoformat(), "confirmation_email_sent": True}


def _t_start_signup(lead_id, conv_id, a):
    p = knowledge.get_plan(a.get("plan_id"))
    if not p:
        return {"error": "unknown plan"}
    kind = a.get("type", "trial")
    link = f"https://store.example.com/signup?plan={p['id']}&users={a.get('users', 1)}&billing={a.get('billing', 'annual')}&type={kind}&lead={lead_id}"
    db.log_event(lead_id, "signup_started", {"plan": p["id"], "users": a.get("users"), "type": kind}, conv_id)
    db.update_lead(lead_id, interested_plan=p["id"])
    _set_status(lead_id, "converted")
    cancel_pending_followups(lead_id, "signed up")
    return {"link": link, "plan": p["name"], "type": kind, "note": "Share this link with the customer."}


def _t_schedule_callback(lead_id, conv_id, a):
    lead = db.get_lead(lead_id)
    if lead["opted_out"]:
        return {"error": "Customer has opted out of outbound contact; do not schedule."}
    try:
        when = datetime.fromisoformat(a["when"])
    except (ValueError, KeyError):
        return {"error": "Invalid datetime; ask the customer for a specific day and time."}
    if when < db.now():
        return {"error": f"That time is in the past (now is {db.now_iso()})."}
    db.ex("INSERT INTO followups(lead_id,scheduled_at,channel,reason,context,status,created_by,created_at) VALUES(?,?,?,?,?,?,?,?)",
          (lead_id, when.isoformat(timespec="minutes"), a["channel"], a["reason"], lead.get("summary") or "",
           "scheduled", "agent", db.now_iso()))
    return {"scheduled": True, "when": when.isoformat(timespec="minutes"), "channel": a["channel"]}


def _t_escalate_to_human(lead_id, conv_id, a):
    db.ex("INSERT INTO escalations(lead_id,reason,priority,status,created_at) VALUES(?,?,?,?,?)",
          (lead_id, a.get("reason", ""), a.get("priority", "medium"), "open", db.now_iso()))
    lead = db.get_lead(lead_id)
    if lead["status"] not in ("demo_booked", "converted", "opted_out"):
        db.update_lead(lead_id, status="needs_human")
    return {"escalated": True, "sla": "A sales manager will contact the customer within 1 business day (high priority: 2 hours)."}


def _t_set_communication_preferences(lead_id, conv_id, a):
    if a.get("opt_out"):
        db.update_lead(lead_id, opted_out=1, consent_email=0, consent_sms=0, status="opted_out",
                       next_action="Do not contact (customer opted out)")
        cancel_pending_followups(lead_id, "opt-out")
        db.log_event(lead_id, "opted_out", {"reason": a.get("reason", "")}, conv_id)
        return {"opted_out": True, "instruction": "Confirm politely in one or two sentences. Do not pitch further."}
    if a.get("preferred_channel"):
        db.update_lead(lead_id, preferred_channel=a["preferred_channel"])
    return {"saved": True}


def _t_mark_not_interested(lead_id, conv_id, a):
    db.update_lead(lead_id, lost_reason=a.get("reason", ""))
    lead = db.get_lead(lead_id)
    if lead["status"] not in ("demo_booked", "converted", "opted_out"):
        db.update_lead(lead_id, status="lost")
    return {"recorded": True}
