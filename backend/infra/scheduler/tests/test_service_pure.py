from infra.scheduler.service import _usage_from_messages, render_prompt


def test_render_prompt_keeps_unknown_placeholders():
    out = render_prompt("since {last_success_at} {unknown} {{json}}", {"last_success_at": "2026-11-01"})
    assert out.startswith("since 2026-11-01 {unknown}")


def test_usage_from_messages():
    msgs = [{"usage_metadata": {"input_tokens": 10, "output_tokens": 3}}, {"content": "x"},
            {"response_metadata": {"usage": {"prompt_tokens": 5, "completion_tokens": 2}}}]
    assert _usage_from_messages(msgs) == (15, 5)
