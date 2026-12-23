"""Shared type aliases."""

from typing import Literal

Tier = Literal["easy", "hard"]
CachePolicy = Literal["default", "bypass", "force"]
CacheStatus = Literal["HIT", "MISS", "BYPASS"]
FinishReason = Literal["stop", "length"]
