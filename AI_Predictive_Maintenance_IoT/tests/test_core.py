from datetime import datetime, timezone
from backend.app.schemas import SensorReading, MaintenanceReport
from backend.app.ml import feature_frame
from simulator.run import sample

def test_feature_columns():
    row = SensorReading(**sample(1, 1))
    assert feature_frame(row).shape == (1, 6)

def test_bad_sensor_rejected():
    import pytest
    from pydantic import ValidationError
    payload = sample(1, 1); payload["torque"] = -1
    with pytest.raises(ValidationError): SensorReading(**payload)

def test_report_schema():
    report = MaintenanceReport(summary="Review", possible_causes=[], recommendations=["Inspect"], priority="LOW")
    assert report.requires_human_review
