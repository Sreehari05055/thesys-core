import asyncio
import json
import os
from typing import Any, List
from urllib.parse import unquote
import chromadb
from llama_index.core import Document, StorageContext, VectorStoreIndex
from llama_index.core.schema import NodeRelationship, RelatedNodeInfo, TextNode
from llama_index.embeddings.huggingface import HuggingFaceEmbedding
from llama_index.postprocessor.flag_embedding_reranker import FlagEmbeddingReranker
from llama_index.vector_stores.chroma import ChromaVectorStore
from app.core.init_db import DEFAULT_DB_PATH
from app.services.parser import iter_documents
from app.services.rag_service.base_rag_pipeline import BaseRAGPipeline
from app.services.rag_service.chunking_service import ChunkingService
from app.utils.bbox_utils import as_list, filter_highlight_bboxes
from app.core.config import config

_REGION_TAGS = frozenset({"table", "code", "picture", "chart"})
_CHROMA_DIR = os.path.join(os.path.dirname(DEFAULT_DB_PATH), "chroma")
_EMBED_MODEL = "BAAI/bge-small-en-v1.5"
_RERANK_MODEL = "BAAI/bge-reranker-base"
_EXCLUDE_EMBED = [
    "bboxes",
    "pages",
    "file_type",
    "title",
    "reference_section",
    "parent_id",
    "parent_text",
    "parent_pages",
    "parent_reference_section",
]
_EXCLUDE_LLM = ["bboxes", "pages", "file_type", "reference_section"]

def _chroma_safe(meta: dict) -> dict:
    """Chroma metadata values must be str/int/float/bool."""
    out = {}
    for k, v in meta.items():
        if isinstance(v, (list, dict)):
            out[k] = json.dumps(v)
        elif isinstance(v, (str, int, float, bool)):
            out[k] = v
    return out

def _pdf_docs_to_nodes(pdf_docs, session_id: str) -> list:
    """Chunk PDFs and build TextNodes (``doc_id`` in metadata)."""
    nodes = []
    chunking_service = ChunkingService()
    for doc in pdf_docs:
        doc_id = doc["id"]
        chunks = chunking_service.chunk_pdf_elements(
            pdf_page_data=doc["page_data"],
            doc_id=doc_id,
            doc_title=doc["title"],
        )
        for chunk in chunks:
            chunk_metadata = _chroma_safe({
                **doc["metadata"],
                **chunk["metadata"],
                "doc_id": doc_id,
                "session_id": session_id,
            })
            nodes.append(
                TextNode(
                    text=chunk["content"],
                    id_=chunk["id"],
                    metadata=chunk_metadata,
                    relationships={
                        NodeRelationship.SOURCE: RelatedNodeInfo(node_id=doc_id),
                    },
                    excluded_embed_metadata_keys=_EXCLUDE_EMBED,
                    excluded_llm_metadata_keys=_EXCLUDE_LLM,
                )
            )
    return nodes


def _where_values(key: str, values: list[str]) -> dict | None:
    """Chroma metadata filter. One value is equality; several is ``$in``."""
    uniq = list(dict.fromkeys(v for v in values if v))
    if not uniq:
        return None
    if len(uniq) == 1:
        return {key: uniq[0]}
    return {key: {"$in": uniq}}


def _region_from_row(node_id, text, meta_raw) -> dict | None:
    """Map a table/code chunk to a reader overlay region."""
    meta = meta_raw if isinstance(meta_raw, dict) else {}
    tag = (meta.get("tag") or "").lower()
    if tag not in _REGION_TAGS:
        return None
    pages = as_list(meta.get("pages"))
    bboxes = filter_highlight_bboxes(as_list(meta.get("bboxes")))
    content = (text or "").strip()
    return {
        "id": str(node_id),
        "tag": tag,
        "page": pages[0] if pages else None,
        "pages": pages,
        "bboxes": bboxes,
        "content": content,
        "preview": content.split("\n", 1)[0][:160],
    }


class LocalRAGPipeline(BaseRAGPipeline):
    """Per-session Chroma collections + BGE embed / BAAI rerank."""

    def __init__(self):
        super().__init__()
        os.makedirs(_CHROMA_DIR, exist_ok=True)
        self._client = chromadb.PersistentClient(path=_CHROMA_DIR)
        self._collections = {}
        
        self.doc_embed_model = HuggingFaceEmbedding(
            model_name=_EMBED_MODEL,
            device = "cuda" if config.USE_GPU_ACCELERATION else "cpu",
            query_instruction="Represent this sentence for searching relevant passages: ",
        )
        self.query_embed_model = self.doc_embed_model
        self.reranker = FlagEmbeddingReranker(
            model=_RERANK_MODEL,
            top_n=self.config.TOP_N,
            use_fp16=config.USE_GPU_ACCELERATION,
        )

    def get_doc_embed_model(self):
        return self.doc_embed_model

    def get_query_embed_model(self):
        return self.query_embed_model

    def get_reranker(self):
        return self.reranker

    def create_reranker(self, top_n: int):
        self.reranker.top_n = top_n
        return self.reranker

    def _files_dir(self, session_id: str) -> str:
        return os.path.join(os.path.dirname(DEFAULT_DB_PATH), "sessions", session_id, "source_files")

    def _collection(self, session_id: str):
        col = self._collections.get(session_id)
        if col is None:
            col = self._client.get_or_create_collection(name=session_id)
            self._collections[session_id] = col
        return col

    def _vector_store(self, session_id: str) -> ChromaVectorStore:
        return ChromaVectorStore(chroma_collection=self._collection(session_id))

    def _fresh_index(self, session_id: str) -> VectorStoreIndex:
        storage_context = StorageContext.from_defaults(vector_store=self._vector_store(session_id))
        return VectorStoreIndex.from_vector_store(
            storage_context.vector_store,
            embed_model=self.doc_embed_model,
        )

    def _index_nodes(self, session_id: str, nodes: list) -> VectorStoreIndex:
        index = self._fresh_index(session_id)
        index.insert_nodes(nodes)
        BaseRAGPipeline.session_indices[session_id] = index
        return index

    async def _load_index(self, session_id: str):
        if session_id in BaseRAGPipeline.session_indices:
            return
        BaseRAGPipeline.session_indices[session_id] = self._fresh_index(session_id)

    async def add_to_index(self, session_id: str, file_paths: List[str], offline: bool = False) -> dict:
        """Index the files. Returns ``{filename: doi-or-arxiv-or-None}`` from the Docling text."""
        def _work():
            docs = list(iter_documents(self._files_dir(session_id), file_paths, offline=offline))
            nodes = _pdf_docs_to_nodes(docs, session_id)
            index = self._fresh_index(session_id)
            index.insert_nodes(nodes)
            return index, {
                doc["metadata"]["filename"]: doc["identifier"] for doc in docs
            }

        index, identifiers = await asyncio.to_thread(_work)
        BaseRAGPipeline.session_indices[session_id] = index
        return identifiers

    async def delete_doc_vectors(self, session_id: str, doc_ids: list[str]) -> None:
        ids = list(dict.fromkeys(
            unquote(d or "").strip().lower() for d in doc_ids if (d or "").strip()
        ))
        if not ids:
            return

        def _work():
            try:
                collection = self._client.get_collection(session_id)
            except Exception:
                return
            where = {"doc_id": ids[0]} if len(ids) == 1 else {"doc_id": {"$in": ids}}
            collection.delete(where=where)

        await asyncio.to_thread(_work)
        self._collections.pop(session_id, None)
        BaseRAGPipeline.session_indices.pop(session_id, None)

    async def delete_session_vectors(self, session_id: str) -> None:
        BaseRAGPipeline.session_indices.pop(session_id, None)
        self._collections.pop(session_id, None)
        try:
            self._client.delete_collection(session_id)
        except Exception:
            pass

    def _fill_parent_text(self, session_id: str, rows: list) -> list:
        if not rows:
            return rows
        parent_ids = list(dict.fromkeys(r["parent_id"] for r in rows))
        data = self._collection(session_id).get(ids=parent_ids, include=["documents", "metadatas"])
        text_by_id = dict(zip(data["ids"], data["documents"]))
        meta_by_id = dict(zip(data["ids"], data["metadatas"]))
        for r in rows:
            r["child"] = r["content"]
            r["content"] = text_by_id[r["parent_id"]]
            r["bboxes"] = filter_highlight_bboxes(as_list(meta_by_id[r["parent_id"]]["bboxes"]))

        children = self._collection(session_id).get(
            where={"parent_id": {"$in": parent_ids}},
            include=["documents", "metadatas"],
        )
        grouped = {}
        for nid, text, meta in zip(children["ids"], children["documents"], children["metadatas"]):
            grouped.setdefault(meta["parent_id"], []).append((nid, text, meta))
        for r in rows:
            slices = grouped[r["parent_id"]]
            slices.sort(key=lambda s: int(s[0].rsplit("_c", 1)[-1]))
            r["sections"] = [{"id": nid, "text": text.strip(), "meta": meta} for nid, text, meta in slices]
        return rows
        
    async def _chunks_by_ids(self, session_id: str, chunk_ids: list) -> list:
        data = self._collection(session_id).get(
            ids=list(chunk_ids),
            include=["documents", "metadatas"],
        )
        rows = [
            self.chunk_dict_from_row(nid, text, meta)
            for nid, text, meta in zip(
                data["ids"], data["documents"], data["metadatas"]
            )
        ]
        return self._fill_parent_text(session_id, rows)

    async def _get_corpus_data(
        self, questions: List[str], user_query: str, session_id: str, search_params=None, top_n: int = config.TOP_N
    ) -> list:
        search_params = search_params or {}
        source_ids = search_params.get("source_ids")
        if source_ids:
            return await self._chunks_by_ids(session_id, source_ids)
        await self._load_index(session_id)
        rows = await self._retrieve_from_session_index(
            questions, user_query, session_id, search_params, top_n
        )
        return self._fill_parent_text(session_id, rows)

    async def fetch_texts_for_summarizer(
        self, session_id: str, filenames: list | None = None
    ) -> list:
        where = _where_values("filename", list(filenames or []))
        get_kwargs = {"include": ["documents", "metadatas"]}
        if where:
            get_kwargs["where"] = where
        data = self._collection(session_id).get(**get_kwargs)
        records = list(zip(data["ids"], data["documents"], data["metadatas"]))
        parent_boxes = {
            nid: meta["bboxes"]
            for nid, _, meta in records
            if meta.get("role") == "parent"
        }
        rows = []
        seen_parents = set()
        for nid, text, meta in records:
            if meta.get("reference_section"):
                continue
            parent_id = meta.get("parent_id") or nid
            if parent_id in seen_parents:
                continue
            seen_parents.add(parent_id)
            rows.append({
                "chunk_id": nid,
                "text": meta.get("parent_text") or text or "",
                "doc_id": meta.get("doc_id") or "",
                "filename": meta.get("filename") or "",
                "title": meta.get("title") or "",
                "pages": as_list(meta.get("parent_pages") or meta.get("pages")),
                "bboxes": as_list(parent_boxes[parent_id]),
            })
        return rows

    async def fetch_file_regions(self, session_id: str, doc_id: str) -> List[dict[str, Any]]:
        needle = unquote(doc_id or "").strip().lower()
        data = self._collection(session_id).get(
            where={"doc_id": needle},
            include=["documents", "metadatas"],
        )
        regions = []
        for nid, text, meta in zip(data["ids"], data["documents"], data["metadatas"]):
            region = _region_from_row(nid, text, meta or {})
            if region:
                regions.append(region)
        regions.sort(key=lambda r: (r.get("page") or 0, r.get("id") or ""))
        return regions