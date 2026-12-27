"""Save the graph as Mermaid text. Run: python -m app.draw_graph"""
from pathlib import Path

from app.graph import build_graph

MERMAID_FILE = Path(__file__).parent.parent / "docs" / "flow_diagram.mmd"


def mermaid_text():
    # Drawing runs no agent, so no database, phone or LLM is needed.
    return build_graph(conn=None, get_phone=None, extractor=None, faq=None).get_graph().draw_mermaid()


if __name__ == "__main__":
    MERMAID_FILE.write_text(mermaid_text(), encoding="utf-8", newline="\n")
    print(f"Saved {MERMAID_FILE}")
