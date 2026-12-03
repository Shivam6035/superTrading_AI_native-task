import json
import re
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.prebuilt import ToolNode
from langgraph.types import interrupt

from app.agent.prompts import build_system_prompt
from app.agent.state import AgentState
from app.config import get_settings
from app.tools import ALL_SUPPORT_TOOLS

HUMAN_REQUEST_PATTERNS = re.compile(
    r"\b(human|real person|live agent|representative|manager|supervisor|speak to someone|talk to someone|escalate)\b",
    re.IGNORECASE,
)

FRUSTRATION_PATTERNS = re.compile(
    r"\b(ridiculous|useless|terrible|worst|scam|furious|angry|unacceptable|garbage|wtf|stupid|fed up|lawsuit|chargeback|consumer court)\b",
    re.IGNORECASE,
)

SAFETY_PATTERNS = re.compile(
    r"\b(spark|sparks|fire|smoke|smoking|burning|melted|melting|shock|swollen battery|exploded)\b",
    re.IGNORECASE,
)

EMAIL_FINDER = re.compile(r"([a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+)")

_tool_executor = ToolNode(ALL_SUPPORT_TOOLS)


def _extract_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
        return "\n".join(p for p in parts if p).strip()
    return str(content).strip()


def _parse_tool_payload(content: Any) -> dict[str, Any]:
    if isinstance(content, dict):
        return content
    if isinstance(content, str):
        try:
            parsed = json.loads(content)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


# def _get_llm() -> Any:
#     settings = get_settings()
#     if not settings.google_api_key:
#         raise RuntimeError(
#             "GOOGLE_API_KEY is missing. Add it to your .env file before running the agent."
#         )
#     model = ChatGoogleGenerativeAI(
#         model=settings.gemini_model,
#         google_api_key=settings.google_api_key,
#         temperature=0.1,
#     )
#     return model.bind_tools(ALL_SUPPORT_TOOLS)

def _get_llm() -> Any:
    settings = get_settings()
    if not settings.google_api_key:
        raise RuntimeError(
            "GOOGLE_API_KEY is missing. Add it to your .env file before running the agent."
        )
    kwargs: dict[str, Any] = {
        "model": settings.gemini_model,
        "google_api_key": settings.google_api_key,
    }
    if "flash-lite" not in settings.gemini_model.lower():
        kwargs["temperature"] = 0.1

    model = ChatGoogleGenerativeAI(**kwargs)
    return model.bind_tools(ALL_SUPPORT_TOOLS)


def triage_node(state: AgentState) -> dict[str, Any]:
    """Deterministic pre-router checking email extraction, human requests, frustration streaks, and safety triggers."""
    latest_human = ""
    for msg in reversed(state.get("messages", [])):
        if isinstance(msg, HumanMessage):
            latest_human = _extract_text(msg.content)
            break

    customer_email = state.get("customer_email")
    if not customer_email:
        match = EMAIL_FINDER.search(latest_human)
        if match:
            customer_email = match.group(1).lower()

    frustration_streak = state.get("frustration_streak", 0)
    if FRUSTRATION_PATTERNS.search(latest_human):
        frustration_streak += 1
    else:
        frustration_streak = 0

    clarification_turns = state.get("clarification_turns", 0)
    force_reason: str | None = None

    if HUMAN_REQUEST_PATTERNS.search(latest_human):
        force_reason = "customer_request"
    elif SAFETY_PATTERNS.search(latest_human):
        force_reason = "hardware_safety_hazard"
    elif frustration_streak >= 2:
        force_reason = "high_frustration"
    elif clarification_turns >= 3:
        force_reason = "resolution_stall"

    return {
        "customer_email": customer_email,
        "frustration_streak": frustration_streak,
        "force_escalation_reason": force_reason,
        "last_tool_calls": [],
    }


def agent_node(state: AgentState) -> dict[str, Any]:
    """Invokes Gemini with the store policy prompt and bound Pydantic support tools."""
    system_prompt = build_system_prompt(
        customer_email=state.get("customer_email"),
        active_ticket_id=state.get("active_ticket_id"),
        force_escalation_reason=state.get("force_escalation_reason"),
        clarification_turns=state.get("clarification_turns", 0),
    )
    llm = _get_llm()
    response = llm.invoke([SystemMessage(content=system_prompt)] + list(state["messages"]))

    tool_calls = [tc["name"] for tc in getattr(response, "tool_calls", []) or []]
    prior_tools = list(state.get("last_tool_calls", []))
    combined_tools = prior_tools + tool_calls

    clarification_turns = state.get("clarification_turns", 0)
    if not tool_calls:
        reply_text = _extract_text(response.content)
        if "?" in reply_text:
            clarification_turns += 1
    else:
        clarification_turns = 0

    return {
        "messages": [response],
        "last_tool_calls": combined_tools,
        "clarification_turns": clarification_turns,
    }


def tools_node(state: AgentState) -> dict[str, Any]:
    """Executes requested tools and syncs ticket IDs and escalation status back into AgentState."""
    result = _tool_executor.invoke(state)
    new_messages: list[ToolMessage] = result.get("messages", [])

    active_ticket_id = state.get("active_ticket_id")
    is_escalated = state.get("is_escalated", False)
    pending_handoff = state.get("pending_handoff", False)
    handoff_summary = state.get("handoff_summary")

    for msg in new_messages:
        payload = _parse_tool_payload(msg.content)

        if msg.name in ("create_ticket", "update_ticket") and payload.get("success"):
            ticket = payload.get("ticket") or {}
            if ticket.get("ticket_id"):
                active_ticket_id = ticket["ticket_id"]

        elif msg.name == "get_ticket" and payload.get("found"):
            tickets = payload.get("tickets") or []
            if tickets and tickets[0].get("ticket_id"):
                active_ticket_id = tickets[0]["ticket_id"]

        elif msg.name == "escalate_to_human" and payload.get("success"):
            ticket = payload.get("ticket") or {}
            if ticket.get("ticket_id"):
                active_ticket_id = ticket["ticket_id"]
            if payload.get("pause_ai"):
                is_escalated = True
                pending_handoff = True
                handoff_summary = payload.get("handoff_summary")

    return {
        "messages": new_messages,
        "active_ticket_id": active_ticket_id,
        "is_escalated": is_escalated,
        "pending_handoff": pending_handoff,
        "handoff_summary": handoff_summary,
    }


def human_handoff_node(state: AgentState) -> dict[str, Any]:
    """
    Pauses the graph cleanly via LangGraph interrupt() until a human specialist submits a response.
    No DB writes occur before interrupt(), so re-execution on resume is strictly idempotent.
    """
    ticket_id = state.get("active_ticket_id") or "PENDING"
    handoff_summary = state.get("handoff_summary")

    resume_data = interrupt(
        {
            "type": "human_escalation",
            "ticket_id": ticket_id,
            "handoff_summary": handoff_summary,
            "customer_notice": (
                f"I've escalated your case under ticket {ticket_id} to a human support specialist. "
                "I've passed along a complete summary of your issue so you won't have to repeat anything. "
                "A specialist will reply here shortly."
            ),
        }
    )

    human_reply = str(resume_data.get("human_reply", "")).strip()
    handback_to_ai = bool(resume_data.get("handback_to_ai", False))

    return {
        "messages": [AIMessage(content=f"[Human Specialist]: {human_reply}")],
        "is_escalated": not handback_to_ai,
        "pending_handoff": False,
        "force_escalation_reason": None,
        "frustration_streak": 0,
        "clarification_turns": 0,
    }


def route_after_agent(state: AgentState) -> str:
    last_message = state["messages"][-1]
    if getattr(last_message, "tool_calls", None):
        return "tools"
    return "end"


def route_after_tools(state: AgentState) -> str:
    if state.get("is_escalated") and state.get("pending_handoff"):
        return "human_handoff"
    return "agent"