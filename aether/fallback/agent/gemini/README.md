# Gemini agent (built in) ― Google AI Studio, free tier included

The agent that comes with the core (`aether/fallback/agent/gemini/`). It calls the Gemini API with an API key from Google AI Studio,
in Python's standard library: nothing to install. A workspace that has its own `gemini` in `extensions/` uses that one instead.

## 1. A free key

1. Open https://aistudio.google.com/app/apikey with your Google account.
2. **Create API key** in a Google Cloud project **without billing** (a new project is simplest). If you already have a billing account,
   a new project may be linked to it: unlink it in the Cloud console (Billing → *Disable billing* for that project).
3. The key's row says *Free tier*. A project with billing makes it a paid key, charged for what it uses.

## 2. Give it to the core

Either in the environment of `aether` (`export GEMINI_API_KEY=…`) or, to keep it, in `settings.json` (beside the clone, or
`~/.aether-rsi/settings.json` for a pip install; the file is git-ignored):

```json
{"env": {"GEMINI_API_KEY": "your-key"}}
```

Then pick **Gemini (AI Studio)** in the composer.

## What to expect

- **Model:** `gemini-3.8-flash`, which the free tier serves. ⚠️ It is a light model: good for questions, reading code and small edits,
  clearly weaker than Claude Opus 5.5 on Vertex AI (the main README) at larger changes. Another model:
  `AETHER_AISTUDIO_MODEL` (a model the free tier does not serve fails at once and says so).
- **Busy:** when a job's first call finds the model busy (503 / 500 / 429) or silent for 60 s, the job moves to the next of
  `AETHER_AISTUDIO_FALLBACK` (default `gemini-3.8-flash,gemini-3.6-flash,gemini-3.5-flash-lite`; empty for none) and stays there.
  ⚙ Model access › Try it walks the same list and says OK when any of them answers.
- **Tools:** `list_files`, `read_file`, `write_file`, `replace_in_file`, inside the workspace only. No shell, no web. While the core is
  locked, writes into `protect` are refused (`"guard": true`).
- **Conversations:** one per task. The history stays on this machine in `~/.cache/aether-rsi/gemini/` (`XDG_CACHE_HOME`).
- **Free tier:** rate limits per minute and per day (the agent waits and retries a few times when it hits one), and Google may use
  what is sent to improve its products. Do not send what you would not share; a paid key changes that.
