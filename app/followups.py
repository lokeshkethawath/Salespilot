"""Autonomous follow-up engine.

Each cycle:
  1. PLAN   - for every open lead without a scheduled touch, decide: follow up
              (when, channel, angle, context), stop pursuing, escalate, or wait.
              Hard rules run first in code (consent, opt-out, cadence caps);
              the LLM decides only within what the rules allow.
  2. SEND   - deliver due follow-ups (simulated e-mail/SMS outbox), re-checking
              consent at send time, with an AI-personalised message.
"""
import json
from datetime import datetime, timedelta

from . import config, db, llm

CLOSED = ("converted", "opted_out", "lost")

PLANNER_SYSTEM = """You are a sales follow-up strategist for Zoho CRM. Given a lead's CRM record and interaction history, decide the best next action.
Return JSON: {"action": "follow_up" | "stop" | "escalate" | "wait",
 "delay_hours": number (when to make the next touch, 2-168),
 "channel": "email" | "sms",
 "angle": short description of what the message should focus on (address their specific objection or open question),
 "context_to_carry": the 1-2 facts the next message must reference,
 "reason": one sentence explaining the decision}
Guidance: interested-but-undecided leads deserve a helpful nudge within 1-2 days; price objections -> value/ROI or annual-billing angle;
competitor comparison -> a specific differentiator; silent leads after several touches -> stop; anger, complex enterprise deals, or explicit
requests for a person -> escalate; demo booked -> wait."""

WRITER_SYSTEM = """You write short, personal follow-up messages for Aria, Zoho CRM's AI sales advisor.
Rules: reference the specific context given; one clear call to action (reply, book a demo, start the 15-day free trial, or open the chat link);
no invented prices or discounts; friendly, not pushy; e-mail <= 110 words, SMS <= 300 characters. Always include the opt-out line given.
Return JSON: {"subject": "...", "body": "..."}"""


def _parse(ts):
    try:
        return datetime.fromisoformat(ts) if ts else None
    except ValueError:
        return None


def _allowed_channels(lead):
    ch = []
    if lead["consent_email"] and lead.get("email"):
        ch.append("email")
    if lead["consent_sms"] and lead.get("phone"):
        ch.append("sms")
    return ch


def hard_rules(lead, now):
    """Returns (decision, reason) if code rules decide; None if the AI may decide."""
    if lead["opted_out"]:
        return "stop", "Customer opted out"
    if lead["status"] in CLOSED:
        return "stop", f"Lead is {lead['status']}"
    if lead["status"] == "demo_booked":
        return "wait", "Demo booked - specialist owns next step"
    if lead["status"] == "needs_human":
        return "wait", "With a human sales manager"
    if not _allowed_channels(lead):
        return "stop", "No consented channel"
    if lead["followup_count"] >= config.MAX_FOLLOWUPS:
        return "stop_lost", f"No conversion after {config.MAX_FOLLOWUPS} follow-ups"
    last = _parse(lead.get("last_contact_at"))
    if last and (now - last).total_seconds() < config.MIN_HOURS_BETWEEN_TOUCHES * 3600:
        return "wait", "Contacted recently"
    return None


def _history(lead_id, n=12):
    msgs = db.q("SELECT role, content FROM messages WHERE lead_id=? ORDER BY id DESC LIMIT ?", (lead_id, n))
    return "\n".join(f"{'Customer' if m['role'] == 'user' else 'Aria'}: {m['content'][:300]}" for m in reversed(msgs))


def _record(lead, keys=("name", "company", "role", "team_size", "status", "score", "interested_plan", "intent",
                        "sentiment", "objections", "summary", "next_action", "followup_count", "last_contact_at",
                        "last_customer_reply_at", "preferred_channel", "source")):
    return {k: lead.get(k) for k in keys}


def rule_based_plan(lead):
    """Fallback when the AI planner is unavailable."""
    replied = bool(lead.get("last_customer_reply_at"))
    delay = 24 if replied else 48
    return {"action": "follow_up", "delay_hours": delay * (1 + lead["followup_count"]),
            "channel": lead["preferred_channel"] if lead["preferred_channel"] in _allowed_channels(lead) else _allowed_channels(lead)[0],
            "angle": "Check in and offer the free trial or a demo",
            "context_to_carry": lead.get("next_action") or "", "reason": "Rule-based cadence (AI planner unavailable)"}


def plan_lead(lead, now):
    hr = hard_rules(lead, now)
    if hr:
        decision, reason = hr
        if decision == "stop_lost":
            db.update_lead(lead["id"], status="lost", lost_reason=lead.get("lost_reason") or "No response to follow-ups",
                           next_action="Stopped pursuing (cadence exhausted)")
            db.log_event(lead["id"], "followup_stopped", {"reason": reason})
        return {"action": decision, "reason": reason, "by": "rules"}
    try:
        d = llm.complete_json(PLANNER_SYSTEM, json.dumps({"lead": _record(lead), "now": now.isoformat(timespec="minutes"),
                                                            "allowed_channels": _allowed_channels(lead),
                                                            "recent_messages": _history(lead["id"])}, default=str),
                              "followup_plan")
        d["by"] = "ai"
    except (llm.LLMError, ValueError):
        d = rule_based_plan(lead)
        d["by"] = "rules_fallback"
    action = d.get("action")
    if action == "follow_up":
        ch = d.get("channel") if d.get("channel") in _allowed_channels(lead) else _allowed_channels(lead)[0]
        delay = max(2, min(float(d.get("delay_hours") or 24), 168))
        when = now + timedelta(hours=delay)
        if when.hour >= config.QUIET_HOURS[0] or when.hour < config.QUIET_HOURS[1]:  # respect quiet hours
            when = (when + timedelta(days=1 if when.hour >= config.QUIET_HOURS[0] else 0)).replace(hour=10, minute=0)
        db.ex("INSERT INTO followups(lead_id,scheduled_at,channel,reason,context,status,created_by,created_at) VALUES(?,?,?,?,?,?,?,?)",
              (lead["id"], when.isoformat(timespec="minutes"), ch, d.get("reason", ""),
               json.dumps({"angle": d.get("angle"), "carry": d.get("context_to_carry")}), "scheduled", d["by"], db.now_iso()))
        db.update_lead(lead["id"], next_action=f"Follow up by {ch} on {when:%a %d %b %H:%M}: {d.get('angle', '')}")
    elif action == "escalate":
        db.ex("INSERT INTO escalations(lead_id,reason,priority,status,created_at) VALUES(?,?,?,?,?)",
              (lead["id"], f"Follow-up planner: {d.get('reason', '')}", "medium", "open", db.now_iso()))
        db.update_lead(lead["id"], status="needs_human", next_action="Human sales manager to contact")
    elif action == "stop":
        db.update_lead(lead["id"], status="lost", lost_reason=lead.get("lost_reason") or d.get("reason"),
                       next_action="Stopped pursuing")
    db.log_event(lead["id"], "followup_decision", d)
    return d


def write_message(lead, fu):
    ctx = db.jload(fu.get("context"), {}) if (fu.get("context") or "").startswith("{") else {"carry": fu.get("context")}
    optout = ("Reply STOP to opt out." if fu["channel"] == "sms"
              else "Not interested? Reply 'unsubscribe' and we won't contact you again.")
    link = f"{config.PUBLIC_URL}/chat.html?lead={lead['id']}"
    try:
        m = llm.complete_json(WRITER_SYSTEM, json.dumps({
            "channel": fu["channel"], "lead": _record(lead), "angle": ctx.get("angle") or fu.get("reason"),
            "context_to_carry": ctx.get("carry"), "chat_link": link, "opt_out_line": optout,
            "recent_messages": _history(lead["id"], 8)}, default=str), "followup_message")
        subject, body = m.get("subject", "Following up"), m.get("body", "")
        if optout.split(" ")[0] not in body:
            body += "\n\n" + optout
    except (llm.LLMError, ValueError):
        first = (lead.get("name") or "there").split(" ")[0]
        subject = "Quick follow-up on Zoho CRM"
        body = (f"Hi {first}, following up on your interest in Zoho CRM. Happy to answer any questions, set up a 30-minute demo, "
                f"or help you start the free 15-day trial. Continue our chat here: {link}\n\n{optout}")
    return subject, body


def send_due(now):
    sent = 0
    for fu in db.q("SELECT * FROM followups WHERE status='scheduled' AND scheduled_at<=? ORDER BY scheduled_at", (now.isoformat(),)):
        lead = db.get_lead(fu["lead_id"])
        # Re-check consent at send time (customer may have opted out since scheduling).
        if lead["opted_out"] or fu["channel"] not in _allowed_channels(lead) + ["phone"] or lead["status"] in CLOSED:
            db.ex("UPDATE followups SET status='skipped', reason=reason || ' | skipped: no consent/closed' WHERE id=?", (fu["id"],))
            continue
        if fu["channel"] == "phone":  # phone callbacks go to a human queue
            db.ex("INSERT INTO escalations(lead_id,reason,priority,status,created_at) VALUES(?,?,?,?,?)",
                  (lead["id"], f"Scheduled phone callback: {fu['reason']}", "high", "open", db.now_iso()))
            db.ex("UPDATE followups SET status='sent', sent_at=?, message='Routed to human callback queue' WHERE id=?",
                  (db.now_iso(), fu["id"]))
            continue
        subject, body = write_message(lead, fu)
        to = lead["email"] if fu["channel"] == "email" else lead.get("phone")
        db.ex("INSERT INTO outbox(lead_id,channel,to_addr,subject,body,created_at) VALUES(?,?,?,?,?,?)",
              (lead["id"], fu["channel"], to, subject, body, db.now_iso()))
        db.ex("UPDATE followups SET status='sent', sent_at=?, message=? WHERE id=?", (db.now_iso(), body, fu["id"]))
        db.update_lead(lead["id"], followup_count=lead["followup_count"] + 1, last_contact_at=db.now_iso())
        db.log_event(lead["id"], "followup_sent", {"channel": fu["channel"], "subject": subject})
        sent += 1
    return sent


def run_cycle(limit=25):
    now = db.now()
    sent = send_due(now)
    planned = []
    leads = db.q("""SELECT * FROM leads WHERE is_seed=0 AND status NOT IN ('converted','opted_out','lost')
                    AND id NOT IN (SELECT lead_id FROM followups WHERE status='scheduled')
                    ORDER BY score DESC LIMIT ?""", (limit,))
    for lead in leads:
        # Leads still mid-conversation are left alone for 30 minutes.
        lr = _parse(lead.get("last_customer_reply_at"))
        if lr and (now - lr).total_seconds() < 1800:
            continue
        # Re-plan a lead at most every 6 hours (unless something changed since).
        last_dec = db.q1("SELECT created_at FROM events WHERE lead_id=? AND type='followup_decision' ORDER BY id DESC LIMIT 1",
                         (lead["id"],))
        if last_dec and (now - _parse(last_dec["created_at"])).total_seconds() < 6 * 3600 \
                and (lead.get("updated_at") or "") <= last_dec["created_at"]:
            continue
        d = plan_lead(lead, now)
        planned.append({"lead_id": lead["id"], "name": lead["name"], **{k: d.get(k) for k in ("action", "reason", "by", "channel", "delay_hours")}})
    db.log_event(None, "followup_cycle", {"sent": sent, "planned": len(planned)})
    return {"sent": sent, "decisions": planned}
