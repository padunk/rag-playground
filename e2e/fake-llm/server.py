"""Deterministic fake OpenAI-compatible LLM for e2e (D22). Stdlib only; no real model, no network.

POST /v1/chat/completions (streaming) answers with a fixed sentence. When the request is an
evaluation-judge call (ticket 09) it returns fixed JSON shaped to what the prompt asks for.
"""

import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ANSWER = "Fake answer: the Saturn V rocket carried Apollo to the Moon [1]."
CLAIMS = ["The Saturn V rocket carried Apollo to the Moon"]
QUESTIONS = ["Which rocket carried Apollo to the Moon?", "What launched Apollo?", "Which vehicle went to the Moon?"]


class UnknownJudgePrompt(Exception):
    """The backend's scoring prompts changed; update the markers below (see backend/tests/test_fake_llm_contract.py)."""


def judge_reply(user: str) -> str:
    if "factual claims" in user:
        return json.dumps(CLAIMS)
    if "supports it" in user:
        m = re.search(r"Claims:\n<data>\n(.*?)\n</data>", user, re.DOTALL)
        n = len(json.loads(m.group(1))) if m else 1
        return json.dumps([True] * n)
    if "numbered passages" in user:
        n = len(re.findall(r"^\[\d+\] ", user, re.MULTILINE))
        return json.dumps([i == 0 for i in range(n)])  # only the top passage counts as relevant
    if "different questions" in user:
        return json.dumps(QUESTIONS)
    raise UnknownJudgePrompt(user[:120])


def pieces(text: str) -> list[str]:
    words = text.split(" ")
    return [w + (" " if i < len(words) - 1 else "") for i, w in enumerate(words)]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # keep the output quiet; the key must never be logged anyway
        pass

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/health", "/v1/models"):
            self._json(200, {"status": "ok", "data": [{"id": "fake-model"}]})
        else:
            self._json(404, {"error": {"message": "not found"}})

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            return self._json(404, {"error": {"message": "not found"}})
        length = int(self.headers.get("Content-Length", "0"))
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._json(400, {"error": {"message": "invalid JSON body"}})
        messages = body.get("messages", [])
        system = next((m["content"] for m in messages if m["role"] == "system"), "")
        user = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        try:
            text = judge_reply(user) if "evaluation judge" in system else ANSWER
        except UnknownJudgePrompt as e:
            return self._json(500, {"error": {"message": f"fake-llm does not recognise this judge prompt: {e}"}})

        if not body.get("stream"):
            return self._json(200, {"choices": [{"message": {"role": "assistant", "content": text}}]})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        def chunk(data: str) -> None:
            raw = data.encode()
            self.wfile.write(f"{len(raw):x}\r\n".encode() + raw + b"\r\n")
            self.wfile.flush()

        for piece in pieces(text):
            chunk("data: " + json.dumps({"choices": [{"delta": {"content": piece}}]}) + "\n\n")
        chunk("data: " + json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}]}) + "\n\n")
        chunk("data: [DONE]\n\n")
        self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8000), Handler).serve_forever()
