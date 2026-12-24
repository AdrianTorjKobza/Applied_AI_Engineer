"""FastAPI application: HTTP, validation and error mapping only. Logic lives in ScreeningService."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import ValidationError

from app.config import Settings, get_settings
from app.documents import (
    UnsupportedDocumentError,
    load_sample_cvs,
    load_sample_job,
    to_candidate,
)
from app.llm import (
    LLMOutputError,
    LLMRequestError,
    LLMUnavailableError,
    OllamaClient,
    build_http_client,
    check_ollama,
)
from app.schemas import CandidateDocument, Rubric, RubricRequest, ScreeningResult
from app.service import ScreeningInputError, ScreeningService

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
STATIC_DIR = Path(__file__).parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Create one shared HTTP client and service; close them on shutdown."""
    settings = get_settings()
    async with build_http_client(settings) as http_client:
        app.state.http_client = http_client
        app.state.service = ScreeningService(OllamaClient(http_client, settings), settings)
        yield


app = FastAPI(title="Smart Resume Screening POC", version="0.1.0", lifespan=lifespan)


def get_service(request: Request) -> ScreeningService:
    return request.app.state.service


ServiceDep = Annotated[ScreeningService, Depends(get_service)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def _map_llm_errors(exc: Exception) -> HTTPException:
    if isinstance(exc, LLMUnavailableError):
        return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                             "Local model is unavailable. Is Ollama running? (ollama serve)")
    if isinstance(exc, LLMRequestError):
        return HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc))
    return HTTPException(status.HTTP_502_BAD_GATEWAY,
                         "The model returned an invalid response. Please try again.")


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
async def health(request: Request, settings: SettingsDep) -> dict:
    return await check_ollama(request.app.state.http_client, settings)


@app.get("/api/sample")
async def sample(settings: SettingsDep) -> dict:
    """Return the bundled sample job description and the names of the dummy CVs."""
    cvs = load_sample_cvs(settings.data_dir)
    return {"job_description": load_sample_job(settings.data_dir),
            "cvs": [c.source_file for c in cvs]}


@app.post("/api/rubric", response_model=Rubric)
async def create_rubric(body: RubricRequest, service: ServiceDep) -> Rubric:
    try:
        return await service.generate_rubric(body.job_description)
    except (LLMUnavailableError, LLMRequestError, LLMOutputError) as exc:
        raise _map_llm_errors(exc) from exc


@app.post("/api/screenings", response_model=ScreeningResult)
async def create_screening(
    service: ServiceDep,
    settings: SettingsDep,
    job_description: Annotated[str, Form(min_length=50, max_length=20_000)],
    rubric_json: Annotated[str | None, Form()] = None,
    use_sample_cvs: Annotated[bool, Form()] = False,
    files: Annotated[list[UploadFile] | None, File()] = None,
) -> ScreeningResult:
    """Screen uploaded CVs (and/or the bundled samples) against a job description.

    Runs synchronously for POC simplicity; a production version would queue the job.
    """
    rubric = None
    if rubric_json:
        try:
            rubric = Rubric.model_validate_json(rubric_json)
        except ValidationError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid rubric") from exc

    candidates: list[CandidateDocument] = load_sample_cvs(settings.data_dir) if use_sample_cvs else []
    max_bytes = int(settings.max_upload_mb * 1024 * 1024)
    for upload in files or []:
        content = await upload.read(max_bytes + 1)
        if len(content) > max_bytes:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                                f"{upload.filename} exceeds {settings.max_upload_mb} MB")
        try:
            candidates.append(to_candidate(upload.filename or "cv.txt", content))
        except UnsupportedDocumentError as exc:
            raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from exc

    try:
        return await service.screen(job_description, candidates, rubric)
    except ScreeningInputError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    except (LLMUnavailableError, LLMRequestError, LLMOutputError) as exc:
        raise _map_llm_errors(exc) from exc
