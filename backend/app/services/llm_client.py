"""Provider-agnostic LLM client (Groq API for MVP; swappable for Azure OpenAI / Bedrock)."""

import json
from typing import TypeVar

from groq import AsyncGroq
from pydantic import BaseModel

from app.config import get_settings

T = TypeVar("T", bound=BaseModel)


class LlmClientError(RuntimeError):
    """Raised when the configured LLM provider fails or returns invalid output."""


class LlmClient:
    """Thin async wrapper around Groq chat completions supporting structured Pydantic output."""

    def __init__(self) -> None:
        self.settings = get_settings()
        if not self.settings.groq_api_key:
            raise LlmClientError("GROQ_API_KEY is not configured in .env")
        self._client = AsyncGroq(api_key=self.settings.groq_api_key)

    async def generate_structured_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        temperature: float = 0.0,
    ) -> T:
        """Call Groq in JSON mode and validate the response against a Pydantic model."""
        schema_json = json.dumps(response_model.model_json_schema(), indent=2)
        enforced_system = (
            f"{system_prompt}\n\n"
            "You MUST respond with a single valid JSON object strictly matching this JSON Schema. "
            "Do not include markdown code fences or extra commentary.\n"
            f"JSON Schema:\n{schema_json}"
        )

        try:
            completion = await self._client.chat.completions.create(
                model=self.settings.groq_model,
                temperature=temperature,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": enforced_system},
                    {"role": "user", "content": user_prompt},
                ],
            )
        except Exception as exc:
            raise LlmClientError(f"Groq structured completion failed: {exc}") from exc

        raw_content = completion.choices[0].message.content
        if not raw_content:
            raise LlmClientError("LLM returned empty content")

        try:
            data = json.loads(raw_content)
            return response_model.model_validate(data)
        except Exception as exc:
            raise LlmClientError(f"Failed to validate LLM JSON output: {exc}") from exc

    async def generate_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
    ) -> str:
        """Generate grounded plain-text / markdown responses (used by SOP RAG Copilot)."""
        try:
            completion = await self._client.chat.completions.create(
                model=self.settings.groq_model,
                temperature=temperature,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            )
        except Exception as exc:
            raise LlmClientError(f"Groq text completion failed: {exc}") from exc
        content = completion.choices[0].message.content
        if not content:
            raise LlmClientError("LLM returned empty text response")
        return content.strip()
