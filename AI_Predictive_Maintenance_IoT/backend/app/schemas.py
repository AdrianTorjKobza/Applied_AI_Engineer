from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field, ConfigDict

class SensorReading(BaseModel):
    reading_id: str = Field(min_length=1, max_length=100)
    machine_id: str = Field(min_length=1, max_length=80)
    timestamp: datetime
    machine_type: Literal["L", "M", "H"] = "M"
    air_temperature: float = Field(ge=200, le=450)
    process_temperature: float = Field(ge=200, le=500)
    rotational_speed: float = Field(ge=0, le=10000)
    torque: float = Field(ge=0, le=1000)
    tool_wear: float = Field(ge=0, le=10000)

class MaintenanceReport(BaseModel):
    summary: str
    possible_causes: list[str]
    recommendations: list[str]
    priority: Literal["LOW", "MEDIUM", "HIGH"]
    requires_human_review: bool = True

class ChatRequest(BaseModel):
    prediction_id: int = Field(gt=0)
    question: str = Field(min_length=1, max_length=1000)
