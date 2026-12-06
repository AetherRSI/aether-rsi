# AetherRSI — 🧩 App: a folder with a page and rules for the agent

An app is a folder with an `aether.json` of `kind: "app"`: the person uses its page, the agent follows its rules.
Put apps under an extensions folder (`<extension>/app/<name>/`), so a repository listed in settings.json brings them to every machine.
Its page is sandboxed like a preview's and speaks the same messages ([custom.md §3](custom.md#3-pages-preview-and-app)); the fields every kind
has: [custom.md](custom.md#1-manifest). Other kinds: [👁 Preview](preview.md) · [🤖 Agent](agent.md).

```json
{ "aether": "0.1", "kind": "app", "id": "hello-app", "label": "Ideas board", "entry": "index.html", "agent_rules": "AGENTS.md", "external": false }
```

### Its own tab
An app should also work as a page of its own:
- Every app header bar includes a **↗ Open in new tab (external HTML)** button.
- A manifest may declare `"external": true`: opening the app automatically launches it in its own external browser tab.

The person uses `index.html` (it reads its own files with `aether.read("data.json")`); quote the folder and send, and the agent
is told to read `AGENTS.md` first. See the `aether/sample_project/apps/hello-app/` sample.
An app may give `"url": "http://127.0.0.1:<port>/"` instead of `entry` when a program on this machine serves its page (e.g. a simulator's live viewer on :8770):
clicking the folder opens that page in its own origin (through a relay the shell asks first, because the page would share AetherRSI's origin). See §3.0.

An app is placed under `extensions/` (for example by adding a repository with `"writable": true` in `settings.json`, which clones it into `<workspace>/extensions/<owner>-<repo>`) or elsewhere in the workspace. Clicking the folder runs the app; its files are
one click away (📁 Contents). Its page is served from `files/<path>/`, and `read` reads files inside the app's folder.
The bar above a running app is one group, in this order: 📁 Contents · 📊 log · 📎 quote the app · ↗ open in new tab / external HTML · 🔄 reload · ⬇▾ download (▾: with or without past data, Push · Pull of the Git repository it is in ―― none yet: ⚙ › Extensions › New repo opens with the folder). The app's own controls (`bar`) follow it.

### Outputs, export, import and archive

Keep user-facing deliverables (videos `.mp4`, slides `.pptx`, `.pdf`, or exported `.zip` archives) out of the app's Git history:
- **Visible workspace outputs (`<workspace>/extensions/outputs/<app-id>/`)**: server-backed apps (`start` / `stop`) receive `AETHER_WORKSPACE`, `AETHER_EXTENSIONS_DIR` and `AETHER_OUTPUT_DIR` (`<workspace>/extensions/outputs/<app-id>`) in their environment; sandboxed HTML pages can call `aether.export(name, arrayBuffer, mime)` to save bytes there without overwriting existing files (`{path}` comes back so `aether.open(path)` can preview them). Files placed under `extensions/outputs/` show in 📂 Files while staying outside any extension Git repository.
- **Export / Import / Archive controls in the app**: prefer explicit Export (`aether.download` / `aether.export`), Import (`<input type="file">`), and Archive (zip) buttons in the app UI for handing off deliverables and portable state. If an app keeps runs inside its own folder, list those paths in `.gitignore` and `history`.

An app that sends tasks (scripts in its folder, through `AETHER_URL`: [agent.md §4.1](agent.md#41-environment)) can give each a `ref`,
e.g. `sim-viewer/sessions/12#n7-3`: 📋 Tasks bundles them by the part before `#`, and each session runs one task at a time
([custom.md §5](custom.md#5-core-http-api-for-the-shell-extensions-do-not-call-it)).

## 1. Manifest fields

| Field | Rule |
|:--|:--|
| `entry` | A file inside the folder (relative, no `..`) |
| `url` | Instead of `entry`: a page that a program on this machine serves, `http://127.0.0.1:<port>/…` (or `localhost`, `[::1]`). See §3.0 |
| `agent_rules` | A file inside the folder with instructions for the agent (e.g. `AGENTS.md`). A quote of the app asks the agent to read it first ([agent.md §4.1](agent.md#41-environment)) |
| `external` | `true`: opens the app directly in an external browser tab upon launch (default: `false`, with ↗ always available in bar) |
| `ports` | Ports of servers on this machine the page may `fetch` through the shell (below), e.g. `[8771]`. Never the core's own port |
| `log` | Its log, a file inside the folder (e.g. `"logs/index.json"`): once the file is there, the bar shows 📊, which opens it in Files |
| `history` | Its past data: paths inside the folder (they need not exist yet), e.g. `["runs", "logs"]`. ⬇ leaves out venvs (`pyvenv.cfg`) always, and with "Without past data" also leaves out `history` paths (as empty folders), to try the app elsewhere |
| `start` | The command that starts its server, run in the folder, e.g. `["sh", "start.sh"]` or `["{python}", "start.py"]` (`{python}` expands to the core's Python). Needs `url` or `ports`. See §1.1 |
| `stop` | Optional command that stops its server, run in the folder, e.g. `["python3", "start.py", "stop"]`. Needs `start`. When present, leaving the app while its server answers asks whether to close (stop) it or keep it running, whoever started it (the shell, a bundle's launcher, or the core before a restart) |
| `run` | `true`: the page may start a task of its own when the person clicks (`aether.run(text, label, quote)`, [custom.md §3](custom.md)) ―― e.g. a ▶ Run beside a to-do. Without it a page only quotes and drafts; the person sends |

### 1.1 Start on first use (`start` / `stop`)

Opening the app while one of its ports (`url`'s, then `ports`) does not answer, the shell asks the core (`POST api/app/start`) and waits:
the core runs `start` once, in the folder, detached (its own session: the server outlives the core), with the core's environment and
settings.json `env`, its output in `<data>/logs/start-<…>.log`. A start is under way while the command runs, or for 60 s after it ended
well; the app is up when every port answers. A command that ends with an error, or ports still silent after 60 s, fail: the shell shows
why and the end of the log, and "Try again" runs it again. Two tabs opening it at once start it once. Make `start` do nothing when the
server already runs. Only in a workspace the person trusts (the command is its own code); else the shell says how to trust it.
When `stop` is declared and the core started the app, the shell asks before moving to another app, folder or file preview whether to
close the app (`POST api/app/stop`, running `stop` in the folder) or keep it running. Without `stop`, the core never stops what `start` started.

### fetch: a server on this machine (`ports`)

The page's message `fetch` (`id`, `url`, `method?`, `body?`, `contentType?`; `aether.fetch(url, {method, body, headers})`): the shell
fetches `http://127.0.0.1:<port>/…` for the page, `port` one of the manifest's `ports` (GET, or POST with a string body). Through a
relay it goes to the relay's `/proxy/<port>/` with the shell's cookies ―― the sandboxed page's own requests carry none (a `SameSite=Lax`
cookie is not sent from an opaque origin). When the page is on another host (Cloud Shell's web preview, a tunnel) the core fetches it:
`GET|POST api/port/<port>/<path>` with `X-Aether: 1` and `X-Aether-App: <the app's folder>`. The `reply` carries `status`,
`statusText`, `contentType` and `data` (an ArrayBuffer) instead of `text`.

#### 3.0 An app served by a program (`url`)

An app may name `url` instead of `entry`: a page that a program on this machine serves (a live viewer such as a simulator's).
The shell opens it in `<iframe sandbox="allow-scripts allow-same-origin allow-forms allow-modals allow-popups allow-downloads">`, so it
runs as it would in a tab of its own (modules, storage, its own requests). Only loopback hosts are allowed. Through a relay
(`…/proxy/<port>/`) the shell rewrites it to the same relay's `/proxy/<its port>/`. If that puts the page on the core's own origin, the
page could use the core's API, so the shell shows a warning and opens it only when the person presses ▶ (or offers a tab of its own).
If the program does not answer, the shell says so and offers 🔄. The page does not get the SDK's `open` message; quoting it works from the bar (📎).
