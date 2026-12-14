"""Synthetic data only (no real customers).

- import_sample_leads(): fresh inbound leads used in the live demo scenarios.
- seed_history(): 14 days of synthetic historical outcomes so the dashboard
  and daily report have realistic volume. Marked is_seed=1 / provider='seed'.
"""
import json
import random
from datetime import timedelta

from . import db

SAMPLE_LEADS = [
    dict(name="Priya Sharma", email="priya.sharma@brightpath-logistics.example.com", company="BrightPath Logistics",
         role="Head of Operations", team_size=12, industry="Logistics", current_tool="Excel spreadsheets",
         needs="Track B2B deals and follow-ups; reps lose leads in spreadsheets", source="web_form",
         consent_email=1, consent_sms=0),
    dict(name="Marcus Lee", email="marcus.lee@nimbus-software.example.com", company="Nimbus Software",
         role="Sales Director", team_size=25, industry="SaaS", current_tool="Trial of HubSpot",
         needs="Pipeline management and forecasting", source="google_ads", consent_email=1, consent_sms=0),
    dict(name="Ana Gomez", email="ana@casaverde-interiors.example.com", company="Casa Verde Interiors",
         role="Founder", team_size=6, industry="Interior design", current_tool="Notebook and WhatsApp",
         needs="Quotes and client follow-ups", source="referral", consent_email=1, consent_sms=1, phone="+1-555-0103"),
    dict(name="Jordan Kim", email="jordan.kim@ridgeview-realty.example.com", company="Ridgeview Realty",
         role=None, team_size=5, industry="Real estate", current_tool=None, needs=None, source="web_form",
         consent_email=1, consent_sms=0),
    dict(name="Fatima Al-Sayed", email="fatima@oasis-medtech.example.com", company="Oasis MedTech",
         role="VP Sales", team_size=40, industry="Medical devices", current_tool="Salesforce Essentials",
         needs="Territory management for field reps", source="webinar", consent_email=1, consent_sms=1,
         phone="+1-555-0105"),
    dict(name="Daniel O'Brien", email="daniel@obrien-plumbing.example.com", company="O'Brien Plumbing",
         role="Owner", team_size=3, industry="Home services", current_tool=None, needs="Simple customer list",
         source="web_form", consent_email=0, consent_sms=0),
    dict(name="Emily Chen", email="emily.chen@lumen-analytics.example.com", company="Lumen Analytics",
         role="COO", team_size=18, industry="Consulting", current_tool="Pipedrive", needs="Better reporting",
         source="linkedin", consent_email=1, consent_sms=0),
]

RETURNING = dict(name="Rahul Verma", email="rahul.verma@kitekart.example.com", company="KiteKart",
                 role="Co-founder", team_size=9, industry="E-commerce", current_tool="Google Sheets",
                 needs="Manage wholesale buyer pipeline and reorders", budget="Around $200/month",
                 timeline="Within a month", interested_plan="standard", source="website_chat",
                 consent_email=1, consent_sms=0)
RETURNING_CHAT = [
    ("assistant", "Hi Rahul! I'm Aria, Zoho CRM's AI sales advisor. What's prompting you to look at a CRM right now?"),
    ("user", "We sell wholesale to about 300 shops and track everything in Google Sheets. It's getting messy. 9 of us use it."),
    ("assistant", "That's a classic point to move to a CRM. With 9 users tracking buyers and reorders, Standard fits well: "
                  "pipelines, workflow reminders and lead scoring at $14/user/month billed annually, so $126/month for 9 users. "
                  "What's your budget, and when would you want this running?"),
    ("user", "Budget is around $200 a month, we'd want it within a month. But I need to talk to my co-founder first."),
    ("assistant", "Makes sense. Standard for 9 users fits your budget. Would it help if I sent a summary you can share "
                  "with your co-founder, and we pick this up after you've spoken?"),
    ("user", "Yes, I'll come back after I talk to her."),
]


def import_sample_leads():
    created = 0
    for d in SAMPLE_LEADS:
        if db.q1("SELECT id FROM leads WHERE email=?", (d["email"],)):
            continue
        cols = [k for k in d if d[k] is not None]
        lid = db.ex(f"INSERT INTO leads({','.join(cols)},status,created_at,updated_at) VALUES({','.join('?' * len(cols))},'new',?,?)",
                    (*[d[k] for k in cols], db.now_iso(), db.now_iso()))
        db.log_event(lid, "lead_ingested", {"source": d["source"]})
        created += 1
    if not db.q1("SELECT id FROM leads WHERE email=?", (RETURNING["email"],)):
        t = db.now() - timedelta(days=3)
        cols = list(RETURNING)
        lid = db.ex(f"INSERT INTO leads({','.join(cols)},status,score,created_at,updated_at,last_contact_at,last_customer_reply_at,"
                    f"summary,intent,sentiment,disposition,objections,next_action) VALUES({','.join('?' * len(cols))},?,?,?,?,?,?,?,?,?,?,?,?)",
                    (*RETURNING.values(), "qualified", 75, t.isoformat(timespec="seconds"), t.isoformat(timespec="seconds"),
                     t.isoformat(timespec="seconds"), t.isoformat(timespec="seconds"),
                     f"[{t:%Y-%m-%d}] Rahul (co-founder, KiteKart, 9 users, wholesale e-commerce) tracks ~300 shop buyers in Google Sheets. "
                     "Standard plan quoted at $126/month for 9 users annually; budget ~$200/month, timeline within a month. "
                     "Needs to consult co-founder before deciding.",
                     "evaluating", "positive", "interested_followup",
                     json.dumps([{"type": "authority", "detail": "Needs co-founder approval"}]),
                     "Follow up after co-founder discussion; offer demo for both founders"))
        cid = db.ex("INSERT INTO conversations(lead_id,channel,provider,native_messages,started_at,last_message_at,analyzed_at,summary) VALUES(?,?,?,?,?,?,?,?)",
                    (lid, "chat", "seed", "[]", t.isoformat(timespec="seconds"), t.isoformat(timespec="seconds"),
                     t.isoformat(timespec="seconds"), "Rahul asked about Standard for 9 users; needs co-founder approval."))
        for i, (role, text) in enumerate(RETURNING_CHAT):
            db.ex("INSERT INTO messages(conversation_id,lead_id,role,content,model,created_at) VALUES(?,?,?,?,?,?)",
                  (cid, lid, role, text, "seed" if role == "assistant" else None,
                   (t + timedelta(minutes=i)).isoformat(timespec="seconds")))
        created += 1
    return created


FIRST = ["Alex", "Sam", "Maya", "Leo", "Nina", "Omar", "Grace", "Ivan", "Zara", "Ben", "Chloe", "Dev", "Ella", "Felix",
         "Hana", "Jon", "Kira", "Luis", "Mila", "Noah", "Olga", "Raj", "Sara", "Theo"]
LAST = ["Patel", "Smith", "Nguyen", "Garcia", "Khan", "Muller", "Rossi", "Silva", "Tanaka", "Owens", "Diaz", "Novak"]
INDUSTRIES = ["SaaS", "Manufacturing", "Real estate", "Healthcare", "Education", "Retail", "Logistics", "Agency"]
SOURCES = ["website_chat", "google_ads", "webinar", "referral", "linkedin"]
LOST_REASONS = ["Price too high for team size", "Chose HubSpot (already on HubSpot Marketing)",
                "Not ready - revisit next quarter", "No response after 4 follow-ups",
                "Needs built-in phone dialer", "Too small - staying on spreadsheets"]
OBJ = {"price": "Per-user cost adds up", "competitor": "Comparing with HubSpot/Salesforce",
       "timing": "Busy quarter", "migration": "Worried about moving data", "authority": "Needs boss approval",
       "integration": "Needs accounting integration", "features": "Wants built-in calling"}


def seed_history(n=48):
    rnd = random.Random(42)
    statuses = (["converted"] * 5 + ["demo_booked"] * 9 + ["qualified"] * 6 + ["engaged"] * 7 + ["lost"] * 12
                + ["opted_out"] * 3 + ["needs_human"] * 3 + ["new"] * 3)
    now = db.now()
    for i in range(n):
        st = statuses[i % len(statuses)]
        created = now - timedelta(days=rnd.uniform(0.5, 14), hours=rnd.uniform(0, 8))
        size = rnd.choice([3, 5, 8, 12, 15, 20, 30, 45, 60])
        plan = ("standard" if size < 10 else "professional" if size < 30 else rnd.choice(["enterprise", "professional"]))
        if rnd.random() < 0.15:
            plan = "enterprise"
        source = rnd.choice(SOURCES) if st != "converted" else rnd.choice(["referral", "webinar", "website_chat"])
        objs = []
        for k in rnd.sample(list(OBJ), k=rnd.choice([0, 1, 1, 2, 2, 3])):
            objs.append({"type": k, "detail": OBJ[k]})
        if st == "lost" and not any(o["type"] == "price" for o in objs) and rnd.random() < 0.6:
            objs.append({"type": "price", "detail": OBJ["price"]})
        score = {"converted": 85, "demo_booked": 75, "qualified": 65, "engaged": 40, "lost": 35, "opted_out": 20,
                 "needs_human": 70, "new": 0}[st] + rnd.randint(-8, 8)
        name = f"{rnd.choice(FIRST)} {rnd.choice(LAST)}"
        disp = {"converted": "converted", "demo_booked": "demo_booked", "qualified": "interested_followup",
                "engaged": "undecided", "lost": "not_interested", "opted_out": "opted_out",
                "needs_human": "escalated", "new": None}[st]
        lid = db.ex("""INSERT INTO leads(name,email,company,role,industry,team_size,source,status,score,interested_plan,
                       objections,disposition,intent,sentiment,lost_reason,summary,followup_count,is_seed,opted_out,created_at,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?)""",
                    (name, f"seed{i}@synthetic.example.com", f"{rnd.choice(LAST)} {rnd.choice(['Group', 'Labs', 'Co', 'Partners'])}",
                     rnd.choice(["Founder", "Sales Manager", "Ops Lead", "CEO", "Analyst"]), rnd.choice(INDUSTRIES), size,
                     source, st, max(score, 0), plan if st != "new" else None, json.dumps(objs if st != "new" else []), disp,
                     rnd.choice(["evaluating", "price_shopping", "comparing_competitors", "ready_to_buy"]) if st != "new" else None,
                     rnd.choice(["positive", "neutral", "neutral", "negative"]),
                     rnd.choice(LOST_REASONS) if st == "lost" else None,
                     "Synthetic historical lead.", rnd.randint(0, 4), int(st == "opted_out"),
                     created.isoformat(timespec="seconds"), created.isoformat(timespec="seconds")))
        if st == "new":
            continue
        cid = db.ex("INSERT INTO conversations(lead_id,channel,provider,started_at,last_message_at,analyzed_at) VALUES(?,?,?,?,?,?)",
                    (lid, "chat", "seed", created.isoformat(timespec="seconds"), created.isoformat(timespec="seconds"),
                     created.isoformat(timespec="seconds")))
        turns = rnd.randint(3, 9)
        for t in range(turns):
            lat = int(rnd.lognormvariate(8.0, 0.35))  # ~3s median
            db.ex("INSERT INTO messages(conversation_id,lead_id,role,content,model,latency_ms,created_at) VALUES(?,?,?,?,?,?,?)",
                  (cid, lid, "assistant", "(synthetic history)", "claude-opus-5-5", lat, created.isoformat(timespec="seconds")))
            for _ in range(rnd.choice([1, 1, 2])):
                tin, tout = rnd.randint(5000, 9000), rnd.randint(120, 400)
                cost = ((tin * 0.3) * 4 + (tin * 0.7) * 0.4 + tout * 20) / 1e6  # ~70% cache hits
                db.ex("INSERT INTO llm_calls(purpose,provider,model,input_tokens,output_tokens,cost_usd,latency_ms,success,error,is_fallback,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                      ("chat", "seed", "claude-opus-5-5", tin, tout, cost, int(lat * 0.8), 1, None, 0, created.isoformat(timespec="seconds")))
        db.ex("INSERT INTO llm_calls(purpose,provider,model,input_tokens,output_tokens,cost_usd,latency_ms,success,error,is_fallback,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
              ("analysis", "seed", "claude-haiku-5-5", 2500, 400, (2500 * 0.1 + 400 * 0.5) / 1e6, 1400, 1, None, 0, created.isoformat(timespec="seconds")))
        if rnd.random() < 0.04:
            db.ex("INSERT INTO llm_calls(purpose,provider,model,input_tokens,output_tokens,cost_usd,latency_ms,success,error,is_fallback,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                  ("chat", "seed", "claude-opus-5-5", 0, 0, 0, 30000, 0, "http_529", 0, created.isoformat(timespec="seconds")))
        if st in ("demo_booked", "converted"):
            db.log_event(lid, "demo_booked", {"slot": (created + timedelta(days=2)).isoformat(), "seed": True}, cid)
        if st == "needs_human":
            db.ex("INSERT INTO escalations(lead_id,reason,priority,status,created_at) VALUES(?,?,?,?,?)",
                  (lid, rnd.choice(["Discount request 25% (annual, 30 users)", "Security questionnaire", "Asked for a human"]),
                   "medium", "open", created.isoformat(timespec="seconds")))
    # a couple of historical guardrail catches
    db.ex("INSERT INTO ai_flags(lead_id,kind,detail,status,created_at) VALUES(NULL,'unverified_price','Reply quoted $18 for Standard (synthetic history) [auto-corrected before sending]','auto_fixed',?)",
          ((now - timedelta(days=3)).isoformat(timespec="seconds"),))


def clear_history():
    ids = [r["id"] for r in db.q("SELECT id FROM leads WHERE is_seed=1")]
    for t in ("messages", "events", "escalations", "followups", "ai_flags"):
        db.ex(f"DELETE FROM {t} WHERE lead_id IN (SELECT id FROM leads WHERE is_seed=1)")
    db.ex("DELETE FROM conversations WHERE lead_id IN (SELECT id FROM leads WHERE is_seed=1)")
    db.ex("DELETE FROM leads WHERE is_seed=1")
    db.ex("DELETE FROM llm_calls WHERE provider='seed'")
    return len(ids)
