import streamlit as st

def render_patient_selector(patients: list[dict]) -> dict | None:
    st.sidebar.header("🦷 Clinic workspace")
    if not patients:
        st.sidebar.info("No patients are registered yet.")
        return None
    selected = st.sidebar.selectbox(
        "Chat as patient",
        options=patients,
        format_func=lambda p: f"{p.get('id')} — {p.get('full_name', 'Unknown patient')}",
        key="selected_chat_patient",
    )
    st.sidebar.caption("The assistant conversation is scoped to this patient.")
    return selected
