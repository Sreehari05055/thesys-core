from app import logger
from typing import Any, Dict, List
from app.core.config import config
from app.services.jev_service import classify_pairs
from app.utils.bbox_utils import as_list, filter_highlight_bboxes


def _section_sources(chunks: List[dict]) -> List[dict]:
    """One client source per child slice of a retrieved parent."""
    out = []
    for chunk in chunks:
        for section in chunk["sections"]:
            meta = section["meta"]
            out.append({
                "id": section["id"],
                "content": section["text"],
                "title": chunk["title"],
                "filename": chunk["filename"],
                "doc_id": chunk["doc_id"],
                "pages": as_list(meta["pages"]),
                "bboxes": chunk["bboxes"],
                "precise_bboxes": filter_highlight_bboxes(as_list(meta["bboxes"])),
                "score": chunk["score"],
            })
    return out


def _hit_source(chunk: dict) -> dict:
    hit_id = chunk["id"].lower()
    return next(s for s in _section_sources([chunk]) if s["id"].lower() == hit_id)


def _format_context(context_list: List[dict]) -> str:
    """Format parent chunks into a string for the LLM."""
    blocks = []
    for n in context_list:
        pages = ", ".join(map(str, n["pages"]))
        lines = [f"Title: {n['title']} (Pages {pages})"]
        lines += [f"[{s['id']}] {s['text']}" for s in n["sections"]]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def _search_hit(chunk: dict) -> dict:
    sources = _section_sources([chunk])
    hit_id = chunk["id"].lower()
    return {
        "id": chunk["id"],
        "context_text": _format_context([chunk]),
        "sources": sources,
        "hit": next(s for s in sources if s["id"].lower() == hit_id),
    }


class RAGExecutionService:
    def __init__(self, pipeline=None):
        self.rag_pipeline = pipeline

    async def chunks_by_ids(self, session_id: str, ids: List[str]) -> List[Dict[str, Any]]:
        chunks = await self.rag_pipeline._chunks_by_ids(session_id, ids)
        return _section_sources(chunks)

    async def search_corpus(self, queries: list[str], user_query: str, session_id: str, search_params=None):
        logger.info(f"Corpus search for session {session_id} using keywords: {queries}")
        context_list = await self.rag_pipeline._get_corpus_data(queries, user_query, session_id, search_params=search_params)
        hits = [_search_hit(c) for c in context_list]
        return {
            "type": "search_research",
            "context_text": "\n\n".join(h["context_text"] for h in hits),
            "hits": hits,
            "sources": [s for h in hits for s in h["sources"]],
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
                "chunk_a": _hit_source(a),
                "chunk_b": _hit_source(b),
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
