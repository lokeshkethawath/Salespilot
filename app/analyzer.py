"""Turns raw conversations into structured sales data (summary, intent,
sentiment, objections, disposition, lost reason, next action).

Uses the cheap/fast model. If the model is unavailable, a rule-based
classifier keeps the CRM and dashboards working (graceful degradation)."""
import json
import re
import threading

from . import db, llm

_lock = threading.Lock()

OBJECTION_TYPES = ["price", "competitor", "timing", "features", "integration", "migration", "trust_security",
                   "authority", "contract", "other"]
DISPOSITIONS = ["demo_booked", "converted", "interested_followup", "undecided", "not_interested", "opted_out",
                "escalated", "unqualified", "in_progress"]

ANALYST_SYSTEM = f"""You are a sales operations analyst. Read a sales chat transcript between an AI sales advisor (Aria) for Zoho CRM and a prospect, and extract structured data.
Return JSON with exactly these keys:
"summary": 2-3 sentence factual summary incl. needs, team size, plan discussed and outcome,
"intent": one of ["ready_to_buy","evaluating","price_shopping","comparing_competitors","just_browsing","support_request","not_interested","unclear"],
"sentiment": one of ["positive","neutral","negative"],
"objections": list of {{"type": one of {OBJECTION_TYPES}, "detail": short text}},
"competitors_mentioned": list of names,
"interested_plan": one of ["free","standard","professional","enterprise","ultimate", null],
"disposition": one of {DISPOSITIONS},
"lost_reason": short text or null (only if not_interested/unqualified),
"next_action": the single best next step for sales (short),
"data_issues": list of contradictions or missing critical info,
"agent_quality": {{"score": 1-5, "issues": list of short strings describing any mistakes by the AI advisor (wrong facts, pushy, ignored question, missed qualification)}}"""


def transcript(conversation_id):
    msgs = db.q("SELECT role, content FROM messages WHERE conversation_id=? ORDER BY id", (conversation_id,))
    return "\n".join(f"{'Customer' if m['role'] == 'user' else 'Aria'}: {m['content']}" for m in msgs)


def rule_based(text):
    t = text.lower()
    obj = []
    for typ, pat in [("price", r"expensive|too much|budget|cheaper|cost|discount"),
                     ("competitor", r"hubspot|salesforce|pipedrive|freshsales|zendesk"),
                     ("timing", r"not now|next quarter|later|busy|not ready"),
                     ("migration", r"migrat|move our data|import"),
                     ("trust_security", r"secur|gdpr|compliance|privacy"),
                     ("authority", r"my boss|need approval|decision maker|check with")]:
        if re.search(pat, t):
            obj.append({"type": typ, "detail": "keyword match"})
    disp = "in_progress"
    if re.search(r"don't contact|do not contact|stop (messaging|emailing|contacting)|unsubscribe", t):
        disp = "opted_out"
    elif re.search(r"not interested|no thanks", t):
        disp = "not_interested"
    return {"summary": "Automatic summary unavailable (AI analysis failed); rule-based tags applied.",
            "intent": "unclear", "sentiment": "neutral", "objections": obj,
            "competitors_mentioned": [], "interested_plan": None, "disposition": disp,
            "lost_reason": None, "next_action": "Review transcript manually", "data_issues": [],
            "agent_quality": {"score": None, "issues": []}, "_fallback": True}


def analyze(conversation_id):
    conv = db.q1("SELECT * FROM conversations WHERE id=?", (conversation_id,))
    if not conv:
        return None
    text = transcript(conversation_id)
    if "Customer:" not in text:
        return None
    lead = db.get_lead(conv["lead_id"])
    try:
        result = llm.complete_json(ANALYST_SYSTEM, f"Lead status in CRM: {lead['status']}\n\nTranscript:\n{text}",
                                   "analysis")
    except (llm.LLMError, ValueError):
        result = rule_based(text)

    # Ground truth from tools overrides the model's opinion.
    status = lead["status"]
    disp = result.get("disposition") if result.get("disposition") in DISPOSITIONS else "in_progress"
    if status in ("demo_booked", "converted", "opted_out"):
        disp = status
    elif status == "needs_human":
        disp = "escalated"

    # Merge objections across conversations (dedupe by type).
    prev = {o["type"]: o for o in db.jload(lead.get("objections"))}
    for o in result.get("objections") or []:
        if isinstance(o, dict) and o.get("type"):
            prev[o["type"]] = o

    # Each conversation keeps its own summary; the lead summary is the
    # chronological join, so returning customers keep full context.
    db.ex("UPDATE conversations SET summary=? WHERE id=?", (result.get("summary") or "", conversation_id))
    parts = db.q("SELECT started_at, summary FROM conversations WHERE lead_id=? AND summary IS NOT NULL AND summary!='' ORDER BY id",
                 (lead["id"],))
    summary = " | ".join(f"[{p['started_at'][:10]}] {p['summary']}" for p in parts)[-2000:]

    fields = dict(summary=summary, intent=result.get("intent"), sentiment=result.get("sentiment"),
                  disposition=disp, objections=json.dumps(list(prev.values())),
                  next_action=result.get("next_action"))
    if result.get("interested_plan") and not lead.get("interested_plan"):
        fields["interested_plan"] = result["interested_plan"]
    if disp in ("not_interested", "unqualified"):
        fields["lost_reason"] = lead.get("lost_reason") or result.get("lost_reason")
        if status not in ("demo_booked", "converted", "opted_out"):
            fields["status"] = "lost"
    db.update_lead(lead["id"], **fields)
    db.ex("UPDATE conversations SET analyzed_at=? WHERE id=?", (db.now_iso(), conversation_id))

    q = result.get("agent_quality") or {}
    if q.get("issues") and (q.get("score") or 5) <= 3:
        exists = db.q1("SELECT id FROM ai_flags WHERE conversation_id=? AND kind='quality_review'", (conversation_id,))
        detail = f"Score {q.get('score')}/5: " + "; ".join(q["issues"])[:500]
        if exists:
            db.ex("UPDATE ai_flags SET detail=? WHERE id=?", (detail, exists["id"]))
        else:
            db.ex("INSERT INTO ai_flags(lead_id,conversation_id,kind,detail,status,created_at) VALUES(?,?,?,?,?,?)",
                  (lead["id"], conversation_id, "quality_review", detail, "open", db.now_iso()))
    return result


def safe_analyze(conversation_id):
    try:
        with _lock:
            analyze(conversation_id)
    except Exception as e:  # never crash the background thread
        db.log_event(None, "analysis_error", {"conversation_id": conversation_id, "error": str(e)})
