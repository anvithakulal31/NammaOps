"""LLM Tool-Calling Client supporting Gemini API & OpenAI-compatible APIs via env vars."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

import requests

from config import Config


def is_live_llm_enabled() -> bool:
    return bool(Config.LLM_API_KEY)


def call_llm_with_tools(
    system_prompt: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    image_path: Path | None = None,
) -> dict[str, Any]:
    """Invoke configured LLM API with tool schemas. Returns {ok, text, tool_calls, provider}."""
    if not is_live_llm_enabled():
        return {"ok": False, "error": "LLM_API_KEY not configured", "demo_mode": True}

    if Config.LLM_PROVIDER == "gemini":
        return _call_gemini(system_prompt, messages, tools, image_path)
    return _call_openai_compatible(system_prompt, messages, tools, image_path)


def _call_gemini(
    system_prompt: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    image_path: Path | None = None,
) -> dict[str, Any]:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{Config.LLM_MODEL}:generateContent"
    contents = []
    for idx, msg in enumerate(messages):
        role = "model" if msg.get("role") == "assistant" else "user"
        parts: list[dict[str, Any]] = []
        if msg.get("tool_response"):
            parts.append(
                {
                    "functionResponse": {
                        "name": msg["tool_response"]["name"],
                        "response": msg["tool_response"]["content"],
                    }
                }
            )
            role = "user"
        elif msg.get("function_call"):
            parts.append({"functionCall": msg["function_call"]})
            role = "model"
        else:
            parts.append({"text": str(msg.get("content", ""))})
            if image_path and idx == len(messages) - 1 and role == "user" and image_path.exists():
                mime = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"
                parts.append(
                    {
                        "inlineData": {
                            "mimeType": mime,
                            "data": base64.b64encode(image_path.read_bytes()).decode("ascii"),
                        }
                    }
                )
        contents.append({"role": role, "parts": parts})

    func_decls = [
        {
            "name": t["name"],
            "description": t["description"],
            "parameters": t["parameters"],
        }
        for t in tools
    ]

    payload: dict[str, Any] = {
        "systemInstruction": {"parts": [{"text": system_prompt}]},
        "contents": contents,
        "tools": [{"functionDeclarations": func_decls}] if func_decls else [],
        "generationConfig": {"temperature": 0.2},
    }

    try:
        resp = requests.post(url, params={"key": Config.LLM_API_KEY}, json=payload, timeout=25)
        if resp.status_code != 200:
            return {"ok": False, "error": f"Gemini HTTP {resp.status_code}: {resp.text[:200]}"}
        data = resp.json()
        cand = (data.get("candidates") or [{}])[0]
        parts = cand.get("content", {}).get("parts", [])
        tool_calls = []
        texts = []
        for part in parts:
            if "functionCall" in part:
                fc = part["functionCall"]
                tool_calls.append({"name": fc["name"], "arguments": fc.get("args", {})})
            if "text" in part:
                texts.append(part["text"])
        return {"ok": True, "provider": "gemini", "text": "\n".join(texts).strip(), "tool_calls": tool_calls}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _call_openai_compatible(
    system_prompt: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    image_path: Path | None = None,
) -> dict[str, Any]:
    url = f"{Config.OPENAI_BASE_URL.rstrip('/')}/chat/completions"
    oa_messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    for idx, msg in enumerate(messages):
        if msg.get("tool_response"):
            oa_messages.append(
                {
                    "role": "tool",
                    "tool_call_id": msg["tool_response"].get("id", "call_1"),
                    "content": json.dumps(msg["tool_response"]["content"]),
                }
            )
        elif msg.get("raw_assistant_tool_calls"):
            oa_messages.append({"role": "assistant", "content": None, "tool_calls": msg["raw_assistant_tool_calls"]})
        else:
            content: Any = str(msg.get("content", ""))
            if image_path and idx == len(messages) - 1 and msg.get("role") == "user" and image_path.exists():
                b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")
                mime = "image/png" if image_path.suffix.lower() == ".png" else "image/jpeg"
                content = [
                    {"type": "text", "text": content},
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                ]
            oa_messages.append({"role": msg.get("role", "user"), "content": content})

    oa_tools = [
        {"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["parameters"]}}
        for t in tools
    ]
    try:
        resp = requests.post(
            url,
            headers={"Authorization": f"Bearer {Config.LLM_API_KEY}", "Content-Type": "application/json"},
            json={"model": Config.LLM_MODEL, "messages": oa_messages, "tools": oa_tools, "temperature": 0.2},
            timeout=25,
        )
        if resp.status_code != 200:
            return {"ok": False, "error": f"OpenAI HTTP {resp.status_code}: {resp.text[:200]}"}
        choice = (resp.json().get("choices") or [{}])[0]
        message = choice.get("message", {})
        tool_calls = []
        raw_tcs = message.get("tool_calls") or []
        for tc in raw_tcs:
            fn = tc.get("function", {})
            args = fn.get("arguments", "{}")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            tool_calls.append({"id": tc.get("id"), "name": fn.get("name"), "arguments": args})
        return {
            "ok": True,
            "provider": "openai",
            "text": (message.get("content") or "").strip(),
            "tool_calls": tool_calls,
            "raw_tool_calls": raw_tcs,
        }
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
