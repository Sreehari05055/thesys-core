import json
import re
from typing import AsyncGenerator, List, Dict, Any
from app import logger
from app.core.config import config
from app.services.jev_service import filter_relevant
from app.services.langchain_handler.langchain_service import apply_reasoning_effort, get_llm
from app.services.langchain_handler.tool_definitions import (
    AcceptSources,
    CompareResearch,
    FetchResearch,
    SearchResearch,
    get_tool_schemas,
)
from app.prompts import (
    format_active_documents_scope,
    get_fetch_research_system_prompt,
)
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage, ToolMessage, BaseMessage

# md5 + _cN/_pN, plus bare hex the model invents
_CITE_BRACKET = re.compile(r"\[([0-9a-fA-F]{8,64}(?:_[cp]\d+)?)\]")
_INCOMPLETE_CITE = re.compile(r"\[[0-9a-fA-F]{0,64}(?:_[cp]\d*)?$")


def _last_n_turns(stored_messages: List[Dict[str, Any]], n: int) -> List[Dict[str, Any]]:
    """Keep the last ``n`` turns. One turn = a user message and everything until the next user."""
    user_idxs = [i for i, m in enumerate(stored_messages) if m.get("role") == "user"]
    if len(user_idxs) <= n:
        return stored_messages
    return stored_messages[user_idxs[-n]:]


def _convert_to_langchain_messages(stored_messages: List[Dict[str, Any]]) -> List[BaseMessage]:
    """Prior turns for the model: question and answer, not retrieved passages."""
    lc_messages = []
    for msg in stored_messages:
        role = msg.get("role")
        content = msg.get("content") or ""
        if role == "tool":
            continue
        if role == "user":
            lc_messages.append(HumanMessage(content=content))
        elif role == "assistant":
            if msg.get("tool_calls") and not content.strip():
                continue
            lc_messages.append(AIMessage(content=content))
        elif role == "system":
            lc_messages.append(SystemMessage(content=content))
    return lc_messages


def _filenames_from_active_documents(active_documents: list[dict]) -> list[str]:
    return [d["filename"] for d in active_documents if d.get("filename")]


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
    query: str,
    active_documents: list[dict],
    previous_active_documents: list[dict],
) -> str:
    filenames = _filenames_from_active_documents(active_documents)
    if not filenames:
        return query
    prev_names = _filenames_from_active_documents(previous_active_documents)
    scope = format_active_documents_scope(
        filenames,
        previous_filenames=prev_names if previous_active_documents or prev_names else None,
    )
    return f"{scope}\n\n{query}"


def _extract_source_ids_from_context(text: str) -> set[str]:
    return {i.lower() for i in _CITE_BRACKET.findall(text or "")}


def _cited_sources(sources: List[dict], cited: set[str]) -> List[dict]:
    out = []
    seen = set()
    for src in sources:
        sid = src["id"].lower()
        if sid not in cited or sid in seen:
            continue
        seen.add(sid)
        out.append(src)
    return out


def _sanitize_citations_stream(text: str, allowed_ids: set[str]) -> str:
    def _repl(m: re.Match) -> str:
        return m.group(0) if m.group(1).lower() in allowed_ids else ""
    return _CITE_BRACKET.sub(_repl, text)


def _hold_incomplete_cite(text: str) -> tuple[str, str]:
    m = _INCOMPLETE_CITE.search(text)
    if not m:
        return text, ""
    return text[: m.start()], m.group(0)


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

    async def _non_reasoning_response(self, session_id: str, query: str, search_params: dict) -> AsyncGenerator[str, None]:
        compare_mode = search_params["compare_mode"]
        llm = apply_reasoning_effort(
            get_llm(provider=search_params["provider"], model_name=search_params["model"]),
            "none",
        )
        first = CompareResearch if compare_mode else SearchResearch
        stored_msgs = await self.store.get_messages(session_id, include_sources=False)
        active_documents = search_params["active_documents"]
        previous_active_documents = _last_user_active_documents(stored_msgs)
        user_msg: Dict[str, Any] = {"role": "user", "content": query}
        if active_documents:
            user_msg["active_documents"] = active_documents
        await self.store.add_message(session_id, user_msg)
        stored_msgs.append(user_msg)
        messages = _convert_to_langchain_messages(
            _last_n_turns(stored_msgs, config.MAX_CONVERSATION_TURNS)
        )
        if active_documents:
            messages[-1] = HumanMessage(content=_augment_query_with_active_scope(
                query, active_documents, previous_active_documents
            ))
        runnable = llm.bind_tools([first], parallel_tool_calls=False, tool_choice=first.__name__)
        pending = []
        searches = 0
        while True:
            msg = await runnable.ainvoke(messages)
            tc = msg.tool_calls[0]
            name = tc["name"]
            args = tc["args"]
            if name == "AcceptSources":
                ids = {i.lower() for i in args["ids"]}
                if compare_mode:
                    sources = [
                        rel for rel in pending
                        if rel["chunk_a"]["id"].lower() in ids and rel["chunk_b"]["id"].lower() in ids
                    ]
                else:
                    sources = _cited_sources(pending, ids)
                    sources = await filter_relevant(sources, query)
                notice = "" if sources else "No results found."
                if notice:
                    yield f"data: {json.dumps({'content': notice}, ensure_ascii=False)}\n\n"
                yield f"data: {json.dumps({'sources': sources}, ensure_ascii=False)}\n\n"
                await self.store.add_message(session_id, {"role": "assistant", "content": notice}, sources=sources)
                return
            result = await self.tool_executor.execute(
                name, json.dumps(args), session_id=session_id, store=self.store, search_params=search_params,
            )
            if result["type"] == "compare_research":
                pending.extend(result["sources"])
            else:
                for hit in result["hits"]:
                    pending.extend(hit["sources"])
            messages.append(msg)
            messages.append(ToolMessage(tool_call_id=tc["id"], content=result["context_text"], name=name))
            searches += 1
            call_limit = config.MAX_COMPARE_CALLS if compare_mode else config.MAX_SEARCH_CALLS
            if searches >= call_limit:
                runnable = llm.bind_tools(
                    [AcceptSources], parallel_tool_calls=False, tool_choice=AcceptSources.__name__,
                )
            else:
                runnable = llm.bind_tools(
                    [first, AcceptSources], parallel_tool_calls=False, tool_choice="required",
                )

    def _tools_for_turn(self, research_mode: bool, compare_mode: bool, blocked_tools: set[str]) -> list:
        if compare_mode:
            return [CompareResearch]
        if research_mode:
            return [FetchResearch]
        return [t for t in self.tools if t.__name__ not in blocked_tools]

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

            reasoning = bool(settings.get("reasoning", True))
            if not reasoning and not research_mode:
                async for chunk in self._non_reasoning_response(session_id, query, search_params):
                    yield chunk
                return

            pending_sources = []
            seen_source_ids = set()
            to_save: list[tuple[dict, dict]] = []
            stored_msgs = await self.store.get_messages(session_id, include_sources=False)

            async def save_turn() -> None:
                for message, extra in to_save:
                    await self.store.add_message(session_id, message, **extra)
                to_save.clear()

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
                llm.bind_tools(turn_tools, parallel_tool_calls=False)
                if turn_tools
                else llm
            )

            active_documents = search_params.get("active_documents") or []
            previous_active_documents = _last_user_active_documents(stored_msgs)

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
            history = _last_n_turns(stored_msgs, config.MAX_CONVERSATION_TURNS)
            lc_messages = [SystemMessage(content=system_prompt)] + _convert_to_langchain_messages(history)
            if active_documents:
                augmented_query = _augment_query_with_active_scope(
                    query, active_documents, previous_active_documents
                )
                lc_messages[-1] = HumanMessage(content=augmented_query)
                logger.info(
                    "Active document scope for session %s: %s",
                    session_id,
                    _filenames_from_active_documents(active_documents),
                )

            source_ids = search_params.get("source_ids") or []
            llm_for_turn = llm_with_tools
            allowed_source_ids = _extract_source_ids_from_context(
                "\n".join(m.get("content") or "" for m in history if m.get("role") in ("assistant", "tool"))
            )
            if source_ids and not compare_mode and reasoning:
                allowed_source_ids |= {str(s).lower() for s in source_ids if s}
                prefetch_result = await self.rag_service.search_corpus(
                    queries=[query],
                    user_query=query,
                    session_id=session_id,
                    search_params=search_params,
                )
                if prefetch_result["context_text"]:
                    pinned_sources = prefetch_result["sources"]
                    pending_sources.extend(pinned_sources)
                    for src in pinned_sources:
                        seen_source_ids.add(src["id"])
                    augmented_content = (
                        f"{lc_messages[-1].content}\n\n"
                        f"[Relevant document sections]\n{prefetch_result['context_text']}"
                    )
                    allowed_source_ids |= _extract_source_ids_from_context(prefetch_result["context_text"])
                    lc_messages[-1] = HumanMessage(content=augmented_content)
                    blocked_tools.add("SearchResearch")
                    turn_tools = self._tools_for_turn(research_mode, compare_mode, blocked_tools)
                    llm_for_turn = _with_effort(
                        llm.bind_tools(turn_tools, parallel_tool_calls=False)
                        if turn_tools
                        else llm
                    )
                    logger.info(f"Augmented HumanMessage with {len(pinned_sources)} pinned chunks for session {session_id}.")

            tool_calls_done = 0
            while True:
                accumulated_msg = None
                cite_buf = ""
                async for chunk in llm_for_turn.astream(lc_messages):
                    if accumulated_msg is None:
                        accumulated_msg = chunk
                    else:
                        accumulated_msg += chunk

                    if chunk.text:
                        ready, cite_buf = _hold_incomplete_cite(cite_buf + chunk.text)
                        emit = _sanitize_citations_stream(ready, allowed_source_ids)
                        if emit:
                            yield f"data: {json.dumps({'content': emit}, ensure_ascii=False)}\n\n"

                if cite_buf:
                    emit = _sanitize_citations_stream(cite_buf, allowed_source_ids)
                    if emit:
                        yield f"data: {json.dumps({'content': emit}, ensure_ascii=False)}\n\n"

                final_content = _sanitize_citations_stream(
                    accumulated_msg.text or "", allowed_source_ids
                )

                ai_msg_dict = {
                    "role": "assistant",
                    "content": final_content,
                }
                
                if accumulated_msg.tool_calls:
                    tc = accumulated_msg.tool_calls[0]
                    tool_name = tc["name"]
                    tool_args = tc["args"]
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

                    ai_msg_dict_to_store = ai_msg_dict.copy()
                    ai_msg_dict_to_store["tool_calls"] = tool_calls_data_to_store

                    logger.info(f"Invoking tool: {tool_name}")
                    tool_result = await self.tool_executor.execute(
                        tool_name,
                        json.dumps(tool_args),
                        session_id=session_id,
                        store=self.store,
                        search_params=search_params,
                    )

                    tool_result_content = ""
                    tool_papers = None
                    if tool_name == "FetchResearch":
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
                    elif tool_result["type"] == "compare_research":
                        for src in tool_result["sources"]:
                            pending_sources.append(src)
                            for sid in (src["chunk_a"]["id"], src["chunk_b"]["id"]):
                                seen_source_ids.add(sid)
                                allowed_source_ids.add(sid.lower())
                        tool_result_content = tool_result["context_text"]
                        allowed_source_ids |= _extract_source_ids_from_context(tool_result_content)
                    elif tool_result["type"] == "search_research":
                        new_parts = []
                        for hit in tool_result["hits"]:
                            if hit["id"] in seen_source_ids:
                                continue
                            seen_source_ids.add(hit["id"])
                            for src in hit["sources"]:
                                seen_source_ids.add(src["id"])
                            pending_sources.extend(hit["sources"])
                            new_parts.append(hit["context_text"])

                        if new_parts:
                            tool_result_content = "\n\n".join(new_parts)
                            logger.info(f"Content: {tool_name} : {tool_result_content}")
                        else:
                            tool_result_content = "All retrieved sources were already present in your context. No new information found."
                        allowed_source_ids |= _extract_source_ids_from_context(tool_result_content)

                    lc_messages.append(ToolMessage(
                        tool_call_id=tool_id,
                        content=tool_result_content,
                        name=tool_name,
                    ))
                    to_save.append((ai_msg_dict_to_store, {}))
                    to_save.append((
                        {
                            "role": "tool",
                            "tool_call_id": tool_id,
                            "name": tool_name,
                            "content": tool_result_content,
                        },
                        {"papers": tool_papers},
                    ))
                    tool_calls_done += 1
                    call_limit = config.MAX_COMPARE_CALLS if compare_mode else config.MAX_SEARCH_CALLS
                    if tool_calls_done >= call_limit:
                        llm_for_turn = _with_effort(llm)
                    else:
                        llm_for_turn = _with_effort(
                            llm.bind_tools(turn_tools, parallel_tool_calls=False)
                        )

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
                        have = {s["id"].lower() for s in pending_sources}
                        missing = cited - have
                        if missing:
                            pending_sources.extend(await self.rag_service.chunks_by_ids(session_id, list(missing)))
                        final_sources = _cited_sources(pending_sources, cited)
                        yield f"data: {json.dumps({'sources': final_sources}, ensure_ascii=False)}\n\n"
                    await save_turn()
                    await self.store.add_message(session_id, ai_msg_dict, sources=final_sources)
                    pending_sources = []
                    break

        except Exception as e:
            logger.error(f"Error in generation: {e}", exc_info=True)
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
