from app.workflow.sections import split_into_sections


def test_known_and_caps_headers() -> None:
    text = (
        "CT HEAD WITHOUT CONTRAST\nINDICATION: Fall.\nFINDINGS:\nNo hemorrhage.\n"
        "No mass effect.\nIMPRESSION: Normal study."
    )
    sections = split_into_sections(text)
    assert sections["Indication"] == "Fall."
    assert sections["Findings"] == "No hemorrhage.\nNo mass effect."
    assert sections["Impression"] == "Normal study."
    assert "preamble" in sections


def test_no_headers_returns_full_text() -> None:
    assert split_into_sections("just some free text without headers") == {
        "full_text": "just some free text without headers"
    }


def test_lab_value_lines_are_not_headers() -> None:
    sections = split_into_sections("RESULTS:\nPotassium: 6.8 mmol/L\nSodium: 134 mmol/L")
    assert list(sections) == ["Results"]
    assert "Potassium: 6.8" in sections["Results"]
