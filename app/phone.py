"""Simulated phones. The agent does not care which one it is using.

ask() returns what the customer pressed or said, or None for no answer.
Every phone keeps a transcript of both sides.
"""


class Phone:
    def __init__(self):
        self.transcript = []  # [{"speaker": "agent", "text": "..."}, ...]

    def say(self, text):
        self.transcript.append({"speaker": "agent", "text": text})
        self.show_agent(text)

    def ask(self, text):
        self.say(text)
        reply = self.get_reply()
        self.transcript.append({"speaker": "customer", "text": reply})  # None = no answer
        return reply


class TypedPhone(Phone):
    """You play the customer by typing. An empty line means no answer."""

    def show_agent(self, text):
        print(f"  Agent:    {text}")

    def get_reply(self):
        return input("  Customer: ").strip() or None


class ScriptedPhone(Phone):
    """Gives prepared replies, for tests and demos. None means no answer."""

    def __init__(self, replies, show=False):
        super().__init__()
        self.replies = list(replies)
        self.show = show

    @property
    def spoken(self):
        """Everything the agent said."""
        return [line["text"] for line in self.transcript if line["speaker"] == "agent"]

    def show_agent(self, text):
        if self.show:
            print(f"  Agent:    {text}")

    def get_reply(self):
        reply = self.replies.pop(0)
        if self.show:
            print(f"  Customer: {reply or '(no answer)'}")
        return reply
