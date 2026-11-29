"""Role-isolated LangGraph agents. create_agent builds a ReAct graph with model/tool routing."""
from langchain_groq import ChatGroq
from langchain.agents import create_agent
from backend.config.settings import settings
from backend.agent.prompts import build_system_prompt
from backend.agent.tools import build_tools, build_doctor_tools, build_admin_tools

def get_agent(patient_id=None, checkpointer=None, role="patient", dentist_id=None, memory_context=""):
    if role not in {"admin", "doctor", "patient"}:
        raise ValueError(f"Unsupported agent role: {role}")
    llm = ChatGroq(api_key=settings.groq_api_key, model=settings.groq_model, temperature=0)
    if role == "admin":
        tools = build_admin_tools()
    elif role == "doctor":
        if not dentist_id: raise ValueError("Doctor agent requires authenticated dentist_id")
        tools = build_doctor_tools(dentist_id)
    else:
        if not patient_id: raise ValueError("Patient agent requires authenticated patient_id")
        tools = build_tools(patient_id)
    return create_agent(model=llm, tools=tools, system_prompt=build_system_prompt(role=role, memory_context=memory_context), checkpointer=checkpointer)
