from datetime import date
from decimal import Decimal
from typing import Annotated, Literal
from typing_extensions import Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    HttpUrl,
    PositiveInt,
    StringConstraints,
    model_validator,
)


NonBlankText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
CurrencyCode = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
PriceAmount = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
PriceStatus = Literal["exact_trip_match", "from_price", "estimated", "unverified"]
ResearchCategory = Literal["stays", "attractions", "dining"]


class ResearchSource(BaseModel):
    source_id: NonBlankText
    url: HttpUrl
    searched_at: AwareDatetime


class PriceInfo(BaseModel):
    status: PriceStatus = "unverified"
    source: ResearchSource
    amount: PriceAmount | None = None
    max_amount: PriceAmount | None = None
    currency: CurrencyCode | None = None
    unit: NonBlankText | None = None
    conditions: NonBlankText | None = None
    evidence_quote: NonBlankText | None = None

    @model_validator(mode="after")
    def validate_price(self) -> Self:
        if self.max_amount is not None and (
            self.amount is None or self.max_amount < self.amount
        ):
            raise ValueError("max_amount requires amount and must be at least amount.")
        if self.status != "unverified" and (
            self.amount is None or self.currency is None or self.unit is None
        ):
            raise ValueError("A classified price requires an amount, currency, and unit.")
        if self.status == "exact_trip_match" and self.evidence_quote is None:
            raise ValueError("An exact trip match requires a source quote.")
        return self


class ResearchCandidate(BaseModel):
    name: NonBlankText
    source: ResearchSource
    area: NonBlankText | None = None
    prices: list[PriceInfo] = Field(default_factory=list)


class StayCandidate(ResearchCandidate):
    check_in: date | None = None
    check_out: date | None = None
    guest_count: PositiveInt | None = None
    room_type: NonBlankText | None = None
    room_capacity: PositiveInt | None = None
    room_count: PositiveInt | None = None
    included_fees: list[NonBlankText] = Field(default_factory=list)
    excluded_fees: list[NonBlankText] = Field(default_factory=list)


class AttractionCandidate(ResearchCandidate):
    opening_hours: NonBlankText | None = None


class DiningCandidate(ResearchCandidate):
    cuisine: NonBlankText | None = None


class ResearchResult(BaseModel):
    stays: list[StayCandidate] = Field(default_factory=list)
    attractions: list[AttractionCandidate] = Field(default_factory=list)
    dining: list[DiningCandidate] = Field(default_factory=list)
    missing_reasons: dict[ResearchCategory, NonBlankText] = Field(default_factory=dict)
    rejected_candidates: list[NonBlankText] = Field(default_factory=list)
