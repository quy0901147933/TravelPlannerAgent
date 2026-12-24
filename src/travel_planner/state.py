from datetime import date
from typing import Literal

from typing_extensions import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .browser.validation import OfferValidation, TicketDetails, StayDetails
from .browser.reopen import ReopenDecision

from .models import TravelPreferences
from .research_models import NonBlankText, ResearchResult
from .transport_models import TransportResult


class OfferItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    scope: Literal["outbound", "inbound", "stay"]
    details: TicketDetails | StayDetails
    validation: OfferValidation
    night: date | None = None

    @classmethod
    def from_browser(cls, *, scope, details, validation: OfferValidation, night=None) -> Self:
        """Keep the public source path and discard session-specific link data."""
        quote = validation.quote
        source = quote.source
        url = source.url
        public_url = str(url).split("?", 1)[0].split("#", 1)[0]
        public_source = source.model_copy(update={"url": type(url)(public_url)})
        public_quote = quote.model_copy(update={"source": public_source})
        return cls(
            scope=scope, details=details, night=night,
            validation=validation.model_copy(update={"quote": public_quote}),
        )

    @model_validator(mode="after")
    def check_item(self) -> Self:
        if (self.scope == "stay") != isinstance(self.details, StayDetails):
            raise ValueError("Offer details must match the service")
        if self.night is not None:
            if not isinstance(self.details, StayDetails):
                raise ValueError("Only rooms have nightly rates")
            if ((self.details.check_in and self.night < self.details.check_in)
                    or (self.details.check_out and self.night >= self.details.check_out)):
                raise ValueError("Night outside stay")
        url = self.validation.quote.source.url
        if url.username or url.password or url.query or url.fragment:
            raise ValueError("Use a public source URL without credentials, query or fragment")
        return self


class TripOffer(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    offer_id: NonBlankText
    provider: Literal["eurostar", "blablacar", "accor"]
    status: Literal["verified", "partial", "handoff", "unavailable", "error"]
    reason: NonBlankText | None = None
    items: tuple[OfferItem, ...] = ()
    reopen: ReopenDecision | None = None
    reopen_status: Literal["verified", "search_verified", "unverified"] = "unverified"

    @model_validator(mode="after")
    def check_items(self) -> Self:
        seen = set()
        for item in self.items:
            if (self.provider == "accor") != (item.scope == "stay"):
                raise ValueError("Provider and service differ")
            key = (item.scope, item.night)
            if key in seen:
                raise ValueError("Duplicate leg or night")
            seen.add(key)
            if self.status == "verified":
                result = item.validation
                if (result.checks.get("price") != "verified" or result.status == "mismatch"
                        or result.quote.amount is None or not result.quote.currency
                        or not result.quote.unit or result.quote.availability != "available"):
                    raise ValueError("Verified offers require available, confirmed prices")
        if ("stay", None) in seen and len(seen) > 1:
            raise ValueError("Cannot combine nightly and whole-stay prices")
        if self.status == "verified" and not self.items:
            raise ValueError("Verified offer requires evidence")
        return self


class OfferCollection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offers: list[TripOffer] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_offers(self) -> Self:
        if len({offer.offer_id for offer in self.offers}) != len(self.offers):
            raise ValueError("Duplicate offer_id")
        return self


class TripState(OfferCollection):
    model_config = ConfigDict(extra="forbid")

    preferences: TravelPreferences
    research: ResearchResult | None = None
    transport: TransportResult | None = None
    searches_used: int = Field(default=0, ge=0)
    errors: dict[NonBlankText, NonBlankText] = Field(default_factory=dict)

    @classmethod
    def from_saved_json(cls, data: str | bytes | bytearray) -> Self:
        return cls.model_validate_json(data, context={"allow_past_departure": True})


class StateUpdate(OfferCollection):
    model_config = ConfigDict(extra="forbid")

    research: ResearchResult | None = None
    transport: TransportResult | None = None
    searches_used_delta: int = Field(default=0, ge=0)
    errors: dict[NonBlankText, NonBlankText] = Field(default_factory=dict)


def apply_update(state: TripState, update: StateUpdate) -> TripState:
    offers = {offer.offer_id: offer for offer in state.offers}
    for offer in update.offers:
        previous = offers.get(offer.offer_id)
        if previous and previous.provider != offer.provider:
            raise ValueError("An offer_id cannot change provider")
        offers[offer.offer_id] = offer
    return TripState(
        offers=list(offers.values()),
        preferences=state.preferences,
        research=update.research if update.research is not None else state.research,
        transport=update.transport if update.transport is not None else state.transport,
        searches_used=state.searches_used + update.searches_used_delta,
        errors={**state.errors, **update.errors},
    )
