from contextlib import asynccontextmanager
from datetime import datetime, timezone
from fastapi import FastAPI, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from backend.app.db import Base, engine, get_db, Machine, Reading, Prediction, Alert, Analysis
from backend.app.schemas import SensorReading, ChatRequest
from backend.app.ml import predict
from backend.app.ai.graph import graph

@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(engine)
    yield

app = FastAPI(title="Predictive Maintenance AI", version="1.0.0", lifespan=lifespan)

@app.get("/api/v1/health")
def health():
    return {"status": "ok"}

@app.post("/api/v1/sensors/readings")
def ingest(item: SensorReading, db: Session = Depends(get_db)):
    existing = db.get(Reading, item.reading_id)
    if existing:
        prediction = db.scalar(select(Prediction).where(Prediction.reading_id == item.reading_id))
        return {"reading_id": item.reading_id, "prediction_id": prediction.id if prediction else None, "duplicate": True}
    try:
        result = predict(item)
    except (FileNotFoundError, OSError) as exc:
        raise HTTPException(503, "Model artifacts unavailable. Run training first.") from exc
    if not db.get(Machine, item.machine_id):
        db.add(Machine(id=item.machine_id, machine_type=item.machine_type))
        db.flush()
    db.add(Reading(id=item.reading_id, machine_id=item.machine_id, recorded_at=item.timestamp, values=item.model_dump(mode="json")))
    row = Prediction(reading_id=item.reading_id, machine_id=item.machine_id, probability=result["failure_probability"], anomaly=result["anomaly_detected"], details=result)
    db.add(row); db.flush()
    if result["risk_level"] == "HIGH" or result["anomaly_detected"]:
        db.add(Alert(prediction_id=row.id, machine_id=item.machine_id, severity=result["risk_level"]))
    db.commit()
    return {"reading_id": item.reading_id, "prediction_id": row.id, **result}

@app.get("/api/v1/machines")
def machines(db: Session = Depends(get_db)):
    return [{"id": x.id, "type": x.machine_type} for x in db.scalars(select(Machine).order_by(Machine.id)).all()]

@app.get("/api/v1/machines/{machine_id}/history")
def history(machine_id: str, limit: int = 100, db: Session = Depends(get_db)):
    rows = db.scalars(select(Reading).where(Reading.machine_id == machine_id).order_by(Reading.recorded_at.desc()).limit(min(max(limit, 1), 500))).all()
    return [{"reading_id": x.id, "timestamp": x.recorded_at, **x.values} for x in rows]

@app.get("/api/v1/predictions")
def predictions(limit: int = 100, db: Session = Depends(get_db)):
    rows = db.scalars(select(Prediction).order_by(Prediction.id.desc()).limit(min(max(limit, 1), 500))).all()
    return [{"id": x.id, "machine_id": x.machine_id, "reading_id": x.reading_id, "created_at": x.created_at, **x.details} for x in rows]

@app.get("/api/v1/alerts")
def alerts(db: Session = Depends(get_db)):
    rows = db.scalars(select(Alert).order_by(Alert.id.desc()).limit(200)).all()
    return [{"id": x.id, "machine_id": x.machine_id, "prediction_id": x.prediction_id, "severity": x.severity, "status": x.status} for x in rows]

@app.patch("/api/v1/alerts/{alert_id}")
def update_alert(alert_id: int, status: str, db: Session = Depends(get_db)):
    if status not in ("open", "acknowledged", "resolved"):
        raise HTTPException(422, "Invalid status")
    row = db.get(Alert, alert_id)
    if not row: raise HTTPException(404, "Alert not found")
    row.status = status; db.commit()
    return {"id": row.id, "status": row.status}

@app.post("/api/v1/ai/analyze")
async def ai_analyze(request: ChatRequest, db: Session = Depends(get_db)):
    row = db.get(Prediction, request.prediction_id)
    if not row: raise HTTPException(404, "Prediction not found")
    reading = db.get(Reading, row.reading_id)
    evidence = {"prediction_id": row.id, "machine_id": row.machine_id, "prediction": row.details, "sensor_reading": reading.values}
    outcome = await graph.ainvoke({"evidence": evidence, "question": request.question})
    if outcome.get("error"):
        return {"status": "unavailable", "message": outcome["error"], "prediction": row.details}
    db.add(Analysis(prediction_id=row.id, content=outcome["report"])); db.commit()
    return {"status": "ok", "report": outcome["report"]}
