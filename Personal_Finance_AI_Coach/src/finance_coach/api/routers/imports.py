from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from finance_coach.api.deps import ImportServiceDep
from finance_coach.domain.schemas import BankProfileInfo, ImportBatchRead, ImportResult

router = APIRouter(prefix="/imports", tags=["imports"])

_MAX_UPLOAD_BYTES = 5 * 1024 * 1024


@router.get("/profiles", response_model=list[BankProfileInfo])
async def list_profiles(service: ImportServiceDep) -> list[BankProfileInfo]:
    return service.profiles()


@router.get("", response_model=list[ImportBatchRead])
async def list_imports(service: ImportServiceDep) -> list[ImportBatchRead]:
    return await service.recent_batches()


@router.post("", response_model=ImportResult, status_code=201)
async def import_statement(
    service: ImportServiceDep,
    file: Annotated[UploadFile, File(description="CSV bank statement")],
    profile: Annotated[str, Form()] = "demo_bank",
) -> ImportResult:
    """Upload a CSV statement. Categorization (LLM) runs synchronously, which can take a minute."""
    content = await file.read(_MAX_UPLOAD_BYTES + 1)
    if len(content) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File larger than 5 MB")
    return await service.import_statement(content, file.filename or "statement.csv", profile)
