"""Simulated phones. The agent does not care which one it is using.

ask() returns what the customer pressed or said, or None for no answer.
"""


class TypedPhone:
    """You play the customer by typing. An empty line means no answer."""

    def say(self, text):
        print(f"  Agent:    {text}")

    def ask(self, text):
        self.say(text)
        return input("  Customer: ").strip() or None


class ScriptedPhone:
    """Gives prepared replies, for tests and demos. None means no answer."""

    def __init__(self, replies, show=False):
        self.replies = list(replies)
        self.show = show
        self.spoken = []  # everything the agent said

    def say(self, text):
        self.spoken.append(text)
        if self.show:
            print(f"  Agent:    {text}")

    def ask(self, text):
        self.say(text)
        reply = self.replies.pop(0)
        if self.show:
            print(f"  Customer: {reply or '(no answer)'}")
        return reply
