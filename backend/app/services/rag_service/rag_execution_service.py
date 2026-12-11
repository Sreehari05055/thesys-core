from app import logger
from typing import Any, Dict, List
from app.core.config import config
from app.services.jev_service import classify_pairs


def _public_chunk(chunk: Dict[str, Any]) -> Dict[str, Any]:
    """Drop internal keys from a corpus chunk dict."""
    return {k: v for k, v in chunk.items() if k not in ("parent_id", "child")}


class RAGExecutionService:
    def __init__(self, pipeline=None):
        self.rag_pipeline = pipeline

    async def chunks_by_ids(self, session_id: str, ids: List[str]) -> List[Dict[str, Any]]:
        chunks = await self.rag_pipeline._chunks_by_ids(session_id, ids)
        return [_public_chunk(c) for c in chunks]

    @staticmethod
    def format_context(context_list: List[dict]) -> str:
        """Format a list of chunks into a string for the LLM."""
        blocks = []

        for n in context_list:
            pages = ", ".join(map(str, n["pages"]))
            lines = [f"Title: {n['title']} (Pages {pages})"]
            lines += [f"[{s['id']}] {s['text']}" for s in n["sections"]]
            blocks.append("\n".join(lines))
        return "\n\n".join(blocks)

    async def search_corpus(self, queries: list[str], user_query: str, session_id: str, search_params=None):
        logger.info(f"Corpus search for session {session_id} using keywords: {queries}")
        context_list = await self.rag_pipeline._get_corpus_data(queries, user_query, session_id, search_params=search_params)
        sources = [_public_chunk(c) for c in context_list]
        return {
            "type": "search_research",
            "context_text": self.format_context(context_list),
            "sources": sources,
        }
    async def compare_research(self, queries: list[str], user_query: str, session_id: str, search_params=None):
        """Retrieve COMPARE_TOP_N child chunks, classify pairs with Jev, keep confident relations."""
        search_params = dict(search_params or {})
        search_params["top_k"] = config.COMPARE_TOP_K
        queries = queries or [user_query]
        chunks = await self.rag_pipeline._get_corpus_data(
            queries, user_query, session_id, search_params=search_params, top_n=config.COMPARE_TOP_N
        )
        logger.info("CompareResearch session %s: %d chunks", session_id, len(chunks))
        labels = await classify_pairs(chunks, user_query) if len(chunks) > 1 else {}

        kept = []
        used = {}
        for qid, ans in labels.items():
            if ans.get("choice") == "neutral" or (ans.get("confidence") or 0) <= config.COMPARE_MIN_CONF:
                continue
            left, right = qid.split("_")
            i, j = int(left[1:]), int(right[1:])
            a, b = chunks[i], chunks[j]
            kept.append((a, b, ans))
            used[a["id"]] = a
            used[b["id"]] = b

        sources = [
            {
                "choice": ans["choice"],
                "confidence": ans["confidence"],
                "chunk_a": _public_chunk(a),
                "chunk_b": _public_chunk(b),
            }
            for a, b, ans in kept
        ]
        lines = []
        blocks = [
            f"Title: {c['title']} (Pages {', '.join(map(str, c['pages']))})\n[{c['id']}] {c['child']}"
            for c in used.values()
        ]
        if blocks:
            lines.append("\n\n".join(blocks))
        lines.append(f"Relations (confidence > {config.COMPARE_MIN_CONF}):")
        if not kept:
            lines.append("None.")
        else:
            for a, b, ans in kept:
                lines.append(
                    f"[{a['id']}] {ans['choice']} [{b['id']}] confidence_score={ans['confidence']}"
                )
        logger.info(f"Context Text: {"\n".join(lines)}")
        return {
            "type": "compare_research",
            "context_text": "\n".join(lines),
            "sources": sources,
        }
