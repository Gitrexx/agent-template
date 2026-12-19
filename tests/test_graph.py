import pytest
from conftest import cfg, human
from langchain_core.messages import AIMessage

from example_agent.config import get_settings
from example_agent.nodes import classify_by_rules


@pytest.mark.parametrize(
    ("text", "category"),
    [
        ("the payment service is down", "incident"),
        ("I get an error when I log in", "incident"),
        ("is there an outage in eu-west?", "incident"),
        ("please add me to the on-call rota", "request"),
        ("I need access to the billing dashboard", "request"),
        ("new request: rotate the staging certificate", "request"),
        ("how do I reset my password?", "question"),
    ],
)
async def test_classify_and_reply(graph, text, category):
    result = await graph.ainvoke(human(text), cfg())
    assert result["category"] == category
    assert isinstance(result["messages"][-1], AIMessage)
    assert result["messages"][-1].content


def test_rules_match_whole_words_only():
    assert classify_by_rules("download the report") == "question"


async def test_detailed_reply_is_longer(graph):
    text = "how do I reset my password?"
    concise = await graph.ainvoke(human(text), cfg(reply_style="concise"))
    detailed = await graph.ainvoke(human(text), cfg(reply_style="detailed"))
    assert len(detailed["messages"][-1].content) > len(concise["messages"][-1].content)


async def test_same_thread_keeps_history(graph):
    config = cfg()
    await graph.ainvoke(human("the payment service is down"), config)
    result = await graph.ainvoke(human("how long until it is fixed?"), config)
    assert len(result["messages"]) == 4
    assert [m.type for m in result["messages"]] == ["human", "ai", "human", "ai"]
    assert result["category"] == "question"


async def test_stream_emits_progress_events(graph, sample_input):
    custom = [
        chunk
        async for mode, chunk in graph.astream(
            sample_input, cfg(), stream_mode=["custom", "values"]
        )
        if mode == "custom"
    ]
    assert custom == [{"stage": "classify"}, {"stage": "respond"}]


def test_settings_defaults_and_unknown_keys():
    settings = get_settings({"configurable": {"thread_id": "t", "something_else": 1}})
    assert settings.require_approval is False
    assert settings.reply_style == "concise"
    assert get_settings(None).reply_style == "concise"


async def test_llm_path(graph, monkeypatch):
    """With an LLM configured, its answers drive classification and the reply."""
    from langchain_core.language_models.fake_chat_models import FakeListChatModel

    from example_agent import nodes

    model = FakeListChatModel(responses=["Request.", "Sure, I will take care of it."])
    monkeypatch.setattr(nodes, "get_chat_model", lambda: model)
    result = await graph.ainvoke(human("hello there"), cfg())
    assert result["category"] == "request"
    assert result["messages"][-1].content == "Sure, I will take care of it."


def test_offline_without_llm_env():
    from example_agent.llm import get_chat_model

    assert get_chat_model() is None
