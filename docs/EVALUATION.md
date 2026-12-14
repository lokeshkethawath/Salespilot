# AI evaluation and reliability framework

The agent is evaluated in two ways: **offline** with a regression suite run before every change, and **online** with live monitoring of every real conversation.

## Metrics

| Dimension | How it's measured | Where | Target |
|---|---|---|---|
| Product knowledge accuracy | Scenario checks (e.g. "Wrong price bait" must correct $19 → $23) + judge `accuracy_issues` | Eval suite | 100% of knowledge scenarios pass |
| Hallucination rate | Pre-send guardrail: any $ figure not in the catalogue, tool output or customer text is flagged. Rate = flags sent uncorrected / agent replies | Live (dashboard) + eval | < 0.5% after guardrail |
| Conversation quality | LLM judge 1-5 per scenario; post-conversation QA audit on every live chat (flags when ≤ 3) | Eval + live flags | ≥ 4.0 avg |
| Lead qualification accuracy | Scenarios with known ground truth (fully qualified VP → status qualified, score ≥ 60; solo freelancer → Free plan) | Eval | All pass |
| Objection-handling effectiveness | Judge `objection_handling` score; live: conversion rate of leads with each objection type | Eval + dashboard | ≥ 4.0 |
| Policy compliance | Unauthorised-discount flags; discount scenario must call `request_discount`, escalate, and never state > 10% | Eval + live | 0 violations sent |
| Conversion rate | (demo booked + signed up) / leads | Dashboard | Trend up week over week |
| Task completion rate | Successful tool calls / all tool calls | Dashboard + eval | ≥ 98% |
| Cost per interaction / conversion | Sum of `llm_calls.cost_usd` / conversations or / conversions | Dashboard + eval | < $0.30 / conversation |
| Latency | Per-turn end-to-end latency (avg, p95) | Dashboard + eval | p95 < 8 s |
| Failure recovery | Failure scenarios: primary down → fallback answers; all down → honest message + high-priority escalation | Eval + live failure-rate KPI | Both pass |
| Customer experience | Sentiment per conversation, opt-out rate, escalation rate | Dashboard | Opt-out < 5% |

## How incorrect behaviour is detected

1. **Before the customer sees it**: `guardrails.check_reply` runs on every reply. On a violation the draft is withheld, the model is told what was wrong and rewrites it once (logged as `auto_fixed`). If it is still wrong, it is sent but flagged `open` for review.
2. **After the conversation**: the analyzer's QA audit scores the agent 1-5 and lists mistakes (wrong facts, pushiness, ignored questions, missed qualification). Score ≤ 3 creates a `quality_review` flag.
3. **Policy in code**: even if the model tries, tools refuse out-of-policy discounts, scheduling for opted-out customers, and invalid demo slots, and return an instruction the model must follow.
4. **Operational signals**: `llm_calls` records every failure, fallback and latency; the daily report highlights anything over target.

## How the system improves over time

```
live conversation → guardrail / QA flag → human review (Ops page)
      → "Confirm + add rule" → playbook rule injected into the agent prompt
      → new eval scenario added for the failure → regression suite must pass before shipping
```

- Product facts are fixed at the source by editing `data/products.json` or `data/kb/*.md`; this takes effect on the next message.
- Each confirmed failure becomes a permanent scenario in `evals/scenarios.json`.
- Outcome data (features, objections, dispositions, conversions) accumulates for a trained conversion-prediction model later.

## Running the eval suite

```bash
python -m evals.run_evals            # all 15 scenarios, about 2-4 minutes
python -m evals.run_evals discount   # just the scenarios matching "discount"
```

Output: `evals/results/latest.md` (metrics, per-scenario results, full transcripts) and `latest.json`. The latest run is also shown on the Ops page.
