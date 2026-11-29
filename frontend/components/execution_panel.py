import streamlit as st

def render_execution_panel(tool_events: list[dict] | None) -> None:
    if not tool_events:
        return
    with st.expander("⚙️ Agent execution details", expanded=True):
        for index, event in enumerate(tool_events, start=1):
            st.markdown(f"**{index}. {event.get('tool', 'Tool')}**")
            if event.get("status"):
                st.caption(f"Status: {event['status']}")
            if event.get("arguments"):
                st.caption("Arguments")
                st.json(event["arguments"])
            if event.get("result") is not None:
                st.caption("Result")
                st.write(event["result"])
            if index < len(tool_events):
                st.divider()
