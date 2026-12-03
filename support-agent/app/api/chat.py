from typing import Any

from fastapi import APIRouter, HTTPException
from langchain_core.messages import AIMessage, HumanMessage

from app.agent.graph import get_support_graph, resume_escalated_thread, run_chat_turn
from app.agent.nodes import _extract_text
from app.api.tickets import link_ticket_to_thread
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    HumanResumeRequest,
    HumanResumeResponse,
)

router = APIRouter(tags=["chat"])


@router.post("/chat", response_model=ChatResponse)
def post_chat_message(payload: ChatRequest) -> ChatResponse:
    try:
        result = run_chat_turn(
            thread_id=payload.thread_id,
            message=payload.message,
            customer_email=payload.customer_email,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Agent execution failed: {exc}") from exc

    if result.get("active_ticket_id"):
        link_ticket_to_thread(result["active_ticket_id"], payload.thread_id)

    return ChatResponse(**result)


@router.get("/threads/{thread_id}/messages")
def get_thread_messages(thread_id: str) -> dict[str, Any]:
    graph = get_support_graph()
    config = {"configurable": {"thread_id": thread_id}}
    snapshot = graph.get_state(config)
    values = snapshot.values or {}

    messages: list[dict[str, str]] = []
    for msg in values.get("messages", []):
        if isinstance(msg, HumanMessage):
            text = _extract_text(msg.content)
            if text:
                messages.append({"role": "user", "content": text})
        elif isinstance(msg, AIMessage):
            text = _extract_text(msg.content)
            if text:
                role = "human_agent" if text.startswith("[Human Specialist]:") else "assistant"
                messages.append({"role": role, "content": text})

    is_paused = "human_handoff" in (snapshot.next or ())
    return {
        "thread_id": thread_id,
        "messages": messages,
        "is_escalated": bool(is_paused or values.get("is_escalated", False)),
        "active_ticket_id": values.get("active_ticket_id"),
        "handoff_summary": values.get("handoff_summary"),
    }


@router.post("/threads/{thread_id}/resume", response_model=HumanResumeResponse)
def post_human_resume(thread_id: str, payload: HumanResumeRequest) -> HumanResumeResponse:
    try:
        result = resume_escalated_thread(
            thread_id=thread_id,
            human_reply=payload.human_reply,
            ticket_id=payload.ticket_id,
            resolve_ticket=payload.resolve_ticket,
            handback_to_ai=payload.handback_to_ai,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to resume thread: {exc}") from exc

    link_ticket_to_thread(payload.ticket_id, thread_id)
    return HumanResumeResponse(**result)