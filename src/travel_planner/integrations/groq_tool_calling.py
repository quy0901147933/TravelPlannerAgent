SEARCH_TRAVEL_TOOL = {
    "type": "function",
    "function": {
        "name": "search_travel_info",
        "description": "Search the web for information relevant to a travel question.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 1, "maxLength": 1000},
                "max_results": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
}



def send_groq_turn(client, messages, *, allow_tool: bool, final_system_prompt=None,
                   json_object=False, response_format=None, temperature=None,
                   reasoning_effort=None, max_completion_tokens=None):
    request_options = {}
    if allow_tool:
        request_options = {"tools": [SEARCH_TRAVEL_TOOL], "tool_choice": "auto"}
    else:
        if response_format is not None:
            request_options = {"response_format": response_format}
        elif json_object:
            request_options = {"response_format": {"type": "json_object"}}
        messages = [
            {
                "role": "system",
                "content": final_system_prompt or (
                    "Give the final answer now. Use the available search results and "
                    "cite their sources where relevant. If evidence is insufficient, "
                    "say what could not be verified. Do not call tools."
                ),
            },
            *messages,
        ]
    for name, value in (
        ("temperature", temperature), ("reasoning_effort", reasoning_effort),
        ("max_completion_tokens", max_completion_tokens),
    ):
        if value is not None:
            request_options[name] = value
    response = client.chat.completions.create(
        model="openai/gpt-oss-20b",
        messages=messages,
        timeout=20.0,
        **request_options,
    )
    if not response.choices or response.choices[0].message is None:
        raise ValueError("Groq returned no message.")
    return response.choices[0].message
