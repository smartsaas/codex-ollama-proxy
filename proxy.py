#!/usr/bin/env python3
"""
Minimal Ollama-compatible proxy for Codex CLI.
Handles Ollama endpoints and forwards /v1/responses to llama.cpp,
which supports the Responses API natively.
"""

import json, hashlib
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn
import urllib.request, urllib.error

CONFIG = {
    "remote": "http://192.168.1.102:8080",
    "port": 11434,
    "model": "qwen3.6-27b",
    "remote_model": "Qwen3.6-27B-NVFP4.gguf",
}

def slugify(name):
    return name.replace(".", "-").replace(" ", "-").lower()

def fix_responses_request(data):
    """
    Ensure system messages are ordered correctly for llama.cpp Jinja templates.
    In Responses API, 'instructions' are the system prompt.
    If instructions is present, strip developer/system from input to avoid
    duplicate system messages that trigger 'System message must be at the beginning'.
    """
    instructions = data.get("instructions", "")
    input_val = data.get("input", "")

    if isinstance(input_val, list):
        if instructions:
            data["input"] = [
                item for item in input_val
                if not (isinstance(item, dict) and item.get("role") in ("developer", "system"))
            ]
        else:
            system_items = []
            other_items = []
            for item in input_val:
                if isinstance(item, dict) and item.get("role") in ("developer", "system"):
                    system_items.append(item)
                else:
                    other_items.append(item)
            data["input"] = system_items + other_items

    return data

def fix_models_response(resp):
    """Add missing fields to /v1/models response."""
    reasoning_levels = [
        {"level": "default", "effort": "medium"},
        {"level": "low", "effort": "low"},
        {"level": "medium", "effort": "medium"},
        {"level": "high", "effort": "high"},
    ]
    desc = "OpenAI-compatible model served by llama.cpp"
    for arr_key in ("data", "models"):
        if arr_key not in resp:
            continue
        for model in resp[arr_key]:
            model["slug"] = slugify(model.get("id") or model.get("name", CONFIG["model"]))
            model["display_name"] = model.get("id") or model.get("name", CONFIG["model"])
            model["description"] = desc
            details = model.get("details", {})
            if details:
                details["parent_model"] = details.get("parent_model") or ""
                details["family"] = details.get("family") or "llama"
                details["families"] = details.get("families") or ["llama"]
                details["parameter_size"] = details.get("parameter_size") or "27B"
                details["quantization_level"] = details.get("quantization_level") or "NVFP4"
            model["supported_reasoning_levels"] = reasoning_levels
            model["supported_tool_use"] = True
            model["supported_output_modalities"] = ["text"]
    return resp

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        if self.path == "/api/tags":
            resp = self._http(self.path, body=None)
            models = [
                {"name": m.get("name", CONFIG["model"]), "model": m.get("name", CONFIG["model"])}
                for m in resp.get("models", [])
            ]
            self._send_json({"models": models})
            return

        if self.path == "/api/version":
            self._send_json({"version": "0.13.4"})
            return

        if self.path.startswith("/v1/models"):
            resp = self._http(self.path, body=None)
            self._send_json(fix_models_response(resp))
            return

        if self.path.startswith("/v1"):
            self._proxy_get()
            return

        self._send_error(404, "Not found")

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))

        if self.path.startswith("/api/pull"):
            self._send_pull_response()
            return

        if self.path.startswith("/v1/responses"):
            data = json.loads(body)
            data = fix_responses_request(data)
            self._proxy_post_stream(json.dumps(data).encode())
            return

        if self.path.startswith("/v1/chat"):
            self._proxy_post_stream(body)
            return

        self._proxy_post(body)

    def _send_pull_response(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Connection", "close")
        self.end_headers()
        digest = f"sha256:{hashlib.sha256(CONFIG['model'].encode()).hexdigest()}"
        self.wfile.write(json.dumps({
            "status": f"pulling manifest for {CONFIG['model']}",
            "digest": digest,
        }).encode() + b"\n")
        self.wfile.write(json.dumps({
            "status": "verifying sha256 digest",
            "digest": digest,
        }).encode() + b"\n")
        self.wfile.write(json.dumps({"status": "success"}).encode() + b"\n")
        self.wfile.flush()

    def _http(self, path, body=None):
        url = f"{CONFIG['remote']}{path}"
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as e:
            body = e.read()
            return json.loads(body) if body else {}

    def _send_json(self, data):
        payload = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)

    def _send_error(self, code, msg):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"error": msg}).encode())

    def _proxy_get(self):
        url = f"{CONFIG['remote']}{self.path}"
        req = urllib.request.Request(url, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                data = resp.read()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)
        except Exception as e:
            self._send_error(500, str(e))

    def _proxy_post(self, body):
        url = f"{CONFIG['remote']}{self.path}"
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                data = resp.read()
                self.send_response(resp.status)
                self.send_header("Content-Type", resp.headers.get("Content-Type", "application/json"))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(data)
        except urllib.error.HTTPError as e:
            data = e.read()
            self.send_response(e.code)
            self.send_header("Content-Type", e.headers.get("Content-Type", "application/json"))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)

    def _proxy_post_stream(self, body):
        url = f"{CONFIG['remote']}{self.path}"
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                self.send_response(resp.status)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("X-Accel-Buffering", "no")
                self.end_headers()
                while True:
                    chunk = resp.read(8192)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
        except urllib.error.HTTPError as e:
            data = e.read()
            self.send_response(e.code)
            self.send_header("Content-Type", e.headers.get("Content-Type", "application/json"))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)


class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True


if __name__ == "__main__":
    print(f"Proxy: http://127.0.0.1:{CONFIG['port']} -> {CONFIG['remote']}", flush=True)
    server = ThreadedHTTPServer(("0.0.0.0", CONFIG['port']), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.", flush=True)
        server.shutdown()
