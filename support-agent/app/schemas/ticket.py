import re
from enum import Enum
from pydantic import BaseModel, Field, field_validator, model_validator

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _validate_email(value: str) -> str:
    cleaned = value.strip().lower()
    if not EMAIL_REGEX.match(cleaned):
        raise ValueError(f"Invalid email address: {value!r}")
    return cleaned


class TicketCategory(str, Enum):
    BILLING = "billing"
    ORDER = "order"
    TECHNICAL = "technical"
    ACCOUNT = "account"


class TicketPriority(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class TicketStatus(str, Enum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    ESCALATED = "escalated"
    RESOLVED = "resolved"


class OrderRecord(BaseModel):
    order_id: str
    customer_email: str
    customer_name: str
    item_name: str
    amount_inr: float
    delivery_status: str
    days_since_delivery: int | None = None
    within_return_window: bool
    auto_refund_eligible: bool
    policy_note: str


class TicketEvent(BaseModel):
    event_id: int
    ticket_id: str
    actor: str
    action: str
    note: str
    timestamp: str


class HandoffSummary(BaseModel):
    ticket_id: str
    customer_email: str
    reason: str
    verified_facts: list[str] = Field(default_factory=list)
    troubleshooting_tried: list[str] = Field(default_factory=list)
    summary: str
    recommended_action: str
    frustration_level: str = "medium"


class TicketRecord(BaseModel):
    ticket_id: str
    customer_email: str
    order_id: str | None = None
    title: str
    description: str
    category: TicketCategory
    priority: TicketPriority
    status: TicketStatus
    assigned_to: str
    handoff_summary: HandoffSummary | None = None
    created_at: str
    updated_at: str
    events: list[TicketEvent] = Field(default_factory=list)


# --- Tool Input Schemas ---


class LookupOrderInput(BaseModel):
    order_id: str | None = Field(
        default=None,
        description="Exact order ID such as ORD-1001.",
    )
    customer_email: str | None = Field(
        default=None,
        description="Customer email address to list associated orders.",
    )

    @field_validator("customer_email")
    @classmethod
    def check_email(cls, v: str | None) -> str | None:
        return _validate_email(v) if v is not None else None

    @model_validator(mode="after")
    def require_identifier(self) -> "LookupOrderInput":
        if not self.order_id and not self.customer_email:
            raise ValueError("Provide either order_id or customer_email.")
        return self


class CreateTicketInput(BaseModel):
    customer_email: str = Field(..., description="Verified customer email address.")
    title: str = Field(..., min_length=4, max_length=120, description="Short ticket headline.")
    description: str = Field(
        ...,
        min_length=10,
        max_length=2000,
        description="Detailed description of the customer issue.",
    )
    category: TicketCategory = Field(..., description="Issue category: billing, order, technical, or account.")
    priority: TicketPriority = Field(
        default=TicketPriority.MEDIUM,
        description="Urgency level: low, medium, high, or urgent.",
    )
    order_id: str | None = Field(default=None, description="Related order ID if applicable.")

    @field_validator("customer_email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return _validate_email(v)


class GetTicketInput(BaseModel):
    ticket_id: str | None = Field(default=None, description="Exact ticket ID such as TKT-1001.")
    customer_email: str | None = Field(
        default=None,
        description="Customer email to fetch all tickets belonging to that customer.",
    )

    @field_validator("customer_email")
    @classmethod
    def check_email(cls, v: str | None) -> str | None:
        return _validate_email(v) if v is not None else None

    @model_validator(mode="after")
    def require_identifier(self) -> "GetTicketInput":
        if not self.ticket_id and not self.customer_email:
            raise ValueError("Provide either ticket_id or customer_email.")
        return self


class UpdateTicketInput(BaseModel):
    ticket_id: str = Field(..., min_length=4, description="Existing ticket ID such as TKT-1001.")
    note: str = Field(
        ...,
        min_length=3,
        max_length=1000,
        description="Chronological update note appended to ticket_events.",
    )
    new_status: TicketStatus | None = Field(
        default=None,
        description="Updated status (open, in_progress, resolved). Use escalate_to_human for escalations.",
    )
    new_priority: TicketPriority | None = Field(
        default=None,
        description="Optional updated priority level.",
    )


class EscalateToHumanInput(BaseModel):
    ticket_id: str = Field(..., min_length=4, description="Existing ticket ID to escalate.")
    reason: str = Field(
        ...,
        min_length=5,
        max_length=300,
        description="Concrete trigger: customer_request, high_frustration, policy_exception, high_value_refund, or resolution_stall.",
    )
    summary: str = Field(
        ...,
        min_length=15,
        max_length=1500,
        description="Zero-restart summary of the conversation so a human rep does not ask the user to repeat details.",
    )
    recommended_action: str = Field(
        ...,
        min_length=5,
        max_length=500,
        description="Specific next step for the human support specialist.",
    )
    verified_facts: list[str] = Field(
        default_factory=list,
        description="Verified facts gathered from tools (order status, price, days since delivery).",
    )
    troubleshooting_tried: list[str] = Field(
        default_factory=list,
        description="Steps already attempted with the customer.",
    )
    frustration_level: str = Field(
        default="medium",
        pattern="^(low|medium|high)$",
        description="Customer frustration level: low, medium, or high.",
    )