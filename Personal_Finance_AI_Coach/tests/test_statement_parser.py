from pathlib import Path

import pytest

from finance_coach.core.errors import ImportValidationError
from finance_coach.services.statement_parser import load_bank_profiles, parse_amount, parse_statement

PROFILES = load_bank_profiles(Path(__file__).resolve().parent.parent / "bank_profiles")


@pytest.mark.parametrize(("raw", "value"), [("1,234.50", 1234.5), ("AED 99", 99.0), ("(45.00)", -45.0), ("", 0.0)])
def test_parse_amount(raw: str, value: float) -> None:
    assert parse_amount(raw) == value


def test_debit_credit_profile() -> None:
    csv = (
        b"Transaction Date,Description,Debit,Credit,Balance\n"
        b'01/12/2026,TALABAT,"1,045.00",,100\n'
        b"02/12/2026,SALARY,,500.00,600\n"
    )
    rows = parse_statement(csv, PROFILES["demo_bank"])
    assert [r.amount for r in rows] == [-1045.0, 500.0]


def test_signed_profile() -> None:
    rows = parse_statement(b"date,description,amount\n2026-12-01,NOON.COM,-89.5\n", PROFILES["generic_signed"])
    assert rows[0].amount == -89.5 and rows[0].booked_on.isoformat() == "2026-12-01"


def test_missing_columns_are_reported() -> None:
    with pytest.raises(ImportValidationError, match="Missing column"):
        parse_statement(b"foo,bar\n1,2\n", PROFILES["generic_signed"])


def test_bad_rows_are_reported_with_line_numbers() -> None:
    with pytest.raises(ImportValidationError, match="line 2"):
        parse_statement(b"date,description,amount\n31/31/2026,X,1\n", PROFILES["generic_signed"])
