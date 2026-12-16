# Roxa 2.0 — Where Social Energy Meets Real Chemistry

Roxa is a next-generation **Dating + Social Hybrid** web application replacing lonely, static swipe decks with a **Dual-Mode Discovery Feed**, **Multi-Agent AI Matchmaking & Wingman Coaching**, and **Live Local Hangouts**.

## Highlights
- **Dual-Mode Discovery Feed (`Dating` ❤️‍🔥 vs `Social` ⚡)**: Editorial moments, interactive **16 kHz WAV Voice Vibe waveform prompts**, and **Live Local Hangout cards** with spot capacity & 1-click RSVP.
- **Hybrid Semantic Matchmaking**: Local Hugging Face embeddings (`all-MiniLM-L6-v2`, 384-dim) stored in **Qdrant** with metadata filtering (`modes`, `city`), fused with **BM25 Reciprocal Rank Fusion (RRF)** and re-ordered by a local **Cross-Encoder Reranker** (`ms-marco-MiniLM-L-6-v2`).
- **LangGraph 3-Node Multi-Agent Vibe Engine (`Compatibility` → `Wingman/Icebreaker` → `Safety/Moderation`)**:
  - **Task-Based Hybrid Routing**: Lightweight tasks (`Safety/Moderation Agent`, `Vibe Auto-Tagger`) default to local **Ollama** (`llama3.1:8b` / `qwen2.5:14b`) and **automatically cascade to OpenAI / Anthropic cloud APIs** if local inference is offline or fails strict Pydantic v2 validation.
- **Real-Time WebSocket Chat + AI Wingman**: Live 1-on-1 rooms (`/ws/chat/{match_id}`), typing indicators, Redis presence/caching/rate-limiting, 1-click **Catch Me Up** thread recap, and a tamper-evident **SHA-256 hash-chained Trust & Safety Audit Ledger**.
- **Observability & Automated Evals**: OpenTelemetry FastAPI + LLM span tracing and a golden-dataset benchmark suite (`/evals`).

## Quick Start (Docker Compose)
```bash
cp .env.example .env
docker compose up --build
```
- **Frontend (Next.js App Router)**: http://localhost:3000
- **Backend API & OpenAPI Docs**: http://localhost:8000/docs
- **Qdrant Dashboard**: http://localhost:6333/dashboard

## Local Dev (Zero-Docker Instant Mode)
```bash
# Terminal 1 — FastAPI Backend (auto-seeds 7 SF demo personas + embedded Qdrant)
cd backend
DATABASE_URL=sqlite+aiosqlite:///./roxa_local.db USE_FAKE_EMBEDDINGS=true ../.venv/bin/python -m uvicorn app.main:app --port 8000

# Terminal 2 — Next.js Frontend
cd frontend
npm run dev
```

## AI Evals & Local-vs-Cloud Benchmark Table
Run the 12-case golden evaluation suite across Local Ollama, Cloud (`gpt-4o-mini` / `claude-sonnet-4-5`), and Hybrid Task-Routed mode:
```bash
python -m evals.run --save
python -m evals.benchmark --local-model llama3.1:8b --cloud-provider openai --cloud-model gpt-4o-mini
```
Outputs a paste-ready Markdown comparison table (`Schema Pass Rate`, `Eval Score`, `p95 Latency`, `Est. Cost / 1k Calls`) to `evals/latest_benchmark.md`.
