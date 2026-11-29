SEARCH_TRAVEL_TOOL = {
    "type": "function",
    "function": {
        "name": "search_travel_info",
        "description": (
            "Search the web for travel information such as opening hours, "
            "ticket prices, and transport options."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "minLength": 1,
                },
                "max_results": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 5,
                    "default": 3,
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
}

def send_groq_turn(client, messages, *, allow_tool: bool):
    tool_choice = "auto" if allow_tool else "none"
    response = client.chat.completions.create(
        model="openai/gpt-oss-20b",
        messages=messages,
        tools=[SEARCH_TRAVEL_TOOL],
        tool_choice=tool_choice,
        timeout=20.0,
    )
    if not response.choices:
        raise ValueError("Groq returned no completion choices.")

    return response.choices[0].message