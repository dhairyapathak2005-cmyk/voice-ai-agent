"""LangSmith tracing, on only inside traced_run(). Used only with the scripted mock customers."""
import os
import sys
from contextlib import contextmanager

from langchain_core.tracers.langchain import wait_for_all_tracers
from langsmith import Client, trace, tracing_context


@contextmanager
def traced_run(name, tags, run_id, inputs):
    """Put everything inside the "with" block into one trace, and finish the upload before leaving."""
    project = os.getenv("LANGSMITH_PROJECT", "voice-ai-agent")
    client = Client(omit_traced_runtime_info=True)  # fewer details about this computer
    try:
        next(iter(client.list_projects(limit=1)), None)  # check the key before making any calls
    except Exception as error:
        sys.exit(f"LangSmith refused the connection ({type(error).__name__}). Check LANGSMITH_API_KEY in .env.")
    try:
        with tracing_context(enabled=True, project_name=project, client=client):
            with trace(name, "chain", inputs=inputs, project_name=project, tags=tags,
                       metadata={"run_id": run_id}, client=client) as run:
                yield run
    finally:
        print("\nUploading the trace to LangSmith...")
        wait_for_all_tracers()
        client.flush()
