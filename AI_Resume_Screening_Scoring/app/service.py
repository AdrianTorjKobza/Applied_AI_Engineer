"""Application service: the single entry point used by the API and the CLI."""

import time

from app.config import Settings
from app.graph import build_screening_graph, rubric_from_draft
from app.llm import LLMClient
from app.prompt_loader import load_prompt, render_prompt
from app.schemas import CandidateDocument, DraftRubric, Rubric, ScreeningResult


class ScreeningInputError(ValueError):
    """Invalid screening request (e.g., no CVs, too many CVs)."""


class ScreeningService:
    """Coordinates rubric generation and screening runs."""

    def __init__(self, llm: LLMClient, settings: Settings) -> None:
        self._llm = llm
        self._settings = settings
        self._graph = build_screening_graph(llm, settings)

    async def generate_rubric(self, job_description: str) -> Rubric:
        """Draft a rubric from a job description for the recruiter to review."""
        draft = await self._llm.generate(
            system=load_prompt("rubric_system"),
            user=render_prompt("rubric_user", job_description=job_description),
            schema=DraftRubric,
        )
        return rubric_from_draft(draft)

    async def screen(self, job_description: str, candidates: list[CandidateDocument],
                     rubric: Rubric | None = None) -> ScreeningResult:
        """Score, rank and explain candidates against the job."""
        if not candidates:
            raise ScreeningInputError("Provide at least one CV.")
        if len(candidates) > self._settings.max_cvs_per_screening:
            raise ScreeningInputError(
                f"Too many CVs: maximum is {self._settings.max_cvs_per_screening}.")
        unique = list({c.candidate_id: c for c in candidates}.values())  # drop duplicate files

        started = time.perf_counter()
        state = await self._graph.ainvoke(
            {"job_description": job_description, "rubric": rubric, "candidates": unique})
        return ScreeningResult(
            rubric=state["rubric"],
            candidates=state["ranked"],
            model=self._llm.model_name,
            duration_seconds=round(time.perf_counter() - started, 1),
        )
