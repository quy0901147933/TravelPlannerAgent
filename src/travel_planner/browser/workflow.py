"""Versioned, validated configuration for the BlaBlaCar Bus workflow."""

from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlencode

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .search_loop import BrowserSearchGoal

FIXTURE_CONTROLS = ("Điểm đi", "Điểm đến", "Ngày đi", "Ngày về", "Người lớn", "Tìm chuyến")
Label = Annotated[str, Field(min_length=1, max_length=80)]


class BlaBlaCarWorkflow(BaseModel):
    # The JSON records the verified operation. It cannot grant network or DOM
    # authority, even when supplied from a caller-selected file.
    model_config = ConfigDict(extra="forbid", strict=True)
    provider: Literal["blablacar_bus"]
    version: int = Field(ge=1)
    search_url: Literal["https://www.blablacar.fr/search"]
    steps: tuple[Literal["open_search"], Literal["read_bus_panel"], Literal["verify_route_date_party"]]
    inputs: tuple[Literal["origin"], Literal["destination"], Literal["departure"], Literal["adults"]]
    transport_type: Literal["BUS"]
    operator: Literal["OUIBUS"]
    bus_panel_id: Literal["content-BUS"]
    trip_path: Literal["/trip"]
    price_id_prefix: Literal["pricing-"]
    price_rule: Literal["party_eur_in_same_card"]
    fixture_labels: dict[str, Annotated[tuple[Label, ...], Field(min_length=1, max_length=4)]]

    @model_validator(mode="after")
    def check_labels(self) -> "BlaBlaCarWorkflow":
        if set(self.fixture_labels) != set(FIXTURE_CONTROLS):
            raise ValueError("Unexpected workflow controls")
        all_labels = []
        for canonical, labels in self.fixture_labels.items():
            if labels[0] != canonical:
                raise ValueError("A workflow must retain each original label")
            all_labels.extend(label.casefold() for label in labels)
            if any(label != label.strip() or any(not c.isprintable() for c in label) for label in labels):
                raise ValueError("Invalid fixture label")
        if len(set(all_labels)) != len(all_labels):
            raise ValueError("A fixture label must identify exactly one control")
        return self

    def search_address(self, goal: BrowserSearchGoal) -> str:
        if goal.return_date is not None:
            raise ValueError("Replay one direction at a time")
        params = {
            "fn": goal.origin,
            "tn": goal.destination,
            "db": goal.departure.isoformat(),
            "seats": str(goal.adults),
            "search_origin": "BUS_ROUTE",
            "transport_type": self.transport_type,
            **{f"p{i}[ac]": "adult" for i in range(goal.adults)},
        }
        return f"{self.search_url}?{urlencode(params)}"


def load_workflow(path: Path) -> BlaBlaCarWorkflow:
    return BlaBlaCarWorkflow.model_validate_json(path.read_bytes())
