import pytest
from fastapi.testclient import TestClient

from app.api import app, get_service
from app.config import get_settings
from app.llm import LLMUnavailableError
from app.service import ScreeningService
from tests.conftest import FakeLLM

JD = "We need a Python AI engineer with FastAPI experience. Arabic is a plus. " * 2


class DownLLM(FakeLLM):
    async def generate(self, **kwargs):
        raise LLMUnavailableError("down")


@pytest.fixture
def client(settings):
    def factory(llm):
        app.dependency_overrides[get_service] = lambda: ScreeningService(llm, settings)
        app.dependency_overrides[get_settings] = lambda: settings
        return TestClient(app)

    yield factory
    app.dependency_overrides.clear()


def test_screen_sample_cvs(client):
    response = client(FakeLLM()).post(
        "/api/screenings", data={"job_description": JD, "use_sample_cvs": "true"})
    assert response.status_code == 200
    body = response.json()
    assert len(body["candidates"]) == 6 and body["candidates"][0]["rank"] == 1


def test_upload_cv(client):
    files = [("files", ("cv.md", b"# Test Person\n- Python and FastAPI developer", "text/markdown"))]
    response = client(FakeLLM()).post("/api/screenings", data={"job_description": JD}, files=files)
    assert response.status_code == 200
    assert response.json()["candidates"][0]["display_name"] == "Test Person"


def test_unsupported_file_type(client):
    files = [("files", ("cv.exe", b"binary", "application/octet-stream"))]
    response = client(FakeLLM()).post("/api/screenings", data={"job_description": JD}, files=files)
    assert response.status_code == 415


def test_no_cvs_is_bad_request(client):
    response = client(FakeLLM()).post("/api/screenings", data={"job_description": JD})
    assert response.status_code == 400


def test_ollama_down_maps_to_503(client):
    response = client(DownLLM()).post("/api/rubric", json={"job_description": JD})
    assert response.status_code == 503
    assert "Ollama" in response.json()["detail"]
