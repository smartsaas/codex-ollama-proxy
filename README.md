# codex-ollama-proxy

A minimal HTTP proxy that lets **OpenAI Codex CLI** work with **local GGUF models** served by **llama.cpp**.

Codex's `--local-provider ollama` expects an Ollama-compatible API on `localhost:11434`. This proxy bridges that to any llama.cpp server (local or remote) that supports the OpenAI-compatible API — including the native `/v1/responses` endpoint added in llama.cpp 0.13+.

## Problem

You have a powerful local LLM (Qwen, Llama, Mistral, etc.) running on llama.cpp but want to use OpenAI Codex CLI for coding tasks without sending anything to the cloud.

- Codex `--local-provider ollama` talks Ollama protocol (`/api/tags`, `/api/pull`, `/v1/responses`)
- llama.cpp speaks OpenAI-compatible API (`/v1/chat/completions`, `/v1/models`)
- They don't speak the same language

This proxy translates between them.

## Features

- **Ollama endpoint emulation** — `/api/tags`, `/api/pull`, `/api/version`
- **`/v1/responses` forwarding** — llama.cpp natively supports the OpenAI Responses API (v0.13+)
- **Tool call support** — model can emit function calls, Codex executes them and loops back
- **Streaming** — full SSE passthrough for real-time responses
- **Model metadata enrichment** — fills in fields Codex expects (`supported_reasoning_levels`, `slug`, etc.)
- **System message reordering** — fixes llama.cpp's Jinja template requirement (system must come first)
- **Single file, zero dependencies** — pure Python stdlib, no pip install needed

## Requirements

- Python 3.7+
- llama.cpp server running with `--port 8080` (or whatever port you configure)
- llama.cpp version 0.13.4+ (for native `/v1/responses` support)

## Quick Start

### 1. Start llama.cpp

```bash
./llama-server -m Qwen3.6-27B-NVFP4.gguf --port 8080 --host 0.0.0.0 -c 8192
```

### 2. Configure the proxy

Edit `proxy.py` and update `CONFIG`:

```python
CONFIG = {
    "remote": "http://192.168.1.102:8080",  # Your llama.cpp server
    "port": 11434,                           # Codex expects Ollama on this port
    "model": "qwen3.6-27b",                  # Codex model alias
    "remote_model": "Qwen3.6-27B-NVFP4.gguf", # Actual model name on the server
}
```

### 3. Start the proxy

```bash
python3 proxy.py
```

### 4. Use Codex

```bash
codex exec --oss --local-provider ollama --model qwen3.6-27b "Your task here"
```

Or for interactive sessions:

```bash
codex chat --oss --local-provider ollama --model qwen3.6-27b
```

## How It Works

```
┌─────────────┐     Ollama API      ┌──────────────┐   OpenAI API    ┌─────────────┐
│  Codex CLI  │ ──────────────────── │ codex-ollama │ ────────────────│  llama.cpp  │
│  (ollama)   │  /api/tags, /pull    │    proxy     │  /v1/chat,       │  server     │
│             │  /v1/responses        │ :11434        │  /v1/responses   │  :8080      │
└─────────────┘                      └──────────────┘                  └─────────────┘
```

**Ollama endpoints** are handled locally:
- `/api/tags` — returns model list from llama.cpp
- `/api/pull` — streams a success response (model already loaded)
- `/api/version` — returns compliant version string

**OpenAI endpoints** are forwarded:
- `/v1/responses` — proxied directly to llama.cpp (native support)
- `/v1/chat/completions` — proxied as fallback
- `/v1/models` — enriched with fields Codex expects

**Request transformation:**
- When Codex sends `instructions` + developer messages, the proxy strips duplicates to satisfy llama.cpp's Jinja template requirement

## Architecture Decisions

### Why not use litellm?

LiteLLM is excellent for API translation, but this proxy is simpler:
- llama.cpp 0.13+ natively supports `/v1/responses` — no translation needed
- Zero dependencies (pure stdlib Python vs litellm's 100+ MB install)
- Full control over Ollama endpoint emulation
- No config files, no environment variables — just edit `CONFIG`

### Why does the tool loop work?

1. Model emits tool calls via `/v1/responses` (native llama.cpp support)
2. Codex receives them and executes the tools locally
3. Results are fed back in the next `/v1/responses` request
4. Model continues reasoning with tool output

The key is that llama.cpp handles tool schemas natively, so no schema stripping or reformatting is needed.

## Supported Models

Any GGUF model served by llama.cpp. Tested with:
- Qwen3.6-27B (NVFP4 quantized)
- Works with any model that supports function calling in its tokenizer/template

## Hardware Reference

The reference setup uses **Qwen3.6-27B-NVFP4.gguf** served on a machine with an **NVIDIA RTX 5090** via llama.cpp. This configuration delivers responsive tool-call loops for Codex CLI sessions.

If you're running on different hardware, adjust the model size/quantization accordingly. A 27B parameter model in NVFP4 quantization fits comfortably in a single RTX 5090 and provides strong coding performance.

## FAQ

**Q: Can I use this with models other than Qwen?**
A: Yes. Update `CONFIG["remote"]` and `CONFIG["remote_model"]` to match your setup.

**Q: My llama.cpp server is on a different machine?**
A: Just point `CONFIG["remote"]` at its IP. The proxy handles everything.

**Q: Why do I see a "Model metadata not found" warning?**
A: Codex can't find local model metadata and falls back to defaults. This is cosmetic — execution works fine.

**Q: Can I run multiple proxies for different models?**
A: Yes, just use different ports. Codex connects to port 11434 by default, so one proxy should be on that port. For others, use custom providers.

**Q: Does this work with `codex chat`?**
A: Yes, both `codex exec` and `codex chat` work with full tool loops.

## License

MIT
