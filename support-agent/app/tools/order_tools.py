from typing import Any

from langchain_core.tools import tool

from app.db.database import get_connection
from app.schemas.ticket import LookupOrderInput, OrderRecord

RETURN_WINDOW_DAYS = 30
AUTO_REFUND_LIMIT_INR = 2000.0


def _evaluate_order_policy(row: Any) -> OrderRecord:
    status = row["delivery_status"]
    days = row["days_since_delivery"]
    amount = float(row["amount_inr"])

    within_window = status == "delivered" and days is not None and days <= RETURN_WINDOW_DAYS
    auto_refund_ok = within_window and amount <= AUTO_REFUND_LIMIT_INR

    if status != "delivered":
        policy_note = (
            f"Order is currently '{status}'. Refunds cannot be processed before delivery; "
            "open or update an order ticket for shipping follow-up."
        )
    elif not within_window:
        policy_note = (
            f"Delivered {days} days ago, outside the {RETURN_WINDOW_DAYS}-day return window. "
            "Automated refund is not permitted; escalate only if the customer requests a policy exception."
        )
    elif amount > AUTO_REFUND_LIMIT_INR:
        policy_note = (
            f"Within the {RETURN_WINDOW_DAYS}-day return window, but amount (INR {amount:.2f}) exceeds "
            f"the INR {AUTO_REFUND_LIMIT_INR:.0f} automated refund limit. Human approval is required."
        )
    else:
        policy_note = (
            f"Eligible for standard return/refund (delivered {days} days ago, INR {amount:.2f} "
            f"within INR {AUTO_REFUND_LIMIT_INR:.0f} automated limit)."
        )

    return OrderRecord(
        order_id=row["order_id"],
        customer_email=row["customer_email"],
        customer_name=row["customer_name"],
        item_name=row["item_name"],
        amount_inr=amount,
        delivery_status=status,
        days_since_delivery=days,
        within_return_window=within_window,
        auto_refund_eligible=auto_refund_ok,
        policy_note=policy_note,
    )


@tool("lookup_order", args_schema=LookupOrderInput)
def lookup_order(
    order_id: str | None = None,
    customer_email: str | None = None,
) -> dict[str, Any]:
    """Look up verified order details and deterministic return/refund eligibility by order_id or customer_email."""
    with get_connection() as conn:
        if order_id:
            rows = conn.execute(
                "SELECT * FROM mock_orders WHERE UPPER(order_id) = UPPER(?)",
                (order_id.strip(),),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM mock_orders WHERE LOWER(customer_email) = LOWER(?) ORDER BY created_at DESC",
                (customer_email.strip(),),
            ).fetchall()

    if not rows:
        return {
            "found": False,
            "orders": [],
            "message": "No matching order found. Ask the customer to double-check their order ID or email.",
        }

    records = [_evaluate_order_policy(row).model_dump() for row in rows]
    return {
        "found": True,
        "count": len(records),
        "orders": records,
    }