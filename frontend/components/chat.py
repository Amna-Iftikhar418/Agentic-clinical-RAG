import streamlit as st

from components.execution_panel import render_execution_panel
from components.notifications import show_error, show_success
from services.api_client import delete, get, post, upload_file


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

    if user.get("role") == "patient":
        with st.expander("📄 Upload dental report", expanded=False):
            st.caption("Upload a report here. After upload, ask the assistant to analyze it and suggest the best-matching dentist. This is preliminary routing, not diagnosis.")
            uploaded = st.file_uploader(
                "Report file (PDF, TXT, PNG, JPG; max 10 MB)",
                type=["pdf", "txt", "png", "jpg", "jpeg"],
                key=f"chat_report_upload_{thread}",
            )
            upload_cols = st.columns([1, 1])
            if upload_cols[0].button("Upload report", disabled=uploaded is None, use_container_width=True, key=f"upload_report_{thread}"):
                try:
                    result = upload_file("/reports", uploaded)
                    extraction = "successful" if result.get("text_extracted") else "not available"
                    st.session_state["latest_uploaded_report"] = result
                    show_success(f"Uploaded {result.get('filename', 'report')}. Text extraction: {extraction}.")
                    st.caption("Ask: 'Analyze my latest report and suggest the most suitable dentist.'")
                except Exception as exc:
                    show_error(str(exc))
            if upload_cols[1].button("Analyze latest report", use_container_width=True, key=f"analyze_report_{thread}"):
                st.session_state["pending_chat_prompt"] = (
                    "Analyze my latest uploaded dental report. Identify the key dental concerns from the report text, "
                    "explain why they matter in plain language, and recommend the most suitable dentist(s) from this clinic. "
                    "For each recommendation, explain the match clearly and mention uncertainty/need for dentist review. "
                    "Ask if I want to book an appointment after I choose a dentist and give a date/time."
                )
                st.rerun()

            try:
                reports = get("/reports")
                if reports:
                    latest = reports[0]
                    st.caption(f"Latest report: {latest.get('filename')} (text extracted: {'Yes' if latest.get('text_extracted') else 'No'})")
                else:
                    st.caption("No reports uploaded yet.")
            except Exception as exc:
                show_error(str(exc))

    for item in st.session_state.get("chat_messages", []):
        with st.chat_message(item.get("role", "assistant")):
            st.markdown(item.get("content", ""))

    prompt = st.chat_input("Ask your clinic assistant...")
    pending_prompt = st.session_state.pop("pending_chat_prompt", None)
    if pending_prompt and not prompt:
        prompt = pending_prompt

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
                    if pending_prompt:
                        st.rerun()
                except Exception as exc:
                    show_error(str(exc))
