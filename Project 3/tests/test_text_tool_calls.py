from langchain_core.messages import AIMessage

from agent.llm import recover_text_tool_calls

NAMES = {"list_files", "read_file", "edit_file"}


def test_json_text_becomes_a_tool_call():
    msg = AIMessage(content='{"name": "list_files", "arguments": {"path": "."}}')
    out = recover_text_tool_calls(msg, NAMES)
    assert out.content == ""
    assert [(c["name"], c["args"]) for c in out.tool_calls] == [("list_files", {"path": "."})]
    assert out.tool_calls[0]["id"].startswith("call_")


def test_several_calls_fenced_or_tagged():
    msg = AIMessage(content='```json\n{"name": "read_file", "arguments": {"path": "a.py"}}\n'
                            '{"name": "read_file", "arguments": "{\\"path\\": \\"b.py\\"}"}\n```')
    assert [c["args"]["path"] for c in recover_text_tool_calls(msg, NAMES).tool_calls] == ["a.py", "b.py"]
    tagged = AIMessage(content='<tool_call>\n{"name": "list_files", "arguments": {}}\n</tool_call>')
    assert recover_text_tool_calls(tagged, NAMES).tool_calls[0]["name"] == "list_files"


def test_unknown_tool_is_left_as_text():
    msg = AIMessage(content='{"name": "delete_everything", "arguments": {}}')
    out = recover_text_tool_calls(msg, NAMES)
    assert out.tool_calls == [] and out.content == msg.content


def test_prose_then_trailing_json_call_is_recovered():
    msg = AIMessage(content='Run the tests to ensure the change did not break anything.\n\n'
                            '{"name": "read_file", "arguments": {"path": "x.py"}}')
    out = recover_text_tool_calls(msg, NAMES)
    assert [c["name"] for c in out.tool_calls] == ["read_file"]
    assert out.content == msg.content  # kept, so the call stays visible in Ollama's history


def test_mixed_or_prose_reply_is_left_alone():
    for text in ["All done, the tests pass.",
                 'I will call {"name": "list_files", "arguments": {}} next',
                 '{"name": "list_files", "arguments": {}} and then something else']:
        out = recover_text_tool_calls(AIMessage(content=text), NAMES)
        assert out.tool_calls == [] and out.content == text


def test_real_tool_calls_are_not_touched():
    msg = AIMessage(content='{"name": "edit_file", "arguments": {}}',
                    tool_calls=[{"name": "list_files", "args": {}, "id": "x", "type": "tool_call"}])
    assert recover_text_tool_calls(msg, NAMES) is msg
