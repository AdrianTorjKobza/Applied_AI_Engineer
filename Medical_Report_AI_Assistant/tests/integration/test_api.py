from collections.abc import AsyncIterator

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import LLMUnavailableError
from app.llm.base import LLMHealth
from app.main import create_app
from app.schemas.findings import FindingsExtraction
from tests.fakes import PNEUMOTHORAX_REPORT, FakeLLM

API = "/api/v1"


async def _client(settings: Settings, llm: FakeLLM) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(settings, llm_client=llm)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


@pytest.fixture
async def client(settings: Settings, fake_llm: FakeLLM) -> AsyncIterator[httpx.AsyncClient]:
    async for c in _client(settings, fake_llm):
        yield c


async def upload(client: httpx.AsyncClient, text: str = PNEUMOTHORAX_REPORT) -> str:
    resp = await client.post(f"{API}/reports", files={"file": ("cxr.txt", text.encode(), "text/plain")})
    assert resp.status_code == 202, resp.text
    return str(resp.json()["report_id"])


async def test_full_lifecycle_approve(client: httpx.AsyncClient) -> None:
    report_id = await upload(client)
    # ASGITransport waits for background tasks, so processing is complete here.
    status = (await client.get(f"{API}/reports/{report_id}")).json()
    assert status["status"] == "awaiting_review"
    assert status["report_type"] == "radiology"

    result = (await client.get(f"{API}/reports/{report_id}/summary")).json()
    assert result["critical_flags"][0]["rule_id"] == "pneumothorax"
    assert len(result["findings"]) == 3
    assert result["draft_note"].startswith("# Clinical Note (draft)")
    assert result["source_text"].startswith("CHEST X-RAY")
    assert "Not a medical device" in result["disclaimer"]

    resp = await client.post(
        f"{API}/reports/{report_id}/review", json={"decision": "approved", "reviewer": "Dr. Test"}
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "finalized"

    final = (await client.get(f"{API}/reports/{report_id}/summary")).json()
    assert final["final_note"] == result["draft_note"]
    assert final["reviewer"] == "Dr. Test"

    audit = [e["event"] for e in (await client.get(f"{API}/reports/{report_id}/audit")).json()]
    assert audit == ["report_uploaded", "processing_completed", "review_approved", "report_finalized"]


async def test_text_submission_and_edit(client: httpx.AsyncClient) -> None:
    resp = await client.post(f"{API}/reports/text", json={"text": PNEUMOTHORAX_REPORT, "title": "cxr"})
    report_id = resp.json()["report_id"]
    resp = await client.post(
        f"{API}/reports/{report_id}/review", json={"decision": "edited", "edited_note": "Edited note"}
    )
    assert resp.status_code == 200
    assert (await client.get(f"{API}/reports/{report_id}/summary")).json()["final_note"] == "Edited note"


async def test_regenerate_returns_202_and_returns_to_review(client: httpx.AsyncClient) -> None:
    report_id = await upload(client)
    resp = await client.post(f"{API}/reports/{report_id}/review", json={"decision": "regenerate"})
    assert resp.status_code == 202
    assert (await client.get(f"{API}/reports/{report_id}")).json()["status"] == "awaiting_review"


async def test_review_not_allowed_after_finalization(client: httpx.AsyncClient) -> None:
    report_id = await upload(client)
    await client.post(f"{API}/reports/{report_id}/review", json={"decision": "approved"})
    resp = await client.post(f"{API}/reports/{report_id}/review", json={"decision": "approved"})
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "invalid_state"


async def test_edited_without_note_is_422(client: httpx.AsyncClient) -> None:
    report_id = await upload(client)
    resp = await client.post(f"{API}/reports/{report_id}/review", json={"decision": "edited"})
    assert resp.status_code == 422


async def test_unknown_report_404(client: httpx.AsyncClient) -> None:
    resp = await client.get(f"{API}/reports/does-not-exist")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "report_not_found"


async def test_unsupported_file_type_422(client: httpx.AsyncClient) -> None:
    resp = await client.post(f"{API}/reports", files={"file": ("x.png", b"\x89PNG" * 20, "image/png")})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "invalid_document"


async def test_file_too_large_413(settings: Settings, fake_llm: FakeLLM) -> None:
    settings.max_upload_mb = 1
    async for client in _client(settings, fake_llm):
        big = b"a" * (1024 * 1024 + 10)
        resp = await client.post(f"{API}/reports", files={"file": ("big.txt", big, "text/plain")})
        assert resp.status_code == 413


async def test_llm_outage_marks_failed_then_retry_succeeds(settings: Settings) -> None:
    llm = FakeLLM({FindingsExtraction: LLMUnavailableError("Ollama is unavailable.")})
    async for client in _client(settings, llm):
        report_id = await upload(client)
        status = (await client.get(f"{API}/reports/{report_id}")).json()
        assert status["status"] == "failed"
        assert status["error"] == "Ollama is unavailable."

        llm.responses.pop(FindingsExtraction)
        from tests.fakes import DEFAULT_RESPONSES

        llm.responses[FindingsExtraction] = DEFAULT_RESPONSES[FindingsExtraction]
        resp = await client.post(f"{API}/reports/{report_id}/retry")
        assert resp.status_code == 202
        assert (await client.get(f"{API}/reports/{report_id}")).json()["status"] == "awaiting_review"


async def test_retry_only_for_failed(client: httpx.AsyncClient) -> None:
    report_id = await upload(client)
    assert (await client.post(f"{API}/reports/{report_id}/retry")).status_code == 409


async def test_unexpected_error_is_sanitised(settings: Settings) -> None:
    llm = FakeLLM({FindingsExtraction: RuntimeError("secret internal detail")})
    async for client in _client(settings, llm):
        report_id = await upload(client)
        status = (await client.get(f"{API}/reports/{report_id}")).json()
        assert status["status"] == "failed"
        assert "secret" not in status["error"]


@pytest.mark.parametrize(
    ("health", "expected"),
    [
        (LLMHealth(True, True), "ok"),
        (LLMHealth(True, False), "degraded"),
        (LLMHealth(False, False), "degraded"),
    ],
)
async def test_health(settings: Settings, health: LLMHealth, expected: str) -> None:
    async for client in _client(settings, FakeLLM(health=health)):
        body = (await client.get(f"{API}/health")).json()
        assert body["status"] == expected
        assert body["model"] == "fake-model"
