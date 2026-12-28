from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from app.schemas.provenance import (
    FetchPlan,
    NormalizedObservationInput,
    ProviderDescriptor,
    ProviderHealthResult,
    RawFetchEnvelope,
)


class ProviderContractError(RuntimeError):
    """The provider response violated its approved structured-data contract."""


class ProviderUnavailableError(RuntimeError):
    """All bounded attempts to contact a configured provider failed."""


@runtime_checkable
class ProviderAdapter(Protocol):
    """Provider-independent async boundary consumed by ingestion workflows.

    Implementations may know vendor field names. Callers outside the ingestion
    boundary receive only :class:`NormalizedObservationInput` objects.
    """

    @property
    def descriptor(self) -> ProviderDescriptor: ...

    async def fetch(self, plan: FetchPlan) -> RawFetchEnvelope: ...

    async def normalize(
        self, envelope: RawFetchEnvelope, *, parser_version: str
    ) -> Sequence[NormalizedObservationInput]: ...

    async def healthcheck(self) -> ProviderHealthResult: ...
