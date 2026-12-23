import base64

import httpx

from config.settings import settings
from affiliate.llm.adapter import LLMResponse

URL = "https://openrouter.ai/api/v1/chat/completions"


class OpenRouterProvider:
    def __init__(self, client=None):
        self.client = client

    def complete(self, system: str, user: str, images: list[bytes] | None = None) -> LLMResponse:
        if self.client is None:
            self.client = httpx.Client(timeout=settings.llm_timeout_s)
        response = self.client.post(
            URL,
            headers={"Authorization": f"Bearer {settings.openrouter_api_key}"},
            json={
                "model": settings.openrouter_model,
                "max_tokens": settings.llm_max_tokens,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": _content(user, images)},
                ],
            },
        )
        response.raise_for_status()
        data = response.json()
        input_tokens = data["usage"]["prompt_tokens"]
        output_tokens = data["usage"]["completion_tokens"]
        cost = (
            input_tokens * settings.llm_input_usd_per_mtok
            + output_tokens * settings.llm_output_usd_per_mtok
        ) / 1_000_000
        return LLMResponse(
            text=data["choices"][0]["message"]["content"] or "",
            provider="openrouter",
            model=data["model"],
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost,
        )


def _content(user: str, images: list[bytes] | None):
    if not images:
        return user
    return [
        *({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(i).decode()}}
          for i in images),
        {"type": "text", "text": user},
    ]
