"""Inspect the three role-isolated LangGraph agents and optionally call the LLM.

Run graph-only: python -m backend.scripts.verify_agent_graphs
Run live Groq smoke test: python -m backend.scripts.verify_agent_graphs --live-llm
"""
import argparse
from backend.agent.graph import get_agent


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live-llm", action="store_true", help="Send a short live prompt to the configured Groq model for each role.")
    args = parser.parse_args()
    roles = {"admin": {}, "doctor": {"dentist_id": 1}, "patient": {"patient_id": 1}}
    for role, identity in roles.items():
        agent = get_agent(role=role, **identity)
        graph = agent.get_graph()
        print(f"\\n[{role.upper()}] nodes={list(graph.nodes.keys())}")
        print(f"[{role.upper()}] edges={[(edge.source, edge.target) for edge in graph.edges]}")
        if args.live_llm:
            result = agent.invoke({"messages": [{"role": "user", "content": "Reply with exactly: OK. Do not call any tools."}]})
            final = result.get("messages", [])[-1]
            print(f"[{role.upper()}] live_llm_reply={getattr(final, 'content', final)}")
    print("\\nGraph construction completed for all three roles.")

if __name__ == "__main__":
    main()
