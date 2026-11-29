# Dental Clinic AI — role-isolated LangGraph architecture

## Roles and identity

- Exactly one `admin` account is provisioned by `backend/scripts/seed_admin.py` from `ADMIN_EMAIL`, `ADMIN_PASSWORD`, and `ADMIN_FULL_NAME` in `.env`.
- Running the seed script again updates that same admin's email, password hash, and display name. It refuses to silently create a second admin or repurpose a non-admin account.
- Public registration accepts only `patient` and `doctor`. Dentist self-registration creates `approval_status=pending` and `active=false`; login is blocked until the admin approves.
- Admin can create an approved dentist account, approve/reject pending accounts, and update the single admin's own credentials after verifying the current password.

## LangGraph nodes and edges

The project uses the LangGraph Graph API (`StateGraph`) to build a ReAct-style agent graph per authenticated role:

```mermaid
graph TD
    START([START]) --> AGENT[agent node: system prompt + LLM.bind_tools]
    AGENT -->|tools_condition: tool_calls| TOOLS[role-scoped ToolNode]
    TOOLS --> AGENT
    AGENT -->|tools_condition: no tool calls| END([END])
```

- **Admin graph:** clinic overview, dentist listing and approval/rejection, appointment summary, recent audit activity.
- **Doctor graph:** only the authenticated dentist's appointments, schedule, authorized patient history, own availability.
- **Patient graph:** only the authenticated patient's profile, reports, dentist search, slots and own appointments.

`backend/agent/graph.py` chooses tools from the verified backend `AuthUser.role`; the role is never accepted from the chat payload. Each request's identity is derived from the signed bearer token. The LLM cannot grant itself tools or change its identity.

## Memory isolation

Every authenticated conversation uses all of the following scope keys:

- SQL conversation rows: `(user_id, role, thread_id)` ownership checks.
- LangGraph PostgreSQL checkpointer: `thread_id = "{role}-{user_id}-{conversation_uuid}"`.
- Semantic memory: `AgentSemanticMemory.user_id` and `.role`; embeddings are searched only within that account and role.
- Episodic memory: `AgentEpisode.user_id` and `.role`; patient-owned events are further constrained by `patient_id` where applicable.

Admin, doctor, and patient histories are not merged. Different users with the same role also have separate memory. Retrieved memory is labeled untrusted historical context and never supplies authorization or current clinic state. Current facts must be re-read from tools.

## Verify memory and graph

1. Start FastAPI and check `/health` for `checkpoint_storage=configured`.
2. Log in as each role and create a new chat; verify distinct thread IDs with role and user prefixes in checkpoint configuration.
3. Ask each role a fact-specific question, then ask a follow-up referring to the earlier turn. The correct account should retrieve relevant semantic context; another account must not.
4. Execute a tool successfully and verify an `agent_episodes` row exists for that `user_id`, `role`, and `thread_id`.
5. Delete a conversation and verify its checkpoint, semantic memories and episodic memories for that thread are deleted.
6. Run the automated tests. A successful static test does not prove the live Groq model or embedding download/API availability; those require configured network access and valid credentials.

## Database migration

New installations get the columns from SQLAlchemy metadata. Existing PostgreSQL databases also receive additive startup compatibility changes for `auth_users.display_name` and `dentists.approval_status`. The equivalent SQL is in `backend/migrations/003_admin_and_dentist_approval.sql`.
