"""Authenticated, role-scoped chat, conversation management and semantic memory."""
import logging
import threading
import uuid

from fastapi import APIRouter, HTTPException, Request, Query, Header
from sqlalchemy import select, desc
from sqlalchemy.exc import IntegrityError

from backend.config.database import SessionLocal
from backend.models.agent_conversation import AgentConversation
from backend.memory.semantic_memory import delete_thread_memories
from backend.routes.auth import current_user, bearer_token
from backend.schemas.agent import ChatRequest, ChatResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/chat", tags=["AI Agent"])

_thread_locks: dict[str, threading.Lock] = {}
_thread_locks_guard = threading.Lock()


def _acquire_thread_lock(thread_id: str) -> threading.Lock:
    with _thread_locks_guard:
        lock = _thread_locks.setdefault(thread_id, threading.Lock())
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "Another message is being processed for this conversation. Please wait for it to finish.")
    return lock


def _release_thread_lock(thread_id: str, lock: threading.Lock) -> None:
    try:
        lock.release()
    finally:
        with _thread_locks_guard:
            current = _thread_locks.get(thread_id)
            if current is lock and not lock.locked():
                _thread_locks.pop(thread_id, None)




def _message_text(content) -> str:
    """Normalize LangChain/provider message content into plain text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                text = block.get("text")
                if isinstance(text, str):
                    parts.append(text)
                elif block.get("type") == "text" and "content" in block and isinstance(block["content"], str):
                    parts.append(block["content"])
            else:
                text = getattr(block, "text", None)
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts).strip()
    if content is None:
        return ""
    return str(content)


def _ground_operation_claims(answer: str, messages: list) -> str:
    """Prevent the assistant from claiming a write succeeded without tool proof."""
    import json
    import re

    operations = {
        "book_my_appointment": ("booking", re.compile(r"\b(booked successfully|has been booked|appointment is confirmed|booking is confirmed)\b", re.I)),
        "cancel_my_appointment": ("cancellation", re.compile(r"\b(cancelled successfully|canceled successfully|appointment has been cancelled|appointment has been canceled)\b", re.I)),
        "reschedule_my_appointment": ("rescheduling", re.compile(r"\b(rescheduled successfully|appointment has been rescheduled|new appointment time is confirmed)\b", re.I)),
        "approve_dentist": ("dentist approval", re.compile(r"\b(dentist (?:has been )?approved|approval (?:was )?successful)\b", re.I)),
        "reject_dentist": ("dentist rejection", re.compile(r"\b(dentist (?:has been )?rejected|registration (?:was )?rejected)\b", re.I)),
    }
    outcomes = {}
    for message in messages:
        if getattr(message, "type", None) != "tool":
            continue
        name = getattr(message, "name", "")
        if name not in operations:
            continue
        content = _message_text(message.content)
        try:
            payload = json.loads(content) if content else {}
        except (TypeError, ValueError):
            payload = {}
        outcomes[name] = payload if isinstance(payload, dict) else {}

    for tool_name, (label, claim_pattern) in operations.items():
        if not claim_pattern.search(answer or ""):
            continue
        result = outcomes.get(tool_name)
        if not result or result.get("success") is not True:
            if result and result.get("error"):
                return f"I couldn't complete the {label}. The clinic system returned: {result['error']}"
            return f"I can't confirm that the {label} succeeded because the clinic system did not return a successful {label} result. Please check the appointment status before trying again."
    return answer

def _identity(user):
    if user.role == "admin":
        return {"role": "admin", "patient_id": None, "dentist_id": None}
    if user.role == "patient":
        return {"role": "patient", "patient_id": user.patient_id, "dentist_id": None}
    if user.role == "doctor":
        return {"role": "doctor", "patient_id": None, "dentist_id": user.dentist_id}
    raise HTTPException(status_code=403, detail="This account role cannot use the clinic assistant.")


def _new_conversation(db, user):
    memory = AgentConversation(
        thread_id=str(uuid.uuid4()),
        user_id=user.id,
        role=user.role,
        messages=[],
    )
    db.add(memory)
    db.commit()
    db.refresh(memory)
    return memory


@router.get("/session")
def get_session(authorization: str | None = Header(None)):
    with SessionLocal() as db:
        user = current_user(bearer_token(authorization), db)
        memory = db.scalar(
            select(AgentConversation)
            .where(AgentConversation.user_id == user.id, AgentConversation.role == user.role)
            .order_by(desc(AgentConversation.updated_at), desc(AgentConversation.id))
            .limit(1)
        )
        if memory is None:
            memory = _new_conversation(db, user)
        return {
            "thread_id": memory.thread_id,
            "role": memory.role,
            "messages": memory.messages or [],
        }


@router.get("/session/{thread_id}")
def get_conversation(thread_id: str, authorization: str | None = Header(None)):
    with SessionLocal() as db:
        user = current_user(bearer_token(authorization), db)
        memory = db.scalar(select(AgentConversation).where(AgentConversation.thread_id == thread_id, AgentConversation.user_id == user.id, AgentConversation.role == user.role))
        if memory is None:
            raise HTTPException(404, "Conversation not found.")
        return {"thread_id": memory.thread_id, "role": memory.role, "messages": memory.messages or []}


@router.post("/session")
def create_session(authorization: str | None = Header(None)):
    with SessionLocal() as db:
        user = current_user(bearer_token(authorization), db)
        memory = _new_conversation(db, user)
        return {"thread_id": memory.thread_id, "role": memory.role, "messages": []}


@router.get("/sessions")
def list_sessions(authorization: str | None = Header(None)):
    with SessionLocal() as db:
        user = current_user(bearer_token(authorization), db)
        rows = db.scalars(
            select(AgentConversation)
            .where(AgentConversation.user_id == user.id, AgentConversation.role == user.role)
            .order_by(desc(AgentConversation.updated_at), desc(AgentConversation.id))
        ).all()
        return [{
            "thread_id": row.thread_id,
            "role": row.role,
            "updated_at": row.updated_at,
            "preview": (row.messages or [{}])[-1].get("content", "")[:100] if row.messages else "New conversation",
        } for row in rows]


@router.delete("/session")
def delete_session(
    request: Request,
    thread_id: str = Query(min_length=16, max_length=64),
    authorization: str | None = Header(None),
):
    checkpointer = getattr(request.app.state, "checkpointer", None)
    lock = _acquire_thread_lock(thread_id)
    try:
        with SessionLocal() as db:
            user = current_user(bearer_token(authorization), db)
            identity = _identity(user)
            user_id, role = user.id, user.role
            memory = db.scalar(select(AgentConversation).where(
                AgentConversation.thread_id == thread_id,
                AgentConversation.user_id == user_id,
                AgentConversation.role == role,
            ))
            if memory is None:
                raise HTTPException(404, "Conversation not found.")
            if checkpointer is None:
                raise HTTPException(503, "Conversation storage is unavailable; try again later.")

            db.delete(memory)
            delete_thread_memories(db, user_id=user_id, role=role, thread_id=thread_id)
            from backend.models.agent_episode import AgentEpisode
            db.query(AgentEpisode).filter(
                AgentEpisode.user_id == user_id,
                AgentEpisode.role == role,
                AgentEpisode.thread_id == thread_id,
            ).delete(synchronize_session=False)
            db.commit()

        checkpoint_thread_id = f"{identity['role']}-{user_id}-{thread_id}"
        try:
            checkpointer.delete_thread(checkpoint_thread_id)
        except Exception:
            logger.exception("Checkpoint cleanup failed after conversation delete for %s", thread_id)
            # DB state is authoritative for deleted conversations; checkpoint cleanup can be retried later.
        return {"success": True, "deleted_thread_id": thread_id}
    finally:
        _release_thread_lock(thread_id, lock)


@router.post("", response_model=ChatResponse)
def chat(data: ChatRequest, request: Request, authorization: str | None = Header(None)):
    lock = _acquire_thread_lock(data.thread_id)
    try:
        with SessionLocal() as db:
            user = current_user(bearer_token(authorization), db)
            identity = _identity(user)
            user_id = user.id
            memory = db.scalar(select(AgentConversation).where(
                AgentConversation.thread_id == data.thread_id,
                AgentConversation.user_id == user_id,
                AgentConversation.role == user.role,
            ))
            if memory is None:
                raise HTTPException(404, "Conversation not found. Start a new conversation.")
            prior_messages = list(memory.messages or [])[-30:]

        checkpointer = getattr(request.app.state, "checkpointer", None)
        pool = getattr(request.app.state, "checkpoint_pool", None)
        if checkpointer is None or pool is None:
            raise HTTPException(503, "Chat memory storage is temporarily unavailable. Please try again shortly.")

        try:
            from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
            from backend.agent.graph import get_agent

            config = {
                "configurable": {"thread_id": f"{identity['role']}-{user_id}-{data.thread_id}"},
                "recursion_limit": 25,
            }
            try:
                checkpoint = checkpointer.get_tuple(config)
            except Exception:
                logger.warning("Checkpoint read failed; refreshing pooled connections and retrying once.", exc_info=True)
                pool.check()
                checkpoint = checkpointer.get_tuple(config)

            # A checkpointed agent returns the complete thread state. Keep IDs of
            # prior messages so episodic memory records only tool calls from this turn.
            previous_message_ids = set()
            if checkpoint is not None:
                try:
                    previous_messages = checkpoint.checkpoint.get("channel_values", {}).get("messages", [])
                    previous_message_ids = {
                        getattr(message, "id", None) for message in previous_messages
                        if getattr(message, "id", None)
                    }
                except Exception:
                    logger.warning("Could not inspect previous checkpoint messages; episodic deduplication is best-effort.")

            memory_context_parts = []
            try:
                from backend.memory.semantic_memory import recall
                with SessionLocal() as db:
                    semantic_context = recall(
                        db, user_id=user_id, role=identity["role"],
                        query=data.message, limit=4,
                    )
                if semantic_context:
                    memory_context_parts.append(
                        "RELEVANT SEMANTIC MEMORY (historical user-provided context):\n"
                        + "\n".join(f"- {item}" for item in semantic_context)
                    )
            except Exception:
                logger.exception("Semantic memory recall failed; continuing without retrieved memories.")

            try:
                from backend.memory.episodic_memory import format_episode_context, recent_episodes
                with SessionLocal() as db:
                    allowed_patient_ids = None
                    if identity["role"] == "doctor" and identity.get("dentist_id"):
                        from sqlalchemy import select as _select
                        from backend.models.appointment import Appointment
                        rows = db.scalars(_select(Appointment.patient_id).where(Appointment.dentist_id == identity["dentist_id"]).distinct()).all()
                        allowed_patient_ids = {int(pid) for pid in rows if pid is not None}
                    elif identity["role"] == "admin":
                        # Admins have clinic-wide access, but avoid dumping unrelated patient-specific
                        # episode details into prompt context. Keep only non-patient-scoped episodes.
                        allowed_patient_ids = set()
                    episodes = recent_episodes(
                        db,
                        user_id=user_id,
                        role=identity["role"],
                        patient_id=identity["patient_id"],
                        allowed_patient_ids=allowed_patient_ids,
                        query=data.message,
                        limit=5,
                    )
                    episode_context = format_episode_context(episodes)
                if episode_context:
                    memory_context_parts.append(episode_context)
            except Exception:
                logger.exception("Episodic memory recall failed; continuing without retrieved episodes.")

            # Keep retrieved memory in the agent's system context. The user's actual
            # message remains an unmodified HumanMessage, avoiding memory/user prompt mixing.
            memory_context = "\n\n".join(memory_context_parts)
            agent = get_agent(
                patient_id=identity["patient_id"],
                dentist_id=identity["dentist_id"],
                role=identity["role"],
                checkpointer=checkpointer,
                memory_context=memory_context,
            )

            messages = []
            if checkpoint is None:
                for item in prior_messages:
                    if item.get("role") == "user":
                        messages.append(HumanMessage(content=item.get("content", "")))
                    elif item.get("role") == "assistant":
                        messages.append(AIMessage(content=item.get("content", "")))
                if prior_messages:
                    memory_context_parts.append(
                        "SYSTEM NOTICE: Durable checkpoint state was unavailable; conversation was rebuilt from recent saved transcript and may be missing older tool-call details."
                    )
                    memory_context = "\n\n".join(memory_context_parts)
                    agent = get_agent(
                        patient_id=identity["patient_id"],
                        dentist_id=identity["dentist_id"],
                        role=identity["role"],
                        checkpointer=checkpointer,
                        memory_context=memory_context,
                    )
            messages.append(HumanMessage(content=data.message))
            result = agent.invoke({"messages": messages}, config=config)
            result_messages = result.get("messages", [])
            current_turn_messages = [
                item for item in result_messages
                if not getattr(item, "id", None) or getattr(item, "id", None) not in previous_message_ids
            ]
            reply = next((
                item for item in reversed(result_messages)
                if isinstance(item, AIMessage) and _message_text(item.content).strip() and not getattr(item, "tool_calls", None)
            ), None)
            if reply is None:
                raise RuntimeError("The agent completed without returning a final response.")
            answer = _message_text(reply.content)
            answer = _ground_operation_claims(answer, current_turn_messages)
            tool_arguments = {}
            for message in current_turn_messages:
                if getattr(message, "type", None) == "ai":
                    for call in (getattr(message, "tool_calls", None) or []):
                        tool_arguments[call.get("id")] = call.get("args", {}) or {}
            events = []
            for item in current_turn_messages[-15:]:
                if isinstance(item, ToolMessage):
                    try:
                        import json
                        content = _message_text(item.content)
                        parsed_result = json.loads(content) if content else item.content
                    except (TypeError, ValueError):
                        parsed_result = _message_text(item.content)
                    success = not (isinstance(parsed_result, dict) and (parsed_result.get("success") is False or "error" in parsed_result))
                    events.append({"tool": item.name, "arguments": tool_arguments.get(getattr(item, "tool_call_id", None), {}), "status": "success" if success else "failed", "result": parsed_result})

            # Persist transcript and both memory types in one transaction after
            # re-checking ownership. This prevents an in-flight chat from recreating
            # memories after a conversation has been deleted.
            with SessionLocal() as db:
                saved = db.scalar(select(AgentConversation).where(
                    AgentConversation.thread_id == data.thread_id,
                    AgentConversation.user_id == user_id,
                    AgentConversation.role == identity["role"],
                ))
                if saved is None:
                    try:
                        checkpointer.delete_thread(config["configurable"]["thread_id"])
                    except Exception:
                        logger.exception("Could not clean up checkpoint recreated by a deleted in-flight conversation.")
                    raise HTTPException(404, "Conversation was deleted while this message was processing.")

                saved.messages = (
                    (saved.messages or [])
                    + [{"role": "user", "content": data.message}, {"role": "assistant", "content": answer}]
                )[-100:]

                try:
                    from backend.memory.episodic_memory import record_tool_episodes
                    with db.begin_nested():
                        record_tool_episodes(
                            db,
                            user_id=user_id,
                            role=identity["role"],
                            patient_id=identity["patient_id"],
                            thread_id=data.thread_id,
                            user_request=data.message,
                            result_messages=current_turn_messages,
                        )
                except Exception:
                    logger.exception("Episodic memory save failed; chat response remains successful.")

                # Store only user-originated text. Assistant-generated claims are
                # deliberately excluded so hallucinations cannot become user facts.
                try:
                    from backend.memory.semantic_memory import remember
                    with db.begin_nested():
                        remember(
                            db,
                            user_id=user_id,
                            role=identity["role"],
                            thread_id=data.thread_id,
                            text=f"User stated/requested: {data.message}",
                        )
                except Exception:
                    logger.exception("Semantic memory save failed; chat response remains successful.")

                db.commit()

            return ChatResponse(reply=answer, tool_events=events)

        except HTTPException:
            raise
        except Exception:
            logger.exception("Role agent failed for user_id=%s role=%s", user_id, identity["role"])
            raise HTTPException(
                status_code=500,
                detail="The AI assistant encountered a temporary error. Please try again. If it continues, contact the administrator.",
            )
    finally:
        _release_thread_lock(data.thread_id, lock)
