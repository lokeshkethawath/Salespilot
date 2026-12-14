# Estimated unit economics

All figures are **estimates** from list token prices and assumed conversation sizes. The dashboard and the eval run show the **measured** values from `llm_calls`; replace these assumptions with measured numbers once you have real traffic.

## Assumptions

- Average chat: 8 customer turns; about 1.6 model calls per turn (tool loops) → ~13 primary-model calls.
- Average input per call ~7,000 tokens (system prompt + tools ≈ 3.5k, plus growing history); ~70% served from prompt cache (billed at 0.1x).
- Average output per call ~300 tokens (reply + tool calls + brief thinking at `low` effort).
- Prices per 1M tokens: Opus 5.5 $4 in / $20 out; Sonnet 5.5 $2 / $10; Haiku 5.5 $0.10 / $0.50.

## Cost per conversation

| Item | Calls | Calculation | Cost |
|---|---|---|---|
| Conversation (Opus 5.5) | 13 | 13 × [7,000 × (0.3 × $4 + 0.7 × $0.4) + 300 × $20] / 1M | **~$0.21** |
| Post-turn analysis (Haiku 5.5) | 8 | 8 × (3,000 × $0.10 + 400 × $0.50) / 1M | ~$0.004 |
| Follow-up plan + message (Haiku), per touch | 2 | ~(4,000 × $0.10 + 500 × $0.50) / 1M | ~$0.001 |
| Daily report (Haiku), per day | 1 | ~(6,000 × $0.10 + 1,500 × $0.50) / 1M | ~$0.0014 / day |
| **Total per AI-handled lead** | | | **≈ $0.22** |

With Sonnet 5.5 as the primary model: ≈ $0.11. With Haiku 5.5: ≈ $0.01 (with a quality trade-off; see MODEL_SELECTION.md).

## Cost per conversion

At a 25-30% conversion rate of engaged leads (demo booked or signup), AI cost per conversion is **≈ $0.75-0.90**.

## Comparison with a human SDR

| | Human SDR | AI agent |
|---|---|---|
| Fully loaded cost | ~$5,000-7,000 / month | ~$0.22 / conversation + hosting (~$25 / month) |
| Conversations / month | ~300-500 | Unlimited, 24/7, instant response |
| Cost per conversation | ~$12-20 | ~$0.22 |
| Speed to lead | Minutes to hours | Seconds |

## Value side

Average deal (Professional, 10 users, annual) ≈ 10 × $23 × 12 = **$2,760 ACV**. One extra conversion per ~3,000 AI conversations pays for all of their AI cost. The real lever is **speed to lead and follow-up coverage**: answering inbound leads in seconds and following up consistently.

## Cost controls built in

- Prompt caching of the static system prompt and tool definitions.
- `low` effort on the conversational model.
- Cheap model for every high-volume back-office job.
- Hard cap of 8 tool rounds per turn; capped follow-ups per lead (`MAX_FOLLOWUPS`).
- Cost per conversation and per conversion tracked on the dashboard and in the daily report.
