# Voice AI Agent

Confirms home appliance repair visits by phone (text simulation, mock data only).
Built in stages. **Done so far: Stage 1, databases and mock data.**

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
