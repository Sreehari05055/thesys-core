"""TypeSafe Jev client for pairwise chunk relations."""
from typesafe_sdk import AsyncTypeSafeClient, Choice
from app.core.config import config

async def classify_pairs(chunks: list[dict], query: str) -> dict:
    """One Choice per unordered child pair. Returns {c{i}_c{j}: {choice, confidence, probabilities}}."""
    if not (config.TYPESAFE_API_KEY or "").strip():
        raise RuntimeError("CompareResearch requires TYPESAFE_API_KEY")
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

    async with AsyncTypeSafeClient(
        api_key=config.TYPESAFE_API_KEY,
        model="jev-1.13.0",
        timeout=180,
    ) as client:
        response = await client.system_one(state=state, questions=questions)

    return {
        qid: {
            "choice": ans.choice,
            "confidence": ans.confidence,
            "probabilities": dict(ans.probabilities or {}),
        }
        for qid, ans in response.choices.items()
    }