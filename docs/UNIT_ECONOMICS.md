# Estimated unit economics

All figures are **estimates** from list token prices and assumed conversation sizes. The dashboard and the eval run show the **measured** values from `llm_calls`; replace these assumptions with measured numbers once you have real traffic.

## Assumptions

- Average chat: 8 customer turns; about 1.6 model calls per turn (tool loops) → ~13 primary-model calls.
- Average input per call ~7,000 tokens (system prompt + tools ≈ 3.5k, plus growing history). **No prompt-cache discount assumed** (conservative).
- Average output per call ~300 tokens (reply + tool calls + reasoning).
- Groq prices per 1M tokens used in the app's cost tracking (`config.MODEL_PRICES`): `gpt-oss-120b` $0.15 in / $0.60 out; `gpt-oss-20b` $0.075 / $0.30. Check groq.com/pricing before quoting: list prices change.

## Cost per conversation

| Item | Calls | Calculation | Cost |
|---|---|---|---|
| Conversation (`gpt-oss-120b`) | 13 | 13 × (7,000 × $0.15 + 300 × $0.60) / 1M | **~$0.016** |
| Post-turn analysis (`gpt-oss-20b`) | 8 | 8 × (3,000 × $0.075 + 400 × $0.30) / 1M | ~$0.003 |
| Follow-up plan + message (`gpt-oss-20b`), per touch | 2 | ~(4,000 × $0.075 + 500 × $0.30) / 1M | ~$0.0005 |
| Daily report (`gpt-oss-20b`), per day | 1 | ~(6,000 × $0.075 + 1,500 × $0.30) / 1M | ~$0.001 / day |
| **Total per AI-handled lead** (incl. up to 4 follow-ups) | | | **≈ $0.02** |

For comparison, the same traffic on Claude Opus 5.5 ($4 / $20, with prompt caching) is ≈ $0.22 per lead, about 11x more. See `MODEL_SELECTION.md` for the quality side of that trade-off.

**Measured:** the eval suite logs real token usage for every call. See the cost columns in the benchmark table in `MODEL_SELECTION.md` and the AI cost tiles on the dashboard.

## Cost per conversion

At a 25-30% conversion rate of engaged leads (demo booked or signup), AI cost per conversion is **≈ $0.07-0.08**.

## Comparison with a human SDR

| | Human SDR | AI agent |
|---|---|---|
| Fully loaded cost | ~$5,000-7,000 / month | ~$0.02 / conversation + hosting (~$25 / month) |
| Conversations / month | ~300-500 | Unlimited, 24/7, instant response |
| Cost per conversation | ~$12-20 | ~$0.02 |
| Speed to lead | Minutes to hours | Seconds |

## Value side

Average deal (Professional, 10 users, annual) ≈ 10 × $23 × 12 = **$2,760 ACV**. One extra conversion per ~100,000 AI conversations pays for all of their AI cost; the AI bill is effectively a rounding error next to hosting. The real lever is **speed to lead and follow-up coverage**: answering inbound leads in seconds and following up consistently.

## Cost controls built in

- Small open-weight models on Groq: the cheapest tier that passes the eval suite (see the decision rule in `MODEL_SELECTION.md`).
- Prompt caching of the static prompt when running on Claude; `low` effort on Claude.
- Cheap model for every high-volume back-office job.
- Hard cap of 8 tool rounds per turn; capped follow-ups per lead (`MAX_FOLLOWUPS`).
- Cost per conversation and per conversion tracked on the dashboard and in the daily report.
