"""OpenAI-compatible chat client (Gemini, OpenAI, Anthropic compatibility endpoint, OpenRouter,
vLLM / NeotecAI on-prem). Pure Python apart from `requests`."""

import json

import requests


class AIProviderError(Exception):
	pass


def chat(base_url: str, api_key: str, model: str, messages: list, tools: list | None = None,
		max_tokens: int = 1500, temperature: float = 0.2, timeout: int = 90, json_mode: bool = False) -> dict:
	body = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": int(max_tokens)}
	if tools:
		body["tools"] = tools
		body["tool_choice"] = "auto"
	if json_mode:
		body["response_format"] = {"type": "json_object"}
	try:
		r = requests.post(
			base_url.rstrip("/") + "/chat/completions",
			headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
			data=json.dumps(body),
			timeout=timeout,
		)
	except requests.RequestException as exc:
		raise AIProviderError(f"AI provider unreachable: {exc}") from exc
	try:
		data = r.json()
	except ValueError:
		data = {"raw": r.text[:500]}
	if r.status_code != 200:
		msg = (data.get("error") or {}).get("message") if isinstance(data.get("error"), dict) else data.get("error") or data
		raise AIProviderError(f"AI provider error {r.status_code}: {str(msg)[:400]}")
	choice = (data.get("choices") or [{}])[0]
	usage = data.get("usage") or {}
	return {
		"message": choice.get("message") or {"role": "assistant", "content": ""},
		"finish_reason": choice.get("finish_reason"),
		"prompt_tokens": int(usage.get("prompt_tokens") or 0),
		"completion_tokens": int(usage.get("completion_tokens") or 0),
		"model": data.get("model") or model,
	}


def parse_json(text: str) -> dict:
	"""Lenient JSON extraction from a model reply (handles ```json fences and leading prose)."""
	t = (text or "").strip()
	if t.startswith("```"):
		t = t.strip("`")
		t = t[4:] if t.lower().startswith("json") else t
	start, end = t.find("{"), t.rfind("}")
	if start == -1 or end == -1:
		raise ValueError("No JSON object in AI reply")
	return json.loads(t[start : end + 1])
