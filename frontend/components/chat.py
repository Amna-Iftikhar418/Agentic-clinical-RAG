import streamlit as st
from services.api_client import get, post, delete
from components.notifications import show_error, show_success
from components.execution_panel import render_execution_panel


def render_chat(user):
    top1, top2 = st.columns([1, 1])
    if top1.button("＋ New conversation", use_container_width=True):
        try:
            session = post("/chat/session", {})
            st.session_state.active_chat_key = None
            st.session_state.chat_messages = []
            st.session_state.current_thread_id = session["thread_id"]
            st.rerun()
        except Exception as exc:
            show_error(str(exc))
    if top2.button("🗑️ Delete conversation", use_container_width=True):
        thread = st.session_state.get("current_thread_id")
        if not thread:
            try:
                thread = get("/chat/session")["thread_id"]
            except Exception as exc:
                show_error(str(exc))
                return
        try:
            delete("/chat/session", params={"thread_id": thread})
            st.session_state.pop("active_chat_key", None)
            st.session_state.pop("current_thread_id", None)
            st.session_state.chat_messages = []
            show_success("Conversation and its thread-specific semantic memories were deleted.")
            st.rerun()
        except Exception as exc:
            show_error(str(exc))

    try:
        sessions = get("/chat/sessions")
        if sessions:
            labels = {row["thread_id"]: f"{row['preview'][:55]} — {str(row['updated_at'])[:16]}" for row in sessions}
            current = st.session_state.get("current_thread_id") or sessions[0]["thread_id"]
            selected = st.selectbox("Conversation history", options=list(labels.keys()), format_func=lambda value: labels.get(value, value), index=list(labels.keys()).index(current) if current in labels else 0, key=f"history_select_{user['id']}")
            if selected != st.session_state.get("current_thread_id"):
                st.session_state.current_thread_id = selected
                st.session_state.active_chat_key = None
                st.rerun()
        if st.session_state.get("current_thread_id"):
            thread = st.session_state.current_thread_id
            session = get(f"/chat/session/{thread}")
        else:
            session = get("/chat/session")
            thread = session["thread_id"]
        key = f"chat:{user['id']}:{thread}"
        if st.session_state.get("active_chat_key") != key:
            st.session_state.active_chat_key = key
            st.session_state.current_thread_id = thread
            st.session_state.chat_messages = session.get("messages", [])
    except Exception as exc:
        show_error(f"Could not load saved conversation: {exc}")
        return

    for item in st.session_state.get("chat_messages", []):
        with st.chat_message(item.get("role", "assistant")):
            st.markdown(item.get("content", ""))

    prompt = st.chat_input("Ask your clinic assistant...")
    if prompt:
        with st.chat_message("user"):
            st.markdown(prompt)
        with st.chat_message("assistant"):
            with st.spinner("Working on your request..."):
                try:
                    result = post("/chat", {"message": prompt, "thread_id": thread})
                    st.markdown(result["reply"])
                    render_execution_panel(result.get("tool_events", []))
                    st.session_state.chat_messages.extend([
                        {"role": "user", "content": prompt},
                        {"role": "assistant", "content": result["reply"]},
                    ])
                except Exception as exc:
                    show_error(str(exc))
