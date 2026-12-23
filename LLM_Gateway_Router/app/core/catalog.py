"""Model catalog loaded from ``config/models.yaml``."""

from decimal import Decimal
from pathlib import Path
from typing import Literal, Self

import yaml
from pydantic import BaseModel, Field, model_validator

from app.schemas.common import Tier

ProviderKind = Literal["ollama", "mock_cloud", "mock_flaky"]


class ModelSpec(BaseModel):
    provider: ProviderKind
    description: str = ""
    input_per_1m: Decimal = Field(ge=0)
    output_per_1m: Decimal = Field(ge=0)


class ModelCatalog(BaseModel):
    """Aliases, tier fallback chains and per-model pricing."""

    aliases: dict[str, Tier]
    baseline_model: str
    chaos_model: str
    models: dict[str, ModelSpec]
    tiers: dict[Tier, list[str]]

    @model_validator(mode="after")
    def _check_references(self) -> Self:
        missing_tiers = {"easy", "hard"} - set(self.tiers)
        if missing_tiers:
            raise ValueError(f"tiers missing: {sorted(missing_tiers)}")
        referenced = {self.baseline_model, self.chaos_model}
        for chain in self.tiers.values():
            if not chain:
                raise ValueError("tier chains must not be empty")
            referenced.update(chain)
        unknown = referenced - set(self.models)
        if unknown:
            raise ValueError(f"unknown models referenced: {sorted(unknown)}")
        return self

    def is_known_model(self, name: str) -> bool:
        """True for 'auto', an alias, or a catalog model."""
        return name == "auto" or name in self.aliases or name in self.models


def load_catalog(path: Path) -> ModelCatalog:
    """Load and validate the catalog YAML file."""
    with path.open(encoding="utf-8") as handle:
        return ModelCatalog.model_validate(yaml.safe_load(handle))
