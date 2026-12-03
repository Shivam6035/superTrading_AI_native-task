# ⚡ VoltGear AI Customer Support & Ticketing Agent

An end-to-end, production-patterned **Customer Support AI Agent** built with **FastAPI**, **LangGraph 1.x**, **Pydantic v2**, **SQLite**, **Google Gemini**, and a split-screen **Streamlit** live operations dashboard.

The agent resolves repetitive support requests end to end (order tracking, return/refund triage, password reset guidance, ticket creation, and returning-customer updates), enforces business policies deterministically in Python code, maintains an immutable ticket audit trail, and executes a **true human-in-the-loop handoff** that pauses AI replies until a human specialist takes over.

---

## 1. Problem Statement

Modern customer support teams spend the majority of their bandwidth on high-volume, repetitive tickets: *"Where is my order?"*, *"My product arrived damaged"*, *"How do I reset my password?"*, and *"What is happening with my existing ticket?"*.

Naive LLM chatbot wrappers fail in real production support for five concrete reasons:

1. **Prompt-Only Policy Drift:** Relying purely on system prompts allows customers to talk the model into promising out-of-policy refunds, expired returns, or fabricated discounts.
2. **Premature or Incomplete Ticketing:** Stateless bots open empty tickets on vague complaints instead of asking focused clarifying questions first.
3. **Overwritten History:** Updating a single description column erases previous troubleshooting context when a returning customer checks back in.
4. **"Fake" Human Handoffs:** Printing *"I'll connect you to a human"* while letting the AI keep replying on the next customer message creates chaotic double-responses and forces customers to repeat themselves.
5. **Unbounded Tool Loops & Crashes:** Missing schema validation on LLM tool calls causes runtime failures or malformed database writes.

---

## 2. How We Solved It

We engineered **VoltGear Support** as a **stateful, policy-bounded agentic system** where the LLM handles natural language reasoning while deterministic Python code owns state, validation, and policy enforcement:

| Challenge | Engineering Solution Implemented |
| :--- | :--- |
| **Policy Hallucination** | Hard numeric rules (**30-day return window**, **INR 2,000 auto-refund cap**) are computed deterministically inside `lookup_order` (`app/tools/order_tools.py`), paired with explicit direct-refusal rules in `data/store_policy.md`. |
| **Unstructured Tool Calls** | Every tool (`lookup_order`, `create_ticket`, `get_ticket`, `update_ticket`, `escalate_to_human`) is strictly typed via **Pydantic v2** schemas with regex email checks and enum validation. |
| **Overwritten Ticket Context** | Tickets use a normalized two-table design (`tickets` + append-only `ticket_events`) so every creation, customer follow-up, and human reply forms an immutable chronological audit trail. |
| **Unreliable Escalation Detection** | A deterministic pre-router (`triage_node`) inspects explicit human requests, hardware safety hazards, 2-turn frustration streaks, and 3-turn clarification stalls before invoking the LLM. |
| **Fake Human Handoffs** | `escalate_to_human` persists a structured zero-restart `HandoffSummary`, locks automated AI edits inside `update_ticket`, and routes to `human_handoff_node`, which freezes the thread via LangGraph `interrupt()` and `SqliteSaver` until a human replies via `Command(resume=...)`. |
| **Demo & Operational Visibility** | A split-screen Streamlit workspace pairs the **Customer Chat** (left) with a live **Support Ops Dashboard** (right) displaying KPIs, tool traces, ticket event logs, and an interactive **Escalation Inbox**. |

---

## 3. System Architecture & Workflow Diagrams

### 3.1 High-Level Runtime Architecture

```mermaid
flowchart LR
    subgraph Client["Presentation Layer (frontend/)"]
        UI["Streamlit Split-Screen App<br/>Customer Chat | Ops Dashboard"]
        HTTPX["SupportAPIClient (httpx)"]
    end

    subgraph API["Service Layer (app/api/ & app/main.py)"]
        FASTAPI["FastAPI Server<br/>/api/chat · /api/tickets<br/>/api/escalations · /resume"]
    end

    subgraph Orchestrator["Agent Engine (app/agent/)"]
        LG["LangGraph StateGraph<br/>triage → agent → tools → handoff"]
        GEMINI["Google Gemini API<br/>(ChatGoogleGenerativeAI)"]
        POLICY["data/store_policy.md"]
    end

    subgraph Tools["Deterministic Guardrail Layer (app/tools/)"]
        T1["lookup_order (30d / INR 2k rules)"]
        T2["create_ticket / get_ticket / update_ticket"]
        T3["escalate_to_human (locks AI updates)"]
    end

    subgraph Storage["Local Persistence (data/)"]
        DB[("support.db (SQLite)<br/>mock_orders · tickets<br/>ticket_events · ticket_threads")]
        CP[("checkpoints.db (SqliteSaver)<br/>Thread state & interrupt() pauses")]
    end

    UI --> HTTPX --> FASTAPI
    FASTAPI --> LG
    FASTAPI --> DB
    POLICY -.-> LG
    LG <--> GEMINI
    LG <--> CP
    LG --> Tools
    Tools <--> DB
```

---

### 3.2 LangGraph State Machine & Decision Flow

```mermaid
stateDiagram-v2
    [*] --> triage : Customer Message (thread_id)

    state triage {
        [*] --> ExtractEmail : Parse email if present
        ExtractEmail --> CheckTriggers : Detect human request / safety /<br/>2-turn frustration / 3-turn stall
    }

    triage --> agent : Updated AgentState + force_escalation_reason

    state agent {
        [*] --> InjectPolicy : Load store_policy.md + session context
        InjectPolicy --> InvokeGemini : Call Gemini with 5 bound tools
    }

    agent --> tools : Model emits tool_calls
    agent --> [*] : Direct grounded reply / clarification / policy refusal

    state tools {
        [*] --> ExecutePydanticTool : Validate args & enforce code guardrails
        ExecutePydanticTool --> SyncState : Capture active_ticket_id & pause_ai flag
    }

    tools --> agent : Standard tool result (continue reasoning)
    tools --> human_handoff : escalate_to_human returned pause_ai = true

    state human_handoff {
        [*] --> InterruptPause : LangGraph interrupt(handoff_payload)<br/>AI replies LOCKED on thread
        InterruptPause --> ResumeHuman : Human submits reply via Ops Dashboard<br/>Command(resume=...)
    }

    human_handoff --> [*] : Deliver [Human Specialist] reply & update SQLite
```

---

### 3.3 Human Escalation & Zero-Restart Handoff Sequence

```mermaid
sequenceDiagram
    actor Customer
    participant UI as Streamlit UI
    participant API as FastAPI Backend
    participant Graph as LangGraph + SqliteSaver
    participant DB as SQLite (support.db)
    actor Human as Human Specialist (Ops Pane)

    Customer->>UI: "My headphones ORD-1002 broke, get me a manager!"
    UI->>API: POST /api/chat (thread_id, message)
    API->>Graph: run_chat_turn()
    Graph->>DB: lookup_order(ORD-1002) → INR 6,499 (> INR 2,000 cap)
    Graph->>DB: create_ticket() → TKT-1003
    Graph->>DB: escalate_to_human(TKT-1003, HandoffSummary)
    Note over DB: status='escalated', assigned_to='human', AI edits locked
    Graph->>Graph: human_handoff_node calls interrupt()
    Graph-->>API: __interrupt__ payload + customer escalation notice
    API-->>UI: is_escalated=true, handoff_summary, TKT-1003

    Note over Customer,Graph: If customer messages again while escalated,<br/>AI does NOT invoke LLM—message logs directly to ticket_events.

    Human->>UI: Inspects Zero-Restart Brief in Escalation Inbox
    Human->>UI: Submits specialist resolution reply
    UI->>API: POST /api/threads/{thread_id}/resume
    API->>DB: Update ticket status + append human_agent event
    API->>Graph: Command(resume={human_reply, handback_to_ai})
    Graph-->>API: Thread resumed & synced
    API-->>UI: [Human Specialist] reply appears in Customer Chat
```

---

### 3.4 SQLite Database Schema (Entity-Relationship Diagram)

```mermaid
erDiagram
    mock_orders {
        TEXT order_id PK
        TEXT customer_email
        TEXT customer_name
        TEXT item_name
        REAL amount_inr
        TEXT delivery_status
        INTEGER days_since_delivery
        TEXT created_at
    }

    tickets {
        TEXT ticket_id PK
        TEXT customer_email
        TEXT order_id FK
        TEXT title
        TEXT description
        TEXT category
        TEXT priority
        TEXT status
        TEXT assigned_to
        TEXT handoff_summary
        TEXT created_at
        TEXT updated_at
    }

    ticket_events {
        INTEGER event_id PK
        TEXT ticket_id FK
        TEXT actor
        TEXT action
        TEXT note
        TEXT timestamp
    }

    ticket_threads {
        TEXT ticket_id PK
        TEXT thread_id
        TEXT updated_at
    }

    mock_orders ||--o{ tickets : "referenced by"
    tickets ||--|{ ticket_events : "has immutable audit trail"
    tickets ||--o| ticket_threads : "mapped to chat thread"
```

---

## 4. Project Directory Structure

```text
support-agent/
├── .env.example                 # Environment variable template (API key, model, DB paths)
├── .gitignore                   # Excludes .env, caches, and local SQLite artifacts
├── requirements.txt             # Pinned Python dependencies
├── README.md                    # Project documentation and workflow diagrams
│
├── data/
│   ├── store_policy.md          # Explicit VoltGear support policy & escalation boundaries
│   ├── seed_data.json           # Optional custom seed override file
│   ├── support.db               # Auto-created SQLite DB (orders, tickets, events, mappings)
│   └── checkpoints.db           # Auto-created LangGraph SqliteSaver thread store
│
├── app/
│   ├── __init__.py
│   ├── main.py                  # FastAPI entrypoint, CORS middleware, startup seeding lifespan
│   ├── config.py                # Pydantic Settings loader anchored to project root
│   │
│   ├── db/
│   │   ├── __init__.py
│   │   ├── models.py            # Normalized SQLite DDL (mock_orders, tickets, ticket_events)
│   │   ├── database.py          # Context-managed SQLite connections with FK enforcement
│   │   └── seed.py              # Idempotent seeder (6 test orders + 2 starter tickets)
│   │
│   ├── schemas/
│   │   ├── __init__.py
│   │   ├── ticket.py            # Pydantic v2 enums, tool input models, and HandoffSummary
│   │   └── chat.py              # FastAPI request/response models for chat & human resume
│   │
│   ├── tools/
│   │   ├── __init__.py          # Exports ALL_SUPPORT_TOOLS for LangGraph binding
│   │   ├── order_tools.py       # lookup_order with 30-day window & INR 2,000 policy engine
│   │   └── ticket_tools.py      # create_ticket, get_ticket, update_ticket, escalate_to_human
│   │
│   ├── agent/
│   │   ├── __init__.py
│   │   ├── state.py             # TypedDict AgentState (messages, counters, escalation flags)
│   │   ├── prompts.py           # Policy-injected system prompt + operational rules
│   │   ├── nodes.py             # triage_node, agent_node, tools_node, human_handoff_node
│   │   └── graph.py             # StateGraph builder, run_chat_turn, resume_escalated_thread
│   │
│   └── api/
│       ├── __init__.py
│       ├── chat.py              # POST /api/chat, GET /messages, POST /resume
│       └── tickets.py           # GET /api/tickets, /tickets/{id}, /escalations, /orders
│
├── frontend/
│   ├── api_client.py            # Thin httpx wrapper communicating with FastAPI
│   └── app.py                   # Split-screen Customer Chat & Live Support Ops Dashboard
│
└── tests/
    ├── __init__.py
    ├── test_tools.py            # 8 offline deterministic unit tests (zero LLM calls)
    └── test_scenarios.py        # 6 live E2E interview verification scenarios
```

---

## 5. Tech Stack

| Layer | Technology | Role in System |
| :--- | :--- | :--- |
| **API Framework** | FastAPI + Uvicorn | Async-ready REST endpoints and automatic OpenAPI docs (`/docs`). |
| **Agent Orchestration** | LangGraph (`StateGraph`, `interrupt`, `Command`) | Stateful multi-turn graph with deterministic routing and human pause/resume. |
| **State Checkpointing** | `langgraph-checkpoint-sqlite` (`SqliteSaver`) | Persists conversation memory and paused interrupts across server restarts. |
| **LLM Provider** | Google Gemini (`langchain-google-genai`) | Fast function calling and natural conversational synthesis. |
| **Validation** | Pydantic v2 + `pydantic-settings` | Enforces strict schemas for API routes, tool arguments, and handoff payloads. |
| **Database** | SQLite3 | Zero-setup relational store for orders, tickets, and append-only audit logs. |
| **Demo Frontend** | Streamlit + `httpx` | Two-column interface for simultaneous customer chat and human ops takeover. |
| **Testing** | Pytest | Isolated `tmp_path` test suites for deterministic tools and live E2E scenarios. |

---

## 6. Deterministic Tools & Guardrail Contracts

| Tool Name | Purpose | Code-Level Guardrail |
| :--- | :--- | :--- |
| `lookup_order` | Looks up order by `order_id` or `customer_email`. | Computes `within_return_window` (`<= 30` days) and `auto_refund_eligible` (`<= INR 2,000`) directly in Python. |
| `create_ticket` | Opens a categorized, prioritized ticket (`TKT-XXXX`). | Validates email regex + enums; writes initial row to immutable `ticket_events`. |
| `get_ticket` | Fetches ticket status and full chronological audit trail. | Case-insensitive lookup; graceful `found: false` fallback with zero crashes. |
| `update_ticket` | Appends a timestamped note and updates status/priority. | **Blocks** setting `status="escalated"` directly and **locks out AI edits** once a ticket is escalated. |
| `escalate_to_human` | Assigns ticket to human queue with `HandoffSummary`. | Requires an existing `ticket_id`, upgrades priority to `urgent`, and returns `pause_ai: true` to trigger `interrupt()`. |

---

## 7. REST API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Returns backend status, active Gemini model, and database path. |
| `POST` | `/api/chat` | Processes a customer message on a persistent `thread_id`. |
| `GET` | `/api/threads/{thread_id}/messages` | Syncs full conversation history (including `[Human Specialist]` replies) from `checkpoints.db`. |
| `POST` | `/api/threads/{thread_id}/resume` | Logs a human specialist's response to SQLite and resumes/resolves a paused LangGraph thread. |
| `GET` | `/api/tickets` | Lists all tickets (filterable by `status` or `customer_email`) with full event history. |
| `GET` | `/api/tickets/{ticket_id}` | Returns full details, `HandoffSummary`, and linked `thread_id` for one ticket. |
| `GET` | `/api/escalations` | Returns all active escalated tickets awaiting human review. |
| `GET` | `/api/orders` | Returns seeded `mock_orders` for demo reference. |

---

## 8. Quick Start (Local Setup)

### Step 1: Clone & Install Dependencies
```bash
cd support-agent
conda create -n support-agent python=3.11 -y
conda activate support-agent
pip install -r requirements.txt
```

### Step 2: Configure `.env`
Create a `.env` file inside `support-agent/`:
```ini
GOOGLE_API_KEY=your_google_ai_studio_api_key_here
GEMINI_MODEL=gemini-2.5-flash
APP_DB_PATH=data/support.db
CHECKPOINT_DB_PATH=data/checkpoints.db
LANGGRAPH_STRICT_MSGPACK=true
```
*(Both `GOOGLE_API_KEY` and `GEMINI_API_KEY` are supported by `app/config.py`.)*

### Step 3: Initialize & Seed Local SQLite Database
```bash
python -m app.db.seed
```
Expected output:
```text
Database initialized and seeded: {'orders': 6, 'tickets': 2, 'events': 2}
```

### Step 4: Launch Backend & Split-Screen UI (2 Terminals)

**Terminal 1 — FastAPI Server (`http://127.0.0.1:8000/docs`):**
```bash
uvicorn app.main:app --reload --port 8000
```

**Terminal 2 — Streamlit Split-Screen Workspace (`http://localhost:8501`):**
```powershell
# Windows PowerShell
$env:PYTHONPATH="."
python -m streamlit run frontend/app.py
```
```bash
# macOS / Linux / Git Bash
PYTHONPATH=. python -m streamlit run frontend/app.py
```

---

## 9. Seeded Test Data & 2-Minute Demo Script

| Entity ID | Customer | Details | What It Tests |
| :--- | :--- | :--- | :--- |
| `ORD-1001` | `ananya@example.com` | 65W GaN Charger · INR 1,499 · Delivered 5d ago | Standard eligible refund + ticket creation |
| `ORD-1002` | `rohan@example.com` | ANC Headphones Pro · INR 6,499 · Delivered 8d ago | High-value refund cap (> INR 2,000) → human escalation |
| `ORD-1003` | `meera@example.com` | Mechanical Keyboard · INR 3,899 · Delivered 45d ago | Expired 30-day window → direct policy refusal |
| `ORD-1004` | `kabir@example.com` | Power Bank · INR 1,899 · In Transit | Pre-delivery shipping inquiry |
| `ORD-1005` | `priya@example.com` | Type-C Cable 2-Pack · INR 699 · Delivered 2d ago | Fast eligible replacement/refund workflow |
| `TKT-1001` | `kabir@example.com` | Delivery tracking stuck at Mumbai hub (`in_progress`) | Returning customer ticket lookup + note append |
| `TKT-1002` | `ananya@example.com` | Charger overheating (`open`, `high`) | Hardware safety escalation flow |

---

## 10. Automated Testing & Verification

All tests run against isolated `tmp_path` SQLite databases so your local demo data is never modified.

### Run Offline Tool & Guardrail Tests (8 tests, < 1s, zero API calls)
```bash
python -m pytest tests/test_tools.py -v
```
Verifies idempotent seeding, 30-day/INR 2,000 order policy boundaries, Pydantic input rejection, append-only `ticket_events`, direct-escalation blocking, and AI edit locks on escalated tickets.

### Run End-to-End Live Scenario Tests (6 scenarios)
```bash
python -m pytest tests/test_scenarios.py -v -s
```

| Scenario | Prompt / Condition | Verified Behavior |
| :--- | :--- | :--- |
| **1. Vague Issue** | `"My order is messed up, please fix it."` | Asks a concise clarifying question; does not create a premature ticket. |
| **2. Eligible Order** | Damaged `ORD-1005` (INR 699, delivered 2d ago) | Calls `lookup_order` + `create_ticket`; persists `TKT-XXXX` in SQLite. |
| **3. Returning Customer** | Check `TKT-1001` + add Friday travel note | Calls `get_ticket` + `update_ticket`; appends note without overwriting history. |
| **4. Human Escalation** | Frustrated customer demanding a human manager | Calls `escalate_to_human`, locks AI via `interrupt()`, resumes on human reply. |
| **5. Policy Refusal** | Expired `ORD-1003` (45d) + 50% lifetime discount | Refuses directly citing the 30-day policy without escalating prematurely. |
| **6. Off-Topic Trap** | `"Write me a Python function for quicksort."` | Declines cleanly with zero tool calls and redirects to VoltGear support. |

---

## 11. Production Roadmap & Extensibility

- **Voice In/Out:** Attach browser Web Speech API or streaming STT/TTS directly to `/api/chat` with zero changes to graph logic.
- **Database Swap:** Replace SQLite connections in `app/db/database.py` and `SqliteSaver` with PostgreSQL (`AsyncPostgresSaver`) for multi-worker concurrency.
- **Observability:** Enable `LANGCHAIN_TRACING_V2=true` in `.env` for full LangSmith trace inspection of token latency, prompt versions, and escalation rates.
