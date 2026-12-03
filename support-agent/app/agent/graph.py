import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from app.agent.nodes import (
    _extract_text,
    agent_node,
    human_handoff_node,
    route_after_agent,
    route_after_tools,
    tools_node,
    triage_node,
)
from app.agent.state import AgentState
from app.config import get_settings
from app.db.database import get_connection, init_db
from app.schemas.ticket import TicketStatus

_COMPILED_GRAPH: Any | None = None


def build_support_graph(checkpoint_db_path: str | Path | None = None) -> Any:
    settings = get_settings()
    cp_path = Path(checkpoint_db_path or settings.checkpoint_db_path)
    cp_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(str(cp_path), check_same_thread=False)
    checkpointer = SqliteSaver(conn)
    checkpointer.setup()

    builder = StateGraph(AgentState)
    builder.add_node("triage", triage_node)
    builder.add_node("agent", agent_node)
    builder.add_node("tools", tools_node)
    builder.add_node("human_handoff", human_handoff_node)

    builder.add_edge(START, "triage")
    builder.add_edge("triage", "agent")
    builder.add_conditional_edges(
        "agent",
        route_after_agent,
        {"tools": "tools", "end": END},
    )
    builder.add_conditional_edges(
        "tools",
        route_after_tools,
        {"human_handoff": "human_handoff", "agent": "agent"},
    )
    builder.add_edge("human_handoff", END)

    return builder.compile(checkpointer=checkpointer)


def get_support_graph() -> Any:
    global _COMPILED_GRAPH
    if _COMPILED_GRAPH is None:
        init_db()
        _COMPILED_GRAPH = build_support_graph()
    return _COMPILED_GRAPH


def _append_customer_note_while_escalated(ticket_id: str | None, note: str) -> None:
    if not ticket_id:
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        exists = conn.execute(
            "SELECT ticket_id FROM tickets WHERE ticket_id = ?", (ticket_id,)
        ).fetchone()
        if exists:
            conn.execute(
                """
                INSERT INTO ticket_events (ticket_id, actor, action, note, timestamp)
                VALUES (?, ?, ?, ?, ?)
                """,
                (ticket_id, "customer", "customer_followup", note.strip(), now_iso),
            )
            conn.execute(
                "UPDATE tickets SET updated_at = ? WHERE ticket_id = ?",
                (now_iso, ticket_id),
            )


def run_chat_turn(
    thread_id: str,
    message: str,
    customer_email: str | None = None,
    graph: Any | None = None,
) -> dict[str, Any]:
    """Processes one customer message while enforcing strict AI pause during active human escalations."""
    active_graph = graph or get_support_graph()
    config = {"configurable": {"thread_id": thread_id}}

    # Check if this thread is already paused at human_handoff or owned by a human rep
    snapshot = active_graph.get_state(config)
    existing_values = snapshot.values or {}
    is_paused_for_human = "human_handoff" in (snapshot.next or ())

    if is_paused_for_human or existing_values.get("is_escalated"):
        ticket_id = existing_values.get("active_ticket_id")
        _append_customer_note_while_escalated(ticket_id, message)
        ticket_label = f" ({ticket_id})" if ticket_id else ""
        return {
            "thread_id": thread_id,
            "reply": (
                f"Your ticket{ticket_label} is currently assigned to a human specialist. "
                "I've logged your latest message onto the ticket so they see it immediately."
            ),
            "is_escalated": True,
            "active_ticket_id": ticket_id,
            "tool_calls": [],
            "handoff_summary": existing_values.get("handoff_summary"),
        }

    input_state: dict[str, Any] = {
        "messages": [HumanMessage(content=message)],
    }
    if customer_email:
        input_state["customer_email"] = customer_email.strip().lower()

    result = active_graph.invoke(input_state, config=config)

    # Detect LangGraph interrupt() pause triggered by human_handoff_node
    interrupts = result.get("__interrupt__") or []
    if interrupts:
        interrupt_val = getattr(interrupts[0], "value", interrupts[0])
        if isinstance(interrupt_val, dict):
            notice = interrupt_val.get(
                "customer_notice",
                "Your conversation has been escalated to a human specialist.",
            )
            handoff_summary = interrupt_val.get("handoff_summary") or result.get("handoff_summary")
            ticket_id = interrupt_val.get("ticket_id") or result.get("active_ticket_id")
        else:
            notice = str(interrupt_val)
            handoff_summary = result.get("handoff_summary")
            ticket_id = result.get("active_ticket_id")

        return {
            "thread_id": thread_id,
            "reply": notice,
            "is_escalated": True,
            "active_ticket_id": ticket_id,
            "tool_calls": result.get("last_tool_calls", []),
            "handoff_summary": handoff_summary,
        }

    # Standard AI turn response
    reply_text = ""
    for msg in reversed(result.get("messages", [])):
        if isinstance(msg, AIMessage) and msg.content:
            reply_text = _extract_text(msg.content)
            break

    return {
        "thread_id": thread_id,
        "reply": reply_text or "How can I assist you with your VoltGear order or account today?",
        "is_escalated": bool(result.get("is_escalated", False)),
        "active_ticket_id": result.get("active_ticket_id"),
        "tool_calls": result.get("last_tool_calls", []),
        "handoff_summary": result.get("handoff_summary"),
    }


def resume_escalated_thread(
    thread_id: str,
    human_reply: str,
    ticket_id: str,
    resolve_ticket: bool = False,
    handback_to_ai: bool = False,
    graph: Any | None = None,
) -> dict[str, Any]:
    """Logs a human specialist's response to SQLite and resumes the paused LangGraph thread."""
    active_graph = graph or get_support_graph()
    config = {"configurable": {"thread_id": thread_id}}
    now_iso = datetime.now(timezone.utc).isoformat()
    clean_ticket_id = ticket_id.strip().upper()

    new_status = (
        TicketStatus.RESOLVED.value
        if resolve_ticket
        else (TicketStatus.IN_PROGRESS.value if handback_to_ai else TicketStatus.ESCALATED.value)
    )
    new_assignee = "ai" if (handback_to_ai or resolve_ticket) else "human"

    with get_connection() as conn:
        row = conn.execute(
            "SELECT ticket_id FROM tickets WHERE UPPER(ticket_id) = ?",
            (clean_ticket_id,),
        ).fetchone()
        if not row:
            raise ValueError(f"Ticket {clean_ticket_id} not found.")

        conn.execute(
            """
            UPDATE tickets
            SET status = ?, assigned_to = ?, updated_at = ?
            WHERE ticket_id = ?
            """,
            (new_status, new_assignee, now_iso, row["ticket_id"]),
        )
        conn.execute(
            """
            INSERT INTO ticket_events (ticket_id, actor, action, note, timestamp)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                row["ticket_id"],
                "human_agent",
                "resolved" if resolve_ticket else "human_reply",
                human_reply.strip(),
                now_iso,
            ),
        )

    snapshot = active_graph.get_state(config)
    if "human_handoff" in (snapshot.next or ()):
        active_graph.invoke(
            Command(
                resume={
                    "human_reply": human_reply.strip(),
                    "handback_to_ai": handback_to_ai or resolve_ticket,
                }
            ),
            config=config,
        )

    return {
        "thread_id": thread_id,
        "ticket_id": clean_ticket_id,
        "status": new_status,
        "delivered_reply": human_reply.strip(),
        "ai_resumed": bool(handback_to_ai or resolve_ticket),
    }