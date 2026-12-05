"""One place that talks to models. Factory agents use AGENT_MODEL; writing agents use the
writer slot (OpenAI, or any OpenAI-compatible local server such as Ollama)."""
from __future__ import annotations

import json
import re

from . import config, mock

_clients: dict = {}


def _client(writer: bool):
    from openai import OpenAI
    key = "writer" if (writer and config.WRITER_BASE_URL) else "openai"
    if key not in _clients:
        if key == "writer":
            _clients[key] = OpenAI(base_url=config.WRITER_BASE_URL,
                                   api_key=config.WRITER_API_KEY or "local")
        else:
            _clients[key] = OpenAI(api_key=config.OPENAI_API_KEY)
    return _clients[key]


def chat(messages: list[dict], *, role: str, writer: bool = False, temperature: float = 0.7,
         json_mode: bool = False, model: str | None = None) -> str:
    """role is a label (spec, build, write, baseline, claims, conductor) used for mock mode."""
    if config.MOCK:
        return mock.respond(role, messages)
    kwargs = {"model": model or (config.WRITER_MODEL if writer else config.AGENT_MODEL),
              "messages": messages, "temperature": temperature}
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    client = _client(writer)
    try:
        resp = client.chat.completions.create(**kwargs)
    except Exception as e:  # some models reject temperature; retry without it
        if "temperature" in str(e).lower():
            kwargs.pop("temperature", None)
            resp = client.chat.completions.create(**kwargs)
        else:
            raise
    return (resp.choices[0].message.content or "").strip()


def chat_json(messages: list[dict], *, role: str, **kw) -> dict:
    text = chat(messages, role=role, json_mode=True, **kw)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        return json.loads(m.group(0)) if m else {}
