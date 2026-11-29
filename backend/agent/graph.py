"""Role-isolated LangGraph agents built with the LangGraph Graph API."""
from langchain_core.messages import SystemMessage
from langchain_groq import ChatGroq
from langgraph.graph import END, MessagesState, START, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from backend.agent.prompts import build_system_prompt
from backend.agent.tools import build_admin_tools, build_doctor_tools, build_tools
from backend.config.settings import settings


def get_agent(patient_id=None, checkpointer=None, role="patient", dentist_id=None, memory_context=""):
    if role not in {"admin", "doctor", "patient"}:
        raise ValueError(f"Unsupported agent role: {role}")

    llm = ChatGroq(api_key=settings.groq_api_key, model=settings.groq_model, temperature=0)
    if role == "admin":
        tools = build_admin_tools()
    elif role == "doctor":
        if not dentist_id:
            raise ValueError("Doctor agent requires authenticated dentist_id")
        tools = build_doctor_tools(dentist_id)
    else:
        if not patient_id:
            raise ValueError("Patient agent requires authenticated patient_id")
        tools = build_tools(patient_id)

    llm_with_tools = llm.bind_tools(tools)
    system_message = SystemMessage(content=build_system_prompt(role=role, memory_context=memory_context))

    def call_model(state: MessagesState):
        response = llm_with_tools.invoke([system_message, *state["messages"]])
        return {"messages": [response]}

    graph = StateGraph(MessagesState)
    graph.add_node("agent", call_model)
    graph.add_node("tools", ToolNode(tools))
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", tools_condition)
    graph.add_edge("tools", "agent")
    return graph.compile(checkpointer=checkpointer)
