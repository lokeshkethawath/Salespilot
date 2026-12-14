# Known limitations and improvement opportunities

## Limitations (honest list)

| Area | Limitation | Impact | Improvement |
|---|---|---|---|
| Channels | E-mail/SMS sending is **simulated** (outbox table); inbound replies arrive via `/api/inbound` rather than real providers | Can't reach real phones/inboxes (intentional: no unsolicited contact) | SendGrid / Twilio / WhatsApp Business API + delivery and reply webhooks |
| Voice | No voice channel | Misses phone-first buyers | STT (Deepgram/Whisper) + TTS (ElevenLabs) over Twilio Media Streams |
| Data | Synthetic leads; 14-day synthetic history so the dashboard has volume | Dashboard numbers are illustrative until real traffic | Connect to real CRM via the Zoho CRM API; clear synthetic history from the Ops page |
| Pricing | Prices are a snapshot of public list prices; competitor prices are approximate | Could go stale | Scheduled sync from a pricing source of truth; competitor facts reviewed monthly |
| Retrieval | Lexical TF-IDF; weaker on paraphrases | Some phrasings may miss the right chunk | Embeddings + reranker once the KB grows past ~100 docs |
| Lead scoring | Rule-based BANT score, not a trained model | Less predictive than a learned model | Train a conversion model on recorded features and outcomes after ~300 outcomes |
| Guardrails | Price check is numeric/regex; it can't catch every wrong feature claim | Feature hallucinations rely on the QA audit (after the fact) | Claim-level verification against the KB (LLM-as-verifier) before sending |
| Time zones | Demo slots and quiet hours use server time | Wrong local times for international leads | Store the lead's time zone (from form/IP) and convert |
| Scale | SQLite + in-process scheduler thread; single instance | Not horizontally scalable | Postgres + a job queue + stateless API instances |
| Security | No authentication on the console/ops pages | Fine for a demo, not for production | SSO + role-based access; PII encryption at rest |
| Evals | 15 scenarios; LLM judge from the same model family | Limited coverage; possible judge bias | Grow from real failures; periodic human-labelled samples; cross-family judge |
| Model provider | Groq free tier has tight per-minute token limits (HTTP 429 seen in testing); no prompt caching assumed in cost figures | Bursts of traffic push turns onto the fallback model or the canned reply | Paid Groq tier, or a second provider as cross-vendor fallback (the LLM layer already supports OpenAI/Gemini/Claude) |
| Analysis cost | Analyzer runs after every turn | Small extra cost per turn | Debounce: analyze on conversation idle/end only |

## Next improvements by business impact

1. Real channel integrations (e-mail + WhatsApp) with reply webhooks: unlocks true multi-channel follow-up.
2. Trained conversion-prediction model: prioritise human attention on the highest-value leads.
3. A/B testing of prompts and playbook rules against conversion rate (not just eval pass rate).
4. Voice agent for inbound calls.
5. Two-way sync with the real Zoho CRM (leads, deals, activities).
