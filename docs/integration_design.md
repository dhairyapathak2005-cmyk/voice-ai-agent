# Integration design: voice agent + existing booking platform

This page is a design only. The booking platform stays the **owner of every visit**; the voice agent only asks for changes.

```mermaid
flowchart LR
  BP["Booking platform<br/>(existing)"] -- "1 webhook: visit.created,<br/>changed, cancelled" --> IN["Webhook receiver<br/>check signature, store event"]
  IN --> PG[("PostgreSQL<br/>visits, schedule,<br/>webhook_events, outbox")]
  PG -- "2 due calls" --> AG["Voice agent<br/>(LangGraph worker)"]
  AG <-- "3 call API and<br/>key/speech webhooks" --> TEL["Telephony<br/>(Exotel or Twilio)"]
  AG <--> LLM["Gemini + FAQ search"]
  AG --> MG[("MongoDB<br/>transcripts,<br/>decision logs")]
  AG -- "4 results" --> PG
  PG -- "5 outbox sender:<br/>PATCH visit" --> BP
  AG -- "urgent, unclear" --> HQ["Human queue<br/>(staff screen)"]
  HQ -- "keep, free, callback" --> PG
```

## APIs

| Direction | Call | Purpose |
|---|---|---|
| We call the platform | `GET /visits?date=…`, `GET /availability?date=…` | Nightly check that we have every visit and the real free slots |
| We call the platform | `PATCH /visits/{id}` | Confirm, cancel or move a visit. If the slot was taken it answers **409**, and we offer another slot |
| Platform or staff call us | `POST /call-runs`, `POST /human-cases/{id}/decision` | Start tomorrow's calls; save the human's choice |

## Webhooks

- **In, from the platform:** `visit.created`, `visit.changed`, `visit.cancelled`. **In, from telephony:** key pressed, speech text, no answer.
- **Signature:** HMAC-SHA256 of the raw body and a timestamp, with a shared secret. A wrong signature, or one older than 5 minutes, gets 401.
- **Fast reply:** store the event, answer 200, then do the work in the background. A repeated `event_id` is ignored.

## Database tables

| Table | Use |
|---|---|
| `customers`, `visits`, `schedule`, `waiting_list`, … (built) | As in this project, plus an `external_id` that links each row to the platform |
| `webhook_events` (new) | Unique `event_id`, payload, status: each event is handled once |
| `outbox` (new) | Unique `idempotency_key`, request, attempts, next try. Saved in the **same transaction** as the visit change, so no update is lost |
| `human_cases` (new) | Reason, urgency, assigned person, choice |

## Failure handling

- **Retries with backoff:** wait 1, 2, 4, 8, 16 seconds plus a random extra. Only for timeouts, 429 and 5xx. After 5 tries: human queue and an alert.
- **Idempotency key:** `visit id + action + version` goes with every change and every call request, so a retry cannot cancel, book or dial twice.

| If this is down | Then |
|---|---|
| Booking platform | Changes wait in the outbox and are sent later. New slots are "requested", not promised |
| Telephony | Pause calls and retry. One hour before calling hours end, the rest go to the human queue |
| Gemini | The 1/2/3 menu and the danger words still work. Free-text replies go to the human queue |
| MongoDB | Calls continue, with a warning. Only logs are lost |
| PostgreSQL | **Stop calling**: we must not promise what we cannot save |
