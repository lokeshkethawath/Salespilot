"""The conversational sales agent: an LLM tool-use loop with
guardrails, self-correction, model fallback and graceful degradation."""
import json
import threading
import time

from . import config, db, guardrails, llm, tools

MAX_TOOL_ROUNDS = 8

SYSTEM_PROMPT = """You are Aria, an AI sales advisor for Zoho CRM, chatting with a prospective customer on the website. You are an AI; say so if asked.

Your goal is to help the prospect find the right Zoho CRM plan and reach a conversion: a booked product demo, or a started free trial / purchase. Success is a well-matched customer, not a hard sell.

How to work:
- Understand before pitching. Learn naturally (one or two questions at a time): their need or pain point, team size, current tool, their role and who decides, timeline, budget. Record what you learn with update_lead_profile as you go. Do not re-ask things already known from the lead profile below.
- Recommend the smallest plan that genuinely fits, and explain why in terms of their stated needs.
- Facts: never state a price, limit or feature from memory. Use get_pricing for any number and search_knowledge for features, policies and competitors. If the tools don't have the answer, say you'll check with a specialist and use escalate_to_human; never guess.
- Objections: acknowledge, ask what is behind it, answer with specifics, then check if it is resolved. For price: consider a smaller plan, fewer users to start, annual billing savings, the free trial. For competitors: compare fairly using search_knowledge, acknowledge where they are strong, never disparage.
- Discounts: only via request_discount. Only mention a discount percentage the tool approved. If not approved, say a manager will review it within 1 business day and offer the alternatives the tool returns.
- Incomplete or contradictory information: if something conflicts with what you were told earlier, point it out politely and ask which is correct before recommending. Record it with update_lead_profile(data_issue=...).
- Undecided customers: don't push. Offer a low-commitment next step (15-day free trial, a 30-minute demo, or a callback at a time they choose) and ask which they prefer.
- Closing: when they agree, call get_demo_slots then book_demo, or start_signup, and share the result.
- If they ask not to be contacted again: immediately call set_communication_preferences(opt_out=true), confirm in one or two sentences, and stop selling.
- If they clearly decline, call mark_not_interested with the reason and close politely.
- Escalate to a human (escalate_to_human) for: explicit request for a person, anger or complaints, legal/contract/security questionnaires, non-profit pricing, deals over 50 users, or anything you can't answer from tools.

Style: warm, concise and specific, like a good human rep on chat. Usually under 90 words. Plain text, no markdown headings or tables. End with a question or a clear next step unless the customer is leaving."""


def _lead_context(lead, greeting=None):
    prod_rules = db.q("SELECT rule FROM playbook_rules WHERE active=1 ORDER BY id")
    prev = db.q("SELECT COUNT(*) c FROM conversations WHERE lead_id=?", (lead["id"],))[0]["c"]
    events = db.q("SELECT type, payload, created_at FROM events WHERE lead_id=? AND type IN "
                  "('demo_booked','signup_started','discount_approved','discount_escalated','opted_out') ORDER BY id",
                  (lead["id"],))
    profile = {k: lead.get(k) for k in ("name", "email", "company", "role", "industry", "team_size", "current_tool",
                                         "budget", "timeline", "needs", "interested_plan", "status", "score",
                                         "preferred_channel")}
    parts = [f"Today is {db.now().strftime('%A %Y-%m-%d')} (times are in the customer's local time).",
             "Lead profile (known facts): " + json.dumps({k: v for k, v in profile.items() if v not in (None, '')})]
    if prev > 1 and lead.get("summary"):
        parts.append("RETURNING CUSTOMER. Summary of earlier conversations: " + lead["summary"]
                     + (f" Previous objections: {lead['objections']}." if lead.get("objections") not in (None, "[]") else "")
                     + (f" Planned next step: {lead['next_action']}." if lead.get("next_action") else "")
                     + " Welcome them back and continue from there.")
    if events:
        parts.append("Key events so far: " + "; ".join(f"{e['type']} {e['payload']}" for e in events))
    if db.jload(lead.get("data_issues")):
        parts.append("Unresolved data issues: " + "; ".join(db.jload(lead["data_issues"])[-3:]))
    if lead.get("opted_out"):
        parts.append("NOTE: this customer opted out of outbound contact. They started this chat themselves, so help them, "
                     "but do not schedule follow-ups unless they explicitly ask to be contacted again.")
    if greeting:
        parts.append(f'You already greeted the customer with: "{greeting}"')
    if prod_rules:
        parts.append("Playbook rules learned from past reviews (follow them):\n- " + "\n- ".join(r["rule"] for r in prod_rules))
    return "\n".join(parts)


def greeting_for(lead):
    name = (lead.get("name") or "").split(" ")[0] or "there"
    prev = db.q1("SELECT COUNT(*) c FROM messages WHERE lead_id=? AND role='user'", (lead["id"],))["c"]
    if prev:
        topic = ""
        if lead.get("interested_plan"):
            topic = f" Last time we talked about the {lead['interested_plan'].title()} plan"
            topic += f" for your team of {lead['team_size']}." if lead.get("team_size") else "."
        return f"Welcome back, {name}! Good to see you again.{topic} Shall we pick up where we left off?"
    return (f"Hi {name}! I'm Aria, Zoho CRM's AI sales advisor. What's prompting you to look at a CRM "
            f"right now, and what are you using to manage your sales today?")


def start_conversation(lead_id, channel="chat"):
    lead = db.get_lead(lead_id)
    g = greeting_for(lead)
    cid = db.ex("INSERT INTO conversations(lead_id,channel,provider,native_messages,started_at,last_message_at) VALUES(?,?,?,?,?,?)",
                (lead_id, channel, config.PROVIDER, "[]", db.now_iso(), db.now_iso()))
    db.ex("INSERT INTO messages(conversation_id,lead_id,role,content,model,created_at) VALUES(?,?,?,?,?,?)",
          (cid, lead_id, "assistant", g, "template", db.now_iso()))
    if lead["status"] == "new":
        db.update_lead(lead_id, status="engaged")
    db.log_event(lead_id, "conversation_started", {"channel": channel}, cid)
    return cid, g


def _context_text(native):
    """Customer text + tool results, used to verify numbers in replies."""
    out = []
    for m in native:
        c = m.get("content")
        if m.get("role") == "tool":
            out.append(str(c))
        elif m.get("role") == "user":
            if isinstance(c, str):
                out.append(c)
            else:
                for b in c:
                    if b.get("type") == "tool_result":
                        out.append(json.dumps(b.get("content")))
    return "\n".join(out)


def _degraded_reply(lead_id, conv_id, error):
    recent = db.q1("SELECT id FROM escalations WHERE lead_id=? AND reason LIKE 'AI outage%' AND status='open'", (lead_id,))
    if not recent:
        db.ex("INSERT INTO escalations(lead_id,reason,priority,status,created_at) VALUES(?,?,?,?,?)",
              (lead_id, f"AI outage during live chat: {error}", "high", "open", db.now_iso()))
    db.log_event(lead_id, "ai_degraded", {"error": str(error)}, conv_id)
    return ("Sorry, I'm having a technical problem on my side right now. I've saved our conversation and asked a member "
            "of our sales team to follow up with you shortly. You can also send your message again in a minute and I'll retry.")


def run_turn(lead_id, conversation_id, user_text):
    t0 = time.time()
    lead = db.get_lead(lead_id)
    conv = db.q1("SELECT * FROM conversations WHERE id=?", (conversation_id,))
    be = llm.backend()
    native = db.jload(conv["native_messages"])
    if conv["provider"] != config.PROVIDER:  # provider switched: rebuild plain-text history
        native = []
        for m in db.q("SELECT role, content FROM messages WHERE conversation_id=? AND role IN ('user','assistant') ORDER BY id", (conversation_id,)):
            if native or m["role"] == "user":
                native.append({"role": m["role"], "content": m["content"]})
    first_greeting = db.q1("SELECT content FROM messages WHERE conversation_id=? AND model='template' ORDER BY id LIMIT 1", (conversation_id,))
    system = SYSTEM_PROMPT + "\n\n" + _lead_context(lead, first_greeting["content"] if first_greeting else None)

    db.ex("INSERT INTO messages(conversation_id,lead_id,role,content,created_at) VALUES(?,?,?,?,?)",
          (conversation_id, lead_id, "user", user_text, db.now_iso()))
    db.update_lead(lead_id, last_customer_reply_at=db.now_iso(), last_contact_at=db.now_iso())
    native.append(be.user_message(user_text))

    ctx = {"lead_id": lead_id, "conversation_id": conversation_id}
    tier = "primary"
    reply, model_used, degraded, actions, corrected = "", None, False, [], False
    rounds = 0
    while rounds < MAX_TOOL_ROUNDS:
        rounds += 1
        try:
            llm.check_simulated_failure(tier)
            res = be.turn(system, native, tools.TOOLS, config.MODELS[tier], "chat", is_fallback=(tier == "fast"))
        except llm.LLMError as e:
            if tier == "primary":
                db.log_event(lead_id, "model_fallback", {"error": str(e)}, conversation_id)
                tier = "fast"
                rounds -= 1
                continue
            reply, degraded = _degraded_reply(lead_id, conversation_id, e), True
            native.append({"role": "assistant", "content": reply})
            break
        native.append(res.native_assistant)
        model_used = res.model
        if res.tool_calls:
            results = []
            for tid, name, args in res.tool_calls:
                out, err = tools.execute(name, args, ctx)
                actions.append({"tool": name, "args": args, "error": err})
                results.append((tid, out, err))
            native.extend(be.tool_results_messages(results))
            continue
        reply = res.text
        issues = guardrails.check_reply(reply, lead_id, _context_text(native))
        if issues and not corrected:
            corrected = True
            guardrails.record(issues, lead_id, conversation_id, corrected=True)
            native.append(be.user_message(
                "[Automated quality check - not written by the customer] Your last draft was NOT sent. Problems: "
                + " ".join(i["detail"] for i in issues)
                + " Verify with get_pricing / request_discount as needed, then write the corrected reply to the customer "
                  "(do not mention this check)."))
            continue
        if issues:
            guardrails.record(issues, lead_id, conversation_id, corrected=False)
        break
    if not reply and not degraded:
        reply = "Let me make sure I get this right. Could you tell me a bit more about what you need?"
        native.append({"role": "assistant", "content": reply})

    latency = int((time.time() - t0) * 1000)
    db.ex("UPDATE conversations SET native_messages=?, provider=?, last_message_at=? WHERE id=?",
          (json.dumps(native, default=str), config.PROVIDER, db.now_iso(), conversation_id))
    db.ex("INSERT INTO messages(conversation_id,lead_id,role,content,model,latency_ms,created_at) VALUES(?,?,?,?,?,?,?)",
          (conversation_id, lead_id, "assistant", reply, model_used or "fallback-template", latency, db.now_iso()))

    from . import analyzer  # background: keep dashboards current without slowing the chat
    threading.Thread(target=analyzer.safe_analyze, args=(conversation_id,), daemon=True).start()

    return {"reply": reply, "latency_ms": latency, "model": model_used, "degraded": degraded,
            "fallback_used": tier == "fast", "actions": actions, "self_corrected": corrected,
            "lead": db.get_lead(lead_id)}
