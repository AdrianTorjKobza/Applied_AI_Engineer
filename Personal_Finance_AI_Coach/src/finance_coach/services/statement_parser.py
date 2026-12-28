"""Bank-profile driven CSV statement parsing (pure, no DB)."""

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ValidationError, model_validator

from finance_coach.core.errors import ConfigurationError, ImportValidationError

_MAX_REPORTED_ERRORS = 5


class BankProfile(BaseModel):
    """Column mapping for one bank's CSV export (loaded from ``bank_profiles/*.yaml``)."""

    name: str
    display_name: str
    account: str
    currency: str = "AED"
    delimiter: str = ","
    encoding: str = "utf-8-sig"
    date_column: str
    date_format: str
    description_column: str
    amount_mode: Literal["signed", "debit_credit"]
    amount_column: str | None = None
    debit_column: str | None = None
    credit_column: str | None = None

    @model_validator(mode="after")
    def _check_amount_columns(self) -> "BankProfile":
        if self.amount_mode == "signed" and not self.amount_column:
            raise ValueError("amount_column is required when amount_mode is 'signed'")
        if self.amount_mode == "debit_credit" and not (self.debit_column and self.credit_column):
            raise ValueError("debit_column and credit_column are required for 'debit_credit'")
        return self

    @property
    def required_columns(self) -> list[str]:
        cols = [self.date_column, self.description_column]
        if self.amount_mode == "signed":
            cols.append(self.amount_column or "")
        else:
            cols += [self.debit_column or "", self.credit_column or ""]
        return cols


@dataclass(frozen=True, slots=True)
class ParsedRow:
    booked_on: date
    amount: float
    description: str


def load_bank_profiles(directory: Path) -> dict[str, BankProfile]:
    """Load every YAML profile in ``directory``."""
    if not directory.is_dir():
        raise ConfigurationError(f"Bank profile directory not found: {directory}")
    profiles: dict[str, BankProfile] = {}
    for path in sorted(directory.glob("*.yaml")):
        try:
            profile = BankProfile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        except (yaml.YAMLError, ValidationError) as exc:
            raise ConfigurationError(f"Invalid bank profile {path.name}: {exc}") from exc
        profiles[profile.name] = profile
    return profiles


_AMOUNT_CLEAN_RE = re.compile(r"[^0-9.\-()]")


def parse_amount(value: str) -> float:
    """Parse amounts like ``"1,234.50"``, ``"AED 99"``, ``"(45.00)"`` or ``""`` (=0)."""
    text = (value or "").strip()
    if not text:
        return 0.0
    negative = text.startswith("(") and text.endswith(")")
    cleaned = _AMOUNT_CLEAN_RE.sub("", text.replace(",", "")).strip("()")
    if cleaned in {"", "-", "."}:
        raise ValueError(f"not a number: {value!r}")
    number = float(cleaned)
    return -abs(number) if negative else number


def parse_statement(content: bytes, profile: BankProfile) -> list[ParsedRow]:
    """Parse a CSV statement into rows with signed amounts (negative = money out).

    Raises:
        ImportValidationError: with up to five row-level messages.
    """
    try:
        text = content.decode(profile.encoding)
    except UnicodeDecodeError as exc:
        raise ImportValidationError(f"File is not valid {profile.encoding} text.") from exc

    reader = csv.DictReader(io.StringIO(text), delimiter=profile.delimiter)
    headers = [h.strip() for h in (reader.fieldnames or [])]
    missing = [c for c in profile.required_columns if c not in headers]
    if missing:
        raise ImportValidationError(f"Missing column(s) {missing} for profile '{profile.name}'. Found: {headers}")

    rows: list[ParsedRow] = []
    errors: list[str] = []
    for line_no, raw in enumerate(reader, start=2):
        row = {(k or "").strip(): (v or "").strip() for k, v in raw.items()}
        if not any(row.values()):
            continue
        try:
            booked_on = datetime.strptime(row[profile.date_column], profile.date_format).date()
            if profile.amount_mode == "signed":
                amount = parse_amount(row[profile.amount_column or ""])
            else:
                amount = abs(parse_amount(row[profile.credit_column or ""])) - abs(
                    parse_amount(row[profile.debit_column or ""])
                )
            description = row[profile.description_column]
            if not description:
                raise ValueError("empty description")
        except (ValueError, KeyError) as exc:
            errors.append(f"line {line_no}: {exc}")
            if len(errors) >= _MAX_REPORTED_ERRORS:
                break
            continue
        if amount == 0:
            continue  # informational rows (e.g. card holds released)
        rows.append(ParsedRow(booked_on=booked_on, amount=round(amount, 2), description=description))

    if errors:
        raise ImportValidationError("Could not parse statement: " + "; ".join(errors))
    if not rows:
        raise ImportValidationError("The statement contains no transactions.")
    return rows
