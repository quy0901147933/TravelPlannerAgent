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


def send_groq_turn(client, messages, *, allow_tool: bool, final_system_prompt=None):
    tool_options = {}
    if allow_tool:
        tool_options = {"tools": [SEARCH_TRAVEL_TOOL], "tool_choice": "auto"}
    else:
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
    response = client.chat.completions.create(
        model="openai/gpt-oss-20b",
        messages=messages,
        timeout=20.0,
        **tool_options,
    )
    if not response.choices or response.choices[0].message is None:
        raise ValueError("Groq returned no message.")
    return response.choices[0].message
