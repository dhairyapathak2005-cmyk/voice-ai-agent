# Voice AI Agent

Confirms home appliance repair visits by phone (text simulation, mock data only).
Built in stages. **Done so far: databases and mock data (1), calling agent (2).**

## Setup (Windows PowerShell)

Needs Docker Desktop and a Python 3.11 conda environment.

```powershell
conda activate voice-agent
pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }   # then add your keys
docker compose up -d --wait
python -m app.setup_db    # WARNING: resets the tables to the mock data
python -m app.show_db     # counts, schedule, double-booking attempt
python -m pytest -v
```

`docker compose down` stops the databases and keeps the data.

## No double booking

`schedule` has a partial unique index on technician + date + slot, for rows
where the status is `booked`. PostgreSQL itself rejects a second booking.
Cancelled rows stay as history and do not block the slot.

## Calling agent

Plain Python, no LLM. It speaks Hindi or English, based on the customer.

```powershell
python -m app.demo_calls       # scripted calls; changes are undone at the end
python -m app.calling_agent 1  # you play the customer of visit 1; saves for real
python -m app.calling_agent    # calls every pending visit
```

When typing, press Enter on an empty line for "no answer".

| Customer | Visit status | Slot | Next step |
|---|---|---|---|
| Presses 1 | confirmed | kept | detail agent |
| Presses 2 | cancelled | freed | decision agent |
| Presses 3 | pending, until a new slot is agreed | kept | detail agent |
| Wrong key 3 times (menu repeated twice) | needs_human | kept | human |
| No answer twice | unconfirmed | kept | human |
| Marked do_not_call | needs_human | kept | human, no call made |

Every reply is one row in `call_responses`.
