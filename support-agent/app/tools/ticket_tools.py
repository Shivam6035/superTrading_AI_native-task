import json
from datetime import datetime, timezone
from typing import Any

from langchain_core.tools import tool

from app.db.database import get_connection
from app.schemas.ticket import (
    CreateTicketInput,
    EscalateToHumanInput,
    GetTicketInput,
    HandoffSummary,
    TicketCategory,
    TicketEvent,
    TicketPriority,
    TicketRecord,
    TicketStatus,
    UpdateTicketInput,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _next_ticket_id(conn: Any) -> str:
    row = conn.execute(
        "SELECT MAX(CAST(SUBSTR(ticket_id, 5) AS INTEGER)) AS max_num FROM tickets WHERE ticket_id LIKE 'TKT-%'"
    ).fetchone()
    next_num = (row["max_num"] or 1000) + 1
    return f"TKT-{next_num}"


def _build_ticket_record(conn: Any, row: Any) -> TicketRecord:
    event_rows = conn.execute(
        "SELECT * FROM ticket_events WHERE ticket_id = ? ORDER BY event_id ASC",
        (row["ticket_id"],),
    ).fetchall()
    events = [TicketEvent(**dict(ev)) for ev in event_rows]

    handoff = None
    if row["handoff_summary"]:
        handoff = HandoffSummary.model_validate(json.loads(row["handoff_summary"]))

    return TicketRecord(
        ticket_id=row["ticket_id"],
        customer_email=row["customer_email"],
        order_id=row["order_id"],
        title=row["title"],
        description=row["description"],
        category=TicketCategory(row["category"]),
        priority=TicketPriority(row["priority"]),
        status=TicketStatus(row["status"]),
        assigned_to=row["assigned_to"],
        handoff_summary=handoff,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        events=events,
    )


@tool("create_ticket", args_schema=CreateTicketInput)
def create_ticket(
    customer_email: str,
    title: str,
    description: str,
    category: TicketCategory,
    priority: TicketPriority = TicketPriority.MEDIUM,
    order_id: str | None = None,
) -> dict[str, Any]:
    """Create a new support ticket and log its initial creation event in SQLite."""
    now_iso = _utc_now()
    clean_email = customer_email.strip().lower()
    clean_order = order_id.strip().upper() if order_id else None

    with get_connection() as conn:
        ticket_id = _next_ticket_id(conn)
        conn.execute(
            """
            INSERT INTO tickets (
                ticket_id, customer_email, order_id, title, description,
                category, priority, status, assigned_to, handoff_summary,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ticket_id,
                clean_email,
                clean_order,
                title.strip(),
                description.strip(),
                category.value,
                priority.value,
                TicketStatus.OPEN.value,
                "ai",
                None,
                now_iso,
                now_iso,
            ),
        )
        conn.execute(
            """
            INSERT INTO ticket_events (ticket_id, actor, action, note, timestamp)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                ticket_id,
                "ai_agent",
                "created",
                f"Ticket opened ({category.value}/{priority.value}): {title.strip()}",
                now_iso,
            ),
        )
        row = conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
        record = _build_ticket_record(conn, row)

    return {
        "success": True,
        "ticket": record.model_dump(mode="json"),
    }


@tool("get_ticket", args_schema=GetTicketInput)
def get_ticket(
    ticket_id: str | None = None,
    customer_email: str | None = None,
) -> dict[str, Any]:
    """Retrieve one ticket by ticket_id or all tickets for a customer_email, including chronological event history."""
    with get_connection() as conn:
        if ticket_id:
            rows = conn.execute(
                "SELECT * FROM tickets WHERE UPPER(ticket_id) = UPPER(?)",
                (ticket_id.strip(),),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM tickets WHERE LOWER(customer_email) = LOWER(?) ORDER BY updated_at DESC",
                (customer_email.strip(),),
            ).fetchall()

        if not rows:
            return {
                "found": False,
                "tickets": [],
                "message": "No ticket found matching that ID or email.",
            }

        records = [_build_ticket_record(conn, row).model_dump(mode="json") for row in rows]

    return {
        "found": True,
        "count": len(records),
        "tickets": records,
    }


@tool("update_ticket", args_schema=UpdateTicketInput)
def update_ticket(
    ticket_id: str,
    note: str,
    new_status: TicketStatus | None = None,
    new_priority: TicketPriority | None = None,
) -> dict[str, Any]:
    """Append a timestamped note to an existing ticket and optionally update its status or priority."""
    if new_status == TicketStatus.ESCALATED:
        return {
            "success": False,
            "error": "Cannot set status to 'escalated' via update_ticket. Call escalate_to_human instead.",
        }

    now_iso = _utc_now()
    clean_id = ticket_id.strip().upper()

    with get_connection() as conn:
        row = conn.execute("SELECT * FROM tickets WHERE UPPER(ticket_id) = ?", (clean_id,)).fetchone()
        if not row:
            return {
                "success": False,
                "error": f"Ticket {clean_id} not found.",
            }

        if row["status"] == TicketStatus.ESCALATED.value:
            return {
                "success": False,
                "error": (
                    f"Ticket {clean_id} is currently escalated to a human specialist. "
                    "Automated AI updates are locked until human review completes."
                ),
            }

        status_val = new_status.value if new_status else row["status"]
        priority_val = new_priority.value if new_priority else row["priority"]

        conn.execute(
            """
            UPDATE tickets
            SET status = ?, priority = ?, updated_at = ?
            WHERE ticket_id = ?
            """,
            (status_val, priority_val, now_iso, row["ticket_id"]),
        )
        conn.execute(
            """
            INSERT INTO ticket_events (ticket_id, actor, action, note, timestamp)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                row["ticket_id"],
                "ai_agent",
                "updated",
                note.strip(),
                now_iso,
            ),
        )
        updated_row = conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (row["ticket_id"],)).fetchone()
        record = _build_ticket_record(conn, updated_row)

    return {
        "success": True,
        "ticket": record.model_dump(mode="json"),
    }


@tool("escalate_to_human", args_schema=EscalateToHumanInput)
def escalate_to_human(
    ticket_id: str,
    reason: str,
    summary: str,
    recommended_action: str,
    verified_facts: list[str] | None = None,
    troubleshooting_tried: list[str] | None = None,
    frustration_level: str = "medium",
) -> dict[str, Any]:
    """Escalate a ticket to a human specialist, store a structured handoff brief, and lock automated AI replies."""
    now_iso = _utc_now()
    clean_id = ticket_id.strip().upper()

    with get_connection() as conn:
        row = conn.execute("SELECT * FROM tickets WHERE UPPER(ticket_id) = ?", (clean_id,)).fetchone()
        if not row:
            return {
                "success": False,
                "error": f"Ticket {clean_id} not found. Call create_ticket first, then escalate.",
            }

        handoff = HandoffSummary(
            ticket_id=row["ticket_id"],
            customer_email=row["customer_email"],
            reason=reason.strip(),
            verified_facts=verified_facts or [],
            troubleshooting_tried=troubleshooting_tried or [],
            summary=summary.strip(),
            recommended_action=recommended_action.strip(),
            frustration_level=frustration_level,
        )

        conn.execute(
            """
            UPDATE tickets
            SET status = ?, assigned_to = 'human', priority = 'urgent',
                handoff_summary = ?, updated_at = ?
            WHERE ticket_id = ?
            """,
            (
                TicketStatus.ESCALATED.value,
                handoff.model_dump_json(),
                now_iso,
                row["ticket_id"],
            ),
        )
        conn.execute(
            """
            INSERT INTO ticket_events (ticket_id, actor, action, note, timestamp)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                row["ticket_id"],
                "ai_agent",
                "escalated",
                f"Escalated to human ({reason.strip()}): {recommended_action.strip()}",
                now_iso,
            ),
        )
        updated_row = conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (row["ticket_id"],)).fetchone()
        record = _build_ticket_record(conn, updated_row)

    return {
        "success": True,
        "pause_ai": True,
        "handoff_summary": handoff.model_dump(mode="json"),
        "ticket": record.model_dump(mode="json"),
    }