"""Demo seeding: imports the synthetic statement and applies demo budgets/profile."""

import yaml
from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

from finance_coach.core.config import Settings
from finance_coach.core.errors import ConfigurationError
from finance_coach.domain.schemas import BudgetItem, ImportResult, ProfileData
from finance_coach.services.importer import ImportService
from finance_coach.services.planning import PlanningService

DEMO_STATEMENT = "demo_bank_statement.csv"
DEMO_SETUP = "demo_setup.yaml"
DEMO_PROFILE = "demo_bank"


class DemoService:
    def __init__(self, session: AsyncSession, settings: Settings, importer: ImportService, planning: PlanningService):
        self._session = session
        self._settings = settings
        self._importer = importer
        self._planning = planning

    async def seed(self) -> ImportResult:
        """Idempotent: re-seeding skips already-imported rows thanks to de-duplication hashes."""
        statement = self._settings.demo_data_dir / DEMO_STATEMENT
        setup_file = self._settings.demo_data_dir / DEMO_SETUP
        if not statement.exists() or not setup_file.exists():
            raise ConfigurationError("Demo files missing. Run: python scripts/generate_synthetic_data.py")
        setup = yaml.safe_load(setup_file.read_text(encoding="utf-8"))
        await self._planning.update_profile(ProfileData.model_validate(setup["profile"]))
        await self._planning.replace_budgets(
            [BudgetItem(category=k, monthly_limit=v) for k, v in setup["budgets"].items()]
        )
        return await self._importer.import_statement(statement.read_bytes(), DEMO_STATEMENT, DEMO_PROFILE)

    async def reset(self) -> None:
        """Delete all application data (tables are recreated empty)."""
        connection = await self._session.connection()
        for table in reversed(SQLModel.metadata.sorted_tables):
            await connection.execute(table.delete())
        await self._session.commit()
