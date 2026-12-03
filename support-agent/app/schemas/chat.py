from pydantic import BaseModel, Field

from app.schemas.ticket import HandoffSummary


class ChatRequest(BaseModel):
    thread_id: str = Field(..., min_length=1, max_length=100)
    message: str = Field(..., min_length=1, max_length=4000)
    customer_email: str | None = None


class ChatResponse(BaseModel):
    thread_id: str
    reply: str
    is_escalated: bool = False
    active_ticket_id: str | None = None
    tool_calls: list[str] = Field(default_factory=list)
    handoff_summary: HandoffSummary | None = None


class HumanResumeRequest(BaseModel):
    human_reply: str = Field(..., min_length=1, max_length=4000)
    ticket_id: str
    resolve_ticket: bool = False
    handback_to_ai: bool = False


class HumanResumeResponse(BaseModel):
    thread_id: str
    ticket_id: str
    status: str
    delivered_reply: str
    ai_resumed: bool