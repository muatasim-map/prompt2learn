# Prompt2Learn

Prompt2Learn (P2L.ai) turns a lesson question into an original, narrated animated video. You type a topic, review the script and storyboard, approve it, and the backend writes Manim scenes, checks them, renders them, adds a voice-over and captions, and assembles one MP4.

- **Backend** (`backend/`): Python 3.10+, Flask, Manim Community Edition, FFmpeg.
- **Frontend** (`frontend/`): React + TypeScript + Vite, served by Flask after `npm run build`.
- **Models:** Gemini 3.5 Flash Lite (medium or high thinking), GPT-6.2 Sol, GPT-6.1 Terra, GPT-6 Luna, or a hybrid of a story model and a coder model.

## Defaults

The Studio and the API open on the same settings, so a new lesson starts the same way every time:

| Setting | Default |
|---|---|
| Model | Gemini 3.5 Flash Lite Medium |
| Video length | 2 minutes |
| Script and scene caches | bypassed (a new lesson reflects the latest code) |

## Quick start

Requirements: Python 3.10+, Node 20+, FFmpeg on the PATH, and a Gemini API key.

```powershell
# 1. Backend
cd backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env          # then add GEMINI_API_KEY (and any other keys you use)

# 2. Frontend (once, and again after UI changes)
cd ..\frontend
npm install
npm run build

# 3. Run
cd ..\backend
.venv\Scripts\python.exe run.py    # Studio at http://localhost:5000
```

For UI work, run `npm run dev` in `frontend/` (http://localhost:5173, proxies the API to Flask on :5000).

## Run the tests

```powershell
cd backend ; .venv\Scripts\python.exe -m pytest      # backend, fully mocked, no paid calls
cd ..\frontend ; npm test                            # Studio logic and components
```

## Docker

```powershell
docker compose up --build        # Studio at http://localhost:5000, media kept in ./media
```

## Repository layout

```
backend/p2l/        the application, split by responsibility (see CODEBASE_MAP.md)
backend/p2l_runtime modules the Manim render subprocess imports by bare name
backend/tests/      pytest suite (mocked providers)
frontend/           Studio UI
docs/               architecture, decisions, quality log, testing
evals/              benchmark lesson cases
media/              generated jobs and caches (created at runtime, not in git)
```

## Where to read next

| If you want to... | Read |
|---|---|
| work on the code (human or AI agent) | [AGENTS.md](AGENTS.md) |
| find where something lives | [CODEBASE_MAP.md](CODEBASE_MAP.md) |
| understand how a lesson becomes a video | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| know why something is the way it is | [docs/DECISIONS.md](docs/DECISIONS.md) |
| see known video defects and fixes | [docs/QUALITY_LOG.md](docs/QUALITY_LOG.md) |
| test a change, including paid runs | [docs/TESTING.md](docs/TESTING.md) |

## Safety

API keys live only in `backend/.env`, which git ignores. Never paste a key into a prompt, log, test or commit. Live model calls cost money and are only run with explicit approval (see AGENTS.md).
