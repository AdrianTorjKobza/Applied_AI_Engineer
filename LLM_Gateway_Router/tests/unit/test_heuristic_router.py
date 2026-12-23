import pytest

from app.schemas.openai import ChatMessage
from app.services.router.heuristic import HeuristicClassifier


def user(text: str) -> list[ChatMessage]:
    return [ChatMessage(role="user", content=text)]


@pytest.mark.parametrize(
    "prompt",
    [
        "What is the capital of France?",
        "Translate 'good morning' to Spanish.",
        "hello!",
        "Give me a synonym for happy.",
    ],
)
def test_easy_prompts(prompt: str) -> None:
    assert HeuristicClassifier().score(user(prompt)).tier == "easy"


@pytest.mark.parametrize(
    "prompt",
    [
        "Prove that the square root of 2 is irrational.",
        "Design a URL shortener and compare SQL vs NoSQL storage trade-offs.",
        "Why does this fail?\n```python\nprint(1/0)\n```",
        "Explain why quicksort is O(n log n) on average, step by step.",
    ],
)
def test_hard_prompts(prompt: str) -> None:
    assert HeuristicClassifier().score(user(prompt)).tier == "hard"


def test_long_prompt_scores_higher_than_short() -> None:
    clf = HeuristicClassifier()
    short = clf.score(user("Summarize this.")).score or 0
    long = clf.score(user("Summarize this. " + "lorem ipsum " * 200)).score or 0
    assert long > short


def test_reasons_are_explainable() -> None:
    decision = HeuristicClassifier().score(user("Debug this:\n```js\nx()\n```"))
    assert "code_block" in decision.reasons
    assert "keyword:debug" in decision.reasons
    assert decision.reason_text.startswith("heuristic(")


def test_threshold_is_configurable() -> None:
    prompt = user("Compare cats and dogs.")
    assert HeuristicClassifier(threshold=0.4).score(prompt).tier == "hard"
    assert HeuristicClassifier(threshold=0.9).score(prompt).tier == "easy"


def test_only_last_user_message_drives_keywords() -> None:
    messages = [
        ChatMessage(role="user", content="Design a distributed database."),
        ChatMessage(role="assistant", content="Sure..."),
        ChatMessage(role="user", content="thanks"),
    ]
    assert HeuristicClassifier().score(messages).tier == "easy"
