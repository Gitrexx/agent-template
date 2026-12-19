from conftest import cfg, human
from langchain_core.messages import AIMessage
from langgraph.types import Command

from example_agent.nodes import REFUSAL

TEXT = "the payment service is down"


def interrupt_values(graph, config):
    state = graph.get_state(config)
    return [i.value for task in state.tasks for i in task.interrupts]


async def test_stops_at_approve(graph):
    config = cfg(require_approval=True)
    await graph.ainvoke(human(TEXT), config)

    state = graph.get_state(config)
    assert state.next == ("approve",)
    assert interrupt_values(graph, config) == [{"category": "incident", "question": "Send reply?"}]
    assert len(state.values["messages"]) == 1  # no reply yet


async def test_resume_approved_sends_reply(graph):
    config = cfg(require_approval=True)
    await graph.ainvoke(human(TEXT), config)
    result = await graph.ainvoke(Command(resume={"approved": True}), config)

    assert result["approved"] is True
    reply = result["messages"][-1]
    assert isinstance(reply, AIMessage)
    assert reply.content != REFUSAL
    assert graph.get_state(config).next == ()


async def test_resume_rejected_appends_refusal(graph):
    config = cfg(require_approval=True)  # fresh thread
    await graph.ainvoke(human(TEXT), config)
    result = await graph.ainvoke(Command(resume={"approved": False}), config)

    assert result["approved"] is False
    assert result["messages"][-1].content == REFUSAL


async def test_invalid_resume_value_fails_closed(graph):
    config = cfg(require_approval=True)
    await graph.ainvoke(human(TEXT), config)
    result = await graph.ainvoke(Command(resume={"approved": "yes"}), config)
    assert result["messages"][-1].content == REFUSAL


async def test_refusal_does_not_leak_into_next_turn(graph):
    config = cfg(require_approval=True)
    await graph.ainvoke(human(TEXT), config)
    await graph.ainvoke(Command(resume={"approved": False}), config)

    # Next turn on the same thread, without approval: a normal reply is sent.
    no_approval = {"configurable": {**config["configurable"], "require_approval": False}}
    result = await graph.ainvoke(human("any update?"), no_approval)
    assert result["messages"][-1].content != REFUSAL
    assert len(result["messages"]) == 4
