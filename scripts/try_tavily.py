import os
from dotenv import load_dotenv
from travel_planner.integrations.tavily_search import search_travel_info

def main():
    load_dotenv()
    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        raise RuntimeError("Not yet configured")

    response = search_travel_info(
        query="Strasbourg , where ?",
        max_results=3,
        api_key=api_key,
    )
    print(response.model_dump_json(indent=2))


if __name__ == '__main__':
    main()
