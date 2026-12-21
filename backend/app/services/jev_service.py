"""TypeSafe Jev client. classify_pairs is the compare-mode helper."""
from typesafe_sdk import AsyncTypeSafeClient, Choice, SystemOneResponse
from app import logger
from app.core.config import config

JEV_MODEL = "jev-1.16.0"


async def ask_jev(state, questions, *, timeout: float = 180) -> SystemOneResponse:
    """Run Jev on arbitrary state and questions. Returns the SDK response."""
    if not (config.TYPESAFE_API_KEY or "").strip():
        raise RuntimeError("Jev requires TYPESAFE_API_KEY")
    async with AsyncTypeSafeClient(
        api_key=config.TYPESAFE_API_KEY,
        model=JEV_MODEL,
        timeout=timeout,
    ) as client:
        return await client.system_one(state=state, questions=questions)


async def classify_pairs(chunks: list[dict], query: str) -> dict:
    """One Choice per unordered child pair. Returns {c{i}_c{j}: {choice, confidence, probabilities}}."""
    state = {"query": query}
    for i, chunk in enumerate(chunks):
        state[f"c_{i}"] = chunk["child"]
    questions = {
        f"c{i}_c{j}": Choice(
            instructions=f"How does `c_{j}` relate to `c_{i}` on the topic of `query`?",
            criteria={
                "corroboratory": f"`c_{j}` supports or agrees with `c_{i}` on the same claim",
                "contradictory": f"`c_{j}` conflicts with `c_{i}` on the same claim",
                "neutral": f"`c_{j}` neither supports nor conflicts with `c_{i}`",
            },
        )
        for i in range(len(chunks))
        for j in range(i + 1, len(chunks))
    }

    response = await ask_jev(state, questions)
    return {
        qid: {
            "choice": ans.choice,
            "confidence": ans.confidence,
            "probabilities": dict(ans.probabilities or {}),
        }
        for qid, ans in response.choices.items()
    }

async def classify_relevance(chunks: list[dict], query: str) -> dict:
    """One Choice per child chunk. Returns {c{i}: {choice, confidence, probabilities}}."""
    state = {"query": query}
    for i, chunk in enumerate(chunks):
        state[f"c_{i}"] = chunk["content"]
    questions = {
        f"c{i}": Choice(
            instructions=f"How relevant is `c_{i}` to `query`?",
            criteria={
                "highly_relevant": f"`c_{i}` directly states information that answers `query`",
                "relevant": f"`c_{i}` is on the topic of `query` and gives context, but does not answer it on its own",
                "irrelevant": f"`c_{i}` does not help answer `query`",
            },
        )
        for i in range(len(chunks))
    }
    response = await ask_jev(state, questions)
    return {
        qid: {
            "choice": ans.choice,
            "confidence": ans.confidence,
            "probabilities": dict(ans.probabilities or {}),
        }
        for qid, ans in response.choices.items()
    }

async def filter_relevant(sources: list[dict], query: str) -> list[dict]:
    """Keep sources Jev rates highly_relevant/relevant above threshold, highly_relevant first."""
    if not sources:
        return sources
    try:
        out = await classify_relevance(sources, query)
    except Exception:
        logger.error("Jev relevance classification failed", exc_info=True)
        raise
    kept = []
    for i, s in enumerate(sources):
        ans = out[f"c{i}"]
        p = ans["probabilities"]
        if p["highly_relevant"] + p["relevant"] > config.JEV_MIN_RELEVANCE:
            kept.append({**s, "relevance": ans["choice"]})
    kept.sort(key=lambda s: s["relevance"] != "highly_relevant")  # stable: keeps retrieval order within each group
    return kept