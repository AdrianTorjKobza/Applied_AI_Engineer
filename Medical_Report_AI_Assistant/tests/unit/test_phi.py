from app.core.phi import redact_phi


def test_redacts_common_identifiers() -> None:
    text = "Patient: Jane Doe, MRN: SYN-1234, DOB 01/02/1980, jane@example.com, +971 50 123 4567"
    redacted = redact_phi(text)
    for secret in ("Jane Doe", "SYN-1234", "01/02/1980", "jane@example.com", "123 4567"):
        assert secret not in redacted


def test_clinical_values_survive() -> None:
    assert redact_phi("Potassium 6.8 mmol/L") == "Potassium 6.8 mmol/L"
