from langchain_openai import ChatOpenAI
from langchain_core.language_models.chat_models import BaseChatModel
from app.core.config import config
from app.schemas.schemas import DEFAULT_REASONING_EFFORT

_llms: dict[tuple[str, str], ChatOpenAI] = {}


def get_llm(provider: str = None, model_name: str = None) -> BaseChatModel:
    provider = (provider or "").strip().lower()
    model_name = (model_name or "").strip()
    if provider != "openai":
        raise ValueError(f"Unsupported provider: {provider}")
    key = (provider, model_name)
    llm = _llms.get(key)
    if llm is None:
        llm = ChatOpenAI(
            model=model_name,
            api_key=config.OPENAI_API_KEY,
            max_tokens=config.MAX_TOKENS,
            use_responses_api=True,
            reasoning_effort=DEFAULT_REASONING_EFFORT,
        )
        _llms[key] = llm
    return llm


def apply_reasoning_effort(llm, effort: str):
    return llm.bind(reasoning_effort=effort)
