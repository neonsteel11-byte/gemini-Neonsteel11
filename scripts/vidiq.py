"""Client for the official vidIQ MCP server (https://mcp.vidiq.com/mcp).

The server speaks MCP over streamable HTTP. It needs a vidIQ API key:
create one at https://app.vidiq.com/account/settings/mcp and save it as the
VIDIQ_API_KEY secret. An API key is read-only: it can research keywords,
titles and stats, but it cannot upload or edit YouTube videos.
"""
import json
import os

import requests

DEFAULT_URL = "https://mcp.vidiq.com/mcp"


class VidiqError(RuntimeError):
    pass


class VidiqMCP:
    def __init__(self, api_key=None, url=None, timeout=60):
        key = api_key if api_key is not None else os.getenv("VIDIQ_API_KEY", "")
        self.api_key = str(key or "").strip()
        if not self.api_key:
            raise VidiqError(
                "VIDIQ_API_KEY is not set. Create an API key at "
                "https://app.vidiq.com/account/settings/mcp and add it as a "
                "GitHub Actions secret named VIDIQ_API_KEY."
            )
        self.url = (url or os.getenv("VIDIQ_MCP_URL", DEFAULT_URL)).strip()
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        })
        self._id = 0
        self.session_id = None
        self._initialized = False

    def _headers(self):
        if self.session_id:
            return {"Mcp-Session-Id": self.session_id}
        return {}

    def _parse(self, resp):
        """Return the list of JSON-RPC messages in a JSON or SSE response."""
        ctype = resp.headers.get("content-type", "")
        if "text/event-stream" in ctype:
            messages, data_lines = [], []
            for line in resp.text.splitlines():
                if line.startswith("data:"):
                    data_lines.append(line[5:].strip())
                elif line == "" and data_lines:
                    messages.append("\n".join(data_lines))
                    data_lines = []
            if data_lines:
                messages.append("\n".join(data_lines))
            out = []
            for m in messages:
                try:
                    out.append(json.loads(m))
                except Exception:
                    pass
            return out
        if not resp.text.strip():
            return []
        try:
            return [resp.json()]
        except ValueError:
            return []

    def _post(self, payload):
        resp = self.session.post(
            self.url, json=payload, headers=self._headers(), timeout=self.timeout
        )
        sid = resp.headers.get("Mcp-Session-Id")
        if sid:
            self.session_id = sid
        if resp.status_code >= 400:
            raise VidiqError(
                f"vidIQ HTTP {resp.status_code}: {resp.text[:300]}"
            )
        return self._parse(resp)

    def initialize(self):
        if self._initialized:
            return
        self._id += 1
        msgs = self._post({
            "jsonrpc": "2.0",
            "id": self._id,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {
                    "name": "accidental-genius-automation",
                    "version": "1.0",
                },
            },
        })
        if not any("result" in m for m in msgs):
            raise VidiqError(f"vidIQ initialize failed: {str(msgs)[:300]}")
        try:
            self.session.post(
                self.url,
                json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                headers=self._headers(),
                timeout=self.timeout,
            )
        except requests.RequestException:
            pass
        self._initialized = True

    def list_tools(self):
        self.initialize()
        self._id += 1
        msgs = self._post({
            "jsonrpc": "2.0",
            "id": self._id,
            "method": "tools/list",
            "params": {},
        })
        for m in msgs:
            if "result" in m:
                return m["result"].get("tools", [])
        raise VidiqError(f"vidIQ tools/list failed: {str(msgs)[:300]}")

    def call_tool(self, name, arguments=None):
        self.initialize()
        self._id += 1
        msgs = self._post({
            "jsonrpc": "2.0",
            "id": self._id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        })
        for m in msgs:
            if m.get("id") == self._id:
                if "error" in m:
                    raise VidiqError(f"vidIQ {name} error: {m['error']}")
                result = m.get("result") or {}
                if result.get("isError"):
                    raise VidiqError(
                        f"vidIQ {name} failed: {json.dumps(result)[:400]}"
                    )
                return result
        raise VidiqError(f"vidIQ {name}: no response ({str(msgs)[:200]})")


def extract_text(result):
    """Join the text blocks of an MCP tools/call result."""
    parts = []
    for item in (result or {}).get("content", []) or []:
        if isinstance(item, dict) and item.get("type") == "text":
            parts.append(str(item.get("text", "")))
    if not parts:
        structured = (result or {}).get("structuredContent")
        if structured is not None:
            parts.append(json.dumps(structured, ensure_ascii=False))
    return "\n".join(parts).strip()
