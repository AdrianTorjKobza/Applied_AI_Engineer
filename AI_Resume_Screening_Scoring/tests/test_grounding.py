from app.grounding import find_ungrounded, is_grounded

CV = "## Experience\n- Built and deployed a **document Q&A** assistant to production serving 4,000 users."


def test_exact_and_case_insensitive_quote():
    assert is_grounded("built and deployed a document Q&A assistant", CV)


def test_markdown_and_whitespace_are_ignored():
    assert is_grounded("document   Q&A assistant to production", CV)


def test_ellipsis_fragments():
    assert is_grounded("Built and deployed ... serving 4,000 users", CV)


def test_invented_or_too_short_quotes_are_rejected():
    assert not is_grounded("Led a team of 20 engineers", CV)
    assert not is_grounded("a", CV)
    assert find_ungrounded(["serving 4,000 users", "made up"], CV) == ["made up"]
