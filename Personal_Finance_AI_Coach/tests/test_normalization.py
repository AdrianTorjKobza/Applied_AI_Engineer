import pytest

from finance_coach.services.normalization import dedup_hash, normalize_merchant, slugify


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("POS 4432 CARREFOUR MOE DUBAI AE", "carrefour"),
        ("CAREEM RIDE 773312", "careem ride"),
        ("UBER *TRIP HELP.UBER.COM", "uber trip"),
        ("AMAZON.AE ORDER 4417201", "amazon order"),
        ("NETFLIX.COM", "netflix"),
        ("SALARY TRANSFER ACME TECH SOLUTIONS FZ LLC REF 123", "salary transfer"),
        ("LULU HYPERMARKET AL BARSHA DUBAI", "lulu hypermarket"),
        ("THE COFFEE CLUB JBR", "coffee club"),
        ("12345 6789", "unknown"),
    ],
)
def test_normalize_merchant(raw: str, expected: str) -> None:
    assert normalize_merchant(raw) == expected


def test_dedup_hash_is_stable_and_occurrence_sensitive() -> None:
    a = dedup_hash("acc", "2026-12-01", -18.5, "STARBUCKS  DUBAI", 1)
    assert a == dedup_hash("acc", "2026-12-01", -18.5, "starbucks dubai", 1)
    assert a != dedup_hash("acc", "2026-12-01", -18.5, "starbucks dubai", 2)


def test_slugify() -> None:
    assert slugify("Luxe Timepieces!") == "luxe_timepieces"
