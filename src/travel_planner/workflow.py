import json
import os
from datetime import datetime

from .integrations.groq_tool_calling import send_groq_turn
from .integrations.tavily_search import search_travel_info as _search_tavily


def search_travel_info(query: str, max_results: int = 3):
    return _search_tavily(query=query, max_results=max_results, api_key=os.environ.get("TAVILY_API_KEY", ""))


def answer_travel_question(client, question: str):
    question = question.strip()
    if not question:
        raise ValueError("Question must not be empty.")

    messages: list[dict[str, object]] = [{"role": "user", "content": question}]
    first_message = send_groq_turn(client, messages, allow_tool=True)
    if first_message.role != "assistant":
        raise ValueError("Groq returned an invalid message role.")

    tool_calls = first_message.tool_calls
    if tool_calls is not None and not isinstance(tool_calls, list):
        raise ValueError("tool_calls must be a list.")

    answer_message = first_message

    if tool_calls:
        tool_call, arguments = parse_search_tool_call(tool_calls)
        search_result = search_travel_info(**arguments)
        tool_content = serialize_search_result(search_result)

        messages.append({
            "role": "assistant",
            "content": first_message.content,
            "tool_calls": [tool_call.model_dump(mode="json")],
        })
        messages.append({
            "role": "tool",
            "tool_call_id": tool_call.id,
            "content": tool_content,
        })

        answer_message = send_groq_turn(client, messages, allow_tool=False)
        if answer_message.role != "assistant":
            raise ValueError("Groq returned an invalid message role.")
        if answer_message.tool_calls:
            raise ValueError("Groq requested another tool call.")

    content = answer_message.content
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Groq returned an empty answer.")

    return content


def answer_travel_question_multistep(client, question: str) -> str:
    if not isinstance(question, str):
        raise ValueError("Question must be a string.")
    question = question.strip()
    if not question:
        raise ValueError("Question must not be empty.")

    messages = [{"role": "user", "content": question}]
    return run_search_loop(client, messages, max_searches=2)


def run_search_loop(
    client, messages, *, max_searches: int,
    search=None, send_turn=None, format_search_result=None,
) -> str:
    """Run Groq turns with up to the given number of Tavily searches."""
    send_turn = send_turn or send_groq_turn
    format_search_result = format_search_result or serialize_search_result
    for searches_completed in range(max_searches + 1):
        allow_tool = searches_completed < max_searches
        reply = send_turn(client, messages, allow_tool=allow_tool)
        if reply.role != "assistant":
            raise ValueError("Groq returned an invalid message role.")
        if reply.tool_calls is not None and not isinstance(reply.tool_calls, list):
            raise ValueError("tool_calls must be a list.")
        if not reply.tool_calls:
            if not isinstance(reply.content, str) or not reply.content.strip():
                raise ValueError("Groq returned an empty answer.")
            return reply.content
        if not allow_tool:
            raise ValueError("Groq requested another tool call.")

        tool_call, arguments = parse_search_tool_call(reply.tool_calls)
        tool_content = format_search_result((search or search_travel_info)(**arguments))
        messages.extend([
            {
                "role": "assistant",
                "content": reply.content,
                "tool_calls": [tool_call.model_dump(mode="json")],
            },
            {"role": "tool", "tool_call_id": tool_call.id, "content": tool_content},
        ])


def serialize_search_result(result):
    try:
        if hasattr(result, "model_dump_json"):
            result = result.model_dump_json()
        if isinstance(result, str):
            result = json.loads(result)
    except (TypeError, ValueError) as exc:
        raise ValueError("Search tool returned invalid JSON.") from exc

    if not isinstance(result, dict):
        raise ValueError("Search tool output must be a JSON object.")

    query = result.get("query")
    searched_at = result.get("searched_at")
    results = result.get("results")
    if not isinstance(query, str) or not query.strip() or not isinstance(results, list):
        raise ValueError("Search tool output has an invalid query or results field.")

    if not isinstance(searched_at, str):
        raise ValueError("Search tool output must contain a timestamp.")
    try:
        timestamp = datetime.fromisoformat(searched_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Search tool timestamp is invalid.") from exc
    if timestamp.utcoffset() is None:
        raise ValueError("Search tool timestamp must include a timezone.")

    for entry in results:
        if not isinstance(entry, dict) or any(
            not isinstance(entry.get(field), str) for field in ("title", "url", "content")
        ):
            raise ValueError("Search result must contain a title, URL, and content.")

    try:
        return json.dumps(result, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("Search tool result could not be serialized.") from exc


def parse_search_tool_call(tool_calls):
    if not isinstance(tool_calls, list) or len(tool_calls) != 1:
        raise ValueError("Expected exactly one tool call.")

    tool_call = tool_calls[0]

    call_id = getattr(tool_call, "id", None)
    if getattr(tool_call, "type", None) != "function" or not isinstance(call_id, str) or not call_id.strip():
        raise ValueError("Invalid tool call type or ID.")

    function = getattr(tool_call, "function", None)
    if getattr(function, "name", None) != "search_travel_info":
        raise ValueError("Unexpected tool name.")

    raw_arguments = getattr(function, "arguments", None)
    if not isinstance(raw_arguments, str):
        raise ValueError("Tool arguments must be a JSON string.")

    try:
        arguments = json.loads(raw_arguments)
    except json.JSONDecodeError as exc:
        raise ValueError("Tool arguments contain invalid JSON.") from exc

    if not isinstance(arguments, dict):
        raise ValueError("Tool arguments must be a JSON object.")

    if arguments.keys() - {"query", "max_results"}:
        raise ValueError("Tool arguments contain unknown fields.")

    query = arguments.get("query")
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 1000:
        raise ValueError("query must contain 1 to 1000 characters.")

    max_results = arguments.get("max_results", 3)
    if type(max_results) is not int or not 1 <= max_results <= 5:
        raise ValueError("max_results must be an integer from 1 to 5.")

    return tool_call, {"query": query.strip(), "max_results": max_results}
