# Business understanding: Zoho CRM

> Demo project. Zoho CRM is used as the reference business; all customer data is synthetic and the project is not affiliated with Zoho.

## 1. The business and its offerings

Zoho CRM is a cloud CRM (part of Zoho's 50+ app suite) sold per user per month, self-serve or sales-assisted.

| Plan | Annual billing | Monthly billing | Best for |
|---|---|---|---|
| Free | $0 (max 3 users) | $0 | Micro teams, basic tracking |
| Standard | $14 | $20 | Small teams leaving spreadsheets: scoring, workflows, forecasting |
| Professional | $23 | $35 | Growing teams: Blueprint process, inventory/quotes, unlimited records |
| Enterprise | $40 | $50 | Mid-size: Zia AI, territories, sandbox, portals |
| Ultimate | $52 | $65 | Data-heavy orgs: advanced BI, highest limits |

15-day free trial on paid plans, no card required. Prices: snapshot of the public US pricing page, kept in `data/products.json` (editable live).

## 2. Target customer segments

| Segment | Typical profile | Primary need | Likely plan |
|---|---|---|---|
| Micro / founders | 1-3 users, spreadsheets or notebook | A free, simple contact list | Free |
| SMB sales teams | 5-20 reps, spreadsheets or a basic CRM | Follow-up discipline, pipeline visibility | Standard / Professional |
| Growing mid-market | 20-100 reps, switching from Pipedrive/HubSpot/Salesforce | Process enforcement, forecasting, cost | Professional / Enterprise |
| Field / multi-territory | Distributed teams (medtech, distribution) | Territories, mobile, AI insights | Enterprise |

## 3. Existing sales journey (inbound, sales-assisted)

```
Ad / content / referral → website visit → pricing page / chat / form
   → SDR first response (often hours later) → discovery call → demo with AE
   → trial → proposal / discount negotiation → purchase → onboarding
```

Where it leaks:
- **Speed to lead**: inbound leads wait hours for an SDR; intent decays fast.
- **Inconsistent discovery**: qualification depends on the rep; CRM fields stay empty.
- **Follow-up fatigue**: most leads need several touches; reps stop after 1-2.
- **Discount leakage**: reps concede discounts to close.
- **No visibility into why deals are lost**: lost reasons are rarely recorded.

## 4. Customer pain points and common objections

Pain points: leads lost in spreadsheets, no follow-up reminders, no forecasting, managers can't see pipeline, data spread across tools.

| Objection | How the agent handles it |
|---|---|
| "Too expensive" | Right-size the plan / start with fewer users; annual billing saves ~30-35%; free trial; discounts only within policy via the `request_discount` tool |
| "We're looking at HubSpot / Salesforce / Pipedrive" | Fair comparison from the knowledge base: acknowledge their strengths, specific differentiators, price at equivalent tier |
| "Not the right time" | Low-commitment next step (trial, demo, callback at a time they choose) and an AI-planned follow-up |
| "Migration sounds painful" | Free migration wizard; importers for spreadsheets and major CRMs |
| "I need my boss / co-founder" | Offer a demo for both; summary to share; follow up after their discussion |
| "Is our data safe?" | GDPR, SOC 2, ISO 27001, regional data centres; security questionnaires go to a human |

## 5. Definition of a successful conversion

- **Primary conversion**: a **demo booked** with a product specialist (sales-qualified meeting) **or** a **trial/purchase sign-up started** via the agent.
- **Secondary outcomes**: lead qualified (score ≥ 60 with need and team size known), callback scheduled.
- **Healthy negatives** (also tracked): opted out (respected immediately), unqualified (correctly sent to the Free plan), lost with a recorded reason.

## 6. Where AI creates measurable business value

| Lever | Mechanism | Metric on the dashboard |
|---|---|---|
| Speed to lead | Instant, 24/7 first response and qualification | Engagement rate, reply latency |
| Qualification consistency | Every conversation captures BANT fields into the CRM | Qualification rate, lead score |
| Conversion | Personalised pitch and objection handling, direct demo booking | Conversion rate, demos booked |
| Follow-up coverage | Autonomous, consent-aware follow-ups at the right time and channel | Follow-ups sent, reply/conversion after follow-up |
| Margin protection | Discount policy enforced in code, not by persuasion | Discount escalations, unauthorised-discount flags (should be 0) |
| Management insight | Every conversation becomes structured data, plus a daily AI report | Objections, lost reasons, product demand |
| Cost | ~$0.2 per AI conversation vs ~$10+ per SDR conversation | Cost per conversation / conversion |
