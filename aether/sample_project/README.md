# SampleProject

A workspace made by `aether init` (or the first `aether` start). 📂 Files shows this folder; agents work in it.

1. Click `apps/hello-app` in 📂 Files: the app opens. Select a line, ↪ quote it, and send “add an idea: …”.
2. Pick an agent in the composer: **Echo (demo)** needs nothing; **Gemini (AI Studio)** needs `GEMINI_API_KEY` (a free key works: the core's README, Quick start);
   **Claude Code** (Claude Opus 5.5) needs `claude` on the PATH and Vertex AI in `settings.json`.
3. Copy `apps/hello-app` to make your own app (change `id` in its `aether.json`), then `aether check apps/<yours>`.

| Folder | What is in it |
|:--|:--|
| `AGENTS.md` | Rules for any agent in this workspace: the core asks a new conversation to read it |
| `apps/hello-app/` | An app: `aether.json` (kind `app`) + `index.html` + `data.json` + `AGENTS.md` (the rules for any agent) |
| `extensions/preview/json-preview/` | A preview: JSON as a tree. Plain text comes with the core |
| `extensions/agent/echo-agent/` | An agent: Echo (demo). Gemini (AI Studio) and Claude Code come with the core |
| `samples/` | One file per preview feature, to try the previews (see `samples/README.md`) |

Add an extension by putting its folder under `extensions/<kind>/` and reloading the page; the two above are the samples to copy.
