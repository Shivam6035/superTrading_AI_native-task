import os
from typing import Any

import httpx


class SupportAPIClient:
    def __init__(self, base_url: str | None = None, timeout: float = 45.0) -> None:
        self.base_url = (base_url or os.getenv("API_BASE_URL", "http://127.0.0.1:8000")).rstrip("/")
        self.timeout = timeout

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        with httpx.Client(timeout=self.timeout) as client:
            response = client.request(method, url, **kwargs)
            if response.status_code >= 400:
                try:
                    detail = response.json().get("detail", response.text)
                except Exception:
                    detail = response.text
                raise RuntimeError(f"API error ({response.status_code}): {detail}")
            return response.json()

    def health(self) -> dict[str, Any]:
        return self._request("GET", "/health")

    def send_message(
        self,
        thread_id: str,
        message: str,
        customer_email: str | None = None,
    ) -> dict[str, Any]:
        payload = {
            "thread_id": thread_id,
            "message": message,
            "customer_email": customer_email or None,
        }
        return self._request("POST", "/api/chat", json=payload)

    def get_thread_messages(self, thread_id: str) -> dict[str, Any]:
        return self._request("GET", f"/api/threads/{thread_id}/messages")

    def resume_thread(
        self,
        thread_id: str,
        ticket_id: str,
        human_reply: str,
        resolve_ticket: bool = False,
        handback_to_ai: bool = False,
    ) -> dict[str, Any]:
        payload = {
            "ticket_id": ticket_id,
            "human_reply": human_reply,
            "resolve_ticket": resolve_ticket,
            "handback_to_ai": handback_to_ai,
        }
        return self._request("POST", f"/api/threads/{thread_id}/resume", json=payload)

    def list_tickets(self, status: str | None = None) -> list[dict[str, Any]]:
        params = {"status": status} if status and status != "all" else None
        data = self._request("GET", "/api/tickets", params=params)
        return data.get("tickets", [])

    def list_escalations(self) -> list[dict[str, Any]]:
        data = self._request("GET", "/api/escalations")
        return data.get("escalations", [])

    def list_orders(self) -> list[dict[str, Any]]:
        data = self._request("GET", "/api/orders")
        return data.get("orders", [])