"""Metrics + automated daily management report."""
import json
import smtplib
from collections import Counter
from datetime import timedelta
from email.message import EmailMessage

from . import config, db, llm


def _pct(a, b):
    return round(100.0 * a / b, 1) if b else 0.0


def _p95(vals):
    if not vals:
        return 0
    s = sorted(vals)
    return s[min(len(s) - 1, int(0.95 * len(s)))]


def metrics(days=None):
    since = (db.now() - timedelta(days=days)).isoformat() if days else "0000"
    leads = db.q("SELECT * FROM leads WHERE created_at>=?", (since,))
    n = len(leads)
    st = Counter(l["status"] for l in leads)
    engaged = sum(1 for l in leads if l["status"] != "new")
    qualified = sum(1 for l in leads if (l["score"] or 0) >= 60 or l["status"] in ("qualified", "demo_booked", "converted"))
    demos = st["demo_booked"] + st["converted"]  # converted leads usually passed a demo/trial step
    converted = st["converted"]
    conversions = st["demo_booked"] + st["converted"]

    objections = Counter()
    for l in leads:
        for o in db.jload(l["objections"]):
            if isinstance(o, dict):
                objections[o.get("type", "other")] += 1
    plan_interest = Counter(l["interested_plan"] for l in leads if l["interested_plan"])
    plan_conv = Counter(l["interested_plan"] for l in leads if l["interested_plan"] and l["status"] in ("demo_booked", "converted"))
    lost = [l for l in leads if l["status"] == "lost"]
    lost_reasons = Counter((l["lost_reason"] or "unknown")[:60] for l in lost)
    dispositions = Counter(l["disposition"] or "none" for l in leads)
    intents = Counter(l["intent"] for l in leads if l["intent"])
    sources = {}
    for l in leads:
        s = sources.setdefault(l["source"] or "unknown", {"leads": 0, "conversions": 0})
        s["leads"] += 1
        s["conversions"] += l["status"] in ("demo_booked", "converted")

    calls = db.q("SELECT * FROM llm_calls WHERE created_at>=?", (since,))
    chat_calls = [c for c in calls if c["purpose"] == "chat" and c["success"]]
    total_cost = sum(c["cost_usd"] or 0 for c in calls)
    convs = db.q1("SELECT COUNT(*) c FROM conversations WHERE started_at>=?", (since,))["c"]
    turns = db.q("SELECT latency_ms FROM messages WHERE role='assistant' AND latency_ms IS NOT NULL AND created_at>=?", (since,))
    tl = [t["latency_ms"] for t in turns]
    flags = db.q("SELECT kind, status FROM ai_flags WHERE created_at>=?", (since,))
    tool_err = db.q1("SELECT COUNT(*) c FROM events WHERE type='tool_error' AND created_at>=?", (since,))["c"]
    tool_ok = db.q1("SELECT COUNT(*) c FROM events WHERE type LIKE 'tool:%' AND created_at>=?", (since,))["c"]
    assistant_msgs = db.q1("SELECT COUNT(*) c FROM messages WHERE role='assistant' AND model!='template' AND created_at>=?", (since,))["c"]

    fu = db.q("SELECT status, channel, created_by FROM followups WHERE created_at>=?", (since,))
    esc = db.q("SELECT priority, status FROM escalations WHERE created_at>=?", (since,))
    due_followups = db.q("""SELECT f.scheduled_at, f.channel, f.reason, l.name, l.company, l.id lead_id FROM followups f
                            JOIN leads l ON l.id=f.lead_id WHERE f.status='scheduled' ORDER BY f.scheduled_at LIMIT 15""")
    hot = db.q("""SELECT id, name, company, score, status, interested_plan, next_action FROM leads
                  WHERE status IN ('qualified','engaged','needs_human') AND opted_out=0 ORDER BY score DESC LIMIT 10""")

    return {
        "period_days": days, "generated_at": db.now_iso(),
        "funnel": {"leads": n, "engaged": engaged, "qualified": qualified, "demo_booked_or_better": demos,
                   "converted_signup": converted, "lost": len(lost), "opted_out": st["opted_out"],
                   "needs_human": st["needs_human"]},
        "rates": {"engagement_rate": _pct(engaged, n), "qualification_rate": _pct(qualified, engaged),
                  "conversion_rate": _pct(conversions, n), "conversion_rate_of_engaged": _pct(conversions, engaged),
                  "opt_out_rate": _pct(st["opted_out"], engaged)},
        "status_breakdown": dict(st), "dispositions": dict(dispositions), "intents": dict(intents),
        "objections": dict(objections.most_common()), "plan_interest": dict(plan_interest),
        "plan_conversions": dict(plan_conv), "lost_reasons": dict(lost_reasons.most_common(8)),
        "by_source": sources,
        "followups": {"scheduled": sum(1 for f in fu if f["status"] == "scheduled"),
                      "sent": sum(1 for f in fu if f["status"] == "sent"),
                      "skipped_or_cancelled": sum(1 for f in fu if f["status"] in ("skipped", "cancelled")),
                      "upcoming": due_followups},
        "escalations": {"open": sum(1 for e in esc if e["status"] == "open"),
                        "high_priority_open": sum(1 for e in esc if e["status"] == "open" and e["priority"] == "high"),
                        "total": len(esc)},
        "hot_leads": hot,
        "ai": {"llm_calls": len(calls), "failed_calls": sum(1 for c in calls if not c["success"]),
               "fallback_calls": sum(1 for c in calls if c["is_fallback"]),
               "failure_rate_pct": _pct(sum(1 for c in calls if not c["success"]), len(calls)),
               "total_cost_usd": round(total_cost, 4),
               "cost_per_conversation_usd": round(total_cost / convs, 4) if convs else 0,
               "cost_per_conversion_usd": round(total_cost / conversions, 4) if conversions else 0,
               "avg_model_latency_ms": int(sum(c["latency_ms"] for c in chat_calls) / len(chat_calls)) if chat_calls else 0,
               "avg_turn_latency_ms": int(sum(tl) / len(tl)) if tl else 0, "p95_turn_latency_ms": _p95(tl),
               "conversations": convs, "agent_replies": assistant_msgs,
               "tool_calls": tool_ok, "tool_errors": tool_err,
               "task_completion_rate_pct": _pct(tool_ok, tool_ok + tool_err),
               "guardrail_flags": dict(Counter(f["kind"] for f in flags)),
               "hallucination_rate_pct": _pct(sum(1 for f in flags if f["kind"] == "unverified_price"), assistant_msgs),
               "unreviewed_flags": sum(1 for f in flags if f["status"] == "open"),
               "by_model": {m: {"calls": sum(1 for c in calls if c["model"] == m),
                                "cost_usd": round(sum(c["cost_usd"] or 0 for c in calls if c["model"] == m), 4)}
                            for m in {c["model"] for c in calls}}},
    }


REPORT_SYSTEM = """You are the head of sales operations writing the daily management report for the Zoho CRM sales team, based on metrics from the AI sales agent.
Write in Markdown with these sections:
# Daily Sales Report - <date>
## Headline (3 bullet points: the most important things a sales manager must know today)
## Funnel & conversion (key numbers with brief interpretation)
## Patterns & problems (what is going wrong or right, and WHY, using objections, lost reasons, plans, sources)
## Recommended actions (5 numbered, specific, actionable; each with expected impact)
## Leads needing attention today (hot leads, escalations, upcoming follow-ups by name)
## AI agent health (cost, latency, failure/fallback, guardrail flags; flag anything above target: p95 latency > 8000ms, failure rate > 5%, any unreviewed flags)
Be concrete and quantitative. Do not invent numbers that are not in the data. Keep it under 600 words."""


def _fallback_markdown(m):
    f, r, a = m["funnel"], m["rates"], m["ai"]
    lines = [f"# Daily Sales Report - {m['generated_at'][:10]}", "",
             "_AI narrative unavailable; generated from template._", "",
             "## Funnel", f"- Leads: {f['leads']}, engaged: {f['engaged']}, qualified: {f['qualified']}, "
             f"demos+: {f['demo_booked_or_better']}, signups: {f['converted_signup']}, lost: {f['lost']}",
             f"- Conversion rate: {r['conversion_rate']}% (of engaged: {r['conversion_rate_of_engaged']}%)", "",
             "## Top objections"] + [f"- {k}: {v}" for k, v in list(m["objections"].items())[:5]] + [
             "", "## Lost reasons"] + [f"- {k}: {v}" for k, v in m["lost_reasons"].items()] + [
             "", "## Needs attention", f"- Open escalations: {m['escalations']['open']} (high: {m['escalations']['high_priority_open']})"] + [
             f"- {h['name']} ({h['company']}) score {h['score']} - {h['next_action'] or ''}" for h in m["hot_leads"][:5]] + [
             "", "## AI health", f"- Cost ${a['total_cost_usd']}, p95 turn latency {a['p95_turn_latency_ms']} ms, "
             f"failure rate {a['failure_rate_pct']}%, unreviewed flags {a['unreviewed_flags']}"]
    return "\n".join(lines)


def _deliver(md, date):
    config.REPORTS_DIR.mkdir(exist_ok=True)
    path = config.REPORTS_DIR / f"daily_report_{date}.md"
    path.write_text(md, encoding="utf-8")
    db.ex("INSERT INTO outbox(lead_id,channel,to_addr,subject,body,created_at) VALUES(?,?,?,?,?,?)",
          (None, "email", config.MANAGER_EMAIL, f"Daily Sales Report - {date}", md, db.now_iso()))
    if config.SMTP_HOST:
        try:
            msg = EmailMessage()
            msg["Subject"], msg["From"], msg["To"] = f"Daily Sales Report - {date}", config.SMTP_USER, config.MANAGER_EMAIL
            msg.set_content(md)
            with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=20) as s:
                s.starttls()
                s.login(config.SMTP_USER, config.SMTP_PASSWORD)
                s.send_message(msg)
        except Exception as e:
            db.log_event(None, "report_email_failed", {"error": str(e)})
    return str(path)


def generate_daily_report():
    m = metrics()
    m_today = metrics(days=1)
    date = db.now().strftime("%Y-%m-%d")
    payload = {"date": date, "all_time": m, "last_24h": {k: m_today[k] for k in ("funnel", "rates", "objections", "ai")}}
    try:
        md = llm.complete_with_fallback(REPORT_SYSTEM, json.dumps(payload, default=str), "daily_report", 4000, tier="fast")
    except llm.LLMError:
        md = _fallback_markdown(m)
    rid = db.ex("INSERT INTO reports(report_date,markdown,metrics,created_at) VALUES(?,?,?,?)",
                (date, md, json.dumps(m, default=str), db.now_iso()))
    path = _deliver(md, date)
    db.set_setting("last_report_date", date)
    return {"id": rid, "date": date, "markdown": md, "path": path}
