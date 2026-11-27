import json
import re
import uuid

from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI

from agent.config import Settings


def build_model(settings: Settings, tools: list) -> object:
    model = ChatOpenAI(model=settings.model)
    return TextToolCallAdapter(model.bind_tools(tools), _tool_names(tools))


def _tool_names(tools: list) -> set[str]:
    names = set()
    for tool in tools:
        if isinstance(tool, dict):
            names.add(tool.get("function", {}).get("name") or tool.get("name"))
        else:
            names.add(getattr(tool, "name", None))
    names.discard(None)
    return names


class TextToolCallAdapter:
    """Some self-hosted models (qwen2.5-coder on Ollama) write a tool call as plain JSON text
    instead of returning a structured tool call. The agent would read that as a final reply and
    stop at step 0. This wrapper turns such a reply back into a real tool call.

    It is deliberately narrow: it only acts when the reply has NO tool calls and the text ENDS with
    one or more JSON objects {"name": <one of OUR tool names>, "arguments": {...}}, optionally after
    a sentence of prose (qwen often writes "Let's run the tests. {json}"). JSON in the middle of
    text, or naming a tool we don't have, is left untouched. The text is the model's own output,
    never tool output, and every write still goes through the human checkpoint.
    """

    def __init__(self, bound, tool_names: set[str]):
        self.bound = bound
        self.tool_names = tool_names

    def invoke(self, messages, *args, **kwargs):
        return recover_text_tool_calls(self.bound.invoke(messages, *args, **kwargs), self.tool_names)


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$")
_TAG = re.compile(r"</?tool_call>")


def _parse_calls(text: str, tool_names: set[str]) -> list[dict] | None:
    """All of `text` must be JSON tool calls to our own tools, else None."""
    objects, decoder, pos = [], json.JSONDecoder(), 0
    try:
        while pos < len(text):
            obj, end = decoder.raw_decode(text, pos)
            objects.extend(obj if isinstance(obj, list) else [obj])
            pos = end
            while pos < len(text) and text[pos] in " \t\r\n,":
                pos += 1
    except json.JSONDecodeError:
        return None
    calls = []
    for obj in objects:
        if not isinstance(obj, dict) or obj.get("name") not in tool_names:
            return None
        args = obj.get("arguments", obj.get("parameters", {}))
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                return None
        if not isinstance(args, dict):
            return None
        calls.append({"name": obj["name"], "args": args, "id": f"call_{uuid.uuid4().hex[:24]}", "type": "tool_call"})
    return calls or None


def recover_text_tool_calls(message, tool_names: set[str]):
    if not isinstance(message, AIMessage) or message.tool_calls:
        return message
    raw = message.content if isinstance(message.content, str) else ""
    text = _TAG.sub("\n", raw.strip())
    text = re.sub(r"```(?:json)?", "\n", text).strip()
    # Try each '{' or '[' that starts a line as the start of a trailing block of tool calls.
    for m in re.finditer(r"(?m)^[ \t]*[\[{]", text):
        start = m.end() - 1
        calls = _parse_calls(text[start:], tool_names)
        if calls:
            # Only calls: empty content, so Ollama renders them in its own <tool_call> format.
            # Prose first: keep the model's own text. Ollama's template renders an assistant
            # turn's content and drops its tool_calls when both are set, so this is how the
            # call stays visible to the model in later turns.
            content = "" if not text[:start].strip() else raw
            return message.model_copy(update={"content": content, "tool_calls": calls})
    return message


def cost_of(message, settings: Settings) -> float:
    usage = getattr(message, "usage_metadata", None) or {}
    tokens_in = usage.get("input_tokens", 0)
    tokens_out = usage.get("output_tokens", 0)
    return (
        tokens_in / 1_000_000 * settings.price_input_per_mtok
        + tokens_out / 1_000_000 * settings.price_output_per_mtok
    )
