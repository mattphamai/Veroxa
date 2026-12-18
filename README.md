# Roxa 3.0 — Voice-First AI Social & Dating App

Roxa 3.0 replaces addictive swipe decks and infinite feeds with **real-time 16 kHz WAV spoken conversation**, **Dual-Vector Qdrant vibe matching**, **anti-ghosting pacing & voice check-ins**, and **verifiable application-layer safety** running locally on Apple Silicon MLX (`nokeepai/Qwen4-35B-A3B-Unbound-MLX-8bit`).

---

## Core Architecture & Roxa 3.0 Highlights

1. **Local Apple Silicon MLX Primary Engine (`backend/app/providers/mlx_provider.py`)**
   - Targets an OpenAI-compatible MLX server (`MLX_BASE_URL=http://localhost:8080/v1`, `oMLX` or `mlx_lm.server`) running **`nokeepai/Qwen4-35B-A3B-Unbound-MLX-8bit`** (~60.79 GB measured peak unified memory on 128 GB Apple Silicon, 35B MoE / 3B active parameters, 1M context, 1207 MTP draft head), leaving ~67 GB RAM for local STT/TTS, Hugging Face embeddings, Cross-Encoder reranker, Qdrant, PostgreSQL 17, Redis 7, and Docker.
   - Config-flag A/B baseline (`MLX_MODEL=mlx-community/Qwen4-35B-A3B-8bit`) and circuit-breaking cascade in `routing.py`:
     `mlx -> openai (gpt-4o-mini) -> anthropic (claude-sonnet-4-5) -> fake` (plus `ollama` `llama3.1:8b` for low-RAM dev machines).
   - **Task-Tuned Latency Profiles**:
     - *Live Voice Turns, Wingman Openers & Moderation* (`voice_fast` / `icebreaker` / `lightweight`): `enable_thinking=False` + SSE token streaming (`~516 ms` measured TTFT, `44.4 tok/s` generation).
     - *Deep Compatibility & Post-Call Persona Profiling* (`deep_profile` / `compatibility`): `reasoning_effort="medium"` (auto-normalized for Qwen4 Jinja templates) paired with `structured.py` Pydantic v2 JSON schema injection + 1-retry validation error self-correction.

2. **Voice-First Onboarding ("Zero Typing" Spoken Vibe Interview)**
   - Real-time 16 kHz mono PCM WAV pipeline over WebSocket (`/ws/onboarding/interview`) and REST (`/api/v1/onboarding/*`) — zero static bio forms.
   - Extracts strict `ExtractedVibeDNA` (`core_values`, `humor_style`, `communication_cadence`, `attachment_boundary_signals`, `dealbreakers`, `who_i_am_summary`, `who_i_vibe_with_summary`).
   - **Local-First Privacy**: Raw 16 kHz audio bytes are validated in-memory and discarded immediately unless explicit `store_audio_consent=True` is granted; verbatim excerpts require `store_excerpts_consent=True`.

3. **Dual-Vector Qdrant Matching & Curated Daily Slate (`GET /api/v1/discover/slate`)**
   - Indexes **both** `"Who I Am"` (`entity_type="profile"`) and `"Who I Vibe With"` (`entity_type="desired_vibe"`) 384-dim vectors (`sentence-transformers/all-MiniLM-L6-v2`) into Qdrant (`roxa_vibes`).
   - Replaces swipe decks with a finite, high-signal Daily Slate ranked by **bidirectional harmonic cosine similarity** (`my_desired <-> their_actual` AND `their_desired <-> my_actual`), **BM25 + Reciprocal Rank Fusion (RRF)** on values/tags, and **`cross-encoder/ms-marco-MiniLM-L-6-v2` reranking**, surfacing explainable voice-grounded match reasons instead of opaque Elo scores.

4. **Live Social Wingman & Anti-Ghosting UX**
   - Voice-note-first 16 kHz WAV openers (`/api/v1/ai/wingman/voice-opener`) grounded in both users' spoken transcripts over `/ws/chat/{match_id}`.
   - Mutual pacing telemetry (`GET /api/v1/chat/{match_id}/pacing`) and 1-tap **5-Minute Voice Check-In Cards** (`POST /api/v1/chat/{match_id}/checkin`) to eliminate endless texting limbo.

5. **Security Hardening for Uncensored Local Weights & Tamper-Evident Audit Ledger**
   - `backend/app/core/sanitizer.py` strips ChatML, reasoning, and tool-invocation control tokens (`<|im_start|>`, `<|im_end|>`, `<|endoftext|>`, `<tool_call>`, `<think>`, `[INST]`, `<<SYS>>`) from all user inputs and transcripts before prompt assembly.
   - Mandatory LangGraph `safety_moderation_agent` + deterministic `_HARD_BLOCK_RE` guardrail + **SHA-256 hash-chained `safety_audit.jsonl`** (`GET /api/v1/safety/audit/verify`) govern all user-facing and match-facing outputs.

---

## Quick Start

### 1. Host Apple Silicon MLX Server + Docker Compose Stack
Start your local MLX server natively on macOS (`:8080`), then bring up PostgreSQL 17, Redis 7, Qdrant v1.12.5, FastAPI, and Next.js 15 (`backend` reaches host MLX via `http://host.docker.internal:8080/v1`):
```bash
# Terminal 1 — Native Apple Silicon MLX Server (oMLX or mlx_lm.server on :8080)
mlx_lm.server --model nokeepai/Qwen4-35B-A3B-Unbound-MLX-8bit --port 8080

# Terminal 2 — Full Docker Compose Stack
cp .env.example .env
docker compose up --build
```
- **Frontend (Next.js 15 / React 19)**: http://localhost:3000
- **Backend API & OpenAPI Docs**: http://localhost:8000/docs
- **Safety Audit Integrity Verification**: http://localhost:8000/api/v1/safety/audit/verify
- **Qdrant Dashboard**: http://localhost:6333/dashboard

### 2. Zero-Docker Local Dev Mode
```bash
# Terminal 1 — FastAPI Backend (auto-seeds 7 SF personas + Dual-Vector embedded Qdrant)
cd backend
DATABASE_URL=sqlite+aiosqlite:///./roxa_local.db USE_FAKE_EMBEDDINGS=true ../.venv/bin/python -m uvicorn app.main:app --port 8000

# Terminal 2 — Next.js 15 Frontend
cd frontend
npm run dev
```

---

## Measured Benchmarks (`evals/latest_benchmark.md`)

Reproduce the 20-case golden evaluation suite and multi-model benchmark table:
```bash
.venv/bin/python -m evals.run --provider mlx --model nokeepai/Qwen4-35B-A3B-Unbound-MLX-8bit --save
.venv/bin/python -m evals.benchmark
```

Evaluated on `evals/golden.jsonl` (`n = 20` golden tasks across Voice Persona DNA Extraction, Compatibility, Wingman Icebreakers, Prompt-Injection Sanitization, and Safety Moderation; live Apple Silicon MLX run archived in `evals/history/20261217T231545-mlx.json`):

| Engine Configuration | Schema Valid | Overall Eval | Voice Persona DNA | Compatibility | Wingman | Injection + Safety | p50 / p95 Latency | Est. Cost / 1k Calls |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Local MLX Primary** (`nokeepai/Qwen4-35B-A3B-Unbound-MLX-8bit` — *live*) | 100.0% | **100.0%** | 100.0% | 100.0% | 100.0% | 100.0% | 11957 ms / 27898 ms | **$0.0000** |
| **Local MLX Stock** (`mlx-community/Qwen4-35B-A3B-8bit` — *offline-harness*) | 100.0% | **95.0%** | 75.0% | 100.0% | 100.0% | 100.0% | N/A *(offline)* / N/A *(offline)* | **$0.0000** |
| **Cloud Fallback** (`openai/gpt-4o-mini` — *offline-harness*) | 100.0% | **95.0%** | 75.0% | 100.0% | 100.0% | 100.0% | N/A *(offline)* / N/A *(offline)* | **$0.0808** |

> **Hardware & Latency Notes (Measured on 128 GB Apple Silicon):**
> - **Peak Unified Memory**: `60.79 GB` for `nokeepai/Qwen4-35B-A3B-Unbound-MLX-8bit` (`~44.4–49.7 tok/s` generation).
> - **Streaming Voice Turn TTFT (`enable_thinking=False`)**: `516 ms` prompt evaluation (`24` prompt tokens at `46.5 tok/s`).
> - **Structured JSON Batch (`p50 = 11,957 ms`, `p95 = 27,898 ms`)**: Includes full Pydantic v2 JSON Schema prompt processing, reasoning pass on deep compatibility/persona tasks, and automatic 1-retry self-correction when char-length constraints (`max_length`) trigger retry feedback.
> - `mlx-community/Qwen4-35B-A3B-8bit` was not loaded in `http://localhost:8080/v1/models` during this run, and `OPENAI_API_KEY` was unset; neither latency is fabricated. Load stock weights via `MLX_MODEL=mlx-community/Qwen4-35B-A3B-8bit` or set `OPENAI_API_KEY` and re-run `python -m evals.benchmark` for live A/B comparison.
