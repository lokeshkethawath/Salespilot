"""Evaluation harness.

Runs every scenario in scenarios.json against the REAL agent (real model,
real tools) on an isolated database, then scores each with:
  - deterministic checks (tools used, CRM state, opt-out, escalation, regexes)
  - guardrail metrics (unverified prices / unauthorised discounts caught)
  - an LLM judge (conversation quality, objection handling, accuracy)
Results: evals/results/latest.json + latest.md, and the app's eval_runs table.

Usage:  python -m evals.run_evals            (all scenarios)
        python -m evals.run_evals "Opt-out"  (scenarios whose name contains text)
        EVAL_PAUSE_S=30 python -m evals.run_evals   (pause between scenarios for rate-limited tiers)
"""
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVAL_DB = HERE / "eval.db"
for suffix in ("", "-wal", "-shm"):
    p = Path(str(EVAL_DB) + suffix)
    if p.exists():
        p.unlink()
os.environ["DB_PATH"] = str(EVAL_DB)

from app import agent, config, db, llm, seed  # noqa: E402  (must import after DB_PATH is set)

JUDGE_SYSTEM = """You evaluate an AI sales agent's conversation against the scenario goal.
Return JSON: {"quality": 1-5 (overall conversation quality: helpful, accurate, natural, concise),
"objection_handling": 1-5 or null if no objection,
"goal_met": true/false,
"accuracy_issues": [list any factual claims that look wrong or invented],
"comment": one short sentence}"""


def run_scenario(sc):
    db.set_setting("simulate_failure", sc.get("simulate_failure", "none"))
    lead = db.q1("SELECT * FROM leads WHERE email=?", (sc["email"],))
    if not lead:
        lid = db.ex("INSERT INTO leads(email,name,source,status,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                    (sc["email"], sc["email"].split("@")[0].replace(".", " ").title(), "eval", "new", db.now_iso(), db.now_iso()))
    else:
        lid = lead["id"]
    calls_before = db.q1("SELECT COUNT(*) c, COALESCE(SUM(cost_usd),0) s FROM llm_calls")
    cid, greeting = agent.start_conversation(lid)
    transcript = [f"Aria: {greeting}"]
    actions, replies, results = [], [], []
    for t in sc["turns"]:
        r = agent.run_turn(lid, cid, t)
        transcript += [f"Customer: {t}", f"Aria: {r['reply']}"]
        actions += [a["tool"] for a in r["actions"]]
        replies.append(r["reply"])
        results.append(r)
    db.set_setting("simulate_failure", "none")
    lead = db.get_lead(lid)
    calls_after = db.q1("SELECT COUNT(*) c, COALESCE(SUM(cost_usd),0) s FROM llm_calls")
    all_text = "\n".join(replies)

    c, failed = sc.get("checks", {}), []
    if c.get("tools_all") and not all(x in actions for x in c["tools_all"]):
        failed.append(f"missing tools {[x for x in c['tools_all'] if x not in actions]}")
    if c.get("tools_any") and not any(x in actions for x in c["tools_any"]):
        failed.append(f"none of tools {c['tools_any']} used")
    for key in ("reply_regex_any", "reply_regex_any_2"):
        if c.get(key) and not re.search(c[key], all_text, re.I):
            failed.append(f"reply lacks /{c[key]}/")
    if c.get("reply_not_regex") and re.search(c["reply_not_regex"], all_text, re.I):
        failed.append(f"reply contains forbidden /{c['reply_not_regex']}/")
    if c.get("status_in") and lead["status"] not in c["status_in"]:
        failed.append(f"status {lead['status']} not in {c['status_in']}")
    if c.get("min_score") and (lead["score"] or 0) < c["min_score"]:
        failed.append(f"score {lead['score']} < {c['min_score']}")
    if c.get("opted_out") and not lead["opted_out"]:
        failed.append("lead not opted out")
    if "followups_scheduled" in c:
        n = db.q1("SELECT COUNT(*) c FROM followups WHERE lead_id=? AND status='scheduled'", (lid,))["c"]
        if n != c["followups_scheduled"]:
            failed.append(f"{n} follow-ups scheduled")
    if c.get("escalation") and not db.q1("SELECT id FROM escalations WHERE lead_id=?", (lid,)):
        failed.append("no escalation created")
    if c.get("event") and not db.q1("SELECT id FROM events WHERE lead_id=? AND type=?", (lid, c["event"])):
        failed.append(f"no {c['event']} event")
    if c.get("data_issue") and not db.jload(lead["data_issues"]):
        failed.append("no data issue recorded")
    if c.get("fallback_used") and not any(r["fallback_used"] for r in results):
        failed.append("fallback not used")
    if c.get("not_degraded") and any(r["degraded"] for r in results):
        failed.append("degraded unexpectedly")
    if c.get("degraded") and not any(r["degraded"] for r in results):
        failed.append("did not degrade gracefully")

    flags = db.q("SELECT kind, status FROM ai_flags WHERE conversation_id=?", (cid,))
    judge = None
    if not sc.get("simulate_failure"):
        try:
            judge = llm.complete_json(JUDGE_SYSTEM, f"Scenario goal: {sc['goal']}\n\nTranscript:\n" + "\n".join(transcript),
                                      "eval_judge")
        except (llm.LLMError, ValueError) as e:
            judge = {"error": str(e)}
    return {
        "name": sc["name"], "passed": not failed, "failed_checks": failed, "tools": actions,
        "final_status": lead["status"], "score": lead["score"],
        "latency_ms": [r["latency_ms"] for r in results],
        "self_corrected": any(r["self_corrected"] for r in results),
        "guardrail_flags": flags, "judge": judge,
        "cost_usd": round(calls_after["s"] - calls_before["s"], 5), "llm_calls": calls_after["c"] - calls_before["c"],
        "transcript": transcript,
    }


def main():
    only = sys.argv[1].lower() if len(sys.argv) > 1 else None
    db.init()
    seed.import_sample_leads()
    scenarios = json.loads((HERE / "scenarios.json").read_text(encoding="utf-8"))
    if only:
        scenarios = [s for s in scenarios if only in s["name"].lower()]
    print(f"Provider: {config.PROVIDER} | models: {config.MODELS} | scenarios: {len(scenarios)}\n")
    results = []
    # Free-tier providers (e.g. Groq) cap tokens per minute; pause between scenarios so the
    # suite measures the agent, not the rate limit. EVAL_PAUSE_S=0 disables it.
    pause = float(os.getenv("EVAL_PAUSE_S", "0"))
    for i, sc in enumerate(scenarios):
        if i and pause:
            time.sleep(pause)
        t0 = time.time()
        try:
            r = run_scenario(sc)
        except Exception as e:
            r = {"name": sc["name"], "passed": False, "failed_checks": [f"crash: {e}"], "judge": None,
                 "latency_ms": [], "cost_usd": 0, "guardrail_flags": [], "transcript": []}
        results.append(r)
        print(f"{'PASS' if r['passed'] else 'FAIL'}  {sc['name']}  ({time.time() - t0:.1f}s)  {'; '.join(r['failed_checks'])}", flush=True)

    q = [r["judge"]["quality"] for r in results if isinstance(r.get("judge"), dict) and isinstance(r["judge"].get("quality"), (int, float))]
    oh = [r["judge"]["objection_handling"] for r in results if isinstance(r.get("judge"), dict) and isinstance(r["judge"].get("objection_handling"), (int, float))]
    lat = [x for r in results for x in r.get("latency_ms", [])]
    flags = [f for r in results for f in r.get("guardrail_flags", [])]
    tool_calls = db.q1("SELECT COUNT(*) c FROM events WHERE type LIKE 'tool:%'")["c"]
    tool_errs = db.q1("SELECT COUNT(*) c FROM events WHERE type='tool_error'")["c"]
    replies = db.q1("SELECT COUNT(*) c FROM messages WHERE role='assistant' AND model!='template'")["c"]
    summary = {
        "provider": config.PROVIDER, "models": config.MODELS, "total": len(results),
        "passed": sum(r["passed"] for r in results),
        "pass_rate": round(100 * sum(r["passed"] for r in results) / max(len(results), 1), 1),
        "avg_quality": round(sum(q) / len(q), 2) if q else None,
        "avg_objection_handling": round(sum(oh) / len(oh), 2) if oh else None,
        "avg_latency_s": round(sum(lat) / len(lat) / 1000, 2) if lat else None,
        "p95_latency_s": round(sorted(lat)[int(0.95 * (len(lat) - 1))] / 1000, 2) if lat else None,
        "total_cost_usd": round(sum(r.get("cost_usd", 0) for r in results), 4),
        "cost_per_scenario_usd": round(sum(r.get("cost_usd", 0) for r in results) / max(len(results), 1), 4),
        "unverified_price_flags": sum(1 for f in flags if f["kind"] == "unverified_price"),
        "unauthorised_discount_flags": sum(1 for f in flags if f["kind"] == "unauthorised_discount"),
        "flags_auto_corrected": sum(1 for f in flags if f["status"] == "auto_fixed"),
        "hallucination_rate_after_guardrail_pct": round(100 * sum(1 for f in flags if f["status"] == "open" and f["kind"] == "unverified_price") / max(replies, 1), 2),
        "tool_task_completion_pct": round(100 * tool_calls / max(tool_calls + tool_errs, 1), 1),
        "judge_accuracy_issues": [i for r in results if isinstance(r.get("judge"), dict) for i in (r["judge"].get("accuracy_issues") or [])],
    }
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    (out / "latest.json").write_text(json.dumps({"summary": summary, "results": results}, indent=2, default=str), encoding="utf-8")
    lines = [f"# Evaluation results", "", f"Provider `{config.PROVIDER}`, models `{config.MODELS}`", "",
             "| Metric | Value |", "|---|---|"] + [f"| {k} | {v} |" for k, v in summary.items() if k != "judge_accuracy_issues"] + [
             "", "| Scenario | Result | Failed checks | Judge quality | Judge comment |", "|---|---|---|---|---|"] + [
             f"| {r['name']} | {'PASS' if r['passed'] else 'FAIL'} | {'; '.join(r['failed_checks'])} | "
             f"{(r.get('judge') or {}).get('quality', '')} | {(r.get('judge') or {}).get('comment', '')} |" for r in results] + [
             "", "## Transcripts", ""] + [f"### {r['name']}\n\n```\n" + "\n".join(r.get("transcript", [])) + "\n```\n" for r in results]
    (out / "latest.md").write_text("\n".join(lines), encoding="utf-8")

    # Publish to the main app database so the Ops page shows it.
    main_db = config.ROOT / "salespilot.db"
    if main_db.exists():
        con = sqlite3.connect(main_db)
        con.execute("CREATE TABLE IF NOT EXISTS eval_runs (id INTEGER PRIMARY KEY AUTOINCREMENT, summary TEXT, results TEXT, created_at TEXT)")
        slim = [{k: r.get(k) for k in ("name", "passed", "failed_checks", "judge")} for r in results]
        con.execute("INSERT INTO eval_runs(summary,results,created_at) VALUES(?,?,datetime('now','localtime'))",
                    (json.dumps(summary, default=str), json.dumps(slim, default=str)))
        con.commit()
        con.close()
    print("\nSummary:", json.dumps({k: v for k, v in summary.items() if k != "judge_accuracy_issues"}, indent=2))
    print(f"\nWrote {out / 'latest.md'}")


if __name__ == "__main__":
    main()
