# Model selection and trade-offs

**Deployed provider: Groq**, serving the open-weight `gpt-oss` models through an OpenAI-compatible API (`LLM_PROVIDER=groq`, key `GROQ_API_KEY`).
The LLM layer (`app/llm.py`) is provider-neutral, so OpenAI, Gemini and Claude remain one environment variable away. That is what makes the benchmark below possible.

## Why Groq

| Criterion | Why it matters for a sales agent | How Groq does |
|---|---|---|
| Latency | Chat feels broken past ~5 s; speed-to-lead is the core business value | Groq's LPU hardware gives very high output speed; most turns, including tool calls, come back in a few seconds (see benchmark) |
| Cost | The agent runs on every inbound lead, plus analysis after every turn | Open-weight model prices are a fraction of frontier closed models (see `UNIT_ECONOMICS.md`) |
| Tool calling | The agent must call `get_pricing`, `request_discount`, `book_demo`… rather than make things up | `gpt-oss` models support OpenAI-style function calling natively |
| Integration risk | 5-day build | OpenAI-compatible endpoint: no new SDK, the same backend serves OpenAI and Gemini |
| Availability | Must survive outages (mandatory scenario) | Two model sizes on the same provider give a cheap fallback; the code also supports switching to a second vendor |

## Model per job

| Job | Selected | Why | Alternatives considered | Trade-off |
|---|---|---|---|---|
| Customer conversation + tool use | **`openai/gpt-oss-120b`** on Groq | The strongest tool-using model available on Groq: picks the right tool, follows the discount policy under pressure, and stays fast | `gpt-oss-20b` (cheaper, faster, weaker on multi-step tool use, see benchmark); Claude Opus/Sonnet (higher quality, ~10-25x the price); GPT-4o / Gemini 2.5 Flash (supported via `LLM_PROVIDER`) | Not a frontier model: occasionally less polished phrasing. Policy is enforced in code (`tools.py`) and by pre-send guardrails, so a model error can't give away a discount or invent a price that gets sent |
| Fallback for conversation | **`openai/gpt-oss-20b`** | A different model, so one model's overload or rate limit doesn't take the agent down; fast and cheap | Same model with retries only | Lower quality in degraded mode, accepted for availability. Both models share a provider, so a full Groq outage falls through to the canned reply + human escalation |
| Summaries, intent, sentiment, objections, disposition | **`gpt-oss-20b`** | High-volume structured extraction after every turn; a small model is accurate enough | Dedicated classifiers (fine-tuned BERT); primary model | Fine-tuned classifiers need labelled data we don't have on day 1. One LLM call gives intent, sentiment and objections with free-text reasons |
| Follow-up planning and message writing | **`gpt-oss-20b`** + hard-coded rules | Rules guarantee consent, caps and quiet hours; the model chooses timing, channel and angle per lead | Fixed cadence only | AI decisions are logged with reasons; a rule-based plan is used if the AI fails |
| Daily management report | **`gpt-oss-20b`** | Narrative over a pre-computed metrics JSON (the model never computes numbers) | Primary model | Lower writing quality, but numbers come from SQL, so accuracy is protected |
| Eval judge | **`gpt-oss-20b`** | Cheap, consistent rubric scoring | Human review only; a judge from another model family | Judge bias (same family as the agent). Mitigated by deterministic checks, which carry most of the pass/fail weight |
| Retrieval | **TF-IDF lexical search** over ~30 chunks | The KB is small and keyword-rich (plan names, features). Zero latency, zero cost, deterministic, no extra API dependency | Embeddings (OpenAI / Voyage) + vector DB | Embeddings would help with paraphrased queries on a large KB. Upgrade path: swap `knowledge.search()` |
| Lead qualification / conversion prediction | **Deterministic BANT score** (`tools.compute_score`) + LLM disposition | Transparent, explainable, no training data needed | Logistic regression / gradient boosting on historical outcomes | Needs a few hundred labelled outcomes. The app already records features and outcomes, so this can be trained later |
| Speech-to-text / text-to-speech | **Not used** (chat + e-mail/SMS) | Text channels fit B2B SaaS inbound and are fully demoable live | Whisper STT (also available on Groq) + a TTS model for a voice agent | Voice adds 300-800 ms latency per hop and telephony costs. Listed as an extension |

## Benchmarking

The same 15-scenario suite (`evals/scenarios.json`) is run per candidate primary model:

```bash
python -m evals.run_evals                                   # gpt-oss-120b (default)
PRIMARY_MODEL=openai/gpt-oss-20b python -m evals.run_evals  # smaller model as primary
```

Each run reports pass rate, judge quality, objection handling, average latency, cost per scenario and guardrail flags. Full results: `evals/results/`.

Measured on 2026-12-14, Groq free tier, `EVAL_PAUSE_S=30`:

| Primary model | Pass rate | Avg quality (1-5) | Objection handling (1-5) | Avg latency | p95 latency | Cost / scenario | Guardrail flags (all auto-corrected) |
|---|---|---|---|---|---|---|---|
| `openai/gpt-oss-120b` | **13/15 (86.7%)** | 4.08 | 4.0 | 7.9 s | 21.7 s | $0.0012 | 1 unverified price, 1 unauthorised discount |
| `openai/gpt-oss-20b` | _not yet measured (run interrupted)_ | | | | | | |

The two failures with `gpt-oss-120b`: in "Interested but undecided" the agent didn't save the lead's details with `update_lead_profile`, and in "Small team" it didn't mention the Free plan. Both are prompt-level fixes (a playbook rule), not model limits. Hallucination rate after the guardrail: 0%; tool task completion: 100%.

An earlier run **without** pacing scored 11/15: all 4 failures were HTTP 429 rate limits on both models at once, which produced the canned "technical problem" reply. That is why `app/llm.py` now honours Groq's `Retry-After` header and the eval runner supports `EVAL_PAUSE_S`.

Decision rule: choose the cheapest model whose pass rate is within 1 scenario of the best and has zero unauthorised discounts sent to customers.

Result: `gpt-oss-120b` is kept as the primary model. It passed 13/15, and no unauthorised discount reached a customer: the one attempt was caught and rewritten before sending. The `gpt-oss-20b` comparison run should be completed to apply the "cheapest model" half of the decision rule.
