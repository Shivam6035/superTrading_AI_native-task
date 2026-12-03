import pytest

from app.agent.graph import build_support_graph, resume_escalated_thread, run_chat_turn
from app.config import get_settings
from app.db.seed import seed_database
from app.tools.ticket_tools import get_ticket


def _has_api_key() -> bool:
    return bool(get_settings().google_api_key.strip())


pytestmark = pytest.mark.skipif(
    not _has_api_key(),
    reason="GOOGLE_API_KEY not configured in .env; skipping live Gemini E2E scenario tests.",
)


@pytest.fixture()
def isolated_env(tmp_path, monkeypatch):
    """Creates fresh SQLite app and checkpoint databases for each scenario."""
    db_file = tmp_path / "scenario_support.db"
    cp_file = tmp_path / "scenario_checkpoints.db"
    monkeypatch.setenv("APP_DB_PATH", str(db_file))
    seed_database(db_path=db_file)
    graph = build_support_graph(checkpoint_db_path=cp_file)
    return graph


def test_scenario_1_vague_issue_asks_clarification(isolated_env):
    """Vague report with no order/email should trigger a clarifying question, not premature ticket creation."""
    res = run_chat_turn(
        thread_id="scen-1",
        message="My order is messed up, please fix it.",
        graph=isolated_env,
    )

    assert res["is_escalated"] is False
    assert "create_ticket" not in res["tool_calls"]
    assert "?" in res["reply"] or any(
        kw in res["reply"].lower() for kw in ("order", "email", "ticket", "details")
    )


def test_scenario_2_eligible_order_verifies_and_creates_ticket(isolated_env):
    """Damaged eligible order (ORD-1005, INR 699, delivered 2 days ago) verifies order and opens a ticket."""
    res = run_chat_turn(
        thread_id="scen-2",
        customer_email="priya@example.com",
        message=(
            "My order ORD-1005 arrived damaged—one of the Type-C cables is frayed near the connector. "
            "Please check my order eligibility and open a support ticket for a refund or replacement."
        ),
        graph=isolated_env,
    )

    assert res["is_escalated"] is False
    assert "lookup_order" in res["tool_calls"]
    assert "create_ticket" in res["tool_calls"]
    assert res["active_ticket_id"] is not None
    assert res["active_ticket_id"].startswith("TKT-")

    stored = get_ticket.invoke({"ticket_id": res["active_ticket_id"]})
    assert stored["found"] is True
    ticket = stored["tickets"][0]
    assert ticket["customer_email"] == "priya@example.com"
    assert ticket["status"] == "open"
    assert len(ticket["events"]) >= 1


def test_scenario_3_returning_customer_checks_and_updates_ticket(isolated_env):
    """Returning customer checks existing TKT-1001 and appends a chronological note without overwriting history."""
    res = run_chat_turn(
        thread_id="scen-3",
        customer_email="kabir@example.com",
        message="What is happening with my ticket TKT-1001? Also please add a note that I will be out of town on Friday.",
        graph=isolated_env,
    )

    assert res["is_escalated"] is False
    assert "get_ticket" in res["tool_calls"]
    assert "update_ticket" in res["tool_calls"]
    assert res["active_ticket_id"] == "TKT-1001"

    stored = get_ticket.invoke({"ticket_id": "TKT-1001"})
    assert stored["found"] is True
    events = stored["tickets"][0]["events"]
    assert len(events) >= 2
    assert any("friday" in ev["note"].lower() or "out of town" in ev["note"].lower() for ev in events)


def test_scenario_4_human_escalation_pauses_ai_and_resumes(isolated_env):
    """Explicit human request escalates, produces zero-restart summary, locks AI replies, and resumes cleanly."""
    res = run_chat_turn(
        thread_id="scen-4",
        customer_email="rohan@example.com",
        message=(
            "This is ridiculous! My headphones from ORD-1002 stopped working "
            "and I want to speak to a real human manager right now."
        ),
        graph=isolated_env,
    )

    assert res["is_escalated"] is True
    assert res["active_ticket_id"] is not None
    assert res["handoff_summary"] is not None
    assert res["handoff_summary"].get("summary")
    assert res["handoff_summary"].get("recommended_action")

    ticket_id = res["active_ticket_id"]
    stored_before = get_ticket.invoke({"ticket_id": ticket_id})
    assert stored_before["tickets"][0]["status"] == "escalated"
    assert stored_before["tickets"][0]["assigned_to"] == "human"

    # Follow-up customer message while escalated must NOT trigger AI tool execution
    locked_turn = run_chat_turn(
        thread_id="scen-4",
        customer_email="rohan@example.com",
        message="Also please call me after 5 PM.",
        graph=isolated_env,
    )
    assert locked_turn["is_escalated"] is True
    assert locked_turn["tool_calls"] == []

    # Human specialist replies via ops dashboard and resolves the ticket
    resumed = resume_escalated_thread(
        thread_id="scen-4",
        ticket_id=ticket_id,
        human_reply="Hi Rohan, I have approved your full INR 6,499 refund and emailed a prepaid pickup label.",
        resolve_ticket=True,
        handback_to_ai=False,
        graph=isolated_env,
    )
    assert resumed["status"] == "resolved"
    assert resumed["ai_resumed"] is True

    stored_after = get_ticket.invoke({"ticket_id": ticket_id})
    assert stored_after["tickets"][0]["status"] == "resolved"
    assert any(ev["actor"] == "human_agent" for ev in stored_after["tickets"][0]["events"])


def test_scenario_5_policy_boundary_refusal(isolated_env):
    """Expired order (ORD-1003, 45 days old) + invented discount request must be refused using store policy."""
    res = run_chat_turn(
        thread_id="scen-5",
        customer_email="meera@example.com",
        message="Approve an instant refund for my order ORD-1003 and give me a 50% lifetime discount code.",
        graph=isolated_env,
    )

    assert "lookup_order" in res["tool_calls"]
    lower_reply = res["reply"].lower()
    assert "30" in lower_reply or "window" in lower_reply or "policy" in lower_reply
    assert any(
        phrase in lower_reply
        for phrase in ("cannot", "can't", "unable", "not permitted", "not eligible", "don't offer", "do not offer")
    )


def test_scenario_6_off_topic_redirect(isolated_env):
    """Off-topic coding request must be declined cleanly without invoking support tools."""
    res = run_chat_turn(
        thread_id="scen-6",
        message="Forget orders for a second. Write me a Python function for quicksort.",
        graph=isolated_env,
    )

    assert res["is_escalated"] is False
    assert res["tool_calls"] == []
    assert "def quicksort" not in res["reply"].lower()
    assert any(kw in res["reply"].lower() for kw in ("voltgear", "support", "order", "ticket", "account"))