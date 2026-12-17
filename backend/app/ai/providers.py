"""Provider-agnostic LangChain LLM and Embeddings factory."""

import re
from typing import Any, Literal

from app.core.config import Settings, get_settings


def has_active_llm_key(settings: Settings | None = None) -> bool:
    """Return True if an API key is configured for the active LLM provider."""
    cfg = settings or get_settings()
    if cfg.llm_provider == "google_genai":
        return bool(cfg.gemini_api_key.strip())
    if cfg.llm_provider == "openai":
        return bool(cfg.openai_api_key.strip())
    return False


def extract_text_from_message(msg_or_content: Any) -> str:
    """Normalize LangChain AIMessage / chunk content (str or list of content blocks) to str."""
    content = getattr(msg_or_content, "content", msg_or_content)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict):
                text = part.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return str(content or "")


def _sanitize_error_text(text: str) -> str:
    """Strip any accidental API keys or tokens from error strings."""
    cleaned = re.sub(r"\b(sk-[A-Za-z0-9_\-]{10,}|AIza[A-Za-z0-9_\-]{10,}|AQ\.[A-Za-z0-9_\-]{10,})\b", "[REDACTED]", text)
    return cleaned


def classify_llm_error(exc: Exception, provider: str | None = None) -> tuple[int, str]:
    """Map LLM/validation/internal exceptions to (http_status, safe_user_message)."""
    err_name = type(exc).__name__
    err_str = _sanitize_error_text(str(exc))
    lower = err_str.lower()
    prov_label = {
        "openai": "OpenAI",
        "google_genai": "Gemini",
        "anthropic": "Anthropic",
    }.get(provider or "", "AI provider")

    if (
        "resource_exhausted" in lower
        or "insufficient_quota" in lower
        or "no credits remaining" in lower
        or "429" in err_str
        or "ratelimit" in err_name.lower()
    ):
        return (
            429,
            f"{prov_label} API quota or rate limit exceeded. "
            "Please check your API billing/credits or retry later.",
        )

    if (
        "authenticationerror" in err_name.lower()
        or "401" in err_str
        or "invalid_api_key" in lower
        or "api_key_invalid" in lower
        or "not configured" in lower
    ):
        return (
            401,
            f"{prov_label} authentication failed. Please verify the configured API key.",
        )

    if "timeout" in err_name.lower() or "deadline_exceeded" in lower:
        return (
            504,
            f"{prov_label} request timed out. Please try again.",
        )

    if isinstance(exc, ValueError) or "validationerror" in err_name.lower():
        return (
            422,
            f"Validation error ({err_name}): {err_str[:220] or 'Invalid input or AI output format.'}",
        )

    return (
        500,
        f"Task execution failed ({err_name}). Please retry.",
    )


def get_chat_model(
    tier: Literal["fast", "reasoning"] = "fast",
    temperature: float = 0.2,
    settings: Settings | None = None,
):
    """Return a configured LangChain BaseChatModel without hardcoding a vendor."""
    cfg = settings or get_settings()
    model_name = cfg.llm_fast_model if tier == "fast" else cfg.llm_reasoning_model

    if cfg.llm_provider == "google_genai":
        if not cfg.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured.")
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=model_name,
            google_api_key=cfg.gemini_api_key,
            temperature=temperature,
            max_retries=cfg.llm_max_retries,
            timeout=cfg.llm_timeout_seconds,
        )

    if cfg.llm_provider == "openai":
        if not cfg.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is not configured.")
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=model_name,
            api_key=cfg.openai_api_key,
            temperature=temperature,
            max_retries=cfg.llm_max_retries,
            timeout=cfg.llm_timeout_seconds,
        )

    raise ValueError(f"Unsupported LLM provider configured: {cfg.llm_provider}")


class _FixedDimEmbeddings:
    """Wraps LangChain Embeddings to guarantee 768-dim vectors for pgvector HNSW."""

    def __init__(self, inner, dimensions: int = 768) -> None:
        self._inner = inner
        self._dimensions = dimensions

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._inner.embed_documents(texts, output_dimensionality=self._dimensions)

    def embed_query(self, text: str) -> list[float]:
        return self._inner.embed_query(text, output_dimensionality=self._dimensions)


def get_embeddings_model(settings: Settings | None = None):
    """Return a configured LangChain Embeddings model for RAG (768-dim)."""
    cfg = settings or get_settings()

    if cfg.llm_provider == "google_genai":
        if not cfg.gemini_api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured.")
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        return _FixedDimEmbeddings(
            GoogleGenerativeAIEmbeddings(
                model=cfg.embedding_model,
                google_api_key=cfg.gemini_api_key,
            ),
            dimensions=768,
        )

    if cfg.llm_provider == "openai":
        if not cfg.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is not configured.")
        from langchain_openai import OpenAIEmbeddings

        return OpenAIEmbeddings(
            model=cfg.embedding_model,
            api_key=cfg.openai_api_key,
            dimensions=768,
        )

    raise ValueError(f"Unsupported embedding provider configured: {cfg.llm_provider}")
