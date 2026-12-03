import pytest
from pydantic import ValidationError

from app.db.seed import seed_database
from app.tools import (
    create_ticket,
    escalate_to_human,
    get_ticket,
    lookup_order,
    update_ticket,
)


@pytest.fixture()
def seeded_db(tmp_path, monkeypatch):
    db_file = tmp_path / "test_support.db"
    monkeypatch.setenv("APP_DB_PATH", str(db_file))
    counts = seed_database(db_path=db_file)
    return db_file, counts


def test_seed_is_idempotent(seeded_db):
    db_file, first_counts = seeded_db
    second_counts = seed_database(db_path=db_file)
    assert first_counts == second_counts
    assert first_counts["orders"] == 6
    assert first_counts["tickets"] == 2
    assert first_counts["events"] == 2


def test_lookup_order_policy_boundaries(seeded_db):
    # Case 1: Delivered 5 days ago, INR 1499 -> eligible for auto-refund
    eligible = lookup_order.invoke({"order_id": "ORD-1001"})
    assert eligible["found"] is True
    assert eligible["orders"][0]["within_return_window"] is True
    assert eligible["orders"][0]["auto_refund_eligible"] is True

    # Case 2: Delivered 8 days ago, INR 6499 -> exceeds INR 2000 auto-refund cap
    high_value = lookup_order.invoke({"order_id": "ORD-1002"})
    assert high_value["found"] is True
    assert high_value["orders"][0]["within_return_window"] is True
    assert high_value["orders"][0]["auto_refund_eligible"] is False

    # Case 3: Delivered 45 days ago -> outside 30-day return window
    expired = lookup_order.invoke({"order_id": "ORD-1003"})
    assert expired["found"] is True
    assert expired["orders"][0]["within_return_window"] is False
    assert expired["orders"][0]["auto_refund_eligible"] is False

    # Case 4: Unknown order -> clean fallback, no crash
    missing = lookup_order.invoke({"order_id": "ORD-9999"})
    assert missing["found"] is False
    assert missing["orders"] == []


def test_lookup_order_by_email_and_validation(seeded_db):
    by_email = lookup_order.invoke({"customer_email": "KABIR@EXAMPLE.COM"})
    assert by_email["found"] is True
    assert by_email["orders"][0]["order_id"] == "ORD-1004"

    with pytest.raises(ValidationError):
        lookup_order.invoke({})


def test_create_and_get_ticket_lifecycle(seeded_db):
    created = create_ticket.invoke(
        {
            "customer_email": "priya@example.com",
            "order_id": "ORD-1005",
            "title": "Damaged cable sleeve on arrival",
            "description": "One of the two Type-C cables arrived frayed near the connector.",
            "category": "order",
            "priority": "medium",
        }
    )
    assert created["success"] is True
    ticket = created["ticket"]
    assert ticket["ticket_id"] == "TKT-1003"
    assert ticket["status"] == "open"
    assert len(ticket["events"]) == 1

    fetched = get_ticket.invoke({"ticket_id": "tkt-1003"})
    assert fetched["found"] is True
    assert fetched["tickets"][0]["title"] == "Damaged cable sleeve on arrival"


def test_update_ticket_appends_history_and_blocks_direct_escalation(seeded_db):
    # Direct status='escalated' via update_ticket must be blocked
    blocked = update_ticket.invoke(
        {
            "ticket_id": "TKT-1001",
            "note": "Attempting direct escalation bypass.",
            "new_status": "escalated",
        }
    )
    assert blocked["success"] is False
    assert "escalate_to_human" in blocked["error"]

    # Valid update appends a second event without overwriting the first
    updated = update_ticket.invoke(
        {
            "ticket_id": "TKT-1001",
            "note": "Customer confirmed they will be out of town on Friday.",
            "new_priority": "high",
        }
    )
    assert updated["success"] is True
    assert updated["ticket"]["priority"] == "high"
    assert len(updated["ticket"]["events"]) == 2
    assert "out of town" in updated["ticket"]["events"][-1]["note"]


def test_escalate_to_human_locks_ai_updates(seeded_db):
    result = escalate_to_human.invoke(
        {
            "ticket_id": "TKT-1002",
            "reason": "high_frustration",
            "summary": "Customer reports 65W charger overheating and demanded a human manager immediately.",
            "recommended_action": "Review safety replacement and issue prepaid return label.",
            "verified_facts": ["Order ORD-1001 delivered 5 days ago", "Amount INR 1499"],
            "troubleshooting_tried": ["Asked customer to unplug device immediately"],
            "frustration_level": "high",
        }
    )
    assert result["success"] is True
    assert result["pause_ai"] is True
    assert result["ticket"]["status"] == "escalated"
    assert result["ticket"]["assigned_to"] == "human"
    assert result["ticket"]["priority"] == "urgent"
    assert result["handoff_summary"]["frustration_level"] == "high"

    # Once escalated, further AI updates are blocked by code-level guardrail
    locked_attempt = update_ticket.invoke(
        {
            "ticket_id": "TKT-1002",
            "note": "AI attempting to edit an escalated ticket.",
        }
    )
    assert locked_attempt["success"] is False
    assert "locked" in locked_attempt["error"].lower()


def test_escalate_missing_ticket_returns_graceful_error(seeded_db):
    result = escalate_to_human.invoke(
        {
            "ticket_id": "TKT-9999",
            "reason": "customer_request",
            "summary": "Customer asked for a live support agent before a ticket existed.",
            "recommended_action": "Create ticket first then assign to human.",
        }
    )
    assert result["success"] is False
    assert "create_ticket" in result["error"]


def test_pydantic_rejects_invalid_inputs(seeded_db):
    with pytest.raises(ValidationError):
        create_ticket.invoke(
            {
                "customer_email": "not-an-email",
                "title": "Bad email test",
                "description": "This should fail schema validation immediately.",
                "category": "order",
            }
        )

    with pytest.raises(ValidationError):
        create_ticket.invoke(
            {
                "customer_email": "valid@example.com",
                "title": "Bad category test",
                "description": "This should fail enum validation immediately.",
                "category": "invalid_category",
            }
        )