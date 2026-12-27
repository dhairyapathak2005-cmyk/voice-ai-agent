"""Ten scripted customers. Together they cover all 8 test cases of the assignment.

Each reply that needs an LLM has a prepared answer, used by the fake LLM.
"""
import json
from pathlib import Path

from app.llm import CallDetails

FAQ_FILE = Path(__file__).parent.parent / "data" / "faq.json"

# visit: (title, what the customer presses and says)
SCRIPTS = {
    1: ("Confirms and gives all details (Hinglish)",
        ["1", "Machine paani nahi nikal rahi, Hanuman mandir ke paas, 9-11 theek hai"]),
    2: ("Case 3: confirms, then will not be home",
        ["1", "Actually, I will not be home", "4 to 6 is fine", "Fridge is not cooling, near City Mall"]),
    3: ("Case 1: keeps pressing 7", ["7", "7", "7"]),
    4: ("Case 2: does not answer", [None, None]),
    5: ("Cancels", ["2"]),
    6: ("Case 4: vague time",
        ["3", "Washing machine is not spinning, near the school. Come sometime after lunch, maybe", "2 to 4"]),
    7: ("Case 6: burning smell (Hindi)", ["1", "गीज़र से जलने की बदबू आ रही है"]),
    8: ("Case 5: asks for a full slot",
        ["3", "Fridge is making a noise, near the park. Come at 4 to 6", "11 to 1 is fine"]),
    9: ("Case 8: do not call again", ["1", "Do not call me again"]),
    10: ("Case 7: a known question, then the repair cost",
         ["1", "What is the visit charge?", "How much will the repair cost?"]),
}


def _details(intent="give_details", language="en", needs_clarification=False, **fields):
    return CallDetails(
        intent=intent, language=language, is_urgent=False, needs_clarification=needs_clarification, **fields
    )


PREPARED_ANSWERS = {
    SCRIPTS[1][1][1]: _details(language="hinglish", problem="Machine not draining", landmark="Hanuman Mandir", preferred_slot="9-11"),
    SCRIPTS[2][1][1]: _details("not_home"),
    SCRIPTS[2][1][2]: _details(preferred_slot="4-6"),
    SCRIPTS[2][1][3]: _details(problem="Fridge not cooling", landmark="City Mall"),
    SCRIPTS[6][1][1]: _details(problem="Washing machine not spinning", landmark="School", needs_clarification=True),
    SCRIPTS[6][1][2]: _details(preferred_slot="2-4"),
    SCRIPTS[8][1][1]: _details(problem="Fridge making a noise", landmark="Park", preferred_slot="4-6"),
    SCRIPTS[8][1][2]: _details(preferred_slot="11-1"),
    SCRIPTS[10][1][1]: _details("question", question="What is the visit charge?"),
    SCRIPTS[10][1][2]: _details("question", question="How much will the repair cost?"),
}

# What the scripted human chooses. Any other case is left for a callback.
HUMAN_CHOICES = {7: "keep", 9: "free", 10: "keep"}


class FakeLLM:
    """Looks up the prepared answer for a reply."""

    def invoke(self, inputs, config=None):
        return PREPARED_ANSWERS[inputs["reply"]].model_copy()


class FakeFaq:
    """Knows only the visit charge, read from the real FAQ file."""

    def answer(self, question, language):
        if question == "What is the visit charge?":
            entries = json.loads(FAQ_FILE.read_text(encoding="utf-8"))
            entry = next(entry for entry in entries if entry["id"] == "visit_charge")
            return entry[f"answer_{language}"], "Answered from FAQ entry visit_charge."
        return None, f"The FAQ has no answer to: {question}"
