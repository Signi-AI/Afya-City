from app.core.config import Settings, get_settings
from app.services.llm.base import LLMProvider
from app.services.llm.mock_provider import MockProvider
from app.services.llm.openai_provider import OpenAIProvider


def get_llm_provider(settings: Settings | None = None) -> LLMProvider:
    active_settings = settings or get_settings()
    provider_key = active_settings.llm_provider.strip().lower()
    model_name = active_settings.llm_model.strip()

    if not model_name:
        raise ValueError("LLM_MODEL must be configured.")

    if provider_key == "mock":
        return MockProvider(model=model_name)

    if provider_key == "openai":
        return OpenAIProvider(
            api_key=active_settings.openai_api_key,
            model=model_name,
            base_url=active_settings.openai_base_url,
            timeout_seconds=active_settings.llm_timeout_seconds,
        )

    raise ValueError(
        f"Unsupported LLM_PROVIDER '{active_settings.llm_provider}'. "
        "Supported providers: mock, openai."
    )
