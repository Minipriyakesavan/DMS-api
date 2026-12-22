from __future__ import annotations
from typing import AsyncIterator

import structlog
from openai import AsyncOpenAI

from app.config import settings
from app.core.exceptions import LLMError
from app.services.llm.base import LLMProvider, LLMResponse

logger = structlog.get_logger()


class GemmaService(LLMProvider):
    """
    Gemma 4 26B via Ollama (OpenAI-compatible API on port 11434).

    Ollama setup on GPU server:
        OLLAMA_HOST=0.0.0.0:11434 ollama serve
        ollama pull gemma4:26b

    Config in backend/.env:
        OLLAMA_BASE_URL=http://<gpu-server-ip>:11434/v1
        OLLAMA_API_KEY=ollama
        OLLAMA_MODEL=gemma4:26b
    """

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
    ):
        self._client = AsyncOpenAI(
            base_url=base_url or settings.ollama_base_url,
            api_key=api_key or settings.ollama_api_key,
        )
        self._model = model or settings.ollama_model

    async def generate(
        self,
        system_prompt: str,
        user_message: str,
        temperature: float = 0.0,
        max_tokens: int = 4096,
    ) -> LLMResponse:
        try:
            history = getattr(self, '_conversation_history', [])
            msgs = [{"role": "system", "content": system_prompt}]
            msgs.extend(history)
            msgs.append({"role": "user", "content": user_message})
            response = await self._client.chat.completions.create(
                model=self._model,
                max_tokens=max_tokens,
                temperature=temperature,
                extra_body={"num_ctx": 16384},
                messages=msgs,
            )
            content = response.choices[0].message.content or ""
            return LLMResponse(
                content=content,
                model=response.model,
                prompt_tokens=response.usage.prompt_tokens if response.usage else 0,
                completion_tokens=response.usage.completion_tokens if response.usage else 0,
                stop_reason=response.choices[0].finish_reason or "stop",
            )
        except Exception as e:
            logger.error("gemma.api_error", error=str(e), model=self._model)
            raise LLMError(f"Gemma/Ollama error: {e}") from e

    async def stream_generate(
        self,
        system_prompt: str,
        user_message: str,
        temperature: float = 0.0,
        max_tokens: int = 4096,
    ) -> AsyncIterator[str]:
        try:
            history = getattr(self, '_conversation_history', [])
            msgs = [{"role": "system", "content": system_prompt}]
            msgs.extend(history)
            msgs.append({"role": "user", "content": user_message})
            stream = await self._client.chat.completions.create(
                model=self._model,
                max_tokens=max_tokens,
                temperature=temperature,
                stream=True,
                extra_body={"num_ctx": 16384},
                messages=msgs,
            )
            async for chunk in stream:
                delta = chunk.choices[0].delta.content
                if delta:
                    yield delta
        except Exception as e:
            raise LLMError(f"Gemma/Ollama streaming error: {e}") from e
