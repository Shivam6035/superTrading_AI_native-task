from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.db.database import get_connection
from app.tools.ticket_tools import _build_ticket_record

router = APIRouter(tags=["tickets"])


def init_thread_mapping_table() -> None:
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ticket_threads (
                ticket_id TEXT PRIMARY KEY,
                thread_id TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )


def link_ticket_to_thread(ticket_id: str | None, thread_id: str) -> None:
    if not ticket_id:
        return
    now_iso = datetime.now(timezone.utc).isoformat()
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO ticket_threads (ticket_id, thread_id, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(ticket_id) DO UPDATE SET
                thread_id = excluded.thread_id,
                updated_at = excluded.updated_at
            """,
            (ticket_id.strip().upper(), thread_id, now_iso),
        )


def _attach_thread_id(conn: Any, ticket_dict: dict[str, Any]) -> dict[str, Any]:
    row = conn.execute(
        "SELECT thread_id FROM ticket_threads WHERE ticket_id = ?",
        (ticket_dict["ticket_id"],),
    ).fetchone()
    ticket_dict["thread_id"] = row["thread_id"] if row else None
    return ticket_dict


@router.get("/tickets")
def list_tickets(
    status: str | None = Query(default=None),
    customer_email: str | None = Query(default=None),
) -> dict[str, Any]:
    clauses: list[str] = []
    params: list[Any] = []

    if status:
        clauses.append("LOWER(status) = LOWER(?)")
        params.append(status.strip())
    if customer_email:
        clauses.append("LOWER(customer_email) = LOWER(?)")
        params.append(customer_email.strip())

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query = f"SELECT * FROM tickets {where_sql} ORDER BY updated_at DESC"

    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()
        tickets = [
            _attach_thread_id(conn, _build_ticket_record(conn, row).model_dump(mode="json"))
            for row in rows
        ]

    return {"count": len(tickets), "tickets": tickets}


@router.get("/tickets/{ticket_id}")
def get_ticket_detail(ticket_id: str) -> dict[str, Any]:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM tickets WHERE UPPER(ticket_id) = UPPER(?)",
            (ticket_id.strip(),),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Ticket {ticket_id} not found.")
        record = _attach_thread_id(conn, _build_ticket_record(conn, row).model_dump(mode="json"))

    return {"ticket": record}


@router.get("/escalations")
def list_escalations() -> dict[str, Any]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM tickets WHERE status = 'escalated' ORDER BY updated_at DESC"
        ).fetchall()
        escalations = [
            _attach_thread_id(conn, _build_ticket_record(conn, row).model_dump(mode="json"))
            for row in rows
        ]

    return {"count": len(escalations), "escalations": escalations}


@router.get("/orders")
def list_orders() -> dict[str, Any]:
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM mock_orders ORDER BY order_id ASC").fetchall()
        orders = [dict(row) for row in rows]
    return {"count": len(orders), "orders": orders}