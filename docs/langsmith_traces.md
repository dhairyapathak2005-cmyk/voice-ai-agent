# LangSmith traces

Both traces use mock data only. The links are public and need no login.

## 1. Successful: the whole graph with real Gemini

https://aws.smith.langchain.com/public/bb671d50-719a-43da-a683-e941e1687250/r

All 10 scripted customers, from the first call to the final schedule, with no Gemini
errors. Together they cover the 8 test cases.
Made with `python -m app.run_all --real-llm --trace`.

- `Calls and decisions`: every call, then the decision agent, then the pause for the human.
- `After the human review`: the human's choices are applied and the schedule is finished.

## 2. Failed: an invalid Gemini model name

https://aws.smith.langchain.com/public/83cf4789-c313-4f4f-a429-dcaab5b299c1/r

One customer. Made with `python -m app.run_all --fail-demo --trace`.

1. `Read the reply, try 1` fails: 404, the model was not found.
2. `Read the reply, try 2` is the one retry. It fails in the same way.
3. The customer is sent to a human, and the slot is kept.

The top line says "success", because the program handled the error and finished.
The failed steps are inside `detail_agent`.

In both traces `human_review` is marked "interrupted". That is the planned pause, not a bug.
