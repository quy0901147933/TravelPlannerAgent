"""Groq JSON response adapter for Browser Agent decisions."""

from groq import APIError, Groq

from ..browser.decision import Messages, ModelUnavailable


class GroqBrowserDecider:
    def __init__(self, client: Groq, *, model: str = "openai/gpt-oss-20b") -> None:
        self._client = client
        self._model = model
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.last_error: str | None = None

    def __call__(self, messages: Messages, timeout: float) -> str:
        self.last_error = None
        try:
            response = self._client.with_options(
                timeout=timeout, max_retries=0
            ).chat.completions.create(
                model=self._model,
                messages=messages,
                response_format={"type": "json_object"},
                max_completion_tokens=512,
            )
        except APIError as exc:
            status = getattr(exc, "status_code", None)
            self.last_error = f"HTTP_{status}" if isinstance(status, int) else "CONNECTION_ERROR"
            raise ModelUnavailable("Groq could not complete the decision") from None
        if response.usage:
            self.prompt_tokens += response.usage.prompt_tokens or 0
            self.completion_tokens += response.usage.completion_tokens or 0
        if not response.choices:
            self.last_error = "NO_CHOICE"
            raise ModelUnavailable("Groq returned no decision")
        choice = response.choices[0]
        if choice.finish_reason != "stop" or not choice.message.content or choice.message.tool_calls:
            self.last_error = "INCOMPLETE_DECISION"
            raise ModelUnavailable("Groq did not return a complete JSON decision")
        return choice.message.content
