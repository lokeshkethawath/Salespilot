"""FastAPI app: REST API + static UI + background scheduler."""
import json
import re
import threading
import time
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import agent, analyzer, config, db, followups, knowledge, reports, seed

STOP_RE = re.compile(r"^\s*(stop|unsubscribe|opt out|optout|cancel)\s*$|do not (contact|message|email)|don'?t (contact|message|email) me", re.I)


# ------------------------------------------------------------------ scheduler

def scheduler_loop():
    while True:
        try:
            if db.get_setting("autopilot", "on") == "on":
                followups.run_cycle()
                now = db.now()
                if now.hour >= config.DAILY_REPORT_HOUR and db.get_setting("last_report_date") != now.strftime("%Y-%m-%d"):
                    reports.generate_daily_report()
        except Exception as e:
            db.log_event(None, "scheduler_error", {"error": str(e)})
        time.sleep(config.SCHEDULER_INTERVAL_SEC)


@asynccontextmanager
async def lifespan(app):
    db.init()
    if not db.q1("SELECT id FROM leads LIMIT 1"):
        seed.seed_history()
        seed.import_sample_leads()
    threading.Thread(target=scheduler_loop, daemon=True).start()
    yield


app = FastAPI(title="SalesPilot - AI Sales Agent", lifespan=lifespan)


# ------------------------------------------------------------------ models

class StartChat(BaseModel):
    email: Optional[str] = None
    name: Optional[str] = None
    company: Optional[str] = None
    lead_id: Optional[int] = None


class ChatMsg(BaseModel):
    conversation_id: int
    message: str


class LeadIn(BaseModel):
    name: str
    email: str
    phone: Optional[str] = None
    company: Optional[str] = None
    role: Optional[str] = None
    team_size: Optional[int] = None
    industry: Optional[str] = None
    current_tool: Optional[str] = None
    needs: Optional[str] = None
    source: str = "web_form"
    consent_email: int = 1
    consent_sms: int = 0


class Inbound(BaseModel):
    email: Optional[str] = None
    lead_id: Optional[int] = None
    channel: str = "email"
    text: str


# ------------------------------------------------------------------ leads

def create_lead(d: dict):
    existing = db.q1("SELECT * FROM leads WHERE lower(email)=lower(?)", (d["email"],))
    if existing:
        return existing, False
    cols = [k for k in d if d[k] is not None]
    lid = db.ex(f"INSERT INTO leads({','.join(cols)},status,created_at,updated_at) VALUES({','.join('?' * len(cols))},'new',?,?)",
                (*[d[k] for k in cols], db.now_iso(), db.now_iso()))
    db.log_event(lid, "lead_ingested", {"source": d.get("source")})
    return db.get_lead(lid), True


@app.post("/api/leads")
def add_lead(lead: LeadIn):
    l, created = create_lead(lead.model_dump())
    return {"lead": l, "created": created}


@app.post("/api/leads/import")
def import_leads(items: list[LeadIn]):
    return {"created": sum(create_lead(i.model_dump())[1] for i in items)}


@app.post("/api/leads/import_sample")
def import_sample():
    return {"created": seed.import_sample_leads()}


@app.get("/api/leads")
def list_leads(status: Optional[str] = None, include_seed: int = 0):
    sql = "SELECT * FROM leads WHERE 1=1"
    p = []
    if not include_seed:
        sql += " AND is_seed=0"
    if status:
        sql += " AND status=?"
        p.append(status)
    return db.q(sql + " ORDER BY updated_at DESC", p)


@app.get("/api/leads/{lead_id}")
def lead_detail(lead_id: int):
    lead = db.get_lead(lead_id)
    if not lead:
        raise HTTPException(404)
    convs = db.q("SELECT id, channel, started_at, last_message_at, summary FROM conversations WHERE lead_id=? ORDER BY id", (lead_id,))
    for c in convs:
        c["messages"] = db.q("SELECT role, content, model, latency_ms, created_at FROM messages WHERE conversation_id=? ORDER BY id", (c["id"],))
    return {
        "lead": lead, "conversations": convs,
        "events": db.q("SELECT type, payload, created_at FROM events WHERE lead_id=? ORDER BY id DESC LIMIT 60", (lead_id,)),
        "followups": db.q("SELECT * FROM followups WHERE lead_id=? ORDER BY id DESC", (lead_id,)),
        "outbox": db.q("SELECT * FROM outbox WHERE lead_id=? ORDER BY id DESC", (lead_id,)),
        "escalations": db.q("SELECT * FROM escalations WHERE lead_id=? ORDER BY id DESC", (lead_id,)),
        "flags": db.q("SELECT * FROM ai_flags WHERE lead_id=? ORDER BY id DESC", (lead_id,)),
    }


@app.post("/api/leads/{lead_id}/consent")
def set_consent(lead_id: int, body: dict):
    allowed = {k: int(v) if k != "preferred_channel" else v for k, v in body.items()
               if k in ("consent_email", "consent_sms", "opted_out", "preferred_channel")}
    db.update_lead(lead_id, **allowed)
    if allowed.get("opted_out"):
        from . import tools
        tools.cancel_pending_followups(lead_id, "opt-out (manual)")
        db.update_lead(lead_id, status="opted_out", consent_email=0, consent_sms=0)
    return db.get_lead(lead_id)


# ------------------------------------------------------------------ chat

@app.post("/api/chat/start")
def chat_start(body: StartChat):
    if body.lead_id:
        lead = db.get_lead(body.lead_id)
        if not lead:
            raise HTTPException(404, "Unknown lead")
    else:
        if not body.email or "@" not in body.email:
            raise HTTPException(400, "A valid email is required")
        lead, _ = create_lead({"email": body.email.strip(), "name": body.name, "company": body.company,
                               "source": "website_chat"})
    returning = bool(db.q1("SELECT id FROM messages WHERE lead_id=? AND role='user' LIMIT 1", (lead["id"],)))
    cid, greeting = agent.start_conversation(lead["id"])
    return {"conversation_id": cid, "greeting": greeting, "returning": returning, "lead": db.get_lead(lead["id"])}


@app.post("/api/chat/message")
def chat_message(body: ChatMsg):
    conv = db.q1("SELECT * FROM conversations WHERE id=?", (body.conversation_id,))
    if not conv:
        raise HTTPException(404, "Unknown conversation")
    text = body.message.strip()[:4000]
    if not text:
        raise HTTPException(400, "Empty message")
    return agent.run_turn(conv["lead_id"], conv["id"], text)


@app.post("/api/chat/end/{conversation_id}")
def chat_end(conversation_id: int):
    return analyzer.analyze(conversation_id) or {}


@app.post("/api/inbound")
def inbound(body: Inbound):
    """Webhook for replies on e-mail/SMS. STOP keywords are handled
    deterministically (no AI needed); anything else goes to the agent."""
    lead = db.get_lead(body.lead_id) if body.lead_id else db.q1("SELECT * FROM leads WHERE lower(email)=lower(?)", (body.email or "",))
    if not lead:
        raise HTTPException(404, "Unknown sender")
    if STOP_RE.search(body.text):
        from . import tools
        tools.execute("set_communication_preferences", {"opt_out": True, "reason": f"{body.channel}: {body.text[:80]}"},
                      {"lead_id": lead["id"]})
        reply = "You've been unsubscribed and won't hear from us again. Thanks, and all the best!"
    else:
        conv = db.q1("SELECT * FROM conversations WHERE lead_id=? AND channel=? ORDER BY id DESC LIMIT 1", (lead["id"], body.channel))
        cid = conv["id"] if conv else agent.start_conversation(lead["id"], body.channel)[0]
        reply = agent.run_turn(lead["id"], cid, body.text)["reply"]
    to = lead["email"] if body.channel == "email" else lead.get("phone")
    db.ex("INSERT INTO outbox(lead_id,channel,to_addr,subject,body,created_at) VALUES(?,?,?,?,?,?)",
          (lead["id"], body.channel, to, "Re: Zoho CRM", reply, db.now_iso()))
    return {"reply": reply, "lead": db.get_lead(lead["id"])}


# ------------------------------------------------------------------ reporting

@app.get("/api/metrics")
def get_metrics(days: Optional[int] = None):
    return reports.metrics(days)


@app.get("/api/reports")
def list_reports():
    return db.q("SELECT id, report_date, created_at FROM reports ORDER BY id DESC LIMIT 30")


@app.get("/api/reports/latest")
def latest_report():
    return db.q1("SELECT * FROM reports ORDER BY id DESC LIMIT 1") or {}


@app.get("/api/reports/{rid}")
def get_report(rid: int):
    return db.q1("SELECT * FROM reports WHERE id=?", (rid,)) or {}


@app.post("/api/reports/generate")
def gen_report():
    return reports.generate_daily_report()


# ------------------------------------------------------------------ operations

@app.post("/api/followups/run")
def run_followups():
    return followups.run_cycle()


@app.get("/api/followups")
def list_followups():
    return db.q("""SELECT f.*, l.name, l.company FROM followups f JOIN leads l ON l.id=f.lead_id
                   ORDER BY f.id DESC LIMIT 100""")


@app.get("/api/outbox")
def outbox():
    return db.q("SELECT o.*, l.name FROM outbox o LEFT JOIN leads l ON l.id=o.lead_id ORDER BY o.id DESC LIMIT 100")


@app.get("/api/escalations")
def escalations():
    return db.q("""SELECT e.*, l.name, l.company, l.email FROM escalations e LEFT JOIN leads l ON l.id=e.lead_id
                   ORDER BY e.status='open' DESC, e.id DESC LIMIT 100""")


@app.post("/api/escalations/{eid}/resolve")
def resolve_escalation(eid: int):
    db.ex("UPDATE escalations SET status='resolved' WHERE id=?", (eid,))
    return {"ok": True}


@app.get("/api/flags")
def flags():
    return db.q("SELECT f.*, l.name FROM ai_flags f LEFT JOIN leads l ON l.id=f.lead_id ORDER BY f.status='open' DESC, f.id DESC LIMIT 100")


@app.post("/api/flags/{fid}/review")
def review_flag(fid: int, body: dict):
    """Human review of AI behaviour. Optionally turns the lesson into a
    playbook rule that is injected into the agent's instructions."""
    db.ex("UPDATE ai_flags SET status=? WHERE id=?", (body.get("verdict", "reviewed"), fid))
    if body.get("rule"):
        db.ex("INSERT INTO playbook_rules(rule,source,active,created_at) VALUES(?,?,1,?)",
              (body["rule"], f"flag #{fid}", db.now_iso()))
    return {"ok": True}


@app.get("/api/playbook")
def playbook():
    return db.q("SELECT * FROM playbook_rules ORDER BY id DESC")


@app.post("/api/playbook")
def add_rule(body: dict):
    db.ex("INSERT INTO playbook_rules(rule,source,active,created_at) VALUES(?,?,1,?)",
          (body["rule"], body.get("source", "manual"), db.now_iso()))
    return {"ok": True}


@app.delete("/api/playbook/{rid}")
def del_rule(rid: int):
    db.ex("UPDATE playbook_rules SET active=0 WHERE id=?", (rid,))
    return {"ok": True}


@app.get("/api/products")
def get_products():
    return knowledge.load_products()


@app.put("/api/products")
def put_products(body: dict):
    if not body.get("plans"):
        raise HTTPException(400, "plans required")
    knowledge.save_products(body)
    db.log_event(None, "products_updated", {})
    return {"ok": True}


@app.get("/api/status")
def status():
    return {"provider": config.PROVIDER, "models": config.MODELS,
            "simulate_failure": db.get_setting("simulate_failure", "none"),
            "clock_offset_hours": float(db.get_setting("clock_offset_hours", "0")),
            "now": db.now_iso(), "autopilot": db.get_setting("autopilot", "on")}


@app.post("/api/admin/settings")
def admin_settings(body: dict):
    for k in ("simulate_failure", "autopilot"):
        if k in body:
            db.set_setting(k, body[k])
            db.log_event(None, "setting_changed", {k: body[k]})
    return status()


@app.post("/api/admin/advance_clock")
def advance_clock(body: dict):
    cur = float(db.get_setting("clock_offset_hours", "0"))
    db.set_setting("clock_offset_hours", cur + float(body.get("hours", 24)))
    result = followups.run_cycle()
    return {"status": status(), "followup_cycle": result}


@app.post("/api/admin/clear_history")
def clear_history():
    return {"removed_leads": seed.clear_history()}


@app.post("/api/admin/reseed_history")
def reseed_history():
    seed.seed_history()
    return {"ok": True}


@app.post("/api/admin/reset_clock")
def reset_clock():
    db.set_setting("clock_offset_hours", 0)
    return status()


@app.get("/api/evals/latest")
def latest_eval():
    r = db.q1("SELECT * FROM eval_runs ORDER BY id DESC LIMIT 1")
    if r:
        r["summary"], r["results"] = json.loads(r["summary"]), json.loads(r["results"])
    return r or {}


# ------------------------------------------------------------------ static UI

STATIC = config.ROOT / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/{page}.html")
def page(page: str):
    f = STATIC / f"{page}.html"
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f)
