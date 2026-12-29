from functools import lru_cache
from pathlib import Path
import joblib
import pandas as pd
from backend.app.core import settings
from backend.app.schemas import SensorReading

FEATURES = ["Type", "Air temperature [K]", "Process temperature [K]", "Rotational speed [rpm]", "Torque [Nm]", "Tool wear [min]"]

def feature_frame(reading: SensorReading) -> pd.DataFrame:
    return pd.DataFrame([dict(zip(FEATURES, [reading.machine_type, reading.air_temperature, reading.process_temperature, reading.rotational_speed, reading.torque, reading.tool_wear]))])

@lru_cache(maxsize=1)
def load_models():
    path = Path(settings.model_dir)
    return joblib.load(path / "classifier.joblib"), joblib.load(path / "anomaly.joblib")

def predict(reading: SensorReading) -> dict:
    classifier, anomaly = load_models()
    frame = feature_frame(reading)
    probability = float(classifier.predict_proba(frame)[0, 1])
    anomaly_detected = bool(anomaly.predict(frame)[0] == -1)
    risk = "HIGH" if probability >= 0.7 else "MEDIUM" if probability >= 0.3 else "LOW"
    return {"failure_probability": probability, "risk_level": risk, "anomaly_detected": anomaly_detected, "model_version": "ai4i-xgb-v1", "note": "Current failure-condition classification, not validated future failure probability."}
