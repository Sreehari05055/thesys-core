import asyncio
import json
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.responses import StreamingResponse
from app import logger
from app.routes.session_guard import SESSION_HEADER, SessionId
from app.schemas.schemas import ChatRequest
from app.core.config import config
from app.services.session_title_service import SessionTitleService

router = APIRouter()
_title_service = SessionTitleService()


@router.get("/api/status")
async def api_status():
    return JSONResponse(content={"openai_configured": bool(config.OPENAI_API_KEY)})


@router.post("/api/chat", response_class=StreamingResponse)
async def get_bot_response(
    request: Request,
    chat_request: ChatRequest,
    session_id: SessionId,
):
    history_store = request.app.state.history_store
    session_settings = await history_store.get_settings(session_id)
    question = chat_request.question
    source_ids = chat_request.source_ids
    doc_ids = chat_request.resolved_doc_ids()
    active_documents = chat_request.active_documents_dicts()
    if chat_request.compare_mode:
        paper_count = len(set(doc_ids)) if doc_ids else len(await history_store.list_rag_files(session_id))
        if paper_count < 2:
            raise HTTPException(status_code=400, detail="Compare needs more than one paper.")
    logger.info(f"Sources received: {source_ids}")
    logger.info(f"active_documents received: {active_documents}")
    settings = {
        **session_settings,
        "source_ids": source_ids,
        "doc_ids": doc_ids,
        "active_documents": active_documents,
        "research_mode": chat_request.research_mode,
        "compare_mode": chat_request.compare_mode,
    }

    first_message = not await history_store.has_messages(session_id)
    title_task = (
        asyncio.create_task(
            _title_service.generate_and_set_first_title(
                history_store,
                session_id,
                question,
                provider=session_settings.get("provider"),
                model_name=session_settings.get("model"),
                reasoning=bool(session_settings.get("reasoning", True)),
            )
        )
        if first_message
        else None
    )

    async def event_stream():
        async for chunk in request.app.state.chatbot_service._generate_response(
            session_id=session_id, query=question, settings=settings
        ):
            yield chunk
        if title_task is None:
            return
        title = await title_task
        if title:
            yield f"data: {json.dumps({'session_title': title}, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            SESSION_HEADER: session_id,
        },
    )
