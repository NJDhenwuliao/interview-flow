"""One bounded activation per node; human waiting uses LangGraph interrupt."""
from typing import TypedDict

from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt


class InterviewState(TypedDict):
    session_id: str
    activation: int
    terminal: bool


def build_graph(runtime, saver):
    def advance(state):
        snapshot = runtime.read()
        s = snapshot["session"]
        waiting = (s["status"] == "awaiting_confirmation" or
                   (s["status"] == "waiting_user" and snapshot["current_item"]["status"] == "waiting"))
        if waiting:
            # The resume payload is only a wake-up token. Domain commands are read
            # again from SQL; graph state and arbitrary caller data are never trusted.
            interrupt({"session_id": state["session_id"], "awaiting": s["status"]})
            snapshot = runtime.read()
        terminal = runtime.advance(snapshot)
        return {"session_id": state["session_id"], "activation": state.get("activation", 0)+1,
                "terminal": terminal}

    graph = StateGraph(InterviewState)
    graph.add_node("advance", advance)
    graph.add_edge(START, "advance")
    graph.add_conditional_edges("advance", lambda s: END if s["terminal"] else "advance")
    # Persist after each activation before relinquishing the SQL execution lease.
    return graph.compile(checkpointer=saver, interrupt_after=["advance"])
