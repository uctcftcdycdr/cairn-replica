"""Standalone helper: run one Cairn task against a local Ollama server.

Bypasses any agentic CLI harness (which drifts into tool loops) by calling the
OpenAI-compatible /v1/chat/completions API directly with a minimal, fixed toolset
(websearch/webfetch). It loops on tool calls, then emits a single JSON object on
stdout (logs go to stderr). The JSON is the Cairn result the dispatcher parses.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

DEFAULT_HOST = "http://127.0.0.1:11434"
MAX_ROUNDS = int(os.environ.get("OLLAMA_MAX_ROUNDS", "4"))
MAX_CTX = int(os.environ.get("OLLAMA_NUM_CTX", "4096"))
NUM_PREDICT = int(os.environ.get("OLLAMA_NUM_PREDICT", "1024"))
MAX_TOOL_RESULT = 2200  # chars kept per web result to bound context

SYSTEM = (
    "You are a security research assistant contributing one incremental fact to an "
    "authorized assessment task graph. You may call the websearch and webfetch tools to "
    "gather information. Do NOT call any other tools. "
    "Research guidance: search ONE product at a time with a concise query (e.g. 'Roundcube CVE' or "
    "'GLPI vulnerabilities'), using the NVD results and Wikipedia overviews. "
    "Only conclude 'no known vulnerabilities' after you have searched each named product. "
    "When you have enough information (or after a few searches), your FINAL message must contain "
    "ONLY one raw JSON object matching the schema in the task, with no prose before or after it. "
    "Never write files, never run shell commands, never create todo lists, and never output a "
    "tool-call object as your answer."
)

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "websearch",
            "description": "Search the web and return titles, snippets, and URLs.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "webfetch",
            "description": "Fetch a URL and return its visible text.",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
        },
    },
]


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _http(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
            ),
            "Accept": "text/html,application/json;q=0.9,*/*;q=0.5",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read(200000).decode(charset, errors="replace")


def _clean_html(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>", "\n", html)
    html = re.sub(r"(?i)</(p|div|li|tr|h[1-6]|section|article)>", "\n", html)
    html = re.sub(r"(?i)</t[dh]>", " | ", html)
    html = re.sub(r"(?s)<[^>]+>", " ", html)
    html = html.replace("&nbsp;", " ").replace("&amp;", "&").replace("&#39;", "'")
    html = re.sub(r"[ \t]+", " ", html)
    html = re.sub(r"\n\s*\n+", "\n", html)
    return html.strip()


_last_nvd = [0.0]
NVD_MIN_INTERVAL = 7.0  # NVD allows ~5 requests/30s without a key


def _nvd(query: str) -> str:
    last_err = None
    for attempt in range(2):
        wait = NVD_MIN_INTERVAL - (time.time() - _last_nvd[0])
        if wait > 0:
            time.sleep(wait)
        _last_nvd[0] = time.time()
        try:
            url = ("https://services.nvd.nist.gov/rest/json/cves/2.0?keywordSearch="
                   + urllib.parse.quote(query) + "&resultsPerPage=5")
            req = urllib.request.Request(url, headers={"User-Agent": "cairn/1.0", "Accept": "application/json"})
            data = json.load(urllib.request.urlopen(req, timeout=25))
            out = []
            for v in data.get("vulnerabilities", [])[:5]:
                cve = v.get("cve", {})
                desc = next((d.get("value", "") for d in cve.get("descriptions", []) if d.get("lang") == "en"), "")
                out.append(f"{cve.get('id','?')}: {desc[:400]}")
            if out:
                return "NVD vulnerabilities:\n" + "\n".join(out)
            last_err = f"no CVEs matched {query!r}"
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        if attempt == 0:
            time.sleep(NVD_MIN_INTERVAL)  # backoff before retry
    return f"NVD lookup failed for {query!r}: {last_err}"


def _wikipedia(query: str) -> str:
    try:
        base = "https://en.wikipedia.org/w/api.php?action=query&format=json&prop=extracts&exintro=1&explaintext=1&redirects=1&srsearch="
        # search first, then fetch the intro of the top hit
        sreq = urllib.request.Request(
            base + urllib.parse.quote(query) + "&srlimit=3",
            headers={"User-Agent": "cairn/1.0"},
        )
        sdata = json.load(urllib.request.urlopen(sreq, timeout=20))
        pages = sdata.get("query", {}).get("search", [])
        if not pages:
            return f"Wikipedia: no article matched {query!r}"
        titles = [p["title"] for p in pages[:3]]
        out = [f"Wikipedia articles: {', '.join(titles)}"]
        ereq = urllib.request.Request(
            "https://en.wikipedia.org/w/api.php?action=query&format=json&prop=extracts&exintro=1&explaintext=1&redirects=1&titles="
            + urllib.parse.quote("|".join(titles[:1])),
            headers={"User-Agent": "cairn/1.0"},
        )
        edata = json.load(urllib.request.urlopen(ereq, timeout=20))
        for page in edata.get("query", {}).get("pages", {}).values():
            extract = page.get("extract", "")
            if extract:
                out.append(f"[{page.get('title')}] {extract[:900]}")
        return "\n\n".join(out)
    except Exception as exc:  # noqa: BLE001
        return f"Wikipedia lookup failed for {query!r}: {exc}"


def websearch(query: str) -> str:
    parts = [_nvd(query), _wikipedia(query)]
    return "\n\n".join(parts)[: MAX_TOOL_RESULT * 8]


def webfetch(url: str) -> str:
    try:
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        html = _http(url, timeout=20)
        text = _clean_html(html)
        return text[: MAX_TOOL_RESULT * 4] or f"(no readable text at {url})"
    except Exception as exc:  # noqa: BLE001
        return f"webfetch failed for {url}: {exc}"


EXECUTORS = {"websearch": lambda a: websearch(a.get("query", "")), "webfetch": lambda a: webfetch(a.get("url", ""))}


def chat(messages: list[dict], *, tools: list[dict] | None, num_ctx: int) -> dict:
    body = {
        "model": os.environ.get("OLLAMA_MODEL", "qwen2.5:7b"),
        "messages": messages,
        "temperature": 0.3,
        "keep_alive": "1h",
        "options": {"num_ctx": num_ctx, "num_predict": NUM_PREDICT},
    }
    if tools is not None:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    else:
        body["tool_choice"] = "none"
    req = urllib.request.Request(
        os.environ.get("OLLAMA_HOST", DEFAULT_HOST).rstrip("/") + "/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=600) as resp:
        return json.load(resp)


def extract_json(text: str) -> dict | None:
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            obj, _ = decoder.raw_decode(text[i:])
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj
    return None


# Shapes the model may emit for a tool call: either a real tool_calls entry or a
# bare {"name":..., "arguments":...} / {"function": {...}} object in the content.
def _tool_calls_from_content(content: str) -> list[dict]:
    obj = extract_json(content)
    if not obj:
        return []
    calls: list[dict] = []
    if "name" in obj and "arguments" in obj:
        calls.append({"id": "call_content", "type": "function",
                      "function": {"name": obj["name"], "arguments": json.dumps(obj["arguments"])}})
    fn = obj.get("function")
    if isinstance(fn, dict) and "name" in fn:
        calls.append({"id": "call_content", "type": "function",
                      "function": {"name": fn["name"], "arguments": json.dumps(fn.get("arguments", {}))}})
    if "tool_calls" in obj and isinstance(obj["tool_calls"], list):
        for tc in obj["tool_calls"]:
            if isinstance(tc, dict) and "function" in tc:
                calls.append({"id": tc.get("id", "call_content"), "type": "function", "function": tc["function"]})
    return calls


def _looks_like_result(obj: dict | None) -> bool:
    if not isinstance(obj, dict):
        return False
    if "accepted" in obj and isinstance(obj["accepted"], bool):
        if obj["accepted"] is False:
            return True
        # accepted true must carry non-empty content (data or top-level keys)
        data = obj.get("data")
        if isinstance(data, dict) and data:
            return True
        return any(k in obj for k in ("description", "intents", "fact", "complete", "intent"))
    return any(k in obj for k in ("description", "intents", "fact", "complete", "intent"))


COMPACT_BUDGET_CHARS = max(2048, (MAX_CTX - NUM_PREDICT - 256) * 4)


def _compact_messages(messages: list[dict], max_chars: int) -> list[dict]:
    """Keep the system prompt + original task and the most recent turns; drop oldest
    tool-turn pairs (assistant tool_calls + its tool results) when over budget. This
    stops the agentic loop from exceeding the model context on large/complex intents
    (which otherwise makes Ollama truncate/HTTP 500). Small intents are a no-op."""
    if len(messages) <= 2:
        return messages
    system, user = messages[0], messages[1]

    def total(ms: list[dict]) -> int:
        return sum(len(m.get("content") or "") for m in ms)

    if total([system, user] + messages[2:]) <= max_chars:
        return messages
    keep = list(messages[2:])
    while total([system, user] + keep) > max_chars and len(keep) > 2:
        removed = False
        for i, m in enumerate(keep):
            if m.get("role") == "assistant" and m.get("tool_calls"):
                j = i + 1
                while j < len(keep) and keep[j].get("role") == "tool":
                    j += 1
                keep = keep[:i] + keep[j:]  # drop the tool-call pair
                removed = True
                break
        if not removed:
            keep = keep[1:]  # last resort: drop oldest non-task message
        if len(keep) <= 2:
            break
    return [system, user] + keep


def main() -> int:
    if len(sys.argv) < 4:
        _log("usage: ollama_worker.py <model> <host> <prompt>")
        return 2
    model, host, prompt = sys.argv[1], sys.argv[2], sys.argv[3]
    if not host.startswith(("http://", "https://")):
        host = "http://" + host
    os.environ["OLLAMA_MODEL"] = model
    os.environ["OLLAMA_HOST"] = host

    messages: list[dict] = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": prompt},
    ]
    tools: list[dict] | None = TOOLS
    tries = 0

    while tries < MAX_ROUNDS + 8:
        tries += 1
        messages = _compact_messages(messages, COMPACT_BUDGET_CHARS)
        try:
            data = chat(messages, tools=tools, num_ctx=MAX_CTX)
        except Exception as exc:  # noqa: BLE001
            _log(f"chat error: {exc}")
            print(json.dumps({"accepted": False, "reason": f"worker_error: {exc}"}))
            return 0
        msg = data["choices"][0]["message"]
        content = msg.get("content") or ""
        tool_calls = list(msg.get("tool_calls") or [])
        # Detect a tool call smuggled into content (some models emit it there).
        if not tool_calls and content:
            tool_calls = _tool_calls_from_content(content)

        if tool_calls:
            messages.append(msg)
            for tc in tool_calls:
                name = tc["function"]["name"]
                try:
                    args = json.loads(tc["function"]["arguments"] or "{}")
                except json.JSONDecodeError:
                    args = {}
                if name in EXECUTORS:
                    result = EXECUTORS[name](args)
                else:
                    result = f"tool {name!r} is not available; use websearch or webfetch"
                messages.append(
                    {"role": "tool", "tool_call_id": tc.get("id", ""), "content": result[: MAX_TOOL_RESULT * 8]}
                )
                _log(f"tool {name} -> {len(result)} chars")
            continue

        obj = extract_json(content)
        if _looks_like_result(obj):
            print(json.dumps(obj))
            return 0

        # Not a result and not a tool call: nudge once, then stop offering tools.
        _log(f"non-result content, nudging: {content[:160]!r}")
        messages.append({"role": "assistant", "content": content})
        messages.append(
            {"role": "user", "content": "Your previous message was NOT a valid result: its 'data' was empty or malformed. "
                                      "Re-read the Output Requirements in the task above and return ONLY one JSON object that "
                                      "satisfies them. If this is a reason task, include either an 'intents' array (new exploration "
                                      "directions, each with 'from' and 'description') or a 'complete' object {from, description} "
                                      "if the goal is met — never empty data. If this is an explore/bootstrap task, include a "
                                      "non-empty 'description' or 'fact'. Never return empty data, prose, or tool calls."}
        )
        tools = None  # force plain text from here on

    # Exhausted: one last forced answer, then a parseable fallback.
    messages = _compact_messages(messages, COMPACT_BUDGET_CHARS)
    try:
        data = chat(messages, tools=None, num_ctx=MAX_CTX)
        content = data["choices"][0]["message"].get("content") or ""
        obj = extract_json(content)
        if _looks_like_result(obj):
            print(json.dumps(obj))
            return 0
        if isinstance(obj, dict) and "description" in obj:
            print(json.dumps({"accepted": True, "data": obj}))
            return 0
    except Exception as exc:  # noqa: BLE001
        _log(f"final chat error: {exc}")
    # Salvage: scan the conversation for the last valid result-shaped JSON.
    for message in reversed(messages):
        if message.get("role") == "assistant":
            obj = extract_json(message.get("content") or "")
            if _looks_like_result(obj):
                print(json.dumps(obj))
                return 0
    print(json.dumps({"accepted": False, "reason": "max_rounds_no_json"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())