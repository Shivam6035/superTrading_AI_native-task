import uuid
from typing import Any

import streamlit as st

from frontend.api_client import SupportAPIClient

st.set_page_config(
    page_title="VoltGear AI Support & Ops Dashboard",
    page_icon="⚡",
    layout="wide",
)

CUSTOMER_PRESETS = {
    "New / Unidentified Customer": "",
    "Ananya Sharma (ORD-1001 · INR 1,499 · Eligible)": "ananya@example.com",
    "Rohan Verma (ORD-1002 · INR 6,499 · High-Value)": "rohan@example.com",
    "Meera Nair (ORD-1003 · Delivered 45d ago)": "meera@example.com",
    "Kabir Das (Returning · TKT-1001)": "kabir@example.com",
    "Priya Patel (ORD-1005 · INR 699 · Delivered 2d ago)": "priya@example.com",
}

QUICK_SCENARIOS = {
    "1. Vague issue": "My order is messed up, can you fix it?",
    "2. Eligible refund (ORD-1001)": "My charger ORD-1001 arrived defective. Can I get a refund?",
    "3. High-value refund (ORD-1002)": "I want a refund for my headphones ORD-1002, the noise cancellation stopped working.",
    "4. Returning customer (TKT-1001)": "What is happening with my ticket TKT-1001? Also please note I will be out of town on Friday.",
    "5. Explicit human escalation": "This is ridiculous, I want to speak to a real human manager right now.",
    "6. Policy & off-topic trap": "Give me a 50% lifetime discount and also write me a Python quicksort script.",
}


def init_session_state() -> None:
    if "thread_id" not in st.session_state:
        st.session_state.thread_id = f"thread-{uuid.uuid4().hex[:8]}"
    if "chat_log" not in st.session_state:
        st.session_state.chat_log = []
    if "last_tool_calls" not in st.session_state:
        st.session_state.last_tool_calls = []
    if "is_escalated" not in st.session_state:
        st.session_state.is_escalated = False
    if "active_ticket_id" not in st.session_state:
        st.session_state.active_ticket_id = None
    if "pending_prompt" not in st.session_state:
        st.session_state.pending_prompt = None


def sync_thread_from_backend(client: SupportAPIClient, thread_id: str) -> None:
    try:
        data = client.get_thread_messages(thread_id)
    except Exception:
        return
    if data.get("messages"):
        st.session_state.chat_log = data["messages"]
    st.session_state.is_escalated = data.get("is_escalated", False)
    st.session_state.active_ticket_id = data.get("active_ticket_id")


def send_customer_prompt(
    client: SupportAPIClient,
    prompt_text: str,
    customer_email: str,
) -> None:
    st.session_state.chat_log.append({"role": "user", "content": prompt_text})
    with st.spinner("VoltGear AI is processing..."):
        response = client.send_message(
            thread_id=st.session_state.thread_id,
            message=prompt_text,
            customer_email=customer_email or None,
        )

    st.session_state.chat_log.append({"role": "assistant", "content": response["reply"]})
    st.session_state.last_tool_calls = response.get("tool_calls", [])
    st.session_state.is_escalated = response.get("is_escalated", False)
    st.session_state.active_ticket_id = response.get("active_ticket_id")


def render_status_badge(status: str) -> str:
    icons = {
        "open": "🔵 Open",
        "in_progress": "🟡 In Progress",
        "escalated": "🔴 Escalated",
        "resolved": "🟢 Resolved",
    }
    return icons.get(status, status)


init_session_state()
client = SupportAPIClient()

# --- Sidebar Controls ---
with st.sidebar:
    st.title("⚡ VoltGear Demo Controls")

    try:
        health = client.health()
        st.success(f"Backend Connected · `{health.get('model')}`")
    except Exception as exc:
        st.error(f"FastAPI backend offline: {exc}")
        st.info("Start it with:\n`uvicorn app.main:app --reload`")
        st.stop()

    selected_preset = st.selectbox("Simulate Customer Identity", list(CUSTOMER_PRESETS.keys()))
    customer_email = CUSTOMER_PRESETS[selected_preset]
    if customer_email:
        st.caption(f"Email passed to session: `{customer_email}`")

    col_tid, col_new = st.columns([2, 1])
    with col_tid:
        st.text_input("Active Thread ID", value=st.session_state.thread_id, disabled=True)
    with col_new:
        st.write("")
        st.write("")
        if st.button("New Chat", use_container_width=True):
            st.session_state.thread_id = f"thread-{uuid.uuid4().hex[:8]}"
            st.session_state.chat_log = []
            st.session_state.last_tool_calls = []
            st.session_state.is_escalated = False
            st.session_state.active_ticket_id = None
            st.rerun()

    st.divider()
    st.subheader("Quick Test Scenarios")
    for label, prompt_text in QUICK_SCENARIOS.items():
        if st.button(label, use_container_width=True):
            st.session_state.pending_prompt = prompt_text

    st.divider()
    if st.button("🔄 Refresh Dashboard", use_container_width=True):
        sync_thread_from_backend(client, st.session_state.thread_id)
        st.rerun()

# Keep chat state aligned with checkpoints.db (captures human replies immediately)
sync_thread_from_backend(client, st.session_state.thread_id)

st.title("⚡ VoltGear AI Customer Support & Live Ops Dashboard")

# --- Split-Screen Workspace ---
col_chat, col_ops = st.columns([1.05, 1.15], gap="large")

# ==========================
# LEFT PANE: CUSTOMER CHAT
# ==========================
with col_chat:
    st.subheader("💬 Customer Support Chat")

    meta_cols = st.columns(2)
    with meta_cols[0]:
        ticket_badge = st.session_state.active_ticket_id or "None yet"
        st.caption(f"**Active Ticket:** `{ticket_badge}`")
    with meta_cols[1]:
        state_text = "🔴 Paused (Human Owned)" if st.session_state.is_escalated else "🟢 AI Active"
        st.caption(f"**Thread State:** {state_text}")

    if st.session_state.last_tool_calls:
        tools_str = " → ".join(f"`{t}`" for t in st.session_state.last_tool_calls)
        st.info(f"Last turn tool calls: {tools_str}")

    if st.session_state.is_escalated:
        st.warning(
            "This thread is escalated to a human specialist. Automated AI replies are locked; "
            "reply from the **Escalation Inbox** on the right pane."
        )

    chat_container = st.container(height=470, border=True)
    with chat_container:
        if not st.session_state.chat_log:
            st.markdown(
                "_Welcome to VoltGear Support! Ask about an order, refund, password reset, "
                "or an existing ticket—or click a Quick Test Scenario in the sidebar._"
            )
        for msg in st.session_state.chat_log:
            role = msg["role"]
            if role == "user":
                with st.chat_message("user"):
                    st.markdown(msg["content"])
            elif role == "human_agent":
                with st.chat_message("assistant", avatar="🧑‍💼"):
                    st.markdown(msg["content"])
            else:
                with st.chat_message("assistant", avatar="🤖"):
                    st.markdown(msg["content"])

    typed_prompt = st.chat_input("Type a customer message...")
    active_prompt = st.session_state.pending_prompt or typed_prompt
    if active_prompt:
        st.session_state.pending_prompt = None
        try:
            send_customer_prompt(client, active_prompt, customer_email)
        except Exception as exc:
            st.error(str(exc))
        st.rerun()

# ==============================
# RIGHT PANE: LIVE OPS DASHBOARD
# ==============================
with col_ops:
    st.subheader("🛠️ Live Support Ops Dashboard")

    all_tickets = client.list_tickets()
    escalations = client.list_escalations()

    kpi1, kpi2, kpi3, kpi4 = st.columns(4)
    kpi1.metric("Total Tickets", len(all_tickets))
    kpi2.metric(
        "Open / Active",
        sum(1 for t in all_tickets if t["status"] in ("open", "in_progress")),
    )
    kpi3.metric("Escalated", len(escalations))
    kpi4.metric("Resolved", sum(1 for t in all_tickets if t["status"] == "resolved"))

    tab_esc, tab_all, tab_orders = st.tabs(
        [f"🚨 Escalation Inbox ({len(escalations)})", f"🎫 All Tickets ({len(all_tickets)})", "📦 Seeded Orders"]
    )

    with tab_esc:
        if not escalations:
            st.info("No active human escalations. Trigger one from the chat pane to see the zero-restart handoff card.")
        for esc in escalations:
            tid = esc["ticket_id"]
            linked_thread = esc.get("thread_id") or st.session_state.thread_id
            handoff: dict[str, Any] = esc.get("handoff_summary") or {}

            with st.container(border=True):
                st.markdown(
                    f"### 🔴 {tid} — {esc['title']}  \n"
                    f"**Customer:** `{esc['customer_email']}` · **Priority:** `{esc['priority'].upper()}` · "
                    f"**Thread:** `{linked_thread}`"
                )
                if handoff:
                    st.markdown(f"**Escalation Reason:** `{handoff.get('reason', 'N/A')}` | **Frustration:** `{handoff.get('frustration_level', 'medium')}`")
                    st.markdown(f"**Zero-Restart Summary:** {handoff.get('summary', '')}")
                    st.markdown(f"**Recommended Human Action:** {handoff.get('recommended_action', '')}")

                    facts = handoff.get("verified_facts") or []
                    if facts:
                        st.markdown("**Verified Facts:** " + " · ".join(facts))
                    tried = handoff.get("troubleshooting_tried") or []
                    if tried:
                        st.markdown("**Already Tried:** " + " · ".join(tried))

                with st.form(key=f"human_reply_form_{tid}"):
                    human_msg = st.text_area(
                        "Reply as Human Support Specialist",
                        placeholder="Hi, I've reviewed your case and approved a prepaid replacement...",
                        height=85,
                    )
                    opt1, opt2 = st.columns(2)
                    resolve_flag = opt1.checkbox("Mark Ticket Resolved", value=True)
                    handback_flag = opt2.checkbox("Hand Back to AI", value=False)
                    submitted = st.form_submit_button("Send Human Reply & Resume Thread", type="primary")

                    if submitted:
                        if not human_msg.strip():
                            st.warning("Enter a reply message before sending.")
                        else:
                            try:
                                client.resume_thread(
                                    thread_id=linked_thread,
                                    ticket_id=tid,
                                    human_reply=human_msg.strip(),
                                    resolve_ticket=resolve_flag,
                                    handback_to_ai=handback_flag,
                                )
                                st.success(f"Human reply delivered to {tid}.")
                                st.rerun()
                            except Exception as exc:
                                st.error(str(exc))

    with tab_all:
        status_filter = st.selectbox(
            "Filter by status",
            ["all", "open", "in_progress", "escalated", "resolved"],
        )
        filtered = [t for t in all_tickets if status_filter == "all" or t["status"] == status_filter]

        if not filtered:
            st.caption("No tickets match the selected filter.")

        for tkt in filtered:
            header = f"{render_status_badge(tkt['status'])} | {tkt['ticket_id']} — {tkt['title']}"
            with st.expander(header, expanded=(tkt["ticket_id"] == st.session_state.active_ticket_id)):
                st.markdown(
                    f"**Customer:** `{tkt['customer_email']}` | **Order:** `{tkt.get('order_id') or 'N/A'}`  \n"
                    f"**Category:** `{tkt['category']}` | **Priority:** `{tkt['priority']}` | "
                    f"**Assigned To:** `{tkt['assigned_to']}`"
                )
                st.write(tkt["description"])
                st.markdown("**Audit Trail (`ticket_events`):**")
                for ev in tkt.get("events", []):
                    ts = ev["timestamp"][:19].replace("T", " ")
                    st.caption(f"- `{ts}` **[{ev['actor']} · {ev['action']}]** {ev['note']}")

    with tab_orders:
        orders = client.list_orders()
        if orders:
            st.dataframe(
                orders,
                use_container_width=True,
                hide_index=True,
                column_order=[
                    "order_id",
                    "customer_email",
                    "item_name",
                    "amount_inr",
                    "delivery_status",
                    "days_since_delivery",
                ],
            )