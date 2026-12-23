"""Maps catalog model names to provider instances."""

import asyncio
from collections.abc import Mapping

from app.core.catalog import ModelCatalog
from app.providers.base import LLMProvider


class ProviderRegistry:
    def __init__(self, catalog: ModelCatalog, providers: Mapping[str, LLMProvider]) -> None:
        missing = {spec.provider for spec in catalog.models.values()} - set(providers)
        if missing:
            raise ValueError(f"No provider instance for kinds: {sorted(missing)}")
        self._catalog = catalog
        self._providers = dict(providers)

    def get(self, model: str) -> LLMProvider:
        """Return the provider serving ``model`` (KeyError if unknown)."""
        return self._providers[self._catalog.models[model].provider]

    def provider_by_kind(self, kind: str) -> LLMProvider:
        return self._providers[kind]

    async def health(self) -> dict[str, bool]:
        kinds = list(self._providers)
        results = await asyncio.gather(*(self._providers[k].health() for k in kinds))
        return dict(zip(kinds, results, strict=True))
