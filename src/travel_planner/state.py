from typing_extensions import Self

from pydantic import BaseModel, ConfigDict, Field

from .models import TravelPreferences
from .research_models import NonBlankText, ResearchResult
from .transport_models import TransportResult


class TripState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preferences: TravelPreferences
    research: ResearchResult | None = None
    transport: TransportResult | None = None
    searches_used: int = Field(default=0, ge=0)
    errors: dict[NonBlankText, NonBlankText] = Field(default_factory=dict)

    @classmethod
    def from_saved_json(cls, data: str | bytes | bytearray) -> Self:
        return cls.model_validate_json(data, context={"allow_past_departure": True})


class StateUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    research: ResearchResult | None = None
    transport: TransportResult | None = None
    searches_used_delta: int = Field(default=0, ge=0)
    errors: dict[NonBlankText, NonBlankText] = Field(default_factory=dict)


def apply_update(state: TripState, update: StateUpdate) -> TripState:
    return TripState(
        preferences=state.preferences,
        research=update.research if update.research is not None else state.research,
        transport=update.transport if update.transport is not None else state.transport,
        searches_used=state.searches_used + update.searches_used_delta,
        errors={**state.errors, **update.errors},
    )
