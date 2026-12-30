import pytest

from eval_harness.dataset import load_cases, select_cases
from eval_harness.errors import DatasetError

VALID = """
- id: a
  inputs: {customer_message: hi}
  rubric: PASS only if it greets the customer politely.
  tags: [x]
- id: b
  inputs: {customer_message: bye}
  rubric: PASS only if it says goodbye to the customer.
"""


def _write(tmp_path, text):
    path = tmp_path / "cases.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_project_dataset_is_valid(settings) -> None:
    cases = load_cases(
        settings.dataset_path, expected_count=10, required_variables={"customer_message"}
    )
    assert len(cases) == 10
    assert len({c.id for c in cases}) == 10
    assert all(c.rubric for c in cases)


def test_wrong_count(tmp_path) -> None:
    with pytest.raises(DatasetError, match="Expected 10"):
        load_cases(_write(tmp_path, VALID), expected_count=10, required_variables=set())


def test_duplicate_ids(tmp_path) -> None:
    with pytest.raises(DatasetError, match="Duplicate"):
        load_cases(_write(tmp_path, VALID.replace("id: b", "id: a")), expected_count=None,
                   required_variables=set())


def test_missing_prompt_variable(tmp_path) -> None:
    with pytest.raises(DatasetError, match="customer_name"):
        load_cases(_write(tmp_path, VALID), expected_count=2,
                   required_variables={"customer_message", "customer_name"})


def test_missing_rubric(tmp_path) -> None:
    text = "- id: a\n  inputs: {customer_message: hi}\n"
    with pytest.raises(DatasetError, match="rubric"):
        load_cases(_write(tmp_path, text), expected_count=None, required_variables=set())


def test_invalid_yaml(tmp_path) -> None:
    with pytest.raises(DatasetError, match="Invalid YAML"):
        load_cases(_write(tmp_path, "- id: [unclosed"), expected_count=None,
                   required_variables=set())


def test_select_cases(tmp_path) -> None:
    cases = load_cases(_write(tmp_path, VALID), expected_count=2, required_variables=set())
    assert [c.id for c in select_cases(cases, ids=["b"])] == ["b"]
    assert [c.id for c in select_cases(cases, tags=["x"])] == ["a"]
    with pytest.raises(DatasetError, match="Unknown"):
        select_cases(cases, ids=["zzz"])
