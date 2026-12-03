from typing import Annotated, Any, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    customer_email: str | None
    active_ticket_id: str | None
    frustration_streak: int
    clarification_turns: int
    force_escalation_reason: str | None
    is_escalated: bool
    pending_handoff: bool
    handoff_summary: dict[str, Any] | None
    last_tool_calls: list[str]