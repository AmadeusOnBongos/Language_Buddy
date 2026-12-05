from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Optional

from openai import AsyncOpenAI, OpenAI

from app.config import settings


@dataclass
class LLMUsage:
    input_tokens: int
    output_tokens: int


@dataclass
class LLMResponse:
    content: str
    finish_reason: str
    model: Optional[str] = None
    usage: Optional[LLMUsage] = None


def _responses_usage(response) -> Optional[LLMUsage]:
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    input_tokens = getattr(usage, "input_tokens", None)
    output_tokens = getattr(usage, "output_tokens", None)
    if input_tokens is None and output_tokens is None:
        return None
    return LLMUsage(
        input_tokens=input_tokens or 0,
        output_tokens=output_tokens or 0,
    )


def _chat_usage(response) -> Optional[LLMUsage]:
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    return LLMUsage(
        input_tokens=getattr(usage, "prompt_tokens", 0) or 0,
        output_tokens=getattr(usage, "completion_tokens", 0) or 0,
    )


class LLMClient(ABC):
    @abstractmethod
    def chat(
        self,
        messages: list[dict],
        system: Optional[str] = None,
        temperature: float = 0.7,
        model: Optional[str] = None,
    ) -> LLMResponse:
        ...

    @abstractmethod
    async def async_chat(
        self,
        messages: list[dict],
        system: Optional[str] = None,
        temperature: float = 0.7,
        model: Optional[str] = None,
    ) -> LLMResponse:
        ...


class GroqClient(LLMClient):
    def __init__(self, api_key: str, model: str):
        base_url = settings.llm_base_url or "https://api.groq.com/openai/v1"
        self._sync = OpenAI(base_url=base_url, api_key=api_key)
        self._async = AsyncOpenAI(base_url=base_url, api_key=api_key)
        self.model = model

    def chat(
        self,
        messages: list[dict],
        system: Optional[str] = None,
        temperature: float = 0.7,
        model: Optional[str] = None,
    ) -> LLMResponse:
        kwargs = dict(
            model=model or self.model,
            input=messages,
            temperature=temperature,
        )
        if system:
            kwargs["instructions"] = system
        response = self._sync.responses.create(**kwargs)
        return LLMResponse(
            content=response.output_text or "",
            finish_reason="stop",
            model=getattr(response, "model", None),
            usage=_responses_usage(response),
        )

    async def async_chat(
        self,
        messages: list[dict],
        system: Optional[str] = None,
        temperature: float = 0.7,
        model: Optional[str] = None,
    ) -> LLMResponse:
        kwargs = dict(
            model=model or self.model,
            input=messages,
            temperature=temperature,
        )
        if system:
            kwargs["instructions"] = system
        response = await self._async.responses.create(**kwargs)
        return LLMResponse(
            content=response.output_text or "",
            finish_reason="stop",
            model=getattr(response, "model", None),
            usage=_responses_usage(response),
        )


class OpenAIClient(LLMClient):
    def __init__(self, api_key: str, model: str):
        self._sync = OpenAI(api_key=api_key)
        self._async = AsyncOpenAI(api_key=api_key)
        self.model = model

    def chat(
        self,
        messages: list[dict],
        system: Optional[str] = None,
        temperature: float = 0.7,
        model: Optional[str] = None,
    ) -> LLMResponse:
        msgs = list(messages)
        if system:
            msgs.insert(0, {"role": "system", "content": system})
        response = self._sync.chat.completions.create(
            model=model or self.model,
            messages=msgs,
            temperature=temperature,
        )
        choice = response.choices[0]
        return LLMResponse(
            content=choice.message.content or "",
            finish_reason=choice.finish_reason or "",
            model=getattr(response, "model", None),
            usage=_chat_usage(response),
        )

    async def async_chat(
        self,
        messages: list[dict],
        system: Optional[str] = None,
        temperature: float = 0.7,
        model: Optional[str] = None,
    ) -> LLMResponse:
        msgs = list(messages)
        if system:
            msgs.insert(0, {"role": "system", "content": system})
        response = await self._async.chat.completions.create(
            model=model or self.model,
            messages=msgs,
            temperature=temperature,
        )
        choice = response.choices[0]
        return LLMResponse(
            content=choice.message.content or "",
            finish_reason=choice.finish_reason or "",
            model=getattr(response, "model", None),
            usage=_chat_usage(response),
        )


def get_llm_client() -> LLMClient:
    provider = settings.llm_provider.lower()
    if provider == "groq":
        return GroqClient(api_key=settings.llm_api_key, model=settings.llm_model)
    elif provider == "openai":
        return OpenAIClient(api_key=settings.llm_api_key, model=settings.llm_model)
    raise ValueError(f"Unknown LLM provider: {provider}")
