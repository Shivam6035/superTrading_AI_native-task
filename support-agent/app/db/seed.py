import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.db.database import get_connection, init_db

DEFAULT_SEED_DATA: dict[str, list[dict[str, Any]]] = {
    "orders": [
        {
            "order_id": "ORD-1001",
            "customer_email": "ananya@example.com",
            "customer_name": "Ananya Sharma",
            "item_name": "VoltGear USB-C 65W GaN Charger",
            "amount_inr": 1499.0,
            "delivery_status": "delivered",
            "days_since_delivery": 5,
            "created_at": "2026-11-24T10:15:00+00:00",
        },
        {
            "order_id": "ORD-1002",
            "customer_email": "rohan@example.com",
            "customer_name": "Rohan Verma",
            "item_name": "VoltGear ANC Wireless Headphones Pro",
            "amount_inr": 6499.0,
            "delivery_status": "delivered",
            "days_since_delivery": 8,
            "created_at": "2026-11-20T08:30:00+00:00",
        },
        {
            "order_id": "ORD-1003",
            "customer_email": "meera@example.com",
            "customer_name": "Meera Nair",
            "item_name": "VoltGear Mechanical Keyboard 75%",
            "amount_inr": 3899.0,
            "delivery_status": "delivered",
            "days_since_delivery": 45,
            "created_at": "2026-10-12T14:00:00+00:00",
        },
        {
            "order_id": "ORD-1004",
            "customer_email": "kabir@example.com",
            "customer_name": "Kabir Das",
            "item_name": "VoltGear MagSafe Power Bank 10000mAh",
            "amount_inr": 1899.0,
            "delivery_status": "in_transit",
            "days_since_delivery": None,
            "created_at": "2026-12-01T11:20:00+00:00",
        },
        {
            "order_id": "ORD-1005",
            "customer_email": "priya@example.com",
            "customer_name": "Priya Patel",
            "item_name": "VoltGear Braided Type-C Cable (2-Pack)",
            "amount_inr": 699.0,
            "delivery_status": "delivered",
            "days_since_delivery": 2,
            "created_at": "2026-11-28T09:05:00+00:00",
        },
        {
            "order_id": "ORD-1006",
            "customer_email": "arjun@example.com",
            "customer_name": "Arjun Mehta",
            "item_name": "VoltGear 4K Streaming Webcam",
            "amount_inr": 4999.0,
            "delivery_status": "delayed",
            "days_since_delivery": None,
            "created_at": "2026-11-22T16:45:00+00:00",
        },
    ],
    "tickets": [
        {
            "ticket_id": "TKT-1001",
            "customer_email": "kabir@example.com",
            "order_id": "ORD-1004",
            "title": "Delivery tracking stuck at Mumbai hub",
            "description": "Tracking has not updated for 48 hours on ORD-1004.",
            "category": "order",
            "priority": "medium",
            "status": "in_progress",
            "assigned_to": "ai",
            "initial_note": "Ticket created; carrier scan check scheduled.",
        },
        {
            "ticket_id": "TKT-1002",
            "customer_email": "ananya@example.com",
            "order_id": "ORD-1001",
            "title": "Charger overheating during fast charge",
            "description": "65W GaN charger becomes unusually hot after 15 minutes.",
            "category": "technical",
            "priority": "high",
            "status": "open",
            "assigned_to": "ai",
            "initial_note": "Ticket opened for hardware diagnostics.",
        },
    ],
}


def load_seed_payload(seed_file: str | Path | None = None) -> dict[str, list[dict[str, Any]]]:
    path = Path(seed_file) if seed_file else Path("data/seed_data.json")
    if path.exists() and path.stat().st_size > 0:
        return json.loads(path.read_text(encoding="utf-8"))
    return DEFAULT_SEED_DATA


def seed_database(
    db_path: str | Path | None = None,
    seed_file: str | Path | None = None,
) -> dict[str, int]:
    init_db(db_path)
    payload = load_seed_payload(seed_file)
    now_iso = datetime.now(timezone.utc).isoformat()

    with get_connection(db_path) as conn:
        for order in payload.get("orders", []):
            conn.execute(
                """
                INSERT OR IGNORE INTO mock_orders (
                    order_id, customer_email, customer_name, item_name,
                    amount_inr, delivery_status, days_since_delivery, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    order["order_id"].upper(),
                    order["customer_email"].strip().lower(),
                    order["customer_name"],
                    order["item_name"],
                    float(order["amount_inr"]),
                    order["delivery_status"],
                    order.get("days_since_delivery"),
                    order.get("created_at", now_iso),
                ),
            )

        for ticket in payload.get("tickets", []):
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO tickets (
                    ticket_id, customer_email, order_id, title, description,
                    category, priority, status, assigned_to, handoff_summary,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    ticket["ticket_id"].upper(),
                    ticket["customer_email"].strip().lower(),
                    ticket.get("order_id"),
                    ticket["title"],
                    ticket["description"],
                    ticket["category"],
                    ticket["priority"],
                    ticket["status"],
                    ticket.get("assigned_to", "ai"),
                    ticket.get("handoff_summary"),
                    ticket.get("created_at", now_iso),
                    ticket.get("updated_at", now_iso),
                ),
            )
            if cursor.rowcount == 1:
                conn.execute(
                    """
                    INSERT INTO ticket_events (ticket_id, actor, action, note, timestamp)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        ticket["ticket_id"].upper(),
                        "system",
                        "created",
                        ticket.get("initial_note", "Ticket initialized via seed."),
                        now_iso,
                    ),
                )

        order_count = conn.execute("SELECT COUNT(*) FROM mock_orders").fetchone()[0]
        ticket_count = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        event_count = conn.execute("SELECT COUNT(*) FROM ticket_events").fetchone()[0]

    return {
        "orders": order_count,
        "tickets": ticket_count,
        "events": event_count,
    }


if __name__ == "__main__":
    counts = seed_database()
    print(f"Database initialized and seeded: {counts}")