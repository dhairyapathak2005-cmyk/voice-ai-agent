# Voice AI Agent

A small AI agent system for a home appliance repair service. It calls tomorrow's
10 customers, confirms each visit, collects details in Hindi, English or Hinglish,
and builds the technician schedule. Unclear and urgent cases go to a human.
It is a **text simulation with mock data only**: no real phone calls.

**The main idea:** the LLM only *understands language*. Plain Python rules make every
*decision*, so the results are predictable, testable and easy to explain.

## Submission items

| Item | Where |
|---|---|
| Demo video (3 minutes) | [Watch on Google Drive](https://drive.google.com/file/d/1UFpYLx2pxjw6Gif5kHa4IJa91Ju5tfGf/view?usp=sharing) |
| Flow diagram | [docs/flow_diagram.png](docs/flow_diagram.png) and [Mermaid text](docs/flow_diagram.mmd) |
| Integration design (one page) | [docs/integration_design.md](docs/integration_design.md) and [PDF](docs/integration_design.pdf) |
| Results for the 8 test cases | [docs/test_results.md](docs/test_results.md) |
| Two LangSmith traces | [docs/langsmith_traces.md](docs/langsmith_traces.md) |
| 10 fine-tuning samples (JSONL) | [data/fine_tuning.jsonl](data/fine_tuning.jsonl) |
| FAQ and price list | [data/faq.json](data/faq.json) |
| Table schema | [sql/schema.sql](sql/schema.sql) |

## Flow

![Flow diagram](docs/flow_diagram.png)

| Step | File | What it does |
|---|---|---|
| Calling agent | `app/calling_agent.py` | The 1/2/3 menu. Saves every reply, including no answer and wrong key |
| Detail agent | `app/detail_agent.py` | Asks for the problem, landmark and slot. Gemini turns replies into JSON |
| RAG | `app/rag.py` | ChromaDB finds FAQ entries, Gemini picks one, Python gives its written answer. Gemini never writes a price |
| Danger and "do not call" words | `app/keywords.py` | Work even if Gemini is down |
| Decision agent | `app/decision_agent.py` | Keeps, frees or sends to a human, with a one-line reason. Fills free slots from the waiting list, longest waiting first |
| Graph | `app/graph.py` | LangGraph state, conditional routing, and one `interrupt()` for all human cases |

## Setup

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) (running),
Python 3.11 and about 3 GB of disk space. Ports 5432 and 27017 must be free.
On a Mac, PyTorch needs Apple silicon and macOS 14 or newer.

**Windows (PowerShell)**

```powershell
git clone https://github.com/dhairyapathak2005-cmyk/voice-ai-agent.git
cd voice-ai-agent
py -3.11 -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
docker compose up -d --wait
python -m app.setup_db
```

If activating is blocked, first run `Set-ExecutionPolicy -Scope Process RemoteSigned`.
With conda, use `conda create -n voice-agent python=3.11` and `conda activate voice-agent`
instead of the two venv lines.

**Mac or Linux**

```bash
git clone https://github.com/dhairyapathak2005-cmyk/voice-ai-agent.git
cd voice-ai-agent
python3.11 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
docker compose up -d --wait
python -m app.setup_db
```

**Keys (optional).** The fake LLM and the tests need no keys. For real Gemini or
LangSmith, put your keys in `.env`. `LANGSMITH_ENDPOINT` depends on your LangSmith region:
the example is for AWS US. For the default US region, delete that line. A wrong region
gives "403 Forbidden", even if the key is correct.

## Run

```
python -m app.run_all                 # 10 scripted customers, fake LLM; changes are undone
python -m app.run_all --ask           # the same, but you make the human choices
python -m app.run_all --real-llm      # the same, with real Gemini (about 12 calls)
python -m app.run_all --save          # WARNING: resets the mock data, then saves the results
python -m app.show_db                 # counts, tomorrow's schedule, a rejected double booking
python -m app.show_logs               # after --save: one MongoDB document and the human cases
python -m app.talk 1                  # you play the customer of visit 1 (needs a Gemini key)
```

| More | Command |
|---|---|
| Tests, no keys needed | `python -m pytest` |
| Tests with real Gemini | `python -m pytest -m real_llm` |
| Write the 8-case results again | `python -m app.make_test_results --real-llm` |
| Send a run to LangSmith | `python -m app.run_all --real-llm --trace` |
| Failure demo: error, retry, human | `python -m app.run_all --fail-demo` |
| Reset the mock data | `python -m app.setup_db` |
| Stop the databases, keep the data | `docker compose down` |

The first run with RAG downloads a search model (about 0.5 GB).

## Which database holds what, and why

| Data | Database | Why it belongs there |
|---|---|---|
| Customers, technicians, visits, waiting list | PostgreSQL | Fixed columns, linked to each other. Foreign keys stop a visit without a customer |
| Schedule | PostgreSQL | Needs unique indexes and transactions, so a slot cannot be booked twice |
| Call responses (key pressed, no answer) | PostgreSQL | Small rows of the same shape, linked to a visit and easy to count |
| Call transcripts | MongoDB | Every call has a different length. One document holds the whole conversation |
| Extracted JSON | MongoDB | Already JSON, and its fields may change when the prompt changes |
| Agent decision logs | MongoDB | Only added, never changed. Each agent can log different fields |

If MongoDB is down, the program prints one warning and the calls continue.

## Table schema

The full version, with all checks, is in [sql/schema.sql](sql/schema.sql).

| Table | Columns |
|---|---|
| `customers` | id, name, phone (unique), language, address, do_not_call |
| `technicians` | id, name |
| `visits` | id, customer_id → customers, appliance, problem, landmark, is_urgent, status, human_reason, human_choice, decision, decision_reason |
| `schedule` | id, technician_id → technicians, visit_id → visits, visit_date, slot, status, reason |
| `waiting_list` | id, customer_id → customers, appliance, problem, preferred_slot, status, added_at, visit_id → visits, decision_reason |
| `call_responses` | id, visit_id → visits, attempt, response_type, raw_input, created_at |

### Tomorrow's schedule by technician

`python -m app.show_db` runs this query, from [sql/tomorrow_schedule.sql](sql/tomorrow_schedule.sql):

```sql
SELECT t.name AS technician, s.slot, c.name AS customer, v.appliance, v.status AS visit_status
FROM schedule s
JOIN technicians t ON t.id = s.technician_id
JOIN visits v      ON v.id = s.visit_id
JOIN customers c   ON c.id = v.customer_id
WHERE s.visit_date = CURRENT_DATE + 1
  AND s.status = 'booked'
ORDER BY t.id, array_position(ARRAY['9-11', '11-1', '2-4', '4-6'], s.slot);
```

### How double booking is prevented

```sql
CREATE UNIQUE INDEX one_booking_per_technician_slot
    ON schedule (technician_id, visit_date, slot)
    WHERE status = 'booked';
```

PostgreSQL itself rejects a second booking, so even a bug in the Python code cannot
double-book. The index only looks at `booked` rows, so a cancelled slot can be used again.
A second index stops one visit from being booked in two places. The tests are in
[tests/test_database.py](tests/test_database.py).

## MongoDB

There are two collections, `calls` and `decisions`. Every document has a `run_id`.
One saved call (the transcript is shortened here):

```json
{
  "run_id": "20261227-183944-8c88",
  "visit_id": 1,
  "outcome": "completed",
  "next_step": "decision_agent",
  "reason": "All details collected; slot 9-11.",
  "extracted": [
    {
      "problem": "Machine not draining", "landmark": "Hanuman Mandir", "preferred_slot": "9-11",
      "language": "hinglish", "intent": "give_details", "question": null,
      "is_urgent": false, "needs_clarification": false
    }
  ],
  "transcript": [
    {"speaker": "customer", "text": "1"},
    {"speaker": "agent", "text": "धन्यवाद। कल (9-11) की आपकी विज़िट कन्फ़र्म हो गई है।"},
    {"speaker": "customer", "text": "Machine paani nahi nikal rahi, Hanuman mandir ke paas, 9-11 theek hai"}
  ],
  "saved_at": "2026-12-27 13:09:44"
}
```

Cases sent to a human (`python -m app.show_logs` runs this for the latest run):

```js
db.decisions.find({ run_id: "20261227-183944-8c88", agent: "decision_agent", decision: "human" })
```

## Known limits

- Text simulation only: no phone line, speech recognition or voice.
- It only plans tomorrow. "Come next week" goes to a human.
- Danger words are cautious: "there is no smoke" also goes to a human.
- Waiting-list customers are booked but not called yet, so their visits stay `pending`.
- The pause for the human is kept in memory. Closing the program during it loses that run.
- Gemini's free quota is small. If it fails twice, the customer goes to a human.
- Tests need the Docker databases to be running.

## AI tools

AI coding tools (Claude Code) were used to build this project.
