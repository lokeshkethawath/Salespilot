# SalesPilot: an end-to-end AI sales agent (Zoho CRM)

An AI sales agent that takes an inbound lead through to a conversion and reports on the results:

**lead ingestion → AI conversation (qualify, recommend, handle objections, book demo or sign-up) → autonomous consent-aware follow-ups → structured CRM data → automated daily management report**

Reference business: **Zoho CRM** (B2B SaaS). All customer data is synthetic. Not affiliated with Zoho.

## 🔗 Live app: https://salespilot-0gan.onrender.com

| Page | Link |
|---|---|
| Overview + demo scenarios | https://salespilot-0gan.onrender.com/ |
| Customer chat (Aria) | https://salespilot-0gan.onrender.com/chat.html |
| Sales console | https://salespilot-0gan.onrender.com/console.html |
| Dashboard + daily report | https://salespilot-0gan.onrender.com/dashboard.html |
| Ops & AI quality | https://salespilot-0gan.onrender.com/admin.html |
| API docs (Swagger) | https://salespilot-0gan.onrender.com/docs |

Hosted on Render's free tier: the first request after ~15 minutes idle takes 30-60 s while the instance wakes up, and the SQLite database resets on restart (demo data is re-seeded automatically).

AI: **Groq**, `openai/gpt-oss-120b` for conversations and `openai/gpt-oss-20b` for fallback and back-office jobs ([why](docs/MODEL_SELECTION.md)).

## Deliverables

| Deliverable | Where |
|---|---|
| Live, deployed application | https://salespilot-0gan.onrender.com |
| Source code with commit history | this repository |
| Business problem and solution | [docs/BUSINESS.md](docs/BUSINESS.md) |
| System architecture | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Model selection and benchmarking results | [docs/MODEL_SELECTION.md](docs/MODEL_SELECTION.md) |
| AI evaluation framework and results | [docs/EVALUATION.md](docs/EVALUATION.md), [evals/results/latest.md](evals/results/latest.md) (13/15 scenarios pass, full transcripts) |
| Automated reporting dashboard | [/dashboard.html](https://salespilot-0gan.onrender.com/dashboard.html) |
| Sample automated management report | [reports/daily_report_2026-12-14.md](reports/daily_report_2026-12-14.md) |
| Estimated unit economics | [docs/UNIT_ECONOMICS.md](docs/UNIT_ECONOMICS.md) (≈ $0.02 AI cost per lead) |
| Known limitations and improvements | [docs/LIMITATIONS.md](docs/LIMITATIONS.md) |

## Quick start

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env            # then put ONE API key in .env (deployed setup: GROQ_API_KEY)
uvicorn app.main:app --reload --port 8000
```

Open http://localhost:8000. With no key the app runs in **mock mode** (UI, reports and follow-ups work; replies are placeholders).

Run the evaluation suite (needs a key): `python -m evals.run_evals` (on the Groq free tier add `EVAL_PAUSE_S=30` to stay under rate limits)

## What's inside

| Page | What it shows |
|---|---|
| `/chat.html` | Customer chat with "Aria", plus a live CRM side panel and the agent's tool actions |
| `/console.html` | All leads: AI summary, score, intent, objections, disposition, transcripts, follow-ups, outbox, consent |
| `/dashboard.html` | Funnel, conversion, product demand, objections, lost reasons, source performance, AI cost/latency/failures, daily AI management report |
| `/admin.html` | Failure simulation, demo clock, follow-up engine decisions, outbox, escalations, AI-quality review queue, playbook rules, live pricing editor, eval results |

The home page has a **demo script** for every mandatory scenario.

## How the requirements map to the code

| Requirement | Implementation |
|---|---|
| A. Business understanding | [docs/BUSINESS.md](docs/BUSINESS.md) |
| B. Model selection | [docs/MODEL_SELECTION.md](docs/MODEL_SELECTION.md), [app/llm.py](app/llm.py) |
| C. Sales agent | [app/agent.py](app/agent.py) (LLM tool-use loop, no scripts), [app/tools.py](app/tools.py) (11 tools) |
| D. Autonomous follow-ups | [app/followups.py](app/followups.py): rules first (consent, opt-out, caps, quiet hours), then AI decides timing, channel, angle, stop or escalate |
| E. Reporting & BI | [app/reports.py](app/reports.py), [app/analyzer.py](app/analyzer.py), dashboard, daily report at 08:00 → `/reports` + e-mail |
| F. Evaluation & reliability | [docs/EVALUATION.md](docs/EVALUATION.md), [evals/](evals/), [app/guardrails.py](app/guardrails.py), review queue → playbook rules |
| Architecture | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Unit economics | [docs/UNIT_ECONOMICS.md](docs/UNIT_ECONOMICS.md) |
| Limitations | [docs/LIMITATIONS.md](docs/LIMITATIONS.md) |

## Mandatory scenarios

| Scenario | Handled by |
|---|---|
| Interested but undecided | Prompt guidance + trial/demo/callback tools + follow-up planner |
| Comparing competitors | `search_knowledge` competitor chunks (fair comparison) + `get_pricing` |
| Unauthorised discount | `request_discount` enforces policy in code → escalation; guardrail blocks any unapproved "% off" |
| Returning customer | Lead summary from earlier conversations + profile injected into context; returning greeting |
| Incomplete / contradictory info | Agent asks to clarify; `update_lead_profile` also detects contradictions in code (`data_issues`) |
| API / model failure | Primary → fallback model → honest reply + high-priority human escalation; rule-based fallbacks for all back-office AI |
| No further communication | `set_communication_preferences` / STOP keyword on `/api/inbound` → opted out, follow-ups cancelled, consent re-checked at send time |

## Changing things live (expected during evaluation)

- **Prices or products**: Ops page → catalogue editor (or `data/products.json`). Applies to the next message.
- **Knowledge**: edit `data/kb/faq.md`.
- **Agent behaviour**: Ops page → playbook rules (injected into the prompt), or `SYSTEM_PROMPT` in `app/agent.py`.
- **Discount policy**: `discount_policy` in `products.json`; enforced in `tools._t_request_discount`.
- **Model**: `PRIMARY_MODEL` / `FAST_MODEL` / `LLM_PROVIDER` in `.env` (default on Groq: `openai/gpt-oss-120b` / `openai/gpt-oss-20b`).
- **A new tool**: add a schema to `TOOLS` and a `_t_<name>` function in `app/tools.py`.

## Deploying (Render)

1. render.com → **New + → Web Service** → connect this repo (or **New + → Blueprint**, which reads `render.yaml`).
2. Build: `pip install -r requirements.txt` · Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT` · Instance: **Free**.
3. Environment variables: `GROQ_API_KEY` (secret), `PYTHON_VERSION=3.12.7`, `TZ=Asia/Kolkata` (quiet hours, demo slots and the 08:00 report use server time).
4. Every push to `main` redeploys automatically.

## API (selected)

`POST /api/leads` ingest a lead · `POST /api/chat/start` · `POST /api/chat/message` · `POST /api/inbound` e-mail/SMS reply webhook ·
`GET /api/metrics` · `POST /api/reports/generate` · `POST /api/followups/run` · `POST /api/admin/settings` (`simulate_failure`) ·
`POST /api/admin/advance_clock`. Interactive docs at `/docs`.
