import asyncio
import json
import re
from typing import AsyncGenerator, List, Dict, Any
from app import logger
from app.core.config import config
from app.utils.bbox_utils import as_list, filter_highlight_bboxes
from app.services.langchain_handler.langchain_service import apply_reasoning_effort, get_llm
from app.services.langchain_handler.tool_definitions import CompareResearch, FetchResearch, get_tool_schemas
from app.services.session_title_service import SessionTitleService
from app.prompts import (
    format_active_documents_scope,
    get_fetch_research_system_prompt,
)
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage, ToolMessage, BaseMessage

# md5 + _cN/_pN, plus bare hex the model invents
_CITE_BRACKET = re.compile(r"\[([0-9a-fA-F]{8,64}(?:_[cp]\d+)?)\]")
_INCOMPLETE_CITE = re.compile(r"\[[0-9a-fA-F]{0,64}(?:_[cp]\d*)?$")

class ChatbotService:
    def __init__(self, system_prompt: str, store, rag_service=None,scholar_service=None):
        from app.services.langchain_handler.tool_executor import ToolExecutor
        self.system_prompt = system_prompt
        self.store = store
        self.rag_service = rag_service
        self.scholar_service = scholar_service

        self.tool_executor = ToolExecutor(
            rag_service=rag_service,
            scholar_service=scholar_service,
        )
        self.tools = get_tool_schemas()
        self.title_service = SessionTitleService()

    def _tools_for_turn(self, research_mode: bool, compare_mode: bool, blocked_tools: set[str]) -> list:
        if compare_mode:
            return [CompareResearch]
        if research_mode:
            return [FetchResearch]
        return [t for t in self.tools if t.__name__ not in blocked_tools]

    @staticmethod
    def _last_n_turns(stored_messages: List[Dict[str, Any]], n: int) -> List[Dict[str, Any]]:
        """Keep the last ``n`` turns. One turn = a user message and everything until the next user."""
        if n <= 0:
            return stored_messages
        user_idxs = [i for i, m in enumerate(stored_messages) if m.get("role") == "user"]
        if len(user_idxs) <= n:
            return stored_messages
        return stored_messages[user_idxs[-n]:]

    def _convert_to_langchain_messages(self, stored_messages: List[Dict[str, Any]]) -> List[BaseMessage]:
        """Convert stored JSON messages to LangChain Message objects."""
        responded_ids = {
            msg["tool_call_id"]
            for msg in stored_messages
            if msg.get("role") == "tool" and msg.get("tool_call_id")
        }
        lc_messages = []
        for msg in stored_messages:
            role = msg.get("role")
            content = msg.get("content", "")
            
            if role == "user":
                lc_messages.append(HumanMessage(content=content))
            elif role == "assistant":
                tool_calls = msg.get("tool_calls", [])
                lc_tool_calls = []
                for tc in tool_calls:
                   lc_tool_calls.append({
                       "id": tc.get("id"),
                       "name": tc.get("function", {}).get("name"),
                       "args": json.loads(tc.get("function", {}).get("arguments", "{}")),
                       "type": "tool_call"
                   })

                if lc_tool_calls:
                    missing = [tc["id"] for tc in lc_tool_calls if tc["id"] not in responded_ids]
                    if missing:
                        logger.warning(f"Dropping assistant message with unanswered tool_call_ids: {missing}")
                        continue

                lc_messages.append(AIMessage(content=content or "", tool_calls=lc_tool_calls))
            elif role == "tool":
                tool_call_id = msg.get("tool_call_id")
                if not tool_call_id:
                    logger.warning("Skipping ToolMessage with missing tool_call_id (old stored message).")
                    continue
                lc_messages.append(ToolMessage(
                    tool_call_id=tool_call_id,
                    content=content,
                    name=msg.get("name")
                ))
            elif role == "system":
                 lc_messages.append(SystemMessage(content=content))
        return lc_messages

    @staticmethod
    def _filenames_from_active_documents(active_documents: list[dict]) -> list[str]:
        return [d["filename"] for d in active_documents if d.get("filename")]

    @staticmethod
    def _last_user_active_documents(stored_messages: List[Dict[str, Any]]) -> list[dict]:
        """Active doc pins from the most recent prior user turn (if any)."""
        for msg in reversed(stored_messages):
            if msg.get("role") != "user":
                continue
            docs = msg.get("active_documents")
            if docs:
                return docs
            return []
        return []

    def _augment_query_with_active_scope(
        self,
        query: str,
        active_documents: list[dict],
        previous_active_documents: list[dict],
    ) -> str:
        filenames = self._filenames_from_active_documents(active_documents)
        if not filenames:
            return query
        prev_names = self._filenames_from_active_documents(previous_active_documents)
        scope = format_active_documents_scope(
            filenames,
            previous_filenames=prev_names if previous_active_documents or prev_names else None,
        )
        return f"{scope}\n\n{query}"

    @staticmethod
    def _extract_source_ids_from_context(text: str) -> set[str]:
        return {i.lower() for i in _CITE_BRACKET.findall(text or "")}

    @staticmethod
    def _section_sources(chunks: List[dict], cited: set[str] | None = None) -> List[dict]:
        """One source per child slice. ``cited`` keeps only ids the answer used."""
        out = []
        for chunk in chunks:
            for section in chunk["sections"]:
                if cited is not None and section["id"].lower() not in cited:
                    continue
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

    @staticmethod
    def _hit_source(chunk: dict) -> dict:
        return ChatbotService._section_sources([chunk], {chunk["id"].lower()})[0]

    @staticmethod
    def _sanitize_citations_stream(text: str, allowed_ids: set[str]) -> str:
        def _repl(m: re.Match) -> str:
            return m.group(0) if m.group(1).lower() in allowed_ids else ""
        return _CITE_BRACKET.sub(_repl, text)

    @staticmethod
    def _hold_incomplete_cite(text: str) -> tuple[str, str]:
        m = _INCOMPLETE_CITE.search(text)
        if not m:
            return text, ""
        return text[: m.start()], m.group(0)

    async def _generate_response(self, session_id: str, query: str, settings: Dict[str, Any]) -> AsyncGenerator[str, None]:
        try:
            research_mode = settings.get("research_mode")
            compare_mode = bool(settings.get("compare_mode"))
            search_params = {
                "source_ids": settings.get("source_ids") or [],
                "doc_ids": settings.get("doc_ids") or [],
                "active_documents": settings.get("active_documents") or [],
                "provider": settings.get("provider"),
                "model": settings.get("model"),
                "research_mode": bool(research_mode),
                "compare_mode": compare_mode,
            }

            if not settings.get("reasoning", True):
                stored_msgs = await self.store.get_messages(session_id, include_sources=False)
                is_first_user_message = not any(m.get("role") == "user" for m in stored_msgs)
                if is_first_user_message:
                    session_title = await self.title_service.generate_and_set_first_title(
                        self.store,
                        session_id,
                        query,
                        reasoning=False,
                    )
                    if session_title:
                        yield f"data: {json.dumps({'session_title': session_title}, ensure_ascii=False)}\n\n"

                user_msg: Dict[str, Any] = {"role": "user", "content": query}
                active_documents = settings.get("active_documents") or []
                if active_documents:
                    user_msg["active_documents"] = active_documents
                await self.store.add_message(session_id, user_msg)
                result = await self.rag_service.search_corpus(
                    queries=[query],
                    user_query=query,
                    session_id=session_id,
                    search_params=search_params,
                )
                sources = [self._hit_source(c) for c in (result.get("sources") or [])]
                if sources:
                    yield f"data: {json.dumps({'sources': sources}, ensure_ascii=False)}\n\n"
                await self.store.add_message(
                    session_id,
                    {"role": "assistant", "content": ""},
                    sources=sources or None,
                )
                return

            pending_sources = []
            seen_source_ids = set()
            stored_msgs = await self.store.get_messages(session_id, include_sources=False)
            is_first_user_message = not any(m.get("role") == "user" for m in stored_msgs)

            title_task = (
                asyncio.create_task(
                    self.title_service.generate_and_set_first_title(
                        self.store,
                        session_id,
                        query,
                        provider=search_params.get("provider"),
                        model_name=search_params.get("model"),
                    )
                )
                if is_first_user_message
                else None
            )

            llm = get_llm(
                provider=search_params.get("provider"),
                model_name=search_params.get("model"),
            )
            def _with_effort(runnable):
                return apply_reasoning_effort(runnable, settings["reasoning_effort"])

            blocked_tools: set[str] = set()
            if research_mode:
                blocked_tools.add("SearchResearch")

            turn_tools = self._tools_for_turn(research_mode, compare_mode, blocked_tools)
            llm_with_tools = _with_effort(
                llm.bind_tools(
                    turn_tools,
                    parallel_tool_calls=False,
                    **({"tool_choice": "CompareResearch"} if compare_mode else {}),
                )
                if turn_tools
                else llm
            )

            active_documents = search_params.get("active_documents") or []
            previous_active_documents = self._last_user_active_documents(stored_msgs)

            user_msg: Dict[str, Any] = {"role": "user", "content": query}
            if active_documents:
                user_msg["active_documents"] = active_documents
            await self.store.add_message(session_id, user_msg)
            stored_msgs.append(user_msg)

            system_prompt = (
                get_fetch_research_system_prompt()
                if research_mode
                else self.system_prompt
            )
            history = self._last_n_turns(stored_msgs, config.MAX_CONVERSATION_TURNS)
            lc_messages = [SystemMessage(content=system_prompt)] + self._convert_to_langchain_messages(history)
            if active_documents:
                augmented_query = self._augment_query_with_active_scope(
                    query, active_documents, previous_active_documents
                )
                lc_messages[-1] = HumanMessage(content=augmented_query)
                logger.info(
                    "Active document scope for session %s: %s",
                    session_id,
                    self._filenames_from_active_documents(active_documents),
                )

            source_ids = search_params.get("source_ids") or []
            llm_for_turn = llm_with_tools
            allowed_source_ids = self._extract_source_ids_from_context(
                "\n".join(m.get("content") or "" for m in history if m.get("role") in ("assistant", "tool"))
            )
            if source_ids and not compare_mode:
                allowed_source_ids |= {str(s).lower() for s in source_ids if s}
                try:
                    prefetch_result = await self.rag_service.search_corpus(
                        queries=[query],
                        user_query=query,
                        session_id=session_id,
                        search_params=search_params,
                    )
                    if prefetch_result.get("context_text"):
                        pinned_sources = prefetch_result.get("sources", [])
                        pending_sources.extend(pinned_sources)
                        for src in pinned_sources:
                            for section in src["sections"]:
                                seen_source_ids.add(section["id"])
                        base = lc_messages[-1].content if lc_messages else query
                        augmented_content = (
                            f"{base}\n\n"
                            f"[Relevant document sections]\n{prefetch_result['context_text']}"
                        )
                        allowed_source_ids |= self._extract_source_ids_from_context(prefetch_result.get("context_text") or "")
                        lc_messages[-1] = HumanMessage(content=augmented_content)
                        blocked_tools.add("SearchResearch")
                        turn_tools = self._tools_for_turn(research_mode, compare_mode, blocked_tools)
                        llm_for_turn = _with_effort(
                            llm.bind_tools(turn_tools, parallel_tool_calls=False)
                            if turn_tools
                            else llm
                        )
                        logger.info(f"Augmented HumanMessage with {len(pinned_sources)} pinned chunks for session {session_id}.")
                except Exception as e:
                    logger.warning(f"Failed to pre-fetch source_ids context: {e}")

            while True:
                accumulated_msg = None
                cite_buf = ""
                async for chunk in llm_for_turn.astream(lc_messages):
                    if accumulated_msg is None:
                        accumulated_msg = chunk
                    else:
                        accumulated_msg += chunk

                    if chunk.text:
                        ready, cite_buf = self._hold_incomplete_cite(cite_buf + chunk.text)
                        emit = self._sanitize_citations_stream(ready, allowed_source_ids)
                        if emit:
                            yield f"data: {json.dumps({'content': emit}, ensure_ascii=False)}\n\n"

                if cite_buf:
                    emit = self._sanitize_citations_stream(cite_buf, allowed_source_ids)
                    if emit:
                        yield f"data: {json.dumps({'content': emit}, ensure_ascii=False)}\n\n"

                if not accumulated_msg:
                    break
                final_content = self._sanitize_citations_stream(
                    accumulated_msg.text or "", allowed_source_ids
                )

                ai_msg_dict = {
                    "role": "assistant",
                    "content": final_content,
                }
                
                if accumulated_msg.tool_calls:
                    tc = accumulated_msg.tool_calls[0]
                    tool_name = tc["name"]
                    tool_args = tc.get("args", {})
                    tool_id = tc["id"]
                    tool_calls_data_to_store = [{
                        "id": tool_id,
                        "type": "function",
                        "function": {
                            "name": tool_name,
                            "arguments": json.dumps(tool_args),
                        },
                    }]

                    lc_messages.append(accumulated_msg)

                    if final_content or tool_calls_data_to_store:
                        ai_msg_dict_to_store = ai_msg_dict.copy()
                        if tool_calls_data_to_store:
                            ai_msg_dict_to_store["tool_calls"] = tool_calls_data_to_store
                        await self.store.add_message(session_id, ai_msg_dict_to_store)

                    logger.info(f"Invoking tool: {tool_name}")
                    try:
                        tool_result = await self.tool_executor.execute(
                            tool_name,
                            json.dumps(tool_args),
                            session_id=session_id,
                            store=self.store,
                            search_params=search_params,
                        )
                    except Exception as e:
                        tool_result = e

                    if compare_mode and isinstance(tool_result, Exception):
                        err = "Compare is unavailable."
                        await self.store.add_message(
                            session_id, {"role": "assistant", "content": err},
                        )
                        yield f"data: {json.dumps({'content': err}, ensure_ascii=False)}\n\n"
                        break

                    tool_result_content = ""
                    tool_papers = None
                    if isinstance(tool_result, Exception):
                        tool_result_content = f"Error executing tool {tool_name}: {str(tool_result)}"
                    elif tool_name == "FetchResearch" and isinstance(tool_result, dict):
                        if tool_result.get("error"):
                            tool_result_content = tool_result["error"]
                        else:
                            external_papers = tool_result.get("papers") or []
                            if external_papers:
                                tool_papers = external_papers
                                yield f"data: {json.dumps({'external_papers': external_papers}, ensure_ascii=False)}\n\n"
                            tool_result_content = (
                                tool_result.get("context_text")
                                or "No matching papers found."
                            )
                    elif isinstance(tool_result, dict) and tool_result.get("type") == "compare_research":
                        for src in tool_result.get("sources", []):
                            a = self._hit_source(src["chunk_a"])
                            b = self._hit_source(src["chunk_b"])
                            pending_sources.append({
                                "choice": src["choice"],
                                "confidence": src["confidence"],
                                "chunk_a": a,
                                "chunk_b": b,
                            })
                            for sid in (a["id"], b["id"]):
                                seen_source_ids.add(sid)
                                allowed_source_ids.add(sid.lower())
                        tool_result_content = tool_result.get("context_text") or "No comparison results."
                        allowed_source_ids |= self._extract_source_ids_from_context(tool_result_content)
                    elif isinstance(tool_result, dict) and tool_result.get("type") == "search_research" and "context_text" in tool_result:
                        sources = tool_result.get("sources", [])

                        new_chunks = []
                        for src in sources:
                            src_id = src.get("id")
                            if src_id and src_id not in seen_source_ids:
                                pending_sources.append(src)
                                seen_source_ids.add(src_id)
                                for section in src["sections"]:
                                    seen_source_ids.add(section["id"])
                                new_chunks.append(src)

                        if new_chunks:
                            tool_result_content = self.tool_executor.rag_service.format_context(new_chunks)
                            logger.info(f"Content: {tool_name} : {tool_result_content}")
                        else:
                            tool_result_content = "All retrieved sources were already present in your context. No new information found."
                        allowed_source_ids |= self._extract_source_ids_from_context(tool_result_content)
                    else:
                        tool_result_content = str(tool_result)

                    lc_messages.append(ToolMessage(
                        tool_call_id=tool_id,
                        content=tool_result_content,
                        name=tool_name,
                    ))
                    await self.store.add_message(
                        session_id,
                        {
                            "role": "tool",
                            "tool_call_id": tool_id,
                            "name": tool_name,
                            "content": tool_result_content,
                        },
                        papers=tool_papers,
                    )
                    if compare_mode:
                        llm_for_turn = _with_effort(llm)

                else:
                    if compare_mode:
                        cited = {i.lower() for i in _CITE_BRACKET.findall(final_content)}
                        final_sources = [
                            rel for rel in pending_sources
                            if rel["chunk_a"]["id"].lower() in cited or rel["chunk_b"]["id"].lower() in cited
                        ]
                        yield f"data: {json.dumps({'sources': final_sources}, ensure_ascii=False)}\n\n"
                    else:
                        cited = {i.lower() for i in _CITE_BRACKET.findall(final_content)}
                        have = {s["id"].lower() for s in self._section_sources(pending_sources, cited)}
                        missing = cited - have
                        if missing:
                            pending_sources.extend(await self.rag_service.chunks_by_ids(session_id, list(missing)))
                        final_sources = self._section_sources(pending_sources, cited)
                        yield f"data: {json.dumps({'sources': final_sources}, ensure_ascii=False)}\n\n"
                    await self.store.add_message(session_id, ai_msg_dict, sources=final_sources)
                    pending_sources = []
                    if title_task is not None:
                        title = await title_task
                        if title:
                            yield f"data: {json.dumps({'session_title': title}, ensure_ascii=False)}\n\n"
                    break

        except Exception as e:
            logger.error(f"Error in generation: {e}", exc_info=True)
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
