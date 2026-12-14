# System architecture

```mermaid
flowchart LR
  subgraph Channels
    W[Website chat UI] --> API
    IN[Inbound e-mail/SMS webhook<br>/api/inbound] --> API
    F[Lead forms / CSV / API<br>/api/leads] --> API
  end
  API[FastAPI app] --> AG[Sales agent loop<br>app/agent.py]
  AG -->|tool calls| T[Tools<br>pricing, KB search, profile, discount,<br>demo booking, signup, callback,<br>escalation, opt-out]
  AG --> G[Guardrails<br>price + discount checks,<br>self-correction]
  AG --> L[LLM layer<br>primary → fallback → safe reply]
  T --> DB[(SQLite<br>leads, conversations, events,<br>follow-ups, outbox, escalations,<br>llm_calls, flags, reports)]
  T --> KB[Product catalogue + KB<br>data/products.json, data/kb]
  AG -. background .-> AN[Analyzer<br>summary, intent, objections,<br>disposition, QA audit]
  SCH[Scheduler thread] --> FU[Follow-up engine<br>rules + AI planner + AI writer]
  SCH --> RP[Daily report<br>metrics + AI narrative]
  FU --> OB[Outbox e-mail/SMS<br>simulated]
  RP --> OB
  RP --> FILES[/reports/*.md/]
  DB --> DASH[Dashboard / Console / Ops UI]
```

## Components

| Component | File | Responsibility |
|---|---|---|
| API and UI server | `app/main.py` | REST API, static UI, scheduler start-up |
| Agent loop | `app/agent.py` | System prompt + lead context, tool-use loop, fallback, guardrail self-correction, persistence |
| Tools | `app/tools.py` | Business actions; **policy enforced in code** (discount limits, status transitions, consent, scoring) |
| Guardrails | `app/guardrails.py` | Pre-send checks for invented prices and unauthorised discounts |
| LLM layer | `app/llm.py` | Groq (OpenAI-compatible, the deployed provider) / OpenAI / Gemini / Claude (native SDK) / Mock; cost + latency logging; failure simulation |
| Knowledge | `app/knowledge.py` | Live catalogue, TF-IDF retrieval, allowed price points |
| Analyzer | `app/analyzer.py` | Conversation → structured CRM data; rule-based fallback |
| Follow-up engine | `app/followups.py` | Plan (rules → AI), send due touches, consent re-check at send time |
| Reporting | `app/reports.py` | Metrics, daily AI management report, delivery (file, outbox, optional SMTP) |
| Evals | `evals/` | Scenario suite with deterministic checks and an LLM judge |

## Key design decisions

1. **The model decides the conversation, code enforces policy.** The LLM chooses what to say and which tool to call. Discount limits, opt-out, consent, lead status and scoring are enforced in deterministic code, so a jailbreak or model error can't give away a 40% discount or message an opted-out customer.
2. **Three-level failure recovery.** Primary model → fast model (fallback) → honest canned reply, with a high-priority human escalation. Back-office jobs (analysis, follow-ups, reports) all have rule-based fallbacks.
3. **Verify before sending.** Every reply is checked against the catalogue and tool outputs. On a violation the draft is withheld and the model rewrites it once; the event is logged for human review.
4. **Learning loop.** Flags (guardrail and post-conversation QA audit) go to a human review queue. Confirmed issues become playbook rules injected into the agent prompt. The eval suite is the regression test.
5. **Context across interactions.** Each conversation's native message history (including tool calls) is stored. Per-conversation summaries are concatenated into the lead summary, which the agent receives when a customer returns.
6. **Demo clock.** A time offset lets the follow-up engine's multi-day behaviour be shown live.

## Data model (main tables)

`leads` (profile, BANT, status, score, consent, AI summary/intent/objections/disposition) ·
`conversations` (native message history, summary) · `messages` · `events` (audit log of every tool action) ·
`followups` · `outbox` · `escalations` · `llm_calls` (tokens, cost, latency, success, fallback) ·
`ai_flags` · `playbook_rules` · `reports` · `eval_runs` · `settings`

## Production path (not built in 5 days)

SQLite → Postgres; scheduler thread → a job queue (Celery or Cloud Tasks); simulated outbox → SendGrid/Twilio/WhatsApp Business API with delivery webhooks; auth on the console; real CRM sync (Zoho CRM REST API) instead of the local leads table.
