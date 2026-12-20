"""Optional OpenAI-compatible chat-completions client.

Only aggregate metrics are sent. The module is optional at runtime; the CLI
falls back to the deterministic template when no API key is configured.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any, Dict, List

from .narrative import build_prompt, extract_json, validate_narrative


class LLMError(RuntimeError):
    pass


def resolve_config() -> Dict[str, Any]:
    api_key = os.environ.get("DQC_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY")
    base_url = (
        os.environ.get("DQC_LLM_BASE_URL")
        or os.environ.get("OPENAI_BASE_URL")
        or "https://api.openai.com/v1"
    ).rstrip("/")
    model = os.environ.get("DQC_LLM_MODEL") or os.environ.get("OPENAI_MODEL") or "gpt-4o-mini"
    timeout = float(os.environ.get("DQC_LLM_TIMEOUT", "45"))
    return {"api_key": api_key, "base_url": base_url, "model": model, "timeout": timeout}


def _chat(messages: List[Dict[str, str]], config: Dict[str, Any] | None = None) -> str:
    cfg = config or resolve_config()
    if not cfg["api_key"]:
        raise LLMError("No LLM API key configured (set DQC_LLM_API_KEY or OPENAI_API_KEY)")
    payload = {
        "model": cfg["model"],
        "messages": messages,
        "temperature": 0.2,
    }
    request = urllib.request.Request(
        url=cfg["base_url"] + "/chat/completions",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {cfg['api_key']}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=cfg["timeout"]) as response:
            raw = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read().decode("utf-8", errors="replace")[:600]
        except Exception:
            pass
        raise LLMError(f"LLM HTTP {exc.code}: {body or exc.reason}") from exc
    except Exception as exc:  # network, timeout, TLS
        raise LLMError(f"LLM request failed: {exc}") from exc

    try:
        data = json.loads(raw)
        content = data["choices"][0]["message"]["content"]
    except Exception as exc:
        raise LLMError(f"Unexpected LLM response shape: {raw[:400]}") from exc
    return content


def llm_narrative(profile: Dict[str, Any]) -> Dict[str, Any]:
    cfg = resolve_config()
    messages = [
        {
            "role": "system",
            "content": (
                "你是严谨的中文数据质量与运营分析师。只根据用户给出的指标写报告，"
                "不得编造数字。只输出 JSON 对象，不要 markdown 代码块。"
            ),
        },
        {"role": "user", "content": build_prompt(profile)},
    ]
    raw_text = _chat(messages, cfg)
    try:
        payload = extract_json(raw_text)
        return validate_narrative(payload)
    except Exception as exc:
        raise LLMError(f"LLM returned invalid narrative JSON: {exc}") from exc
