# AetherRSI

A small local workbench for coding agents: **send a message → it queues → an agent runs it → you watch, inject, or stop.**
The core does three things ― 💬 Messages, 📋 Tasks, 📂 Files. Everything else is an extension that speaks one protocol ([spec/custom.md](spec/custom.md)).
Python 3.9+ standard library only. No build step, no dependencies.

## Quick start ― free, with Gemini on Google AI Studio

```bash
pip install aether-rsi           # or from a clone: pip install .
export GEMINI_API_KEY=your-key   # a free key: https://aistudio.google.com/app/apikey
aether                           # http://127.0.0.1:8030/ ― offers a SampleProject on the first run
```

Then pick **Gemini (AI Studio)** in the composer and send a message. It comes with the core and needs nothing else installed.

- **Free:** make the key in AI Studio for a Google Cloud project **without billing**; its row then says *Free tier*. A key of a project
  with billing is charged for what it uses.
- ⚠️ **The free tier serves `gemini-3.8-flash`** (the default here), a light model: fine for questions and small edits, clearly weaker
  than Claude Opus 5.5 (below) at larger changes. It reads and writes files in the workspace only (no shell).
  The free tier has rate limits, and Google may use what is sent to improve its products: do not send what you would not share.
- To keep the key, put it in `settings.json` (beside the clone, or `~/.aether-rsi/settings.json` for a pip install):
  `{"env": {"GEMINI_API_KEY": "your-key"}}`. Another model: `AETHER_AISTUDIO_MODEL`. More: [its README](aether/fallback/agent/gemini/README.md).

Python 3.9+ on macOS, Linux or Windows (WSL). From a clone, `python3 -m aether` works too (`--workspace DIR`, `--port N`, `--reload`).
The **Echo** agent of the SampleProject runs without any key.

### A stronger agent on Vertex AI

| Agent | Model | Comes as | Needs |
|:--|:--|:--|:--|
| **Claude Code** | Claude Opus 5.5 | built in (`aether/fallback/agent/claude-code/`) | `claude` (Claude Code CLI) |

It is **for Google Cloud Vertex AI** (billed to your project). Before the first message, put the **path of a service-account key**
in `settings.json`:

```bash
aether setup vertex --project your-project-id --region global --key /abs/path/to/vertex-key.json
```

How to get the key and enable the models, step by step: [aether/fallback/agent/claude-code/README.md](aether/fallback/agent/claude-code/README.md).
Without `vertex` in `settings.json`, it is not switched to Vertex.

## Extensions

An extension is a folder with `aether.json`, put in `<workspace>/extensions/` or listed in `settings.json`. Check one with `aether check <folder>`.
List a Git repository instead of a folder (⚙ Settings › Extensions; private ones by Sign in with GitHub, SSH key or token) and every machine gets the same extensions: it is cloned and pulled into `~/.aether-rsi/repos/`. Where you may write, ⚙ › Push sends back what changed in the clone.
One agent can carry several settings (a model each): pick one under Send ▾ ([spec/agent.md](spec/agent.md#1-manifest-fields)).

```json
{ "extensions": ["https://github.com/you/my-extensions.git"] }
```

| Kind | What it is | Guide |
|:--|:--|:--|
| 👁 Preview | a page that shows a file type | [spec/preview.md](spec/preview.md) |
| 🤖 Agent | a program that reads and writes JSON lines | [spec/agent.md](spec/agent.md) |
| 🧩 App | a folder with a page and rules for the agent, opened here or in its own tab | [spec/app.md](spec/app.md) |

## Safe by default

Binds to 127.0.0.1, keeps agents out of the core and its data, and runs extension pages in sandboxed iframes.
A pip-installed core is always locked.

## More

- [spec/custom.md](spec/custom.md) ― customizing in general: the screen, start and workspace, settings.json, the manifest, pages and the bar, safety and the lock, the HTTP API, tests, releases
- [spec/preview.md](spec/preview.md) · [spec/agent.md](spec/agent.md) (voice, dispatch, the screen) · [spec/app.md](spec/app.md) ― each kind of extension, protocol v0.1 included
- `conformance/` ― the tests (`python3 -m unittest discover -s conformance -t .`)

Status: v0.1 draft. License: MIT ([LICENSE](LICENSE)).
