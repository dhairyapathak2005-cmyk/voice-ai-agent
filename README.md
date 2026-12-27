# Voice AI Agent

Confirms home appliance repair visits by phone (text simulation, mock data only).
Built in stages. **Done so far: databases and mock data (1), calling agent (2), detail agent (3), RAG (4), decision agent (5), LangGraph (6), MongoDB logs and LangSmith (7).**

## Run everything

```powershell
python -m app.run_all              # 10 scripted customers, fake LLM; changes are undone
python -m app.run_all --ask        # the same, but you make the human choices
python -m app.run_all --real-llm   # the same, with real Gemini (about 12 calls)
python -m app.run_all --save       # WARNING: resets the mock data, then saves the results
python -m app.show_logs            # one MongoDB document, and the cases sent to a human
```

![Flow diagram](docs/flow_diagram.png)

The same diagram as text: [docs/flow_diagram.mmd](docs/flow_diagram.mmd)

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

## Detail agent

Collects the problem, landmark and time slot in Hindi, English or Hinglish.
Gemini (through LangChain) only turns each reply into JSON. Python rules decide.

```powershell
python -m app.talk 1           # you play the customer; saves for real
python -m app.demo_details     # scripted calls with real Gemini; changes are undone
python -m pytest               # fake LLM, uses no quota
python -m pytest -m real_llm   # one real Gemini call
```

| Customer | What happens |
|---|---|
| Vague time | Offers the free slots once, then a human |
| Slot is full | Says so and offers the free slots |
| "I will not be home" | Frees the slot and offers other free slots |
| Burning smell, smoke, spark, shock | Safety message, `is_urgent` is set, human |
| "Do not call me again" | Sets `do_not_call`; a human decides about the visit |
| Asks a question | Answers from the FAQ, or a human if it is not there (or after 5 questions) |
| LLM fails twice | Human (a rate limit waits up to 40 seconds before the retry) |

The model is `gemini-3.5-flash-lite`. Set `GEMINI_MODEL` in `.env` to change it.
`data/fine_tuning.jsonl` has 10 sample training examples in the same JSON format.

## RAG: answering questions

`data/faq.json` has 15 entries, each with the question in English, Hindi and
Hinglish and a written answer in English and Hindi. It has the visit charge,
but no total repair cost, because that depends on the fault.

1. **Search:** a small multilingual model turns the question into numbers, and
   ChromaDB finds the 3 closest entries.
2. **Choose:** Gemini picks the one entry that answers the question, or none.
3. **Answer:** Python reads out that entry's written answer in the customer's
   language. If there is none, it says so and sends the customer to a human.

Gemini never writes the answer itself, so it cannot invent a price.

If there is a D: drive, the search model (about 0.5 GB) is saved in
`D:\ai-cache\huggingface`; otherwise in the default Hugging Face folder.

```powershell
python -m app.demo_details --questions   # real Gemini; changes are undone
```

## Decision agent

Plain Python rules, no LLM. Run it once, after all the calls are finished.

```powershell
python -m app.decision_agent   # decides, saves and prints for real
python -m app.demo_decision    # 10 scripted calls, then decides twice; no quota, changes are undone
```

| Visit | Decision |
|---|---|
| Urgent | `human`, at the top of the list; slot kept |
| Cancelled | `free` |
| do_not_call, no answer, unclear, unknown question, LLM failure, unfinished call | `human`; slot kept if there is one |
| Confirmed or rescheduled, with a slot | `keep` |

Then the free slots are filled from the waiting list, longest waiting first.
A customer with no preferred slot takes one that nobody else waiting wants, if possible.
The new visit stays `pending`, because that customer has not been called yet.

Everything happens in one transaction, and only one run can happen at a time.
Running it again gives the same result.

## LangGraph

`app/graph.py` joins the agents. Each node calls an existing agent function.

- **State** holds simple data only: visits still to call, current visit, results,
  human queue, human choices and final schedule. Database connections, phones and
  LLMs are passed to `build_graph()` instead.
- **Routing** uses conditional edges, for example only "confirm" and "reschedule"
  go to the detail agent.
- **Human handoff:** `interrupt()` pauses the graph once, with all human cases
  together, urgent first. The human can `keep` the slot, `free` it, or leave it for a
  `callback`. The node restarts when it resumes, so it writes nothing to the database.
- **Errors:** if one call fails, that customer goes to a human and the others continue.

After changing the graph, run `python -m app.draw_graph` to update the Mermaid text.

## Which database holds what, and why

| Database | Data | Why |
|---|---|---|
| PostgreSQL | Customers, visits, technicians, waiting list, call responses, schedule | Fixed columns that are linked to each other. Transactions and unique indexes stop double bookings. |
| MongoDB | `calls`: transcript and extracted JSON. `decisions`: every agent and human decision with its reason. | Each call has a different length and shape, so one flexible document per call fits better than many tables. |

Every MongoDB document has a `run_id`. If MongoDB is down, the program prints one
warning and the calls continue. Runs without `--save` write nothing to MongoDB.

## LangSmith

Tracing is off unless you add `--trace`. Only the scripted mock customers can be traced.

`LANGSMITH_ENDPOINT` in `.env` depends on the region of your LangSmith account.
For AWS US it is `https://aws.api.smith.langchain.com`. For the default US region,
leave it out. A wrong region gives "403 Forbidden", even if the key is correct.

```powershell
python -m app.run_all --real-llm --trace    # the whole graph with real Gemini
python -m app.run_all --fail-demo --trace   # invalid model name: error, retry, then a human
```

The two shared traces: [docs/langsmith_traces.md](docs/langsmith_traces.md)
