"""Choose the model provider from settings.

``QA_LLM_PROVIDER`` = auto (default) | groq | anthropic | none.
``auto`` uses Groq if a Groq key is set, else Claude if an Anthropic key is set, else none.
Adding another provider later means one new adapter file plus one branch here.
"""

from qa_agent.config.settings import Settings
from qa_agent.llm.base import LLM
from qa_agent.llm.unconfigured import UnconfiguredLLM


def build_llm(settings: Settings) -> LLM:
    provider = settings.llm_provider
    if provider == "auto":
        if settings.groq_api_key is not None:
            provider = "groq"
        elif settings.anthropic_api_key is not None:
            provider = "anthropic"
        else:
            provider = "none"

    if provider == "groq":
        if settings.groq_api_key is None:
            raise ValueError("QA_LLM_PROVIDER=groq needs QA_GROQ_API_KEY")
        from qa_agent.llm.groq import GroqLLM

        return GroqLLM(
            api_key=settings.groq_api_key.get_secret_value(),
            strong_model=settings.groq_strong_model,
            fast_model=settings.groq_fast_model,
            timeout_s=settings.llm_timeout_s,
        )
    if provider == "anthropic":
        if settings.anthropic_api_key is None:
            raise ValueError("QA_LLM_PROVIDER=anthropic needs QA_ANTHROPIC_API_KEY")
        from qa_agent.llm.claude import ClaudeLLM

        return ClaudeLLM(
            api_key=settings.anthropic_api_key.get_secret_value(),
            strong_model=settings.strong_model,
            fast_model=settings.fast_model,
            timeout_s=settings.llm_timeout_s,
        )
    return UnconfiguredLLM()
