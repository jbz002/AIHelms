"""超期 LLM 日志摘要提取测试（纯函数，不依赖数据库）。"""

from tasks.llm_log_tasks import (
    _extract_assistant_text,
    _extract_user_messages,
    _summary_values,
)


def test_extract_user_messages_openai_and_dedupe():
    messages = [
        {"role": "system", "content": "你是助手"},
        {"role": "user", "content": "帮我改代码"},
        {"role": "assistant", "content": "好的"},
        {"role": "user", "content": "帮我改代码"},
        {"role": "user", "content": "再加一个测试"},
    ]

    assert _extract_user_messages(messages) == ["帮我改代码", "再加一个测试"]


def test_extract_user_messages_anthropic_blocks_skip_tool_result():
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "第一句原话"},
                {"type": "image", "source": {}},
            ],
        },
        {
            "role": "user",
            "content": [
                {"type": "tool_result", "content": "工具返回，不算用户原话"},
                {"type": "text", "text": "第二句原话"},
            ],
        },
        {"role": "assistant", "content": [{"type": "text", "text": "收到"}]},
    ]

    assert _extract_user_messages(messages) == ["第一句原话", "第二句原话"]


def test_extract_user_messages_responses_input_shape():
    messages = {
        "input": [
            {"role": "user", "content": [{"type": "input_text", "text": "问题 A"}]},
            {"role": "assistant", "content": "回答"},
        ]
    }

    assert _extract_user_messages(messages) == ["问题 A"]


def test_extract_assistant_text_openai_chat():
    response = {"choices": [{"message": {"role": "assistant", "content": "最终回答"}}]}

    assert _extract_assistant_text(response) == "最终回答"


def test_extract_assistant_text_anthropic_and_responses():
    anthropic = {"content": [{"type": "text", "text": "Anthropic 回答"}]}
    responses = {
        "output": [
            {"type": "message", "content": [{"type": "output_text", "text": "回答 B"}]}
        ]
    }

    assert _extract_assistant_text(anthropic) == "Anthropic 回答"
    assert _extract_assistant_text(responses) == "回答 B"


def test_extract_assistant_text_ignores_empty_payload():
    assert _extract_assistant_text({}) is None
    assert _extract_assistant_text("{}") is None


def test_summary_values_use_last_request_and_first_started_at():
    rows = [
        (1, "req-1", 7, 9, "m1", "g1", "p1", "2026-01-01T00:00:00Z", None, [], None),
        (2, "req-2", 7, 9, "m2", "g2", "p2", "2026-01-02T00:00:00Z", None, [], None),
    ]

    values = _summary_values(rows[0], rows[-1], "sess-1", ["原话"], "最终输出", 2)

    assert values is not None
    assert values["last_request_id"] == "req-2"
    assert values["model_group"] == "g2"
    assert values["started_at"] == "2026-01-01T00:00:00Z"
    assert values["ended_at"] == "2026-01-02T00:00:00Z"


def test_summary_values_skip_empty_summary():
    rows = [(1, "req-1", None, None, None, None, None, None, None, [], None)]

    assert _summary_values(rows[0], rows[0], None, [], None, 1) is None
