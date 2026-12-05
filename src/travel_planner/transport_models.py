from dataclasses import dataclass
from datetime import date
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, Field, HttpUrl, PositiveInt, field_validator

from .research_models import NonBlankText, PriceInfo, ResearchSource


TransportDirection = Literal["outbound", "inbound"]
TransportGroup = Literal[TransportDirection, "local"]


class GTFSSource(BaseModel):
    url: HttpUrl
    downloaded_at: AwareDatetime
    sha256: Annotated[str, Field(pattern=r"^[a-fA-F0-9]{64}$")]


class ScheduledTrip(BaseModel):
    operator: NonBlankText
    trip_id: NonBlankText
    trip_number: NonBlankText | None = None
    service_date: date
    boarding_stop_id: NonBlankText
    boarding_stop_name: NonBlankText
    alighting_stop_id: NonBlankText
    alighting_stop_name: NonBlankText
    departure_at: AwareDatetime
    arrival_at: AwareDatetime


class UnverifiedTransportPrice(BaseModel):
    model_config = {"extra": "forbid"}

    status: Literal["unverified"] = "unverified"


class TransportDuration(BaseModel):
    status: Literal["scheduled", "estimated", "unverified"] = "unverified"
    minutes: PositiveInt | None = None
    source: ResearchSource | None = None
    evidence_quote: NonBlankText | None = None


class TransportCandidate(BaseModel):
    mode: NonBlankText
    origin: NonBlankText | None = None
    destination: NonBlankText
    source: ResearchSource | GTFSSource
    price: PriceInfo | UnverifiedTransportPrice = Field(default_factory=UnverifiedTransportPrice)
    duration: TransportDuration
    schedule: ScheduledTrip | None = None


@dataclass(frozen=True)
class LocalFarePurchase:
    fare_id: str
    name: str
    quantity: int
    unit_price_cents: int
    source_urls: tuple[str, ...]


@dataclass(frozen=True)
class LocalFareEstimate:
    status: Literal["calculated", "estimated", "unavailable"]
    total_cents: int | None
    support_fee_cents: int = 0
    purchases: tuple[LocalFarePurchase, ...] = ()
    assumption: str | None = None
    reason: str | None = None
    currency: str = "EUR"

    def __post_init__(self) -> None:
        if self.status == "unavailable":
            if self.total_cents is not None:
                raise ValueError("An unavailable local fare must have no total.")
        elif type(self.total_cents) is not int or self.total_cents < 0:
            raise ValueError("A calculated or estimated local fare requires a non-negative total in cents.")


class TransportResult(BaseModel):
    outbound: list[TransportCandidate] = Field(default_factory=list)
    inbound: list[TransportCandidate] = Field(default_factory=list)
    local: list[TransportCandidate] = Field(default_factory=list)
    local_fare: LocalFareEstimate | None = None
    missing_reasons: dict[TransportGroup, NonBlankText] = Field(default_factory=dict)
    search_errors: dict[Literal[TransportDirection, "intercity", "local", "groq"], NonBlankText] = (
        Field(default_factory=dict)
    )
    rejected_candidates: list[NonBlankText] = Field(default_factory=list)
    reference_prices: dict[TransportDirection, list[PriceInfo]] = Field(default_factory=dict)
    price_notice: NonBlankText | None = None
    gtfs_errors: dict[NonBlankText, NonBlankText] = Field(default_factory=dict)

    @field_validator("reference_prices")
    @classmethod
    def validate_reference_prices(
        cls, prices: dict[TransportDirection, list[PriceInfo]],
    ) -> dict[TransportDirection, list[PriceInfo]]:
        for direction_prices in prices.values():
            for price in direction_prices:
                if price.status not in ("from_price", "estimated") or price.evidence_quote is None:
                    raise ValueError("A reference price requires a source quote and a reference status.")
        return prices
