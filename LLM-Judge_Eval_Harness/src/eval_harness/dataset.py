"""Golden dataset loading and validation."""

from collections import Counter
from collections.abc import Iterable
from pathlib import Path

import yaml
from pydantic import TypeAdapter, ValidationError

from eval_harness.errors import DatasetError
from eval_harness.prompts import normalized_hash
from eval_harness.schemas import GoldenCase

_CASES = TypeAdapter(list[GoldenCase])


def load_cases(
    path: Path, *, expected_count: int | None, required_variables: set[str]
) -> list[GoldenCase]:
    """Load and validate the golden cases, failing fast on any problem.

    Args:
        path: YAML file containing a list of cases.
        expected_count: Exact number of cases required, or ``None`` to skip the check.
        required_variables: Variables every case must supply for the prompt template.
    """
    if not path.is_file():
        raise DatasetError(f"Dataset not found: {path}")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise DatasetError(f"Invalid YAML in {path}: {exc}") from exc
    if not isinstance(raw, list):
        raise DatasetError(f"{path} must contain a YAML list of cases")
    try:
        cases = _CASES.validate_python(raw)
    except ValidationError as exc:
        raise DatasetError(f"Invalid case definition in {path}:\n{exc}") from exc

    duplicates = [case_id for case_id, n in Counter(c.id for c in cases).items() if n > 1]
    if duplicates:
        raise DatasetError(f"Duplicate case id(s): {duplicates}")
    if expected_count is not None and len(cases) != expected_count:
        raise DatasetError(f"Expected {expected_count} cases, found {len(cases)} in {path}")
    for case in cases:
        missing = required_variables - case.inputs.keys()
        if missing:
            raise DatasetError(f"Case '{case.id}' is missing prompt variable(s): {sorted(missing)}")
    return cases


def dataset_hash(path: Path) -> str:
    return normalized_hash(path.read_text(encoding="utf-8"))


def select_cases(
    cases: list[GoldenCase], ids: Iterable[str] = (), tags: Iterable[str] = ()
) -> list[GoldenCase]:
    """Filter cases by id and/or tag. No filters returns all cases."""
    ids, tags = set(ids), set(tags)
    unknown = ids - {c.id for c in cases}
    if unknown:
        raise DatasetError(f"Unknown case id(s): {sorted(unknown)}")
    selected = [
        c for c in cases if (not ids or c.id in ids) and (not tags or tags.intersection(c.tags))
    ]
    if not selected:
        raise DatasetError("No cases match the given filters")
    return selected
