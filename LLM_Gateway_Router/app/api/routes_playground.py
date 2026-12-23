"""Serves the single-file playground UI."""

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse, RedirectResponse

router = APIRouter(include_in_schema=False)

_PLAYGROUND = Path(__file__).resolve().parent.parent / "static" / "playground.html"


@router.get("/")
async def root() -> RedirectResponse:
    return RedirectResponse("/playground")


@router.get("/playground")
async def playground() -> FileResponse:
    return FileResponse(_PLAYGROUND, media_type="text/html")
