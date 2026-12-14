# Model selection and trade-offs

| Job | Selected | Why | Alternatives considered | Trade-off |
|---|---|---|---|---|
| Customer conversation + tool use | **Claude Opus 5.5** (`claude-opus-5-5`), effort `low` | Best instruction following and tool-use reliability: the agent must pick the right tool, never invent prices, and respect policy under pressure (discount haggling, competitor bait). Mistakes here cost revenue or trust. `low` effort keeps latency acceptable for chat. | Claude Sonnet 5.5 (half the price, slightly lower reasoning); Haiku 5.5 (~40x cheaper, weaker on multi-step tool use); GPT-4o / Gemini 2.5 Flash (supported via `LLM_PROVIDER`) | Highest cost per token, mitigated by prompt caching (static system prompt + tools are cached) and low effort. Swap to Sonnet with one env var if evals show equal quality. |
| Fallback for conversation | **Claude Haiku 5.5** | Different model, so a model-specific outage or overload doesn't take the agent down; fast and cheap | Same model with retries only | Lower quality in degraded mode, accepted for availability |
| Refusal handling | Server-side `fallbacks: "default"` (beta `server-side-fallback-2026-07-01`) | If the primary declines a request, the API re-runs it on a fallback model within the same call | Client-side retry | Beta feature |
| Summaries, intent, sentiment, objections, disposition | **Claude Haiku 5.5** | High-volume structured extraction runs after every turn; a small model is accurate enough and costs ~$0.0005 per analysis | Dedicated classifiers (fine-tuned BERT); primary model | Fine-tuned classifiers need labelled data we don't have on day 1. An LLM gives intent, sentiment and objections in one call, with free-text reasons. |
| Follow-up planning and message writing | **Claude Haiku 5.5** + hard-coded rules | Rules guarantee consent, caps and quiet hours; the model chooses timing, channel and angle per lead | Fixed cadence only | AI decisions are logged with their reasons, and a rule-based plan is used if the AI fails |
| Daily management report | **Claude Haiku 5.5** | Narrative over a pre-computed metrics JSON (the model never computes numbers) | Primary model | Lower writing quality, but numbers come from SQL, so accuracy is protected |
| Eval judge | **Claude Haiku 5.5** | Cheap, consistent rubric scoring | Human review only | Judge bias. Mitigated by deterministic checks, which carry most of the pass/fail weight |
| Retrieval | **TF-IDF lexical search** over ~30 chunks | The KB is small and keyword-rich (plan names, features). Zero latency, zero cost, deterministic, no extra API dependency | Embeddings (Voyage / OpenAI) + vector DB | Embeddings would help with paraphrased queries on a large KB. Upgrade path: swap `knowledge.search()` |
| Lead qualification / conversion prediction | **Deterministic BANT score** (`tools.compute_score`) + LLM disposition | Transparent, explainable, no training data needed | Logistic regression / gradient boosting on historical outcomes | Needs a few hundred labelled outcomes. The app already records features and outcomes, so this can be trained later |
| Speech-to-text / text-to-speech | **Not used** (chat + e-mail/SMS) | Text channels fit B2B SaaS inbound and are fully demoable live | Deepgram / Whisper STT + ElevenLabs TTS for a voice agent | Voice adds 300-800 ms latency per hop and telephony costs. Listed as an extension |

## Benchmarking method

The same 15-scenario suite (`evals/scenarios.json`) is run per candidate model:

```bash
PRIMARY_MODEL=claude-opus-5-5   python -m evals.run_evals
PRIMARY_MODEL=claude-sonnet-5-5 python -m evals.run_evals
PRIMARY_MODEL=claude-haiku-5-5  python -m evals.run_evals
```

Each run reports pass rate, judge quality, objection handling, average and p95 latency, cost per scenario, and guardrail flags. Fill in the table below from `evals/results/latest.md` after each run (results are not filled in until they are actually measured):

| Primary model | Pass rate | Avg quality (1-5) | Avg latency | p95 latency | Cost / scenario | Guardrail flags |
|---|---|---|---|---|---|---|
| claude-opus-5-5 | _run_ | | | | | |
| claude-sonnet-5-5 | _run_ | | | | | |
| claude-haiku-5-5 | _run_ | | | | | |

Decision rule: choose the cheapest model whose pass rate is within 1 scenario of the best and has zero unauthorised-discount flags.
