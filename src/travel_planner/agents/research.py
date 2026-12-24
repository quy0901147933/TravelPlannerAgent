from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from pydantic import ValidationError

from .. import diagnostics, workflow
from ..integrations.groq_tool_calling import send_groq_turn
from ..prompts.research import RESEARCH_FINAL_PROMPT, RESEARCH_SYSTEM_PROMPT
from ..research_models import (
    AttractionCandidate,
    DiningCandidate,
    PriceInfo,
    PriceStatus,
    ResearchResult,
    ResearchSource,
    StayCandidate,
)
from ..workflow import run_search_loop, serialize_search_result

if TYPE_CHECKING:
    from ..models import TravelPreferences


@dataclass(frozen=True)
class _SearchSource:
    title: str
    url: str
    searched_at: str
    content: str

    def as_reference(self, source_id: str) -> ResearchSource:
        return ResearchSource(source_id=source_id, url=self.url, searched_at=self.searched_at)


_JSON_FENCE = re.compile(r"\A```(?:json)?[ \t]*\r?\n(.*?)\r?\n```\Z", re.IGNORECASE | re.DOTALL)
_SOURCE_STATEMENT = re.compile(r"[\r\n]+|(?<=[.!?])\s+")
_AMOUNT = r"[0-9]+(?:[.,][0-9]{1,2})?"
_CURRENCY = r"€|£|EUR|GBP|USD|CAD|CHF"
_UNIT = r"night|stay|room|person|ticket|meal|adult"
_RATE = re.compile(
    rf"(?:(?P<qualifier>from|starting at|à partir de|about|around|approximately|estimated(?: at)?)\s+)?"
    rf"(?:(?P<leading_currency>{_CURRENCY})\s*)?(?P<amount>{_AMOUNT})"
    rf"(?:\s*[-–]\s*(?P<max_amount>{_AMOUNT}))?"
    rf"(?:\s*(?P<trailing_currency>{_CURRENCY}))?\s*(?:per\s+|/\s*|par\s+)"
    rf"(?P<unit>{_UNIT}|nuit|séjour|chambre|personne|billet|repas|adulte)"
    r"(?P<terms> .+)?",
    re.IGNORECASE,
)
_CURRENCY_ALIASES = {"€": "EUR", "£": "GBP"}
_UNIT_ALIASES = {
    "nuit": "night", "séjour": "stay", "chambre": "room", "personne": "person",
    "billet": "ticket", "repas": "meal", "adulte": "adult",
}
_ISO_DATE = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
_DATE_RANGE = rf"(?:from|du) (?P<check_in>{_ISO_DATE}) (?:to|au) (?P<check_out>{_ISO_DATE})"
_PARTY = (
    r"(?:for|pour) (?:(?P<rooms>[1-9][0-9]{0,2}) (?:rooms?|chambres?) (?:with|avec) )?"
    r"(?P<guests>[1-9][0-9]{0,2}) (?:guests?|adults?|people|personnes?|adultes?)"
    r"(?(rooms) (?:each|per room|par chambre))"
)
_STAY_TERMS = (
    re.compile(rf"{_PARTY},? {_DATE_RANGE}", re.IGNORECASE),
    re.compile(rf"{_DATE_RANGE},? {_PARTY}", re.IGNORECASE),
)


def _send_research_turn(client, messages, *, allow_tool: bool):
    if allow_tool:
        return send_groq_turn(client, messages, allow_tool=True)

    # Final synthesis uses the data from the search without the tool-call
    # history, which can prompt Groq to issue a call after the budget expires.
    trip = next(message["content"] for message in messages if message["role"] == "user")
    evidence = [json.loads(message["content"]) for message in messages if message["role"] == "tool"]
    final_messages = [
        {"role": "system", "content": RESEARCH_SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps({"trip": trip, "search_results": evidence}, ensure_ascii=False)},
    ]
    return send_groq_turn(
        client, final_messages, allow_tool=False, final_system_prompt=RESEARCH_FINAL_PROMPT, json_object=True,
    )


def research_trip(
    client, preferences: TravelPreferences, *, max_searches: int = 2, search=None, on_turn=None,
) -> ResearchResult:
    if type(max_searches) is not int or not 0 <= max_searches <= 2:
        raise ValueError("max_searches must be an integer from 0 to 2.")
    if max_searches == 0:
        reason = "Search budget exhausted."
        return ResearchResult(missing_reasons={
            "stays": reason, "attractions": reason, "dining": reason,
        })

    sources: dict[str, _SearchSource] = {}
    search_state = {"index": 0, "max_results": 3}

    def traced_search(**kwargs):
        search_state["max_results"] = kwargs.get("max_results", 3)
        runner = search if search is not None else workflow.search_travel_info
        return runner(**kwargs)

    def format_search_result(result):
        payload = json.loads(serialize_search_result(result))
        traced_results = []
        for entry in payload["results"]:
            source_id = f"src_{len(sources) + 1}"
            entry["source_id"] = source_id
            sources[source_id] = _SearchSource(
                title=entry["title"], url=entry["url"],
                searched_at=payload["searched_at"], content=entry["content"],
            )
            traced_results.append({"source_id": source_id, "url": entry["url"]})
        search_state["index"] += 1
        diagnostics.research_search(
            search_state["index"], payload["query"], search_state["max_results"], len(payload["results"]),
        )
        diagnostics.research_sources(search_state["index"], traced_results)
        return json.dumps(payload, ensure_ascii=False)

    messages = [
        {"role": "system", "content": RESEARCH_SYSTEM_PROMPT},
        {"role": "user", "content": preferences.model_dump_json()},
    ]
    answer = run_search_loop(
        client, messages, max_searches=max_searches, search=traced_search,
        send_turn=on_turn or _send_research_turn,
        format_search_result=format_search_result,
    )
    result = _parse_candidates(answer, sources, preferences)
    diagnostics.research_selection(result.stays, sources)
    return result


def _parse_candidates(
    answer: str, sources: dict[str, _SearchSource], preferences: TravelPreferences,
) -> ResearchResult:
    answer = answer.strip()
    fence = _JSON_FENCE.fullmatch(answer)
    if fence:
        answer = fence.group(1)
    try:
        payload = json.loads(answer, parse_constant=_reject_json_constant)
    except ValueError as exc:
        raise ValueError("Research response contains invalid JSON.") from exc
    if not isinstance(payload, dict):
        raise ValueError("Research response must be a JSON object.")

    result = ResearchResult()
    for category, candidate_type in (
        ("stays", StayCandidate),
        ("attractions", AttractionCandidate),
        ("dining", DiningCandidate),
    ):
        entries = payload.get(category)
        if not isinstance(entries, list):
            raise ValueError(f"Research response must include a {category} array.")
        candidates = getattr(result, category)
        for index, entry in enumerate(entries, start=1):
            if not isinstance(entry, dict):
                result.rejected_candidates.append(f"{category}[{index}]: invalid candidate.")
                continue
            source_id = entry.get("source_id")
            if not isinstance(source_id, str) or source_id not in sources:
                result.rejected_candidates.append(f"{category}[{index}]: unknown source.")
                continue
            search_source = sources[source_id]
            try:
                candidate = candidate_type(
                    name=entry.get("name"), area=entry.get("area"),
                    source=search_source.as_reference(source_id),
                )
            except ValidationError:
                result.rejected_candidates.append(f"{category}[{index}]: invalid candidate.")
                continue
            raw_prices = entry.get("prices")
            if isinstance(raw_prices, list):
                for raw_price in raw_prices:
                    price = _verify_price(raw_price, sources, candidate, preferences)
                    if price is not None:
                        candidate.prices.append(price)
            if not candidate.prices:
                candidate.prices.append(PriceInfo(source=candidate.source))
            candidates.append(candidate)
        if not candidates:
            result.missing_reasons[category] = "No sourced candidates found."
    return result


def _reject_json_constant(token: str) -> None:
    raise ValueError(f"{token} is not valid JSON.")


def _verify_price(
    raw_price, sources: dict[str, _SearchSource],
    candidate: StayCandidate | AttractionCandidate | DiningCandidate,
    preferences: TravelPreferences,
) -> PriceInfo | None:
    if not isinstance(raw_price, dict):
        return None
    source_id = raw_price.get("source_id")
    if not isinstance(source_id, str) or source_id not in sources:
        return None
    source = sources[source_id]
    try:
        reference = source.as_reference(source_id)
    except ValidationError:
        return None

    quote = raw_price.get("evidence_quote")
    if not isinstance(quote, str) or not quote.strip():
        return PriceInfo(source=reference)
    statement = _price_statement(quote, source, candidate.name)
    if statement is None:
        return PriceInfo(source=reference)
    evidence = PriceInfo(source=reference, evidence_quote=quote)
    rate = _RATE.fullmatch(statement)
    if rate is None:
        return evidence

    currency_tokens = (rate["leading_currency"], rate["trailing_currency"])
    currencies = {
        _CURRENCY_ALIASES.get(token, token.upper()) for token in currency_tokens if token
    }
    unit = rate["unit"].casefold()
    unit = _UNIT_ALIASES.get(unit, unit)
    amount = Decimal(rate["amount"].replace(",", "."))
    max_amount = Decimal(rate["max_amount"].replace(",", ".")) if rate["max_amount"] else None
    try:
        proposed = PriceInfo.model_validate({
            "source": reference, "amount": raw_price.get("amount"),
            "max_amount": raw_price.get("max_amount"), "currency": raw_price.get("currency"),
            "unit": raw_price.get("unit"),
        })
    except ValidationError:
        return evidence
    if (
        currencies != {proposed.currency} or proposed.unit != f"per_{unit}"
        or proposed.amount != amount or proposed.max_amount != max_amount
    ):
        return evidence

    terms = (rate["terms"] or "").strip()
    status = _price_status(rate["qualifier"], max_amount, terms, unit, candidate, preferences)
    return PriceInfo(
        source=reference, evidence_quote=quote, conditions=terms or None, status=status,
        amount=amount, max_amount=max_amount, currency=proposed.currency, unit=proposed.unit,
    )


def _price_statement(quote: str, source: _SearchSource, candidate_name: str) -> str | None:
    normalized_quote = " ".join(quote.split())
    # Require the whole statement so the model cannot omit a modifier such as "from".
    if not any(
        normalized_quote == " ".join(statement.split())
        for statement in _SOURCE_STATEMENT.split(source.content)
    ):
        return None

    label, separator, statement = normalized_quote.partition(":")
    name = " ".join(candidate_name.split()).casefold()
    if separator:
        if label.casefold() != name:
            return None
        return statement.strip().rstrip(".")
    if " ".join(source.title.split()).casefold() == name:
        return normalized_quote.rstrip(".")
    return None


def _price_status(
    qualifier: str | None, max_amount: Decimal | None, terms: str, unit: str,
    candidate: StayCandidate | AttractionCandidate | DiningCandidate,
    preferences: TravelPreferences,
) -> PriceStatus:
    if qualifier and qualifier.casefold() in {"from", "starting at", "à partir de"}:
        return "from_price"
    if isinstance(candidate, StayCandidate):
        if terms and not _matches_stay(terms, preferences):
            return "unverified"
        if qualifier or max_amount is not None:
            return "estimated"
        if terms and unit in {"night", "stay", "room"}:
            return "exact_trip_match"
        return "unverified"
    if not terms:
        return "estimated"
    return "unverified"


def _matches_stay(terms: str, preferences: TravelPreferences) -> bool:
    for pattern in _STAY_TERMS:
        match = pattern.fullmatch(terms)
        if match:
            break
    else:
        return False

    try:
        check_in = date.fromisoformat(match["check_in"])
        check_out = date.fromisoformat(match["check_out"])
    except ValueError:
        return False
    guests = int(match["guests"]) * int(match["rooms"] or "1")
    return (
        check_in == preferences.departure_day
        and (check_out - check_in).days == preferences.duration_days - 1
        and guests == preferences.num_adults
    )
