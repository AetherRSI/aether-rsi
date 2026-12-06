// AetherRSI shell: ① 📋 Tasks (🧭 All · 🔄 In progress bundled by session · 👀 To review · ✅ Done) over the conversation of one task (or 🧭 All) · ② the panel (📂 Files) · ③ the composer.
// Survives a reload: the open task is the URL's #task=<id>, the draft of each conversation, quotes, the line between tasks and conversation, panel width and open folders live in localStorage.
// Previews and apps run in sandboxed iframes and talk to this page only through postMessage (spec/custom.md §3).
const $ = (s) => document.querySelector(s);
// Icons are one-colour Material icons (icons.js, 2026-10-24 "use these icons everywhere, each a simple single colour"):
// a string that starts with a known emoji ("📎 Quote", "❌ " + error) draws that emoji as the icon, and tooltips drop it. The data keeps its emoji
// (quote labels "📄 a.md", agent steps "📜 …" are words the agent reads too) ―― only the drawing changes. Arrows are typography inside a sentence:
// they become an icon only when they stand alone (a ← button)
const lead = (k) => {
  if (typeof k !== "string" || (/^[←→↑↓]/.test(k) && !/^[←→↑↓]$/.test(k.trim()))) return [k];
  const [s, w] = muiLead(k);
  if (!s) return [k];
  if (w) s.classList.add("lead");
  return w ? [s, w] : [s];
};
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null && v !== false) k.startsWith("on") ? e.addEventListener(k.slice(2), v) : e.setAttribute(k, k === "title" || k === "aria-label" ? muiPlain(v) : v);
  e.append(...kids.flat(Infinity).filter((k) => k != null && k !== false).flatMap(lead));   // any depth: [icon, words] may sit inside a list of kids
  return e;
};
const LS = localStorage, POLL = 1000;
const LOOPBACK = /^https?:\/\/(127\.0\.0\.1|localhost|\[::1\]):\d{1,5}\//;   // a server on this machine (the same hosts as aether.json "url")
const LOOPBACK_WS = /^wss?:\/\/(127\.0\.0\.1|localhost|\[::1\]):\d{1,5}(\/|$)/;
const FRAME_WS = new Map();
const short = (s, n = 30) => (s.length > n ? `${s.slice(0, n)}…` : s);
let INFO = null, DEST = null, AGENT = "", REV = -1, RELOADING = false;   // RELOADING: --reload holds the queue to swap in new code
let QUOTES = JSON.parse(LS.aetherQuotes || "[]");   // [{n?, label, text, path?, rules?, task?, job?, inject?|append?|edit?, tid?}]

async function api(path, body) {   // relative paths: the same behind a proxy prefix
  const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json", "X-Aether": "1" }, body: JSON.stringify(body) } : {});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { if (r.status === 423 && j.hold) holdRefresh(true); throw Object.assign(new Error(j.error || r.statusText), { body: j }); }
  return j;
}
// 🔒 Hold (settings.json hold, spec/custom.md §6.1): another tool says this machine must not take new work now (2026-11-09 "instead of stopping
// Windows, show 'working on the Mac' with a take-over button"). A modal says who has it and since when; ⏏ View only folds it to a bar.
let HOLD = { stamp: 0, taking: false, view: false };
async function holdRefresh(open) {
  let s; try { s = await api("api/hold"); } catch (e) { console.error(e); return; }
  if (open) HOLD.view = false;
  drawHold(s);
}
function holdTime(iso) { const d = iso ? new Date(iso) : null; return d && !isNaN(d) ? d.toLocaleString([], { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" }) : ""; }
function drawHold(s) {
  let w = $("#hold"), bar = $("#holdbar");
  const h = s.held;
  if (!h) { w?.remove(); bar?.remove(); HOLD.view = false; clearTimeout(HOLD.timer); return; }
  if (!w) { w = el("div", { id: "hold", role: "dialog", "aria-modal": "true", "aria-labelledby": "holdt" }); document.body.append(w); }
  if (!bar) { bar = el("button", { id: "holdbar", type: "button", onclick: () => { HOLD.view = false; holdRefresh(); } }); document.body.append(bar); }
  const until = h.taking?.until ? new Date(h.taking.until) : null, waiting = s.taking || (until && until > new Date());
  const take = async (kind) => {   // "take" | "force" | "check" (look again now: the tool's own round, e.g. ssync tick)
    try { await api("api/hold/take", kind === "take" ? {} : { [kind]: true }); } catch (e) { alert(e.message); }
    holdRefresh();
  };
  const since = holdTime(h.since), p = s.progress;
  w.replaceChildren(el("div", { class: "holdcard" },
    el("h2", { id: "holdt" }, mui("Lock"), h.title),
    h.text && el("p", {}, h.text),
    since && el("p", { class: "holdsince", title: h.since }, mui("History", { class: "inl" }), ` ${since}`),
    waiting && (h.taking?.text || until || !p) && el("p", { class: "holdbusy" }, el("span", { class: "holdspin" }), h.taking?.text || (until ? `… ${holdTime(h.taking.until)}` : "…")),   // a bare "…" over the progress says nothing more
    p && holdProgress(p),
    !waiting && h.failed && el("p", { class: "holdfail" }, mui("Warning", { class: "inl" }), ` ${h.failed.why || ""}`),
    s.busy.length ? el("p", { class: "holdsince", title: "Jobs that run or wait on this machine" }, mui("Assignment", { class: "inl" }), ` ${s.busy.length}`) : null,
    el("div", { class: "holdbtns" },
      h.can_take && el("button", { type: "button", class: "holdtake", disabled: waiting ? "" : null, onclick: () => take("take") }, mui("LockOpen"), h.take_label),
      h.can_check && el("button", { type: "button", class: "holdcheck", disabled: waiting ? "" : null, onclick: () => take("check") }, mui("Refresh"), h.check_label),
      h.can_force && h.failed && !waiting && el("button", { type: "button", class: "holdforce", title: h.force_note || h.force_label, onclick: () => { if (confirm(h.force_note ? `${h.force_label}\n\n${h.force_note}` : `${h.force_label}?`)) take("force"); } }, mui("Warning"), h.force_label),
      el("button", { type: "button", class: "holdview", onclick: () => { HOLD.view = true; drawHold(s); } }, mui("Visibility"), h.view_label))));
  const pct = p?.phase === "copying" ? holdPct(p) : null;
  bar.replaceChildren(mui("Lock"), ` ${h.title}`, since ? ` · ${since}` : "", pct != null ? ` · ${pct}%` : waiting || p ? " · …" : "", el("u", {}, h.can_take ? h.take_label : ""));
  bar.title = h.text;
  w.hidden = HOLD.view; bar.hidden = !HOLD.view;
  // /api/poll moves only when the hold file or the command changes: while a command runs or a copy is under way, read again every second
  clearTimeout(HOLD.timer);
  if (waiting || p) HOLD.timer = setTimeout(() => holdRefresh(), 1000);
}
// The tool's progress file (settings.json hold.progress): pull = ↓ (into this machine), push = ↑. Numbers only, no words of the core's own
function holdPct(p) {
  const [d, t] = p.bytes_total ? [p.bytes_done, p.bytes_total] : [p.files_done, p.files_total];
  return t ? Math.min(100, Math.floor((100 * (d || 0)) / t)) : null;
}
function holdProgress(p) {
  const dir = mui(p.op === "push" ? "ArrowUpward" : "ArrowDownward", { class: "inl" });
  if (p.phase === "error") return el("p", { class: "holdfail holdprog", title: p.op || "" }, mui("Warning", { class: "inl" }), dir, ` ${p.error || ""}`);
  const pct = p.phase === "copying" ? holdPct(p) : null;
  const n = p.files_total != null ? `${p.files_done || 0} / ${p.files_total}` : "";
  const b = p.bytes_total ? `${kb(p.bytes_done || 0)} / ${kb(p.bytes_total)}` : "";
  return el("div", { class: "holdprog", title: `${p.op || ""} ${p.phase || ""}`.trim() },
    el("div", { class: "holdprogrow" }, dir, pct == null ? el("span", { class: "holdspin" }) : el("b", {}, `${pct}%`), el("span", {}, [n, b].filter(Boolean).join(" · "))),
    el("div", { class: "holdprogbar" + (pct == null ? " indet" : "") }, el("i", { style: pct == null ? "" : `width:${pct}%` })),
    p.current && el("div", { class: "holdprogcur", title: p.current }, p.current));
}
// Another session's running job is editing a file this message quotes (409 conflict): the person approves before it is sent (2026-10-18
// "when a message would change a task another task is editing, ask the person first"). Approved → the same request again with confirm: true.
// A new message can instead wait in that task's queue (2026-10-24 "can there be a button to put it in the editing task's queue?"): its session
// runs one job at a time, so it starts after the edit, in the same conversation ―― no confirm needed for that one.
function approve(hits, what, queue) {   // → "ok" · "q<i>" (wait in hits[i]'s queue) · anything else: no
  const d = $("#okdlg");
  $("#okwhat").textContent = what;
  $("#oklist").replaceChildren(...hits.map((h, i) => el("li", {}, el("b", {}, `▶ ${h.title || h.task}`), " is editing ", ...h.paths.map((x, k) => [k ? ", " : "", el("code", {}, x)]),
    queue && el("button", { value: `q${i}`, class: "okq", title: `Wait in this task's queue: it runs after the job editing it now, in the same conversation`, "aria-label": `Queue after ${h.title || h.task}` },
      mui("PlaylistAdd"), "Queue after it"))));
  return new Promise((done) => {
    d.onclose = () => done(d.returnValue);
    d.returnValue = ""; d.showModal(); $("#okno").focus();   // the safe choice has the focus
  });
}
async function approved(path, body, what) {   // api() with the approval step in between
  try { return await api(path, body); }
  catch (e) {
    if (!(e.body && e.body.conflict)) throw e;
    const hits = e.body.conflict, plain = path === "api/send" && "agent" in body;   // a message of its own (not ↪ / ➕ / ✎): it may join the editing task
    const how = await approve(hits, what, plain), h = plain && /^q\d+$/.test(how) && hits[+how.slice(1)];
    if (h) return approved(path, { ...body, task: h.task, parallel: false }, what);   // another session that edits it too still asks
    if (how !== "ok") return null;   // null: the person said no ―― nothing was sent
    return api(path, { ...body, confirm: true });
  }
}
const agentOf = (id) => INFO.agents.find((a) => a.id === id) || { id, label: id || "agent" };
const agentMark = (id) => {   // the manifest's icon where room is short, else the label. One colour: the logo's shape filled with the text colour (a mask)
  const a = agentOf(id);
  return a.icon ? el("span", { class: "amark", role: "img", "aria-label": a.label, title: a.label, style: `--mask:url("${encodeURI(a.icon)}")` }) : a.label;
};   // the manifest's icon where room is short, else the label
// A variant's (or an axis option's) mark: its manifest icon (a Material name) or mark (up to 2 characters, a chemical symbol), so Send shows
// which setting is picked without words (2026-12-06 "make the icon show what is picked"). null when it has neither
const pickBadge = (o) => {
  if (o?.icon && MUI[o.icon]) return mui(o.icon, { class: "abadge" });
  return o?.mark ? el("span", { class: "abadge abadge-mark", "aria-hidden": "true" }, o.mark) : null;
};
const pickBadges = (id) => {   // the picked setting's marks: one per axis (model, effort), else the variant's own
  const a = agentOf(id), v = variantOf(id);
  if (!v) return [];
  const parts = v.id.split(".");
  if (a.axes?.length === parts.length) return a.axes.map((x, k) => pickBadge(x.options.find((o) => o.id === parts[k]))).filter(Boolean);
  return [pickBadge(v)].filter(Boolean);
};
const agentBadge = (id) => { const a = agentOf(id); return a.icon ? [agentMark(id), ` ${a.label.replace(/^\P{L}+/u, "")}`] : [a.label]; };   // icon + name, the label's emoji dropped (2026-10-22 "use the agent's own icon here too")
async function copyText(text, btn) {   // the copy icon → a check (or a cross) for a moment
  let ok = true;
  try { await navigator.clipboard.writeText(text); }
  catch {   // no clipboard API (an http origin that is not localhost): the old way
    const t = el("textarea", { readonly: "", style: "position:fixed;opacity:0" }); t.value = text; document.body.append(t); t.select();
    ok = document.execCommand("copy"); t.remove();
  }
  btn._kids ||= [...btn.childNodes]; btn.replaceChildren(mui(ok ? "Check" : "Close"));
  clearTimeout(btn._t); btn._t = setTimeout(() => { btn.replaceChildren(...btn._kids); }, 1500);
}
const copyBtn = (get, tip, attrs = {}) => el("button", { type: "button", class: "copy", title: tip, "aria-label": tip, ...attrs,
  onclick: (e) => { e.stopPropagation(); copyText(get(), e.currentTarget); } }, mui("ContentCopy"));

// ---------- ③ composer: destination, quotes (@n), inject ----------
const target = (q) => q.inject || q.append || q.edit;   // the one job what you send goes to: ↪ into a running one, ➕ / ✎ onto a waiting one
const mentionable = (q) => !target(q);
const AT = /(^|[^\w@])@(\d+)(?!\d)/g;
const atOf = (n) => new RegExp(`(^|[^\\w@])@${n}(?!\\d)`, "g");
function numbered(qs) { let top = Math.max(0, ...qs.map((q) => q.n || 0)); return qs.map((q) => (!mentionable(q) || q.n ? q : { ...q, n: ++top })); }   // numbers never shift, so @n in the text stays valid
const quoteName = (q) => (q.inject ? `↪ Inject into: ${q.label}` : q.append ? `➕ Add to the queued: ${q.label}` : q.edit ? `✎ Edit the queued: ${q.label}`
  : q.job ? `🧭 Previous: ${q.label}` : q.task ? `📋 ${q.label}` : q.label);
function setQuotes(qs) {
  qs = numbered(qs);
  const gone = QUOTES.filter((q) => q.n && !qs.some((x) => x.n === q.n)), ta = $("#say");   // a removed chip's @n becomes its name
  const v = gone.reduce((s, q) => s.replace(atOf(q.n), (_, p) => `${p}"${q.label}"`), ta.value);
  if (v !== ta.value) { ta.value = LS.aetherDraft = v; growSay(); }
  QUOTES = qs; LS.aetherQuotes = JSON.stringify(qs); drawDest(); drawMic();
}
// On a phone the focus opens the keyboard over what was just quoted: the person reads first and taps ③ when they decide to write (2026-10-27
// "on a phone, tapping a task quotes it but does not focus the input ―― let me read first"). ✎ Edit still focuses: it is pressed to write
const touchOnly = () => matchMedia("(hover: none) and (pointer: coarse)").matches;
function focusSay() { if (!touchOnly()) $("#say").focus(); }
function addQuotes(qs) {   // the same thing is quoted once (and keeps its number)
  const same = (q, x) => (q.task || x.task ? q.task === x.task : q.text === x.text && q.label === x.label);
  setQuotes([...QUOTES.filter((q) => !qs.some((x) => same(q, x))), ...qs.map((x) => { const o = QUOTES.find((q) => same(q, x)); return o && o.n ? { ...x, n: o.n } : x; })]);
  mention(qs.map((x) => QUOTES.find((q) => same(q, x))));
  focusSay();
}
// Every quote taken puts its @n where the cursor of ③ is, again if it was quoted before (2026-10-24 "after a clip, always insert the @ where the cursor of the message box is").
// The textarea keeps its caret while another pane has the focus, so a 📎 pressed in the explorer or a preview lands where the person left off
function mention(qs) { qs.filter((q) => q && q.n).forEach((q) => insertAt(q.n, 0, touchOnly())); }
function clearQuotes() {   // the ✕ of every chip at once (the 📨 To: stays): each @n in the text becomes its name, a pasted image's file goes
  const was = QUOTES;
  setQuotes([]);
  was.filter((q) => q.paste).forEach((q) => api(`api/paste/${q.paste}/drop`, {}).catch(() => {}));
  $("#say").focus();
}
function chip(text, tip, off, cls, n, img) {   // img: a thumbnail before the text (a pasted image). text: a string, or parts each drawn with its own head icon
  const x = el("button", { type: "button", "aria-label": tip, onclick: off }, "✕"), pic = img ? el("img", { class: "qimg", src: img, alt: "" }) : null;
  const all = [text].flat().join("");
  if (!n) return el("span", { class: cls, title: all }, pic, el("span", {}, text), x);
  const at = el("b", { class: "at", role: "button", tabindex: "0", "aria-label": `Insert @${n}`, onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); insertAt(n); } } }, `@${n}`);
  return el("span", { class: `${cls} mention`, title: `${all}\nClick to insert @${n} at the cursor`, onclick: (e) => { if (!e.target.closest("button")) insertAt(n); } }, at, pic, el("span", {}, text), x);
}
function drawDest() {
  const d = $("#dest");
  d.hidden = !DEST && !QUOTES.length;
  d.replaceChildren(...(DEST ? [chip(["📨 To: ", DEST.title], "Remove the destination (back to 🧭 All)", () => openView(null), "chip")] : []),
    ...QUOTES.map((q, i) => chip(quoteName(q), q.edit ? "Stop editing (the queued message stays as it was)" : q.paste ? "Remove the image (its file goes too)" : "Remove the quote",
      () => { setQuotes(QUOTES.filter((_, k) => k !== i)); if (q.paste) api(`api/paste/${q.paste}/drop`, {}).catch(() => {}); },   // a message that still quotes it keeps it (the server checks)
      q.inject ? "chip quote inject" : q.append || q.edit ? "chip quote queued" : "chip quote", q.n || 0, q.paste ? `api/paste/${q.paste}` : null)),
    ...(QUOTES.length > 1 ? [el("button", { type: "button", id: "qclear", title: `Remove all ${QUOTES.length} quotes`, onclick: clearQuotes }, mui("ClearAll"), el("span", {}, "Clear all"))] : []));   // replaceChildren draws a null as the text "null"
}
// A pasted image (Cmd+V in ③) becomes a quote "🖼 Pasted image n" holding its file's absolute path, and @n goes where the cursor is.
// The file is kept outside the workspace and swept by the server (paste.py), so nothing piles up. Shrunk first to 1568 px on its long
// side, what the model would do anyway, so a Retina screenshot stays far below the 5 MB an image may weigh.
const PASTED = /[0-9a-f]{16}\.(?:png|jpg|gif|webp)$/;
async function shrink(blob, side = 1568, cap = 3_700_000) {
  const bm = await createImageBitmap(blob), k = Math.min(1, side / Math.max(bm.width, bm.height));
  if (k === 1 && blob.size <= cap && /^image\/(png|jpeg|gif|webp)$/.test(blob.type)) return blob;
  const c = el("canvas", { width: Math.round(bm.width * k), height: Math.round(bm.height * k) });
  c.getContext("2d").drawImage(bm, 0, 0, c.width, c.height);
  const as = (type, q) => new Promise((done) => c.toBlob(done, type, q));
  const png = await as("image/png");
  return png.size <= cap ? png : as("image/jpeg", 0.9);   // a photo: JPEG
}
async function pasteImages(e) {
  const imgs = [...(e.clipboardData?.items || [])].filter((x) => x.kind === "file" && x.type.startsWith("image/")).map((x) => x.getAsFile());
  if (!imgs.length || e.clipboardData.types.includes("text/plain")) return;   // text with a picture of itself (cells, slides): the text
  e.preventDefault();
  for (const f of imgs) {
    try {
      const b = await shrink(f), r = await fetch("api/paste", { method: "POST", headers: { "Content-Type": b.type, "X-Aether": "1" }, body: b });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || r.statusText);
      addQuotes([{ label: `🖼 Pasted image ${QUOTES.filter((q) => q.paste).length + 1}`, text: j.path, paste: j.name }]);   // @n goes in with it
    } catch (err) { alert(`The image could not be pasted: ${err.message}`); }
  }
}
let COMPOSING = false;   // an IME holds marked text in ③ (compositionstart … compositionend): nothing touches the box or the page then (composerEvents)
function growSay(max = 6, typed = false) {   // grow with the text; past `max` lines it scrolls inside. typed: a keystroke ―― written only when a line came or went
  const ta = $("#say"); if (!ta.offsetParent || COMPOSING) return;
  const n = ta.value.length, fewer = n < (ta._n ?? n); ta._n = n;
  // still fits (or already scrolls inside) and nothing was deleted: no write at all, so a composition the events failed to report is not ended either
  if (typed && !fewer && ta.style.height && (ta.style.overflowY === "auto" || ta.scrollHeight <= ta.clientHeight + 1)) return;
  const cs = getComputedStyle(ta), bd = parseFloat(cs.borderTopWidth) + parseFloat(cs.borderBottomWidth);
  const lim = parseFloat(cs.lineHeight) * max + parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom) + bd, st = ta.scrollTop;
  ta.style.height = "auto"; const h = ta.scrollHeight + bd;
  ta.style.height = `${Math.min(h, lim)}px`; ta.style.overflowY = h > lim + 1 ? "auto" : "hidden";
  const to = document.activeElement === ta && ta.selectionEnd === ta.value.length ? ta.scrollHeight : st;
  if (Math.abs(Math.min(to, ta.scrollHeight - ta.clientHeight) - ta.scrollTop) > 1) ta.scrollTop = to;
}
let LINKHASH = "";   // set by linkOpen while it opens a row: the #… of the link, for an app
let CARET = null;   // [start, end] of ③ when it lost the focus; null: never placed (an @ goes at the end)
function insertAt(n, drop = 0, still = false) {   // "@n " at the cursor (drop: the @ typed to open the menu; still: the focus stays where it is, the next @ goes after this one)
  const ta = $("#say"), v = ta.value;
  let [a, b] = document.activeElement === ta || drop ? [Math.max(0, ta.selectionStart - drop), ta.selectionEnd] : CARET ? CARET.map((x) => Math.min(x, v.length)) : [v.length, v.length];
  const pre = v.slice(0, a), post = v.slice(b), ins = `${/[\w@]$/.test(pre) ? " " : ""}@${n}${/^\s/.test(post) ? "" : " "}`;
  ta.value = LS.aetherDraft = pre + ins + post;
  const at = a + ins.length;
  if (still) CARET = [at, at]; else { ta.focus(); ta.selectionStart = ta.selectionEnd = at; }
  growSay(); closeAt();
}
function addJob(j) {   // ↪ Quote on a finished job: continue that task, with the instruction (and the head of the reply) quoted
  if ((j.task || "") !== ((DEST && DEST.id) || "")) openView({ id: j.task, title: j.title || j.task });
  const flat = (s) => String(s || "").replace(/\s+/g, " ").trim(), text = flat(j.text), reply = flat(j.reply);
  const body = `${short(text, 400)}${reply ? ` → reply: ${short(reply, 200)}` : ""}`;
  const o = QUOTES.find((q) => q.job === j.id);
  setQuotes([...QUOTES.filter((q) => q.job !== j.id && !target(q)), { label: short(text), text: body, job: j.id, ...(o && o.n ? { n: o.n } : {}) }]);
  showLog(); mention([QUOTES.find((q) => q.job === j.id)]); focusSay();
}
function addInject(j) {   // ↪ Quote on a running job: what you send next goes into that conversation
  if ((j.task || "") !== ((DEST && DEST.id) || "")) openView({ id: j.task, title: j.title || j.task });
  setQuotes([...QUOTES.filter((q) => !target(q)), { label: short(j.title || j.text), text: "", inject: j.id, tid: j.task, ...(agentOf(j.agent).audio ? { audio: true } : {}) }]);
  showLog(); focusSay();
}
function addQueued(j) {   // 📎 on a waiting job: what you send is added to it (it keeps its place in the queue)
  if ((j.task || "") !== ((DEST && DEST.id) || "")) openView({ id: j.task, title: j.title || j.task });
  setQuotes([...QUOTES.filter((q) => !target(q)), { label: short(String(j.text || "").trim().split("\n")[0] || j.title), text: "", append: j.id, tid: j.task }]);
  showLog(); focusSay();
}
function editJob(j) {   // ✎ on a waiting job: ③ gets its text and quotes back; sending rewrites it in place
  const ta = $("#say"), text = String(j.text || "");
  if (ta.value.trim() && ta.value.trim() !== text.trim() && !confirm("Replace what is in ③ with this queued message to edit it?")) return;
  if ((j.task || "") !== ((DEST && DEST.id) || "")) openView({ id: j.task, title: j.title || j.task });
  const qs = quotesOf(j.prompt || "").map((q) => { const s = srcOf(q); return { label: q.label, text: q.text, ...(q.at ? { n: q.at } : {}), ...(q.rules ? { rules: q.rules } : {}), ...(s ? { path: s.path } : {}) }; });
  QUOTES = []; ta.value = LS.aetherDraft = text;   // not setQuotes: the chips that leave must not rewrite the @n of the text coming in
  setQuotes([{ label: short(text.trim().split("\n")[0] || j.title), text: "", edit: j.id, tid: j.task }, ...qs]);
  growSay(); showLog(); ta.focus(); ta.selectionStart = ta.selectionEnd = ta.value.length;
}

// @ menu: ↑↓ to pick, Enter/Tab to insert, Esc to close (not while composing with an IME)
let atSel = 0;
function closeAt() { $("#atmenu").hidden = true; $("#say").removeAttribute("aria-activedescendant"); }
function drawAt() {
  const ta = $("#say"), c = ta.selectionStart, v = ta.value, qs = QUOTES.filter((q) => q.n), m = $("#atmenu");
  if (!qs.length || c !== ta.selectionEnd || !/[@＠]/.test(v[c - 1] || "") || /[\w@＠]/.test(v[c - 2] || "")) return closeAt();
  atSel = Math.min(atSel, qs.length - 1);
  m.replaceChildren(...qs.map((q, k) => el("button", { type: "button", role: "option", id: `at-${q.n}`, "aria-selected": String(k === atSel), "data-n": String(q.n), title: q.text,
    onmousedown: (e) => e.preventDefault(), onclick: () => insertAt(q.n, 1) }, el("b", {}, `@${q.n}`), el("span", {}, quoteName(q)))));
  m.hidden = false;
  ta.setAttribute("aria-activedescendant", `at-${qs[atSel].n}`);
}

// ---------- send ----------
// The pick is the core's default (config.json "agent"), not this browser's: senders that name no agent (spawn.py, another tab or address)
// get the same one (2026-10-22 "it says Gemini but Claude Code ran" ―― it lived in localStorage and the core still said claude-code)
async function setAgent(id, save = false) {
  const ok = INFO.agents.filter((a) => !a.disabled);
  AGENT = ok.some((a) => a.id === id) ? id : INFO.agent;
  const parts = (agentOf(AGENT).variant || "").split(".");
  $("#agents").querySelectorAll("button[data-agent]").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.agent === AGENT && ("axis" in b.dataset ? parts[+b.dataset.axis] === b.dataset.opt
    : !("variant" in b.dataset) || b.dataset.variant === (agentOf(AGENT).variant || "")))));
  const v = variantOf(AGENT);   // one agent, several settings (a model each): the one picked shows beside its logo
  // arrow_upward + the agent's logo, icons only (2026-10-22 "make Send an ↑ and the agent's logo"; 2026-12-06 "icons only"):
  // the agent and its setting are words in the button's tooltip; an agent with no logo gets the Material SmartToy. The setting picked shows
  // as its marks after the logo (pickBadges: Speed, Ne, the signal bars of the effort)
  const mark = agentOf(AGENT).icon ? agentMark(AGENT) : mui("SmartToy");
  mark.removeAttribute("title");   // the button's tooltip (agent · setting) shows, not the logo's name alone
  // one icon of a fixed size (2026-12-06 "one agent icon of a fixed size, the setting told by small differences inside it"): the setting's marks sit small in
  // its right corners over the logo ―― one at the bottom; two (model, effort) at the top and the bottom ―― so Send keeps one width whatever is picked
  const marks = pickBadges(AGENT).slice(-2);
  marks.forEach((b, k) => b.classList.add(marks.length > 1 && k === 0 ? "at-top" : "at-bottom"));
  $("#send .agent").replaceChildren(el("span", { class: "aicon" }, mark, ...marks));
  $("#send").title = muiPlain(`Send to ${agentOf(AGENT).label}${v ? ` · ${v.label}` : ""} (▾ to switch)`);
  $("#send").setAttribute("aria-label", $("#send").title);
  drawMic();
  if (save && AGENT !== INFO.agent) {
    try { INFO.agent = (await api("api/config", { agent: AGENT })).agent; }
    catch (e) { bubble("bot", `❌ Could not save the agent choice: ${e.message}`); }
  }
}
const variantOf = (id) => { const a = agentOf(id); return (a.variants || []).find((v) => v.id === a.variant) || null; };
async function setVariant(id, variant) {   // the setting picked for that agent: kept by the core (config.json variant), so every tab and spawn.py send with it
  const a = agentOf(id), was = a.variant || "";
  a.variant = variant; setAgent(id);
  try { await api("api/config", { variant: { agent: id, variant } }); }
  catch (e) { a.variant = was; setAgent(id); bubble("bot", `❌ Could not save the setting: ${e.message}`); }
}
async function pullAgent() {   // back to this tab: another tab (or address) may have picked since
  try {
    const i = await api("api/info"), moved = i.agents.some((a) => (agentOf(a.id).variant || "") !== (a.variant || ""));
    for (const a of i.agents) agentOf(a.id).variant = a.variant;
    INFO.agent = i.agent; if (i.agent !== AGENT || moved) setAgent(i.agent);
  } catch (e) { console.error(e); }
}
const sendMenu = (open) => { $("#send-menu").hidden = !open; $("#send-more").setAttribute("aria-expanded", String(open)); if (open) $("#send-menu button").focus(); };
async function send(mode = "") {
  const ta = $("#say"), said = ta.value.trim();
  if (!said) return ta.focus();
  const inj = QUOTES.find((q) => q.inject), onto = QUOTES.find((q) => q.append || q.edit), qs = QUOTES.filter(mentionable), was = QUOTES;
  ta.value = ""; growSay(); delete LS.aetherDraft; closeAt(); setQuotes([]);
  const me = meBubble({ text: said, prompt: compose(said, qs) }, null, inj ? `↪ Inject: ${inj.label}` : onto ? quoteName(onto) : "");
  const b = bubble("bot", el("div", { class: "step" }, el("span", { class: "spin" }), inj ? "↪ Injecting into the running conversation"
    : onto ? (onto.edit ? "✎ Rewriting the queued message" : "➕ Adding to the queued message") : { first: "⏫ Priority sending", parallel: "⚡ Parallel sending" }[mode] || "Sending"));
  me.classList.add("pending"); b.classList.add("pending");
  try {
    // ↪ an inject carries its quotes in the text (compose): a pasted image is not left behind
    const r = await approved("api/send", inj ? { text: compose(said, qs), inject: inj.inject } : onto ? { text: said, quotes: qs, ...(onto.edit ? { edit: onto.edit } : { append: onto.append }) }
      : { text: said, task: DEST ? DEST.id : "", agent: AGENT, quotes: qs, first: mode === "first", parallel: mode === "parallel" },
      mode === "parallel" ? "⚡ Parallel send runs it now, beside that job." : "This message quotes it too: two agents may change the same files.");
    if (!r) {   // not approved: the message comes back to ③ as it was
      me.remove(); b.remove();
      ta.value = LS.aetherDraft = said; QUOTES = []; setQuotes(was); growSay(); ta.focus();
      return;
    }
    if (inj || r.note) {   // no job of its own (or not the one asked for): keep the pair until the view changes
      me.classList.remove("pending"); b.classList.remove("pending");
      stick(() => b.replaceChildren(el("div", { class: "step" }, r.injected && inj ? "📨 Injected. The agent reads it after its current step and carries on in the same job (progress and reply above)." : `↪ ${r.note}`)));
      return inj ? null : sync();
    }
    if (r.task && r.task.id !== (DEST && DEST.id)) return openView(r.task);   // a new task: move to its conversation
    sync(true);
  } catch (e) {
    me.classList.remove("pending"); b.classList.remove("pending");
    if (onto && onto.edit) { ta.value = LS.aetherDraft = said; QUOTES = []; setQuotes(was.filter((q) => !q.edit)); growSay(); }   // the edit did not land: the text comes back (as a new message now)
    stick(() => b.replaceChildren(el("div", { class: "err" }, `❌ ${e.message}`)));
  }
}
function compose(text, qs) {   // what the server will build (runner.compose), so the pending bubble already shows its chips
  return qs.length ? `${text}\n\n---\nQuoted:\n${qs.map((q) => `@${q.n} ${q.label}${q.text ? `\n> ${q.text}` : ""}`).join("\n\n")}` : text;
}

// ---------- 🎙 voice (spec/agent.md §4.2) ----------
// An agent whose manifest says audio: true hears the person while it runs (2026-10-24 "change the core so the agents that support it
// take live voice input"). 🎙 sends ③ as a new message with voice: true (or, with ↪ on a running job of such an agent, opens the
// mic into it); the core hands a WebSocket ticket, the mic streams PCM16 16 kHz up, the agent's voice (24 kHz) is played as it comes. What was said
// is kept as the job's steps (🎙 / 🔊), so the conversation above shows it. A dropped socket (a --reload swap) opens again by itself.
const MIC = { job: null, state: "", ws: null, ctx: null, out: null, src: null, node: null, stream: null, next: 0, playing: [], tries: 0 };
const MIC_WORKLET = `class P extends AudioWorkletProcessor {
  constructor() { super(); this.b = new Int16Array(1600); this.n = 0; }
  process(i) { const c = i[0] && i[0][0]; if (!c) return true;
    for (let k = 0; k < c.length; k++) { const s = Math.max(-1, Math.min(1, c[k])); this.b[this.n++] = s < 0 ? s * 0x8000 : s * 0x7fff;
      if (this.n === this.b.length) { this.port.postMessage(this.b.buffer, [this.b.buffer]); this.b = new Int16Array(1600); this.n = 0; } }
    return true; } }
registerProcessor("aether-mic", P);`;   // 1,600 samples = 100 ms at 16 kHz
const micInto = () => QUOTES.find((q) => q.inject && q.audio);   // ↪ on a running job of an agent that hears
function drawMic() {
  const b = $("#mic");
  if (!b || !INFO) return;
  const on = !!MIC.job, into = micInto(), can = on || !!into || (!QUOTES.some(target) && !!agentOf(AGENT).audio);
  b.hidden = !can;
  b.setAttribute("aria-pressed", String(on));
  b.classList.toggle("live", on && MIC.state === "live");
  b.classList.toggle("busy", on && MIC.state !== "live");
  b.replaceChildren(mui(on ? "MicOff" : "Mic"));
  b.title = on ? ({ live: "Listening ― press to close the mic (the agent finishes the conversation)", wait: "Waiting for the agent to start (press to cancel)" }[MIC.state] || "Opening the mic…")
    : into ? `Talk into the running conversation: ${into.label}` : `Talk to ${agentOf(AGENT).label} (what is in ③ goes with it)`;
  b.setAttribute("aria-label", b.title);
}
async function micToggle() {
  if (MIC.job) return micClose();
  try {   // made inside the click, so the browser lets them sound and listen
    MIC.out ||= new AudioContext({ sampleRate: 24000 }); MIC.out.resume();
    MIC.ctx = new AudioContext({ sampleRate: 16000 }); MIC.ctx.resume();
  } catch (e) { return bubble("bot", `❌ This browser cannot play or record sound here: ${e.message}`); }
  const into = micInto();
  MIC.job = into ? into.inject : "pending"; MIC.state = ""; drawMic();
  try { MIC.stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } }); }
  catch (e) { micReset(); return bubble("bot", `❌ No microphone: ${e.message}`); }
  if (into) return micConnect();
  const ta = $("#say"), said = ta.value.trim() || "🎙 Voice", qs = QUOTES.filter(mentionable);
  let r;
  try { r = await approved("api/send", { text: said, task: DEST ? DEST.id : "", agent: AGENT, quotes: qs, voice: true }, "This message quotes it too: two agents may change the same files."); }
  catch (e) { micReset(); return bubble("bot", `❌ ${e.message}`); }
  if (!r) return micReset();   // not approved: ③ stays as it is
  ta.value = ""; growSay(); delete LS.aetherDraft; closeAt(); setQuotes([]);
  MIC.job = r.job; micConnect();
  if (r.task && r.task.id !== (DEST && DEST.id)) openView(r.task); else sync(true);
}
async function micConnect() {
  const jid = MIC.job;
  let t;
  try { t = (await api(`api/jobs/${jid}/audio`, {})).ticket; }
  catch (e) {
    if (MIC.job !== jid) return;
    if (!e.body && MIC.tries++ < 5) return setTimeout(micConnect, 1000 * MIC.tries);   // the core is swapping in new code: try again
    micReset(); return e.body ? sync() : bubble("bot", `❌ The mic could not open: ${e.message}`);
  }
  if (MIC.job !== jid) return;
  const u = new URL(`api/jobs/${jid}/audio?ticket=${encodeURIComponent(t)}`, location.href);
  u.protocol = u.protocol === "https:" ? "wss:" : "ws:";
  const ws = MIC.ws = new WebSocket(u);
  ws.binaryType = "arraybuffer";
  ws.onmessage = (e) => {
    if (typeof e.data !== "string") return micPlay(e.data);
    const m = JSON.parse(e.data);
    if (m.interrupted) return micHush();
    if (m.ui) return uiAnswer(ws, m.ui);
    if (MIC.ws !== ws || MIC.job !== jid) return;
    if (m.type === "wait" && MIC.state !== "wait") { MIC.state = "wait"; drawMic(); }
    else if (m.type === "ready") { MIC.state = "live"; MIC.tries = 0; drawMic(); micCapture(); }
    else if (m.type === "end") { MIC.ws = null; micReset(); sync(); }
  };
  ws.onclose = () => {
    if (MIC.ws !== ws || MIC.job !== jid) return;   // closed on purpose, or the job ended
    MIC.ws = null;
    if (MIC.tries++ < 5) return setTimeout(micConnect, 1000 * MIC.tries);
    micReset();   // said, not silent: the agent goes on talking to nobody, and the person took it for a talk that does not answer (2026-10-25)
    bubble("bot", "❌ The mic lost its connection to the core (tried 5 times): the agent no longer hears you. Press 🎙 again, or ⏹ Stop that job");
  };
}
async function micCapture() {
  if (MIC.node) return;   // opened again after a drop: it records already
  try {
    await MIC.ctx.audioWorklet.addModule(URL.createObjectURL(new Blob([MIC_WORKLET], { type: "text/javascript" })));
    if (!MIC.stream) return;
    MIC.src = MIC.ctx.createMediaStreamSource(MIC.stream);
    MIC.node = new AudioWorkletNode(MIC.ctx, "aether-mic");
    MIC.node.port.onmessage = (e) => { if (MIC.ws && MIC.ws.readyState === 1 && MIC.state === "live") MIC.ws.send(e.data); };
    MIC.src.connect(MIC.node); MIC.node.connect(MIC.ctx.destination);   // pulled by the output (it writes silence)
  } catch (e) { bubble("bot", `❌ Could not record: ${e.message}`); micClose(); }
}
function micPlay(buf) {
  const ctx = MIC.out, i16 = new Int16Array(buf);
  if (!ctx || !i16.length) return;
  const ab = ctx.createBuffer(1, i16.length, 24000), f = ab.getChannelData(0);
  for (let k = 0; k < i16.length; k++) f[k] = i16[k] / 32768;
  const src = ctx.createBufferSource(), at = Math.max(ctx.currentTime + 0.03, MIC.next);
  src.buffer = ab; src.connect(ctx.destination); src.start(at); MIC.next = at + ab.duration;
  MIC.playing.push(src); src.onended = () => { MIC.playing = MIC.playing.filter((x) => x !== src); };
}
function micHush() { for (const s of MIC.playing) { try { s.stop(); } catch { /* ended */ } } MIC.playing = []; MIC.next = 0; }   // the person cut in
function micClose() {   // the person closed the mic: the agent finishes; its last words still play (the socket stays until the end)
  const ws = MIC.ws;
  if (ws && ws.readyState === 1) {
    ws.send(JSON.stringify({ type: "end" }));
    ws.onclose = null; MIC.ws = null;
    ws.onmessage = ((on) => (e) => { if (typeof e.data !== "string") return on(e); const m = JSON.parse(e.data); if (m.interrupted) micHush(); if (m.type === "end") { ws.close(); sync(); } })(ws.onmessage);
  }
  micReset(ws && ws.readyState === 1 ? ws : null);
}
function micReset(keep = null) {
  if (MIC.ws && MIC.ws !== keep) { const w = MIC.ws; MIC.ws = null; w.onclose = null; try { w.close(); } catch { /* gone */ } }
  if (MIC.stream) MIC.stream.getTracks().forEach((t) => t.stop());
  try { if (MIC.src) MIC.src.disconnect(); if (MIC.node) MIC.node.disconnect(); } catch { /* gone */ }
  if (MIC.ctx) MIC.ctx.close().catch(() => {});
  Object.assign(MIC, { job: null, state: "", stream: null, src: null, node: null, ctx: null, tries: 0 });
  drawMic();
}

// 🖱 The screen for an agent that hears (spec/agent.md §4.4, 2026-10-24 "know every control on the browser screen the mouse and keyboard can reach,
// and operate it by voice"): it asks over the mic's socket, aetherUI (aether-sdk.js) lists and drives this page; the page open in the panel answers for itself
// when it loads the SDK (its items are "f1", "f2"…). The mic button is never listed: the agent must not close its own ear.
const UIQ = new Map();
let uiSeq = 0;
function uiFrame(q, wait = 1500) {   // → the framed page's answer (null: no frame, or it has no SDK)
  const f = FRAME;
  if (!f || !f.contentWindow || !f.isConnected || !f.getBoundingClientRect().width) return Promise.resolve(null);
  const id = ++uiSeq;
  return new Promise((ok, ng) => {
    UIQ.set(id, { ok, ng });
    f.contentWindow.postMessage({ aether: INFO && INFO.protocol, type: "ui", id, ...q }, "*");
    setTimeout(() => { if (UIQ.delete(id)) q.op === "snapshot" ? ok(null) : ng(new Error("the page in the panel does not answer (it does not load aether-sdk.js)")); }, wait);
  });
}
async function uiDo(q) {
  if (/^f\d+$/.test(String(q.n ?? ""))) return uiFrame({ ...q, n: +String(q.n).slice(1) }, 5000);
  if (q.op !== "snapshot") return aetherUI.act(q);
  const me = aetherUI.snapshot("#mic"), fr = $("dialog[open]") ? null : await uiFrame({ op: "snapshot" });
  const where = CUR && $("#panel") && !$("#panel").hidden ? `${CUR.kind === "app" ? "🧩" : CUR.kind === "dir" ? "📁" : "📄"} ${CUR.path}` : "";
  return { ...me, task: DEST ? DEST.title || DEST.id : "🧭 All", panel: where,
    items: [...me.items, ...(fr ? fr.items.map((x) => ({ ...x, n: `f${x.n}`, area: `Panel › ${x.area || where}` })) : [])],
    ...(fr ? { panel_title: fr.title } : {}) };
}
async function uiAnswer(ws, q) {
  let a;
  try { a = { type: "ui", id: q.id, result: await uiDo(q) }; } catch (e) { a = { type: "ui", id: q.id, error: e.message }; }
  if (ws.readyState === 1) ws.send(JSON.stringify(a));
}

// ---------- ① conversation ----------
const atEnd = () => { const l = $("#log"); return l.scrollHeight - l.scrollTop - l.clientHeight < 40; };
const toEnd = () => { const l = $("#log"); l.scrollTop = l.scrollHeight; };
function stick(fn) { const end = atEnd(); fn(); if (end) toEnd(); }   // follow the bottom only when it is in view
function bubble(cls, ...kids) { const b = el("div", { class: `msg ${cls}` }, ...kids); stick(() => $("#log").append(b)); return b; }
function quotesOf(prompt) {   // the chips of a sent message, read back from its prompt ("@n label" + "> " lines)
  const i = prompt.indexOf("\n\n---\nQuoted:\n");
  if (i < 0) return [];
  return prompt.slice(i + 14).split(/\n\n(?=@)/).map((blk) => {
    const [head, ...rest] = blk.split("\n"), m = head.match(/^@(\d+|-) (.*)$/);
    if (!m) return null;
    const app = m[2].match(/ \(an app folder: read (.*) first and follow it\)$/), label = app ? m[2].slice(0, app.index) : m[2];
    return { at: +m[1] || 0, label, text: rest.map((l) => l.replace(/^> ?/, "")).join("\n"), ...(app ? { rules: app[1] } : {}) };
  }).filter(Boolean);
}
function show(src) {   // open the panel on the quoted thing
  if ($("#main").classList.contains("closed")) setPane("open");
  if (src.path != null) { setTab("files"); (src.dir ? openDir(src.path) : openFile(src.path)).then(() => reveal(src.path)).catch(() => {}); }
  else if (src.task) { foldTasks(false); HILITE = src.task; drawTasks().then(() => document.querySelector("#board .qrow.hit")?.scrollIntoView({ block: "nearest" })); }
}
function srcOf(q) {   // label → where it came from (📄 path · …, 📁 path/, 🧩 path/)
  const m = q.label.match(/^(📄|📁|🧩) (.+?)\/?(?: · .*)?$/);
  return m ? { path: m[2], dir: m[1] !== "📄" } : null;
}
function jobOf(q) {   // job:<id> in a quote's label ("… job:<id>…")
  if (!q) return "";
  if (q.job) return String(q.job);
  const m = String(q.label || "").match(/\bjob:([A-Za-z0-9_-]+)/);
  return m ? m[1] : "";
}
async function openJob(jid) {   // open that job's message in the conversation when it exists on this machine
  if (!jid) return false;
  const j = await api(`api/jobs/${encodeURIComponent(jid)}`).catch(() => null);
  if (!j || !j.task) return false;
  const same = DEST && DEST.id === j.task && $("#log").firstChild;
  JUMP = j.id;
  HILITE = ""; openView({ id: j.task, title: j.title || j.task }); showLog();
  if (same && JUMP) { toJob(JUMP); JUMP = ""; }
  return true;
}
function qpics(qs) {   // the pasted images a message quotes, drawn large under its text (2026-11-29 "show the images in the message view"): click opens the original
  const ps = qs.map((q) => q.label.startsWith("🖼 ") && (q.text.match(PASTED) || [])[0]).filter(Boolean);
  if (!ps.length) return null;
  return el("div", { class: "qpics" }, ...ps.map((n) => el("img", { src: `api/paste/${n}`, alt: "", loading: "lazy", title: "Click to open the original",
    onclick: () => window.open(`api/paste/${n}`, "_blank", "noopener"), onerror: (e) => e.target.remove() })));
}
function meBubble(j, task, head = "", put = true) {
  const qs = quotesOf(j.prompt || ""), src = (label, tip, go) => el("button", { type: "button", class: "src", title: tip, onclick: go }, label);
  const mk = (q, inline) => {
    const pic = q.label.startsWith("🖼 ") && (q.text.match(PASTED) || [])[0];   // a pasted image: its thumbnail while the server keeps it
    const jid = jobOf(q);
    let busy = false;
    return src([q.at && !inline ? `@${q.at} ` : null, pic && !inline ? el("img", { class: "qimg", src: `api/paste/${pic}`, alt: "", onerror: (e) => e.target.remove() }) : null, short(q.label, 40)],
      jid ? `Click to open this job's message (if on this machine), or show on the right and quote it again: ${q.label}` : `Click to show it on the right and quote it again: ${q.label}`,
      async () => {
        if (busy) return;
        busy = true;
        try {
          if (jid && await openJob(jid)) return;
          const s = srcOf(q); if (s) show(s);
          addQuotes([{ label: q.label, text: q.text, ...(s ? { path: s.path } : {}), ...(pic ? { paste: pic } : {}) }]);
        } finally { busy = false; }
      });
  };
  const refs = new Map(qs.filter((q) => q.at).map((q) => [q.at, q])), body = String(j.text || ""), parts = [];
  let last = 0;
  for (const m of body.matchAll(AT)) {   // @n in the text becomes the chip with that number
    const q = refs.get(+m[2]); if (!q) continue;
    const at = m.index + m[1].length, x = mk(q, true);
    x.classList.add("at"); x.title = `@${m[2]} ―― ${x.title}`;
    parts.push(body.slice(last, at), x); last = at + 1 + m[2].length;
  }
  parts.push(body.slice(last));
  const b = el("div", { class: "msg me" },
    task ? src(`📨 ${task.title}`, "Click to open this task", () => openView(task)) : head ? el("div", {}, head) : null,
    el("div", {}, ...parts),
    qpics(qs),
    qs.length ? el("div", { class: "srcs" }, ...qs.map((q) => mk(q, false))) : null,
    body.trim() ? copyBtn(() => body, "Copy this message (without its quotes)", { class: "copy mcopy" }) : null);
  if (put) { stick(() => $("#log").append(b)); toEnd(); }
  return b;
}
const secs = (x) => { const v = Math.max(0, Math.round(x)); return v < 60 ? `${v}s` : `${v}s (${Math.floor(v / 60)}m ${v % 60}s)`; };
const upTime = (j) => (j.started ? ` · ${secs(Date.now() / 1000 - j.started)}` : "");
const ENDED = ["done", "failed", "stopped"];
// What one job can do, in one order for both places (2026-10-18 "put … at the end of a task with a menu behind it … the same inside the message (icons only)"):
// 📎 quote always; waiting: ✎ edit, ⚡ parallel send; running or waiting: ⏹ stop. The … menu of a row in 📋 Tasks shows icon and words, a bubble the icons only
function jobActs(j) {
  const quote = ENDED.includes(j.state) ? ["prompt", "Quote this instruction in ③ ―― what you send continues the same task", () => addJob(j)]
    : j.state === "queued" ? ["append", "Quote this queued message in ③ ―― what you send is added to it (it keeps its place)", () => addQueued(j)]
    : agentOf(j.agent).inject ? ["inject", "Quote this conversation in ③ ―― what you send goes into it right away", () => addInject(j)]
    : ["prompt", "Quote this instruction in ③ ―― what you send runs next in the same task", () => addJob(j)];   // an agent that takes no inject
  return [{ how: "quote", kind: quote[0], icon: "📎", label: "Quote", tip: quote[1], go: quote[2] },
    ...(j.state === "queued" ? [{ how: "edit", icon: "✎", label: "Edit", tip: "Edit this queued message in ③ ―― sending rewrites it in place", go: () => editJob(j) }] : []),
    ...(j.state === "queued" ? [{ how: "parallel", icon: "⚡", label: "Parallel send", tip: "Run it now as a task of its own (a new session), instead of waiting for this session's running task",
      go: async () => { const r = await approved(`api/jobs/${j.id}/parallel`, {}, "⚡ Parallel send runs it now, beside that job."); if (r && r.task) openView(r.task); return r; } }] : []),
    ...(ENDED.includes(j.state) ? [] : [{ how: "stop", icon: "⏹", label: "Stop", tip: "Stop this job", go: () => api(`api/jobs/${j.id}/stop`, {}), once: true }])];
}
function askedOf(j) {   // the instruction that started this job: first line and full text (for the foot of a long reply)
  const qs = quotesOf(j.prompt || ""), refs = new Map(qs.filter((q) => q.at).map((q) => [q.at, q])), used = new Set();
  const body = String(j.text || "").replace(AT, (m, pre, n) => { const q = refs.get(+n); if (!q) return m; used.add(q.at); return `${pre}@${n}${q.label}`; }).trim();
  const rest = qs.filter((q) => !used.has(q.at)).map((q) => `${q.at ? `@${q.at}` : ""}${q.label}`);
  const full = [body, ...rest].filter(Boolean).join("\n");
  const line = (body.split("\n").find((x) => x.trim()) || rest.join(" · ")).trim();
  return full ? { line, full } : null;
}
const isPullback = (a) => (a.send || "").startsWith("⏫");
function redoBtn(j, bar, pb) {
  const id = j.id, k = `${id}:redo`, done = ACTED.has(k) || (pb && ACTED.has(`${id}:send`));
  const on = (j.rating || 0) === -1 || done;
  const tip = pb ? (pb.tip || "Not good enough: do it again with a stronger model") : "Not good enough (rated bad)";
  return el("button", {
    type: "button",
    class: `hbtn rate${on ? " on" : ""}`,
    "data-rate": "-1",
    "aria-pressed": String(on),
    disabled: done ? "" : null,
    title: tip,
    "aria-label": tip,
    onclick: async (e) => {
      e.stopPropagation();
      const btn = e.currentTarget;
      const to = (j.rating || 0) === -1 && !pb ? 0 : -1;
      try {
        await api(`api/jobs/${j.id}/rate`, { rating: to });
        j.rating = to;
        btn.classList.toggle("on", to === -1);
        btn.setAttribute("aria-pressed", String(to === -1));
        if (pb && pb.send) {
          btn.disabled = true;
          const r = await approved("api/send", { text: pb.send, task: j.task, agent: j.agent, ...(j.variant ? { variant: j.variant } : {}) }, "");
          if (r === null) { btn.disabled = false; return; }
          ACTED.add(k);
          ACTED.add(`${id}:send`);
        }
      } catch (err) {
        bar.append(el("span", { class: "err" }, `❌ ${err.message}`));
      }
    }
  }, mui("ThumbDown"));
}
function haltBar(j, more = []) {   // more: running job's working status placed to the left of the button group
  const bar = el("div", { class: "halt" });
  const lock = (on) => bar.querySelectorAll("button:not(.askback)").forEach((y) => { y.disabled = on || y.dataset.acted === "1"; });
  const btn = (a) => el("button", { type: "button", class: "hbtn hicon", "data-how": a.how, "data-kind": a.kind || null, title: a.tip, "aria-label": `${a.label}: ${a.tip}`, onclick: async (e) => {   // once: the bar stays locked after it worked (⏹ Stop); 📎 can be pressed again and again
    e.stopPropagation();
    if (a.once || a.how === "parallel") lock(true);
    try { if ((await a.go()) === null) return lock(false); if (a.how === "stop") bar.append(el("span", { class: "step" }, "Stopping…")); }   // null: not approved
    catch (err) { bar.append(el("span", { class: "err" }, `❌ ${err.message}`)); lock(false); }
  } }, a.icon && MUI_EMOJI[a.icon] ? mui(MUI_EMOJI[a.icon]) : (a.icon && MUI[a.icon] ? mui(a.icon) : a.icon));
  const ask = askedOf(j);
  const askBtn = ask ? el("button", { type: "button", class: "hbtn askback", title: `${ask.full}\n――\nClick to scroll to this message`, "aria-label": `Scroll to message: ${ask.line}`,
    onclick: (e) => { e.stopPropagation(); toJob(j.id); } }, mui("ArrowUpward"), el("span", {}, ask.line)) : null;

  const group = el("div", { class: "halt-group" });
  if (j.state === "done") {
    if (j.reply) group.append(copyBtn(() => j.reply, "Copy the reply (as Markdown)", { class: "hbtn copy" }));
    const acts = j.actions || [];
    const pb = acts.find(isPullback);
    if (agentOf(j.agent).rate || pb) group.append(redoBtn(j, bar, pb));   // an agent that learns from 👎 (aether.json "rate") gets it on every reply
    group.append(...jobActs(j).map(btn));
    if (askBtn) group.append(askBtn);
    bar.append(group, ...more);
  } else {
    group.append(...jobActs(j).map(btn));
    if (j.state === "running" && agentOf(j.agent).inject && j.actions?.length) {
      const got = actButtons(j, bar);
      if (got) group.append(...got.btns);
    }
    if (askBtn) group.append(askBtn);
    bar.append(...more, group);
  }
  return bar;
}
// a step the agent cut short ends with …: click it for the whole text, again to close (2026-10-18 "the agent log in Tasks is cut short: end it with … and show it all on click")
// the … follows the text on the same line and the whole line is the switch
const STEPOPEN = new Set();   // "<job>:<line>" kept open through redraws (a running job redraws at every step)
// 🖼 <path> <caption>: an agent's step that carries a picture of the workspace (an image it made while it works) shows it under the line
// (2026-12-02 "show pictures and results in the message view"). A path outside the workspace stays text
const STEP_IMG = /^🖼 (\S+\.(?:png|jpe?g|webp|gif))(?:\s+(.*))?$/i;
function wsImg(path, alt) {
  const rel = wsRel(path);
  if (!rel) return null;
  const img = el("img", { class: "mdimg", src: fileUrl(rel), alt: alt || rel, loading: "lazy", title: `${alt ? `${alt} ―― ` : ""}Click to open in Files: ${rel}`, onerror: (e) => e.target.remove() });
  img.addEventListener("click", (e) => { e.stopPropagation(); if ($("#main").classList.contains("closed")) setPane("open"); setTab("files"); linkOpen(rel).catch(() => {}); });
  return img;
}
function stepLine(j, t, i) {
  const pic = STEP_IMG.exec(t), img = pic && wsImg(pic[1], pic[2]);
  if (img) return el("div", { class: "step stepimg" }, el("div", {}, `🖼 ${pic[2] || ""}`), img);
  const many = t.includes("\n"), full = (j.fulls || {})[i] || (many ? t : "");   // a line with breaks (older ones, other agents) shows its first line and … too
  if (many) t = t.split("\n")[0];
  if (!full) return el("div", { class: "step" }, t);
  const k = `${j.id}:${i}`, open = STEPOPEN.has(k);
  const btn = el("button", { type: "button", class: "more-btn", "aria-expanded": String(open), title: open ? "Close" : "Show the whole line", "aria-label": open ? "Close the whole line" : "Show the whole line" }, open ? "▲ Close" : "…");
  const row = el("div", { class: `step more${open ? " open" : ""}`, title: open ? "" : "Click for the whole line" }, open ? el("pre", { class: "full" }, full) : t, btn);
  row.addEventListener("click", (e) => {
    if (e.target.closest("a") || (open && e.target.closest("pre") && getSelection().toString())) return;   // a link, or copying from the whole text, does not fold it
    e.stopPropagation(); open ? STEPOPEN.delete(k) : STEPOPEN.add(k); stick(() => row.replaceWith(stepLine(j, t, i)));
  });
  return row;
}
// the agent's own progress: its latest "📋 n/N …" step ―― "📋 0/N …" is the plan before a step is done (spec/agent.md: steps)
// (2026-10-31 "say the steps first, and after each one what comes next")
function progressOf(lines) {
  for (let i = (lines || []).length - 1; i >= 0; i--) {
    const m = /^📋 (\d+)\/(\d+)/.exec(lines[i]);
    if (m && +m[2] > 0) return { n: Math.min(+m[1], +m[2]), of: +m[2], i };
  }
  return null;
}
function progBar(p) {
  const n = Math.min(p.n, p.of);
  return el("span", { class: "prog", role: "progressbar", "aria-valuemin": "0", "aria-valuemax": String(p.of), "aria-valuenow": String(n), title: `${n} of ${p.of} steps done` },
    el("span", { class: "bar" }, el("i", { style: `width:${(100 * n) / p.of}%` })), `${n}/${p.of}`);
}
// the buttons an agent's done offered under its reply (spec/agent.md §4): copy, then open a tab, then send the next message of the task to the
// same agent. Pressed once, the row says so and stays down (2026-11-15 "a button to pull it back to a stronger model")
// A running job's buttons (2026-11-21 "switch to a stronger agent even while it runs"): send goes into the job as ↪, and the row comes up again
// only when the agent offers a different set
const ACTED = new Set();   // "<job>:<i>" pressed, kept through redraws ("<job>~<sends>:<i>" while it runs)
// allow-retry (2026-11-28 "one modal for all of them"): allowed by the rules yet stopped by Gemini CLI's taint check ―― no permission helps,
// the agent retries in another form. It opens the same dialog, and every permission-like button under a reply is folded into one that opens it
const PERM_RE = /^\[(allow-once|allow-session|allow-always|allow-retry):([A-Za-z0-9_-]{16,64})\]\n[^\n]*\n([\s\S]+)$/;
const PERM_SEEN = new Set();
const JOB_STATE = new Map();
let PERM_READY = false;
function permGroupsOf(j) {
  const groups = new Map();
  for (const a of (j.actions || [])) {
    const m = PERM_RE.exec(a.send || "");
    if (!m) continue;
    const [, scope, tok, cmd] = m;
    const g = groups.get(tok) || { tok, cmd: cmd.trim(), once: null, session: null, always: null, retry: null };
    if (scope === "allow-once") g.once = a;
    else if (scope === "allow-session") g.session = a;
    else if (scope === "allow-always") g.always = a;
    else if (scope === "allow-retry") g.retry = a;
    groups.set(tok, g);
  }
  return [...groups.values()].filter((g) => g.once || g.session || g.always || g.retry);
}
async function openPermDialog(j, g) {
  const d = $("#permdlg");
  if (!d || $("dialog[open]")) return;
  const a = agentOf(j.agent);
  const retryOnly = !!g.retry && !(g.once || g.session || g.always);
  $("#permdlg-h").textContent = retryOnly ? "⚠ A command was stopped by a safety check" : "⚠ A command needs your permission";
  $("#permwho").textContent = retryOnly
    ? `The command ${a.label || j.agent} tried to run matches your permission rules, but Gemini CLI's safety check stopped it (a path or flag that came from earlier output). Permission cannot fix that: the agent will rewrite the command and try again.`
    : `The command ${a.label || j.agent} tried to run was held by its policy. Choose how far to allow it to go on.`;
  $("#permcmd").textContent = g.cmd;
  $("#permonce").hidden = !g.once;
  $("#permsess").hidden = !g.session;
  $("#permalways").hidden = !g.always;
  $("#permauto").hidden = retryOnly || INFO?.gemini_approval === "yolo";
  $("#permretry").hidden = !g.retry;
  const choice = await new Promise((done) => {
    d.onclose = () => done(d.returnValue);
    d.returnValue = "";
    d.showModal();
    $("#permno").focus();
  });
  let picked = choice === "once" ? g.once : choice === "session" ? g.session : choice === "always" ? g.always : choice === "retry" ? g.retry : null;
  if (choice === "auto") {
    try {
      const res = await api("api/approval", { mode: "yolo" });
      if (INFO) INFO.gemini_approval = res.gemini_approval;
      picked = g.once || g.session || g.always;
    } catch (err) {
      bubble("bot", `❌ Could not switch to AUTO: ${err.message}`);
      return;
    }
  }
  if (!picked || !picked.send) return;
  const id = j.id;
  if (ACTED.has(`${id}:send`)) return;
  try {
    const r = await approved("api/send", { text: picked.send, task: j.task, agent: j.agent }, "");
    if (r === null) return;
    ACTED.add(`${id}:send`);
    (j.actions || []).forEach((x, idx) => { if (x.send) ACTED.add(`${id}:${idx}`); });
    document.querySelectorAll(`.msg.bot[data-jid="${id}"] .acts button`).forEach((b) => { b.disabled = true; b.dataset.acted = "1"; });
  } catch (err) {
    bubble("bot", `❌ Could not send the permission: ${err.message}`);
  }
}
function actButtons(j, errTarget) {
  const all = j.actions || [];
  const acts = j.state === "done" ? all.filter((a) => !isPullback(a)) : all;
  if (!acts.length) return null;
  const live = j.state === "running" && agentOf(j.agent).inject;
  const id = live ? `${j.id}~${acts.map((a) => a.send || "").join("|")}` : j.id;
  const btns = [];
  const permOf = new Map(permGroupsOf(j).map((g) => [g.once || g.session || g.always || g.retry, g]));   // the group's first button stands for it
  acts.forEach((a, i) => {
    const g = permOf.get(a);
    if (!g && PERM_RE.test(a.send || "")) return;   // folded into its group's one button
    const k = `${id}:${i}`, done = ACTED.has(k);
    if (g) {   // one button, always with words: it opens the same dialog the finished job opened
      const retryOnly = !!g.retry && !(g.once || g.session || g.always);
      const off = done || ACTED.has(`${id}:send`) || ACTED.has(`${j.id}:send`);
      btns.push(el("button", { type: "button", class: live ? "hbtn hact" : "act", "data-acted": off ? "1" : null, disabled: off ? "" : null,
        title: `${retryOnly ? "Command stopped by a safety check" : "Command that needs your permission"}:\n${g.cmd}`.slice(0, 300),
        onclick: (e) => { e.stopPropagation(); openPermDialog(j, g); } },
        mui("GppMaybe"), retryOnly ? "See the stopped command" : "See what needs permission"));
      return;
    }
    const bare = !!(a.icon && MUI[a.icon]);   // icon-only when a Material icon is given; its name and tip stay on hover
    const cls = live ? (bare ? "hbtn hicon hact" : "hbtn hact") : (bare ? "act bare" : "act");
    btns.push(el("button", { type: "button", class: cls,
      "data-acted": done || (a.send && ACTED.has(`${id}:send`)) ? "1" : null,
      disabled: done || (a.send && ACTED.has(`${id}:send`)) ? "" : null,
      title: bare ? `${a.label}${a.tip ? `\n${a.tip}` : ""}` : a.tip || a.label, "aria-label": `${a.label}${a.tip ? `: ${a.tip}` : ""}`,
      onclick: async (e) => {
        e.stopPropagation();
        const btn = e.currentTarget;
        btn.disabled = true;
        try {
          if (a.copy) await navigator.clipboard.writeText(a.copy).catch(() => {});
          if (a.open) window.open(a.open, "_blank", "noopener");
          if (a.send) { const r = await approved("api/send", live ? { text: a.send, inject: j.id } : { text: a.send, task: a.task === "new" ? "" : a.task || j.task, agent: j.agent, ...(j.variant ? { variant: j.variant } : {}) }, ""); if (r === null) { btn.disabled = false; return; } ACTED.add(`${id}:send`); }
          ACTED.add(k);
          btn.dataset.acted = "1";
          btns.forEach((y, n) => { if (a.send && acts[n].send) { y.disabled = true; y.dataset.acted = "1"; } });   // one answer per reply: the other sends go down with it
        } catch (err) { btn.disabled = false; (errTarget || btn.parentElement).append(el("span", { class: "err" }, `❌ ${err.message}`)); }
      } }, a.icon && MUI[a.icon] ? mui(a.icon) : null, bare ? null : a.label));
  });
  return { live, btns };
}
function replyActs(j) {
  const got = actButtons(j);
  if (!got) return null;
  return el("div", { class: got.live ? "acts live" : "acts btn-group" }, ...got.btns);
}
// the reply streamed as 💬 steps while it came (agents that stream their text): once it is drawn whole below, the trailing 💬 steps it contains
// would say it twice, so they go (2026-11-22 "why does it show twice"). A 💬 step the reply does not contain (said before a tool call) stays
function echoEnd(j) {
  const lines = j.lines || [];
  if (j.state !== "done" || !j.reply) return lines.length;
  const flat = (s) => s.replace(/\s+/g, ""), reply = flat(j.reply);
  let n = lines.length;
  while (n > 0 && lines[n - 1].startsWith("💬 ")) {
    const piece = flat((j.fulls || {})[n - 1] || lines[n - 1].slice(2).replace(/…$/, ""));
    if (!piece || !reply.includes(piece)) break;
    n--;
  }
  return n;
}
function drawJob(j, b) {
  const kids = (j.lines || []).slice(0, echoEnd(j)).map((t, i) => stepLine(j, t, i));
  if (j.state === "queued" && RELOADING) kids.unshift(el("div", { class: "step" }, "🔁 The core swaps in its new code first (once nothing runs), then this starts"));
  const pg = j.state === "running" && progressOf(j.lines);
  if (pg) kids.unshift(el("div", { class: "now" }, stepLine(j, j.lines[pg.i], pg.i)));   // pinned at the top: no scrolling up a long run to see where it is
  // running: who works and for how long sits at the left of the bottom row, followed by the joined toolbar (2026-11-21)
  const working = j.state === "running" ? [el("span", { class: "step working" }, el("span", { class: "spin" }), ...agentBadge(j.agent), j.variant ? el("small", { class: "jvar" }, ` · ${(agentOf(j.agent).variants || []).find((v) => v.id === j.variant)?.label || j.variant}`) : null, pg ? progBar(pg) : null, el("span", { class: "up" }, upTime(j)))] : [];
  if (j.state === "queued") kids.unshift(el("div", { class: "step" }, `⏳ Waiting for this session's running task${j.pos ? ` (#${j.pos} in the session)` : ""}`));
  else if (j.state === "running") { /* its "is working" goes to the bottom row (working, above) */ }
  else if (j.state === "done") kids.push(fileLinks(el("div", { class: "md" }, md(j.reply || "(no reply)"))), replyActs(j),
    (j.cost != null || j.note) ? el("div", { class: "step" }, [j.cost != null ? `$${j.cost.toFixed(3)}` : "", j.note || ""].filter(Boolean).join(" | ")) : null);
  else if (j.state === "stopped") kids.push(el("div", { class: "step" }, "⏹ Stopped"));
  else kids.push(el("div", { class: "err" }, `❌ ${j.error || "Failed"}`));
  if (j.state !== "done" && j.error && j.state !== "failed") kids.push(el("div", { class: "err" }, j.error));
  kids.push(haltBar(j, working));
  b.replaceChildren(...kids.filter(Boolean));
}
const HELLO = "AetherRSI. Write what you want done and send it (⌘Enter). Each message becomes a task and its conversation opens here; click a row in {Assignment} Tasks above to continue a task ({Visibility} To review has the ones that ended, {CheckCircle} Done the ones you marked done). Each session runs one task at a time; different sessions run side by side.";
function setDest(t) {
  DEST = t ? { id: t.id, title: t.title } : null;
  swapDraft(DEST ? DEST.id : "");
  if (QUOTES.some((q) => target(q) && q.tid !== (DEST && DEST.id))) setQuotes(QUOTES.filter((q) => !target(q) || q.tid === (DEST && DEST.id)));
  history.replaceState(null, "", DEST ? `#task=${encodeURIComponent(DEST.id)}` : location.pathname + location.search);
  drawDest(); post("dest", { task: DEST });
  drawTasks();
}
// ③ keeps one draft per conversation (2026-11-14 "a draft follows the thread it was written in";
// 2026-11-18 "switching to a task shows its draft if it has one, else keeps the one being written"):
// LS.aetherDraft is the open one's (LS.aetherDraftOf says whose), the others wait in LS.aetherDrafts by task id ("" = a new task).
// Quotes are not swapped: one picked in ② still goes to the task chosen next
function swapDraft(to) {
  const from = LS.aetherDraftOf;
  LS.aetherDraftOf = to;
  if (from === undefined || from === to) return;   // the first time (a draft from before this): it stays with the conversation it opens in
  const ta = $("#say"), all = JSON.parse(LS.aetherDrafts || "{}");
  if (all[to]) {
    if (ta.value.trim()) all[from] = ta.value; else delete all[from];
    ta.value = all[to]; delete all[to];
  } else {
    delete all[from];
  }
  if (ta.value) LS.aetherDraft = ta.value; else delete LS.aetherDraft;
  LS.aetherDrafts = JSON.stringify(all);
  closeAt(); growSay();
}
function openView(t) {
  if ((t && t.id) === (DEST && DEST.id) && $("#log").firstChild) return focusSay();
  setDest(t); sync(true, true); focusSay();
}
let SYNC = 0;
async function sync(force, fresh) {   // ① = the jobs of the open task (or the last 40 of all). Bubbles are redrawn only when their job changed
  const my = ++SYNC;
  const r = await api(`api/jobs${DEST ? `?task=${encodeURIComponent(DEST.id)}` : ""}`).catch(() => null);
  if (!r || my !== SYNC) return;
  const log = $("#log");
  if (DEST && !r.task) { bubble("bot", muiText("{Warning} That task is gone (or the link is wrong). Showing {Explore} All.")); return openView(null); }
  if (DEST && r.task.title !== DEST.title) { DEST.title = r.task.title; drawDest(); }
  // decided once, before anything moves: just sent (a pending pair) or at the bottom → it ends at the bottom. A redraw from scratch (the last 40
  // slide by one at every send in a long task) went through the unstuck meBubble insert and left the view at the top (2026-10-24 "after sending the view scrolls up")
  const follow = fresh || !!log.querySelector(".pending") || atEnd(), top = log.scrollTop;
  log.querySelectorAll(".pending").forEach((x) => x.remove());
  const shown = [...log.querySelectorAll(".msg.bot[data-jid]")].map((x) => x.dataset.jid), ids = r.jobs.map((j) => j.id);
  const redraw = fresh || shown.some((id, i) => ids[i] !== id);
  if (redraw) {   // another view, or the order changed (priority send, the window of 40 moved): draw from scratch
    log.replaceChildren();   // which view this is: the open row in 📋 Tasks (🧭 All or the task) and 📨 To: over ③ (2026-10-18: no breadcrumb over the messages)
    if (!DEST) bubble("bot hello", muiText(HELLO));
    else if (!r.jobs.length) bubble("bot", `📨 This is the conversation of “${DEST.title}”. No messages yet ―― what you send runs in this task's session.`);
  }
  for (const j of r.jobs) {
    const prevState = JOB_STATE.get(j.id);
    JOB_STATE.set(j.id, j.state);
    let b = log.querySelector(`.msg.bot[data-jid="${j.id}"]`);
    if (!b) { b = bubble("bot"); b._me = meBubble(j, DEST ? null : { id: j.task, title: j.title }, "", false); log.insertBefore(b._me, b); b.dataset.jid = j.id; b.dataset.said = j.prompt; }
    else if (b.dataset.said !== j.prompt && b._me) { const nb = meBubble(j, DEST ? null : { id: j.task, title: j.title }, "", false); b._me.replaceWith(nb); b._me = nb; b.dataset.said = j.prompt; }   // ➕ / ✎ changed a queued message
    b._job = j;
    const key = JSON.stringify([j.state, j.pos, RELOADING && j.state === "queued", j.lines.length, Object.keys(j.fulls || {}).length, j.actions || [], j.reply, j.error, j.cost, j.note || "", j.rating || 0, j.prompt || ""]);   // fulls: whole texts can arrive later (filled in from the agent's transcript)
    if (key !== b.dataset.key) { if (b.dataset.key && ENDED.includes(j.state)) treeStale = true; b.dataset.key = key; stick(() => drawJob(j, b)); }
    const lastPending = DEST && j === r.jobs[r.jobs.length - 1];   // the newest message of the open task still waits for an answer
    if (j.state === "done" && !ACTED.has(`${j.id}:send`) && (lastPending || (PERM_READY && !fresh && (prevState === "running" || prevState === "queued" || !prevState)))) {
      const grp = permGroupsOf(j)[0];
      if (grp && !PERM_SEEN.has(`${j.id}:${grp.tok}`) && (!DEST || j.task === DEST.id)) {
        PERM_SEEN.add(`${j.id}:${grp.tok}`);
        setTimeout(() => openPermDialog(j, grp), 50);
      }
    }
  }
  PERM_READY = true;
  if (JUMP) { toJob(JUMP) || toEnd(); JUMP = ""; }   // a message picked in a listed thread: shown once its view is drawn
  else if (follow) toEnd();
  else if (redraw) log.scrollTop = top;   // reading further up: a redraw does not throw the view to the top
}
function tick() {   // the seconds move without redrawing (a redraw under the pointer would swallow the ⏹ click)
  tickQueue();
  document.querySelectorAll("#log .msg.bot[data-jid]").forEach((b) => { const up = b.querySelector(".up"); if (up && b._job) up.textContent = upTime(b._job); });
}

// Markdown for replies: headings, lists (nested by indent), tables, code, quotes, rules, **bold**, `code`, links. Text is escaped first
const esc = (s) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
function mdInline(s) {
  const keep = [], put = (h) => `\u0000${keep.push(h) - 1}\u0000`, out = (x) => x.replace(/\u0000(\d+)\u0000/g, (_, i) => out(keep[i]));
  const h = esc(s).replace(/`([^`]+)`/g, (_, c) => put(fileA(c, `<code>${c}</code>`, true)))
    .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, (_, t, u) => put(`<a href="${esc(reachUrl(unesc(u)))}" target="_blank" rel="noopener">${t}</a>`))
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (m, t, p) => { const a = fileA(p, t); return a === t ? m : put(a); })
    .replace(/(^|[\s（(])(https?:\/\/[^\s<）)]+)/g, (_, b, u) => b + put(`<a href="${esc(reachUrl(unesc(u)))}" target="_blank" rel="noopener">${u}</a>`))
    .replace(MD_PATH, (m, b, p) => { const a = fileA(p, p); return a === p ? m : b + put(a); });
  return out(h);
}
// A file or folder the reply names ―― `a/b.py`, [name](a/b.py), /…/workspace/a/b.py:12, or a/b.py in the text ―― opens in 📂 Files.
// It is drawn as a link only once the workspace is found to have it (fileLinks): a path outside the workspace, or one that is not there, stays text
// (2026-10-24 "when the message view mentions a file, can it link to it in Files?")
const MD_SEG = "[^\\s/<>\"'`|()（）「」『』【】、。，,:：;；*\\u0000]+";
const MD_PATH = new RegExp(`(^|[\\s（(「『【>])((?:\\.?/)?(?:${MD_SEG}/)+(?:${MD_SEG}?\\.[A-Za-z0-9]{1,8}(?!\\w|\\.\\w)|[\\w.\\-]+/?)?(?::\\d+)*)`, "gu");
const unesc = (s) => s.replace(/&(amp|lt|gt|quot);/g, (_, c) => ({ amp: "&", lt: "<", gt: ">", quot: '"' }[c]));
function wsRel(p) {   // a path as the reply wrote it → relative to the workspace, or "" (outside it, or not a path)
  p = p.replace(/(?::\d+)+$|#.*$/, "");
  try { p = decodeURIComponent(p); } catch {}
  const ws = INFO && INFO.workspace_path;
  if (p.startsWith("/")) { if (!ws || !p.startsWith(`${ws}/`)) return ""; p = p.slice(ws.length); }
  p = p.replace(/^(\.\/)+/, "").replace(/^\/+|\/+$/g, "");
  return p.split("/").some((x) => x === ".." || x === ".") ? "" : p;
}
function fileA(p, inner, code = false) {   // p and inner are escaped already; inner comes back as it was when p is not a path
  const raw = unesc(p);
  if (code && (/[\s()<>{}[\]'"|*,;]/.test(raw) || !/\/|\.[A-Za-z0-9]{1,8}(:\d+)*$/.test(raw))) return inner;   // `git diff`, `f(x)`: code, not a path
  if (/^[a-z][\w+.-]*:/i.test(raw) && !/^[^:]+(:\d+)+$/.test(raw)) return inner;   // mailto:, file:… (but a/b.py:12 is a path)
  const rel = wsRel(raw);
  return rel ? `<a class="flink" href="#" data-path="${esc(rel)}">${inner}</a>` : inner;
}
const FL_SEEN = new Map();   // folder → its listing, for half a minute (every reply in a long log asks at once when it opens)
function flList(dir) {
  const hit = FL_SEEN.get(dir);
  if (hit && Date.now() - hit.at < 30000) return hit.items;
  const items = api(`api/files?path=${encodeURIComponent(dir)}`).then((x) => x.items || [], () => []);
  FL_SEEN.set(dir, { at: Date.now(), items });
  return items;
}
async function flFind(rel) {   // down from the workspace one folder at a time: only folders that are there are asked for (no 404 per word that looked like a path)
  let dir = "", r = null;
  for (const name of rel.split("/")) {
    if (r && !r.dir) return null;
    r = (await flList(dir)).find((x) => x.name === name);
    if (!r) return null;
    dir = dir ? `${dir}/${name}` : name;
  }
  return r;
}
function fileLinks(root) {   // keep the file links the workspace has; the others go back to text
  for (const a of root.querySelectorAll("a.flink:not(.ok)")) {
    const rel = a.dataset.path;
    flFind(rel).then((r) => {
      if (!r) return a.replaceWith(...a.childNodes);
      a.classList.add("ok"); a.title = `Open in Files: ${rel}${r.dir ? "/" : ""}`;
    });
  }
  return root;
}
document.addEventListener("click", (e) => {
  const a = e.target.closest("a.flink");
  if (!a) return;
  e.preventDefault();
  if (!a.classList.contains("ok")) return;
  if ($("#main").classList.contains("closed")) setPane("open");
  setTab("files");
  linkOpen(a.dataset.path).catch((err) => alert(`${a.dataset.path}: ${err.message}`));
});
const MD_ROW = /^\s*\|.*\|\s*$/, MD_ITEM = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/, MD_BLOCK = /^\s*(```|\|.*\|\s*$|#{1,6}\s|>|([-*+]|\d+[.)])\s+)/, MD_HR = /^\s*([-*_])(\s*\1){2,}\s*$/;
const mdEl = (tag, s) => { const e = el(tag); e.innerHTML = mdInline(s); return e; };
function mdTable(rows) {
  const cells = (r) => r.trim().replace(/^\||(?<!\\)\|$/g, "").split(/(?<!\\)\|/).map((c) => c.replace(/\\\|/g, "|").trim());   // \| is a pipe inside a cell (GFM), not a column
  const sep = (r) => { const cs = cells(r); return cs.some((c) => c.includes("-")) && cs.every((c) => /^:?-+:?$/.test(c) || !c); };
  const head = rows.length > 1 && sep(rows[1]), align = head ? cells(rows[1]).map((c) => (c.endsWith(":") ? (c.startsWith(":") ? "center" : "right") : "")) : [];
  const t = el("table");
  rows.filter((r) => !sep(r)).forEach((r, k) => t.append(el("tr", {}, ...cells(r).map((c, ci) => { const td = mdEl(head && !k ? "th" : "td", c); if (align[ci]) td.style.textAlign = align[ci]; return td; }))));
  return el("div", { class: "mdtw" }, t);
}
function mdList(lines) {
  const out = document.createDocumentFragment(), stack = [];
  for (const l of lines) {
    const m = l.match(MD_ITEM), top = stack[stack.length - 1];
    if (!m) { const li = top && top.list.lastElementChild; if (li) li.append(el("br"), mdEl("span", l.trim())); continue; }
    const ind = m[1].replace(/\t/g, "    ").length, ordered = /\d/.test(m[2]);
    while (stack.length && ind < stack[stack.length - 1].ind) stack.pop();
    if (!stack.length || ind > stack[stack.length - 1].ind) {
      const list = el(ordered ? "ol" : "ul", ordered ? { start: String(parseInt(m[2], 10) || 1) } : {}), up = stack[stack.length - 1];
      (up ? up.list.lastElementChild || up.list : out).append(list);
      stack.push({ ind, list });
    }
    stack[stack.length - 1].list.append(mdEl("li", m[3]));
  }
  return out;
}
function md(text) {
  const out = document.createDocumentFragment(), L = String(text).split("\n");
  for (let i = 0; i < L.length;) {
    const l = L[i];
    let m;
    if (/^\s*```/.test(l)) { const buf = []; for (i++; i < L.length && !/^\s*```/.test(L[i]); i++) buf.push(L[i]); i++; const code = buf.join("\n"); out.append(el("div", { class: "mdpre" }, el("pre", {}, el("code", {}, code)), copyBtn(() => code, "Copy this block", { class: "copy pcopy" }))); }   // a prompt in a reply copies with one click (2026-11-07)
    else if ((m = l.match(/^\s*!\[([^\]]*)\]\(([^)\s]+)\)\s*$/)) && wsImg(m[2], m[1])) { out.append(el("div", { class: "mdimgw" }, wsImg(m[2], m[1]), m[1] ? el("div", { class: "step" }, m[1]) : null)); i++; }   // ![alt](path) on its own line: a picture of the workspace (2026-12-02)
    else if (MD_ROW.test(l)) { const rows = []; for (; i < L.length && MD_ROW.test(L[i]); i++) rows.push(L[i]); out.append(mdTable(rows)); }
    else if ((m = l.match(/^(#{1,6})\s+(.*)$/))) { out.append(mdEl(`h${Math.min(6, m[1].length + 2)}`, m[2])); i++; }
    else if (MD_HR.test(l)) { out.append(el("hr")); i++; }
    else if (/^\s*>/.test(l)) { const buf = []; for (; i < L.length && /^\s*>/.test(L[i]); i++) buf.push(L[i].replace(/^\s*>\s?/, "")); out.append(el("blockquote", {}, md(buf.join("\n")))); }
    else if (MD_ITEM.test(l)) { const buf = []; for (; i < L.length && (MD_ITEM.test(L[i]) || /^\s{2,}\S/.test(L[i])); i++) buf.push(L[i]); out.append(mdList(buf)); }
    else if (!l.trim()) i++;
    else { const buf = [L[i++]]; while (i < L.length && L[i].trim() && !MD_BLOCK.test(L[i]) && !MD_HR.test(L[i])) buf.push(L[i++]); out.append(mdEl("p", buf.join("\n"))); }
  }
  return out;
}

// ---------- ② panel: 📂 Files, open / close / widen, width ----------
function setTab() {   // ② holds 📂 Files only: 📋 Tasks sits over the conversation in ① (option 3, 2026-10-18)
  $("#app-files").hidden = false;
  filesStart();
}
const narrow = () => matchMedia("(max-width: 800px)").matches;
function setPane(p) {   // "open" | "closed" | "full" (full: ① stays at its narrowest, the panel's head stays)
  LS.aetherPane = p;
  $("#main").classList.toggle("closed", p === "closed");
  $("#main").classList.toggle("full", p === "full");
  document.body.classList.toggle("full", p === "full");
  $("#panel-btn").hidden = p !== "closed";
  const f = $("#panel-full"), on = p === "full";
  f.setAttribute("aria-pressed", String(on)); f.replaceChildren(mui(on ? "CloseFullscreen" : "OpenInFull"));
  f.title = on ? "Back to the normal width (Esc)" : "Widen the panel"; f.setAttribute("aria-label", f.title);
}
function showLog() { if (narrow() && LS.aetherPane !== "closed") setPane("closed"); }   // on a phone the panel covers ①
function setPanelCw(w, save) {   // ① ≥ 360px, ② ≥ 320px; double-click resets to 1 : 1.4
  const m = $("#main");
  if (w === null) { m.classList.remove("cw"); m.style.removeProperty("--cw"); if (save) delete LS.aetherCw; return; }
  const cw = Math.round(Math.min(Math.max(w, 320), Math.max(320, m.getBoundingClientRect().width - 360)));
  m.style.setProperty("--cw", `${cw}px`); m.classList.add("cw");
  if (save) LS.aetherCw = String(cw);
}
function panelControls() {
  $("#panel-close").replaceChildren(mui("Close"));
  $("#panel-btn").replaceChildren(mui("VerticalSplit"));
  $("#panel-close").addEventListener("click", () => setPane("closed"));
  $("#panel-btn").addEventListener("click", () => setPane("open"));
  $("#panel-full").addEventListener("click", () => setPane($("#main").classList.contains("full") ? "open" : "full"));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !e.defaultPrevented && LS.aetherPane === "full") setPane("open"); });
  setPane(["closed", "full"].includes(LS.aetherPane) ? LS.aetherPane : "open");
  if (+LS.aetherCw) setPanelCw(+LS.aetherCw);
  const g = $("#p-resize"), dragging = () => document.body.classList.contains("resizing");
  g.addEventListener("pointerdown", (e) => { if (narrow() || e.button) return; e.preventDefault(); g.setPointerCapture(e.pointerId); document.body.classList.add("resizing"); });
  g.addEventListener("pointermove", (e) => { if (dragging()) setPanelCw($("#main").getBoundingClientRect().right - e.clientX); });
  const end = () => { if (!dragging()) return; document.body.classList.remove("resizing"); setPanelCw($("#panel").getBoundingClientRect().width, true); };
  for (const n of ["pointerup", "pointercancel", "lostpointercapture"]) g.addEventListener(n, end);
  g.addEventListener("dblclick", () => setPanelCw(null, true));
  g.addEventListener("keydown", (e) => { if (narrow() || (e.key !== "ArrowLeft" && e.key !== "ArrowRight")) return; e.preventDefault(); setPanelCw($("#panel").getBoundingClientRect().width + (e.key === "ArrowLeft" ? 24 : -24), true); });
}

// ---------- 📋 Tasks: 🔄 In progress · 👀 To review · ✅ Done (🧭 All is the icon left of ✕) ----------
// 2026-10-24 "can Tasks be split into running, your turn and done? A session with no queue is one line":
// 🔄 In progress: what runs and what waits, in the order it will run, bundled by its task's session (the ref before "#"; a task without a ref
//   is its own bundle). A session with a queue gets a heading over its rows; one with nothing waiting is one row, its name before the text.
// 👀 To review: the tasks whose jobs all ended but nobody marked done yet (its mark says how the last one ended: ✓ done · ❌ failed · ⏹ stopped).
//   One whose last reply asks you something (the core's asks) comes first: its spinner turns, then halts at the top, again and again, beside
//   Your turn ―― alive, but held until you answer (2026-10-24 "one waiting for the person's answer keeps its spinner and shows it is held for a reply…").
// ✅ Done: the tasks marked done (… › ✓ Mark done; sending to one again brings it back to 🔄). In both, a session is one row (its newest task);
//   its count ▸ n unfolds the rest. Newest first, 20 rows at a time. Click a row: the conversation below shows that task.
//   A task whose thread holds 2 or more messages gets ▸ at its left: it lists them under the row (each instruction, how it ended, when);
//   click one to see it in the conversation (2026-10-24 "a done one with two or more exchanges opens and closes to show them")
// It also does what the breadcrumb over the messages did (2026-10-18): 🧭 All (the icon left of ✕) shows every task's messages
let HILITE = "";   // a task to mark (a quoted task was clicked)
const SFOLD = new Set(JSON.parse(LS.aetherSessFold || "[]"));   // folded bundles of 🔄 and folded sections ("live" · "check" · "done")
const SOPEN = new Set(JSON.parse(LS.aetherSessOpen || "[]"));
const TOPEN = new Set(JSON.parse(LS.aetherThreadOpen || "[]"));   // tasks of 👀 / ✅ whose thread is listed under their row
const THREADS = new Map();   // task id → {last, jobs}: a listed thread, read again when the task moves   // sessions of 👀 / ✅ unfolded by ▸ n ("check:s:…" · "done:s:…")
const PAST_STEP = 20;
const MORE = { check: PAST_STEP, done: PAST_STEP };   // how many session rows 👀 / ✅ show (… more adds PAST_STEP)
const ago = (t) => { const v = Math.max(0, Date.now() / 1000 - t); return v < 60 ? "now" : v < 3600 ? `${Math.floor(v / 60)}m` : v < 86400 ? `${Math.floor(v / 3600)}h` : `${Math.floor(v / 86400)}d`; };   // 5m · 3h · 2d (the date is the tooltip): the row keeps its room for the text (2026-11-03)
const ENDWORD = { done: "done", failed: "failed", stopped: "stopped", "": "no messages" };
// how a task or a job ended, as a Material icon (its word is the tooltip: 2026-10-24 "can the done status be shown as an icon?")
const ENDICON = { done: "CheckCircle", failed: "Error", stopped: "StopCircle", "": "RadioButtonUnchecked" };
const endMark = (state, cls = "qst") => el("span", { class: `${cls} st-${state || "none"}`, title: ENDWORD[state] ?? state }, ENDICON[state] !== undefined || state === "" ? mui(ENDICON[state], { title: ENDWORD[state] ?? state }) : state);
const sessOf = (t) => (t.ref || "").split("#")[0].trim();   // ref "sim-viewer/sessions/12#n7-3" → session "sim-viewer/sessions/12"
const sessName = (k) => { const m = k.match(/^(?:(.*)\/)?sessions\/([^/]+)$/); return m ? `${m[1] ? `🧩 ${m[1].split("/").pop()} · ` : ""}#${m[2]}` : k; };
const clock = (x) => { const v = Math.max(0, Math.round(x)); return v < 60 ? `${v}s` : `${Math.floor(v / 60)}'${String(v % 60).padStart(2, "0")}s`; };   // 21s · 25'20s (2026-10-18 「[logo] · 25'20s」 ― the row keeps its room for the text)
const since = (t) => (t ? clock(Date.now() / 1000 - t) : "");
const SECICON = { live: "Autorenew", check: "RateReview", done: "TaskAlt" };
const SECTION = { live: ["In progress", "What runs and what waits, bundled by session"], check: ["To review", "Ended, not marked done yet ― … › ✓ Mark done when you have looked"], done: ["Done", "Marked done ― sending to one again brings it back to 🔄"] };
// 🔄 a running row: a faint bar behind its text, as far as its latest 📋 n/N step, with a sweep running over it ―― the spinner; a session the same
// over all its tasks. No mark before the text: the row keeps the room for the words (2026-10-31 "a faint progress bar in the background instead of
// the pie; drop the icons and the text gets more room; animate the bar so it feels like a spinner")
const PROG = new Map();   // running job id → {n, of} from its latest 📋 step
const runOf = (j) => { const p = PROG.get(j.id); return j.state === "running" && p ? Math.min(p.n, p.of) / p.of : 0; };   // how far one job of 🔄 is, 0..1
let tasksBusy = null, tasksAgain = false;
function drawTasks() {
  if (tasksBusy) { tasksAgain = true; return tasksBusy; }
  tasksBusy = (async () => {
    do {
      tasksAgain = false;
      await drawTasksOnce();
    } while (tasksAgain);
  })().finally(() => { tasksBusy = null; });
  return tasksBusy;
}
async function drawTasksOnce() {
  const [q, all] = await Promise.all([api("api/queue"), api("api/tasks?all=1")]).catch(() => [null, null]);
  if (!q || !all) return;
  if (QDRAG) { QDRAG.stale = true; return; }   // a row is held: the list stays as it is until it is let go
  const groups = new Map();   // first appearance = the order the queue reaches it
  for (const j of q) {
    const k = sessOf(j) ? `s:${sessOf(j)}` : `t:${j.task}`;
    if (!groups.has(k)) groups.set(k, { k, name: sessOf(j) ? sessName(sessOf(j)) : `💬 ${j.title || j.task}`, tip: sessOf(j) || "This task's conversation (no ref)", jobs: [] });
    groups.get(k).jobs.push(j);
  }
  await Promise.all(q.filter((j) => j.state === "running").map((j) => api(`api/jobs/${encodeURIComponent(j.id)}?brief=1`).then((x) => { const p = x && progressOf(x.lines); p ? PROG.set(j.id, p) : PROG.delete(j.id); }).catch(() => {})));
  const live = new Set(q.map((j) => j.task)), ended = all.filter((t) => !live.has(t.id)).map((t) => ({ ...t, last: t.last || t.ts })).sort((a, b) => b.last - a.last);   // last: a server started before it existed sends none
  const bundles = (sec) => {   // 👀 / ✅: one bundle per session (a task without a ref is its own), newest first
    const m = new Map();
    for (const t of ended.filter((x) => (x.status === "done") === (sec === "done"))) {
      const k = sessOf(t) ? `s:${sessOf(t)}` : `t:${t.id}`;
      if (!m.has(k)) m.set(k, { k, name: sessOf(t) ? sessName(sessOf(t)) : "", tip: sessOf(t), tasks: [] });
      m.get(k).tasks.push(t);
    }
    const bs = [...m.values()];
    return sec === "check" ? [...bs.filter((g) => g.tasks[0].asks), ...bs.filter((g) => !g.tasks[0].asks)] : bs;   // waiting for your answer first, each half newest first
  };
  const listed = ended.filter((t) => TOPEN.has(t.id) && t.turns > 1);   // the threads to list: read the ones not read since they last moved
  await Promise.all(listed.filter((t) => THREADS.get(t.id)?.last !== t.last).map((t) => api(`api/jobs?task=${encodeURIComponent(t.id)}`).then((r) => THREADS.set(t.id, { last: t.last, jobs: r.jobs })).catch(() => {})));
  if (QDRAG) { QDRAG.stale = true; return; }
  const check = bundles("check"), done = bundles("done"), nCheck = check.reduce((s, g) => s + g.tasks.length, 0), nDone = done.reduce((s, g) => s + g.tasks.length, 0), nAsk = check.filter((g) => g.tasks[0].asks).length;
  // no pie for the whole in the header (2026-10-31 "the pie in the Tasks header can go, the list shows it"): #total stays empty, only the spacer that pushes ⤢ ✕ right
  const lead = (name) => (name ? el("b", {}, `${short(name, 24)} · `) : null);   // a session that is one row: its name before the text
  // a row in a bundle that would repeat the name over it (a task's own bundle) or the row above (the same task again) shows only its instruction
  // (2026-11-03 "the queue rows of In progress line up the same name: summarize the tasks per queue")
  const row = (j, g, one, dup = false) => { const mv = j.state === "queued" && g.jobs.filter((x) => x.state === "queued").length > 1, named = !dup && j.title && j.title !== String(j.text || "").trim().slice(0, 80);
    const p = PROG.get(j.id), how = j.state === "running" ? (p ? `running ― ${Math.min(p.n, p.of)} of ${p.of} steps done` : "running") : `waiting #${j.pos} in this session`;
    return el("div", { class: `qrow ${j.state}${j.state === "running" ? " bar" : ""}${one ? " solo" : ""}${mv ? " movable" : ""}${DEST && DEST.id === j.task ? " open" : ""}${HILITE === j.task ? " hit" : ""}`,
      "data-task": j.task, "data-title": j.title, "data-job": mv ? j.id : null, "data-sess": mv ? g.k : null, role: "button", tabindex: "0", style: j.state === "running" ? `--p:${runOf(j)}` : null,
      title: `${how}\n` + (one && g.k.startsWith("s:") ? `${g.tip}\n` : "") + fullText(j) + (mv ? "\n― drag up or down (Alt+↑/↓) to change the order it runs in this session" : "") },   // on hover: the whole instruction with what each @n quotes (2026-10-18 "on hover over a task, show 'here, …@1📄 projects-v3/…'")
    el("span", { class: "qtx" }, one && g.k.startsWith("s:") ? lead(g.name) : null, ...(named ? [el("span", { class: "qhd" }, j.title), el("span", { class: "qsub" }, ...withQuotes(j))] : withQuotes(j))),   // the task name first when it says more than the text (the agent's {"title"} heading: 2026-11-03 "with every quote shown the heading cannot be seen")
    el("span", { class: "qmeta" }, agentMark(j.agent), j.state === "running" ? el("span", { class: "qup", "data-started": String(j.started || "") }, since(j.started)) : null),
    dots(j.id)); };
  const sumOf = (jobs) => { const t = new Set(jobs.map((j) => j.task)).size, r = jobs.filter((j) => j.state === "running").length, w = jobs.length - r;   // the bundle in a few words: "2 tasks · 1 running · 2 waiting"
    return [t > 1 ? `${t} tasks` : "", r ? `${r} running` : "", w ? `${w} waiting` : ""].filter(Boolean).join(" · "); };
  const sess = (k, name, tip, jobs) => el("div", { class: `qsess bar${SFOLD.has(k) ? " shut" : ""}`, "data-sess": k, role: "button", tabindex: "0", style: `--p:${jobs.reduce((s, j) => s + runOf(j), 0) / jobs.length}`,
    title: `${name}\n${tip}\n${sumOf(jobs)} ― click to fold or unfold\n${jobs.map((j, i) => `${i + 1}. ${String(j.text || j.title || "").trim().split("\n")[0]}`).join("\n")}` },
    el("span", { class: "qsn" }, name), el("span", { class: "n" }, `· ${sumOf(jobs)}`));   // the name cut with … on one line, what it holds after it, its tasks as one bar
  // a row of 👀 / ✅: t is the task it opens; ids the tasks ✓ Mark done / ↩ To review acts on (a folded session: all of its tasks in this section)
  const turn = (sec, t) => sec === "check" && t.asks;   // the agent asked and waits for your answer
  const prow = (sec, t, ids, o = {}) => el("div", { class: `qrow ended${turn(sec, t) ? " asks" : ""}${o.inner ? "" : " solo"}${DEST && ids.includes(DEST.id) ? " open" : ""}${ids.includes(HILITE) ? " hit" : ""}`, "data-task": t.id, "data-title": t.title,
      "data-status": sec, "data-ids": ids.join(" "), role: "button", tabindex: "0", title: `${o.tip ? `${o.tip}\n` : ""}${t.title} ― ${turn(sec, t) ? "the agent asked you something and waits for your answer: click, read its last reply and answer in ③" : "click to open this task's conversation"}` },
    tw(t), sec === "check" ? closer(t) : endMark(t.job), el("span", { class: "qtx" }, lead(o.name), t.title),
    o.n ? el("button", { type: "button", class: "qn", "data-act": "unfold", "data-sess": o.key, "aria-expanded": String(SOPEN.has(o.key)), title: `${o.n} tasks in this session ― click to list them all` }, mui(SOPEN.has(o.key) ? "ArrowDropDown" : "ArrowRight"), String(o.n)) : null,
    el("span", { class: "qmeta", title: new Date(t.last * 1000).toLocaleString() }, sec === "done" ? outcomeMark(t.outcome) : null, t.agent ? agentMark(t.agent) : null, ago(t.last)), dots(""));
  const outcomeMark = (oc) => { const o = [...OUTCOMES, ...OLD_OUTCOMES].find((x) => x.id === oc); return o ? el("span", { class: `qoc ${o.id}`, title: `${o.label}: ${o.tip}` }, mui(o.icon, { title: o.label })) : null; };
  // 👀: the head is 👍 Good and 👎 Bad, drawn as buttons (how it ended is their tooltip); either one sends this one task alone to ✅ Done with that verdict
  // (2026-10-24 "let Your turn close one task at a time"; 2026-11-21 "make the check button Good / Bad, the thumbs"). Your turn keeps its held spinner beside them
  const closer = (t) => [el("span", { class: "qclose-group" }, ...OUTCOMES.slice(0, 2).map((o) => el("button", { type: "button", class: `qclose ${o.id}`, "data-act": o.id, "data-task": t.id, "aria-label": `${o.label}: ${t.title}`,
      title: `${turn("check", t) ? "Waiting for your answer" : ENDWORD[t.job] ?? t.job} ― ${o.label}: ${o.tip}. Moves this task to ✅ Done (… › ↩ brings it back)` }, mui(o.icon)))),
    turn("check", t) ? el("span", { class: "qst", title: "Waiting for your answer", "aria-label": "waiting for your answer" }, el("span", { class: "spin held", "aria-hidden": "true" })) : null];
  const tw = (t) => (t.turns > 1 ? el("button", { type: "button", class: "qtw", "data-act": "thread", "data-task": t.id, "aria-expanded": String(TOPEN.has(t.id)), title: `${t.turns} messages in this thread ― click to ${TOPEN.has(t.id) ? "fold them" : "list them here"}`, "aria-label": `${t.turns} messages` }, mui(TOPEN.has(t.id) ? "ArrowDropDown" : "ArrowRight"))
    : el("span", { class: "qtw", "aria-hidden": "true" }));   // keeps the column where ▸ goes
  const thread = (t) => (TOPEN.has(t.id) && t.turns > 1 ? (THREADS.get(t.id)?.jobs || []).map((j, i, js) => el("div", { class: "qrow qjob", "data-task": t.id, "data-title": t.title, "data-jid": j.id, role: "button", tabindex: "0",
      title: `${fullText(j)}${j.reply ? `\n――\n${short(String(j.reply).trim(), 300)}` : ""}` },   // on hover: the instruction and the head of its reply
    el("span", { class: "qst", title: `${i + 1} of ${js.length}: ${ENDWORD[j.state] ?? j.state}` }, j.state === "queued" ? mui("HourglassEmpty", { class: "st-queued" }) : j.state === "running" ? el("span", { class: "spin" }) : endMark(j.state, "qjm")),   // how it ended stays an icon (2026-10-31 "the done / error icons were better before")
    el("span", { class: "qtx" }, String(j.text || "").trim().split("\n")[0] || "(empty)"),
    el("span", { class: "qmeta", title: new Date((j.ended || j.ts) * 1000).toLocaleString() }, ago(j.ended || j.started || j.ts)))) : []);
  const head = (sec, n, extra) => el("div", { class: `qsess qsec ${sec}${SFOLD.has(sec) ? " shut" : ""}`, "data-sess": sec, role: "button", tabindex: "0", title: `${SECTION[sec][1]} ― click to fold or unfold` },
    mui(SECICON[sec]), el("span", { class: "qsn" }, SECTION[sec][0]), el("span", { class: "n" }, `· ${n}`), extra);
  const ends = (sec, bs, n) => {
    if (!n) return [];
    const shown = bs.slice(0, MORE[sec]), rest = bs.length - shown.length;
    return [head(sec, n, sec === "check" ? el("button", { type: "button", class: "qall", "data-act": "alldone", title: `Mark all ${n} as done`, "aria-label": `Mark all ${n} as done` }, mui("DoneAll")) : null),
      ...(SFOLD.has(sec) ? [] : [...shown.flatMap((g) => {
        const key = `${sec}:${g.k}`, ids = g.tasks.map((t) => t.id), open = g.tasks.length > 1 && SOPEN.has(key);
        return [prow(sec, g.tasks[0], open ? [g.tasks[0].id] : ids, { name: g.name, tip: g.tip, n: g.tasks.length > 1 ? g.tasks.length : 0, key }), ...thread(g.tasks[0]),
          ...(open ? g.tasks.slice(1).flatMap((t) => [prow(sec, t, [t.id], { inner: true }), ...thread(t)]) : [])];
      }), ...(rest > 0 ? [el("button", { type: "button", class: "qmore", "data-act": "more", "data-sec": sec }, `… ${Math.min(PAST_STEP, rest)} more (of ${rest})`)] : [])])];
  };
  $("#tall").setAttribute("aria-pressed", String(!DEST));   // 🧭 All is the icon left of ✕ (2026-10-18 "show the ALL button as an icon next to ✕" ― was the first row of the list)
  const had = document.activeElement?.closest?.("#board .qrow"), hk = had && (had.dataset.job ? `[data-job="${CSS.escape(had.dataset.job)}"]` : `[data-task="${CSS.escape(had.dataset.task)}"]`);   // the focused row keeps the focus through the redraw (Alt+↑/↓ moves on from it)
  $("#board").replaceChildren(
    head("live", q.length),
    ...(SFOLD.has("live") ? [] : q.length ? [...groups.values()].flatMap((g) => g.jobs.length === 1 && g.jobs[0].state === "running"   // nothing waits in it: one row
      ? [row(g.jobs[0], g, true)]
      : [sess(g.k, g.name, g.tip, g.jobs), ...(SFOLD.has(g.k) ? [] : g.jobs.map((j, i) => row(j, g, false, g.k.startsWith("t:") || g.jobs[i - 1]?.task === j.task)))])
      : [el("p", { class: "fhint" }, "Nothing runs or waits. What you send queues here, bundled by session.")]),
    ...ends("check", check, nCheck), ...ends("done", done, nDone));
  if (hk) document.querySelector(`#board .qrow${hk}`)?.focus({ preventScroll: true });
  drawTPick();
  const m = $("#qmenu");   // an open … menu follows its row through the redraw (a running job redraws the list at every step)
  if (m && !m.hidden && m._btn && !m._btn.isConnected) {
    const nb = [...document.querySelectorAll("#board .qdots")].find((b) => b.closest(".qrow").dataset.task === m._row && (b.dataset.job || "") === (m._btn.dataset.job || ""));
    if (nb) { m._btn = nb; nb.setAttribute("aria-expanded", "true"); nb.closest(".qrow").classList.add("menu"); placeMenu(); } else closeRowMenu();
  }
}
// Closing in 👀 moves you on (2026-10-24 "in Your turn, after one Done, switch to the message of the next highlighted task"): the row that
// took the closed one's place (or the one above, when it was the last) opens below. Only when the closed task was the one open (or 🧭 All
// was shown): closing another row while reading one does not pull you away
const reviewRows = () => [...document.querySelectorAll("#board .qrow.ended[data-status=check]")];
function nextReview(at, ids) {
  if (at < 0 || (DEST && !ids.includes(DEST.id))) return;
  const rows = reviewRows(), r = rows[Math.min(at, rows.length - 1)];
  if (!r) return openView(null);   // 👀 is empty: back to 🧭 All
  HILITE = ""; openView({ id: r.dataset.task, title: r.dataset.title || r.dataset.task }); showLog();
  document.querySelector(`#board .qrow.ended[data-status=check][data-task="${CSS.escape(r.dataset.task)}"]`)?.focus({ preventScroll: true });
}
async function markTasks(ids, status, outcome) {   // 👍 / 👎 / ↩ To review: one task at a time (the store takes one per request)
  for (const id of ids) await api(`api/tasks/${encodeURIComponent(id)}`, outcome ? { status, outcome } : { status });
}
// why a task is marked done (2026-11-15 "ask done, cancelled or duplicate when marking it done"; 2026-11-21 "Good / Bad buttons, both
// mark it done and are logged for an agent to score itself"): an agent may learn from it. Each one also stays in the core's marks (GET api/marks)
const OUTCOMES = [{ id: "good", icon: "ThumbUp", label: "Good", tip: "it went well (counted as a win in the agent's record)" },
  { id: "bad", icon: "ThumbDown", label: "Bad", tip: "it did not go well (counted as a loss)" },
  { id: "duplicate", icon: "ContentCopy", label: "Duplicate", tip: "the same as another task (not counted either way)" }];
const OLD_OUTCOMES = [{ id: "cancelled", icon: "Block", label: "Cancelled", tip: "dropped, or it did not work (counted as a failure)" }];   // given before 2026-11-21: still shown in ✅
// ⌘/Ctrl + click (on a phone: … › Select) picks a task row, Shift + click takes a range; 📎 n in the header quotes them all in ③, as the
// explorer does with files (2026-11-03 "a way to quote several tasks at once when they are selected"). While some are picked a click adds or
// drops a row instead of opening it (a phone has no ⌘); Esc or ✕ ends it. The picks are task ids: they survive the list's redraws
const TPICK = new Map();   // task id → title
let TANCHOR = "";
const taskRows = () => [...document.querySelectorAll("#board .qrow[data-task]:not(.qjob)")];
const taskIds = () => [...new Set(taskRows().map((r) => r.dataset.task))];   // in the list's order
function drawTPick() {
  for (const r of taskRows()) { const on = TPICK.has(r.dataset.task); r.classList.toggle("picked", on); TPICK.size ? r.setAttribute("aria-selected", String(on)) : r.removeAttribute("aria-selected"); }
  const b = $("#tpick"), bx = $("#tpick-box");
  const show = !!TPICK.size;
  if (bx) bx.hidden = !show;
  else b.hidden = $("#tpickx").hidden = !show;
  if (show) { b.replaceChildren(mui("AttachFile"), ` ${TPICK.size}`); b.title = b.ariaLabel = `Quote the ${TPICK.size} selected task${TPICK.size > 1 ? "s" : ""} in ③ (Esc: clear the selection)`; }
}
function tpickToggle(r) {
  const t = r.dataset.task;
  TPICK.has(t) ? TPICK.delete(t) : TPICK.set(t, r.dataset.title || t);
  TANCHOR = t; drawTPick();
}
function tpickRange(r) {   // from the anchor (the last row clicked, else the open task) to this one
  const ids = taskIds(), b = ids.indexOf(r.dataset.task), titles = new Map(taskRows().map((x) => [x.dataset.task, x.dataset.title || x.dataset.task]));
  let a = ids.indexOf(TANCHOR || (DEST && DEST.id) || "");
  if (b < 0) return;
  if (a < 0) a = b;
  TPICK.clear(); ids.slice(Math.min(a, b), Math.max(a, b) + 1).forEach((t) => TPICK.set(t, titles.get(t)));
  drawTPick();
}
function tpickClear() { if (!TPICK.size) return false; TPICK.clear(); drawTPick(); return true; }
function quoteTasks() {   // in the list's order; a pick no longer listed (folded away) keeps its place at the end
  const at = new Map(taskIds().map((t, i) => [t, i]));
  addQuotes([...TPICK].sort(([p], [q]) => (at.get(p) ?? 1e9) - (at.get(q) ?? 1e9)).map(([id, title]) => ({ label: title, text: "", task: id })));
  tpickClear();
}
function fullText(j) {   // the row's tooltip: the instruction in full, each @n followed by the whole name of what it quotes; quotes it does not name on their own lines
  const qs = new Map((j.quotes || []).filter((x) => x.n).map((x) => [x.n, x])), used = new Set();
  const body = String(j.full || j.text || j.title || "").replace(AT, (m, pre, n) => { const x = qs.get(+n); if (!x) return m; used.add(x.n); return `${pre}@${n}${x.label}`; });
  return [body, ...(j.quotes || []).filter((x) => !used.has(x.n)).map((x) => `${x.n ? `@${x.n}` : ""}${x.label}`)].join("\n");
}
function withQuotes(j) {   // the first line with each @n as the chip of what it quotes; quotes the line does not name follow it
  const qs = new Map((j.quotes || []).filter((x) => x.n).map((x) => [x.n, x])), body = j.text || j.title, out = [], used = new Set();
  const qchip = (x) => el("span", { class: "qq", title: x.label }, x.n ? el("b", {}, `@${x.n}`) : null, short(x.label, 28));
  let last = 0;
  for (const m of body.matchAll(AT)) {
    const x = qs.get(+m[2]); if (!x) continue;
    const at = m.index + m[1].length;
    out.push(body.slice(last, at), qchip(x)); used.add(x.n); last = at + 1 + m[2].length;
  }
  out.push(body.slice(last));
  return [...out, ...(j.quotes || []).filter((x) => !used.has(x.n)).map(qchip)];
}
// … at the end of a row: the menu of what its job can do (jobActs). One menu for the page, fixed to the viewport so the list's scroll cannot clip it
const dots = (jid) => el("button", { type: "button", class: "qdots", "data-act": "menu", "data-job": jid || null, title: "Quote, stop, edit…", "aria-label": "Actions", "aria-haspopup": "menu", "aria-expanded": "false" }, mui("MoreHoriz"));
function closeRowMenu(back) {
  const m = $("#qmenu"); if (!m || m.hidden) return;
  m.hidden = true;
  const b = m._btn; if (b) { b.setAttribute("aria-expanded", "false"); b.closest(".qrow")?.classList.remove("menu"); if (back && b.isConnected) b.focus(); }
}
async function rowMenu(btn) {
  const m = $("#qmenu");
  if (!m.hidden && m._btn === btn) return closeRowMenu(true);
  closeRowMenu();
  const r = btn.closest(".qrow"), tid = r.dataset.task, jobs = (await api(`api/jobs?task=${encodeURIComponent(tid)}`)).jobs;
  const j = btn.dataset.job ? jobs.find((x) => x.id === btn.dataset.job) : jobs[jobs.length - 1];   // a past row: its last message
  const ids = (r.dataset.ids || "").split(" ").filter(Boolean), many = ids.length > 1 ? ` (${ids.length})` : "";   // a row of 👀 / ✅: what ✓ / ↩ acts on
  const acts = [...(j ? jobActs(j) : [{ how: "quote", icon: "📎", label: "Quote", tip: "Quote this task in ③", go: () => addQuotes([{ label: r.dataset.title || tid, text: "", task: tid }]) }]),
    { how: "select", icon: TPICK.has(tid) ? "☐" : "☑", label: TPICK.has(tid) ? "Unselect" : "Select", tip: "Select it to quote several tasks at once: tap more rows, then 📎 n above the list", go: () => tpickToggle(r) },
    ...(r.dataset.status === "check" ? OUTCOMES.map((o) => ({ how: `done-${o.id}`, icon: mui(o.icon), label: `${o.label}${many}`, tip: `Mark done: ${o.tip}`,
      go: async () => { const at = reviewRows().indexOf(r); await markTasks(ids, "done", o.id); await drawTasks(); nextReview(at, ids); } }))
      : r.dataset.status === "done" ? [{ how: "review", icon: "↩", label: `Back to review${many}`, tip: "Move it back to 👀 To review", go: () => markTasks(ids, "doing") }] : [])];
  if (btn.dataset.job && (!j || ENDED.includes(j.state))) return drawTasks();   // it moved on meanwhile: the list is redrawn with its new state
  m.replaceChildren(...acts.map((a) => el("button", { type: "button", role: "menuitem", "data-how": a.how, title: a.tip, onclick: async (e) => {
    e.stopPropagation(); closeRowMenu();
    try { await a.go(); } catch (err) { alert(`❌ ${err.message}`); }
    drawTasks();
  } }, el("span", { class: "mi" }, a.icon), a.label)));
  m._btn = btn; m._row = tid; m.hidden = false; btn.setAttribute("aria-expanded", "true"); r.classList.add("menu");
  placeMenu(); m.querySelector("button").focus();
}
function placeMenu() {   // under the …, or above it near the bottom of the window
  const m = $("#qmenu"), b = m._btn.getBoundingClientRect(), w = m.offsetWidth, h = m.offsetHeight;
  m.style.left = `${Math.max(4, Math.min(b.right - w, innerWidth - w - 4))}px`;
  m.style.top = `${b.bottom + 4 + h > innerHeight - 4 ? Math.max(4, b.top - 4 - h) : b.bottom + 4}px`;
}
function tickQueue() { document.querySelectorAll("#board .qup[data-started]").forEach((e) => { if (+e.dataset.started) e.textContent = since(+e.dataset.started); }); }
// ① top: fold to one line, widen, or move the line between the tasks and the conversation (all remembered). A phone starts folded
// The heading row works like 📂 Files': ✕ folds and turns into ▾, which opens it again (no ⤢ here: 2026-10-18 "no ⤢ on Tasks" ― the line below moves the height)
// (the 📋 Tasks title itself does not fold: 2026-10-18 "no folding by clicking the word Tasks")
function foldTasks(on) {
  $("#tpane").classList.toggle("folded", on); LS.aetherTfold = on ? "1" : "0";
  const c = $("#tclose"); c.setAttribute("aria-expanded", String(!on)); c.replaceChildren(mui(on ? "ArrowDropDown" : "Close"));
  c.title = on ? "Open the task list" : "Fold the task list to one line (the arrow opens it again)"; c.setAttribute("aria-label", on ? "Open the task list" : "Fold the task list");
}
function setTh(px, save) {   // the height of the tasks (null: back to the default share)
  const L = $("#left");
  if (px === null) { L.style.removeProperty("--th"); if (save) delete LS.aetherTh; return; }
  const h = Math.round(Math.min(Math.max(px, 60), L.getBoundingClientRect().height - 120));
  L.style.setProperty("--th", `${h}px`); if (save) LS.aetherTh = String(h);
}
function splitControls() {
  $("#tall").replaceChildren(mui("Explore"));
  $("#tpickx").replaceChildren(mui("Close"));
  foldTasks(LS.aetherTfold ? LS.aetherTfold === "1" : narrow());
  if (+LS.aetherTh) setTh(+LS.aetherTh);
  delete LS.aetherTfull;   // left by the ⤢ that was removed
  $("#tclose").addEventListener("click", () => foldTasks(!$("#tpane").classList.contains("folded")));
  $("#tall").addEventListener("click", () => { HILITE = ""; openView(null); showLog(); });   // 🧭 All (works while the list is folded too)
  const g = $("#lsplit"), on = () => document.body.classList.contains("tresizing");
  g.addEventListener("pointerdown", (e) => { if (e.button) return; e.preventDefault(); g.setPointerCapture(e.pointerId); document.body.classList.add("tresizing"); });
  g.addEventListener("pointermove", (e) => { if (on()) setTh(e.clientY - $("#left").getBoundingClientRect().top); });
  const end = () => { if (!on()) return; document.body.classList.remove("tresizing"); setTh($("#tpane").getBoundingClientRect().height, true); };
  for (const n of ["pointerup", "pointercancel", "lostpointercapture"]) g.addEventListener(n, end);
  g.addEventListener("dblclick", () => setTh(null, true));
  g.addEventListener("keydown", (e) => { if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return; e.preventDefault(); setTh($("#tpane").getBoundingClientRect().height + (e.key === "ArrowDown" ? 24 : -24), true); });
}
// Drag a waiting row up or down inside its session to change the order it runs in (2026-10-20 "reorder the Tasks queue by drag and drop").
// Only inside a session (other sessions run beside it anyway), and only where the session has two or more waiting. A mouse drags after 5px;
// a finger holds the row 0.35s first (a plain swipe scrolls the list). The list is not redrawn while a row is held (a running job redraws
// it at every step). Esc lets go without moving; Alt+↑/↓ on a focused row does the same from the keyboard
let QDRAG = null, QSWALLOW = false;   // QDRAG: {row, pid, y0, touch, on, timer, before, stale}; QSWALLOW: the click that follows a drop
const qpeers = (r) => [...document.querySelectorAll(`#board .qrow.movable[data-sess="${CSS.escape(r.dataset.sess)}"]`)];
async function moveQueued(row, before) {   // before: the job it goes in front of, null = last of its session. false: nothing to move
  const ids = qpeers(row).map((r) => r.dataset.job), me = row.dataset.job, now = ids.filter((x) => x !== me);
  now.splice(before ? now.indexOf(before) : now.length, 0, me);
  if (now.join() === ids.join()) return false;
  try { await api(`api/jobs/${me}/move`, { before }); }
  catch (err) { if (!/started|nothing was changed/.test(err.message)) alert(`❌ ${err.message}`); }   // it started meanwhile: the redraw shows where things are
  return true;
}
function queueDrag() {
  const pane = $("#tpane"), clear = () => document.querySelectorAll("#board .drop-before, #board .drop-after").forEach((x) => x.classList.remove("drop-before", "drop-after"));
  const begin = () => {
    const d = QDRAG; d.on = true; clearTimeout(d.timer); closeRowMenu();
    d.row.classList.add("dragging"); document.body.classList.add("qdragging");
    try { d.row.setPointerCapture(d.pid); } catch { /* the pointer is already up */ }
  };
  const aim = (y) => {   // the row the held one would go in front of (none: last), shown by a line
    const d = QDRAG, rows = qpeers(d.row), at = rows.find((r) => { const b = r.getBoundingClientRect(); return y < b.top + b.height / 2; });
    clear(); d.before = at ? at.dataset.job : null;
    (at || rows[rows.length - 1]).classList.add(at ? "drop-before" : "drop-after");
    const b = pane.getBoundingClientRect();
    if (y < b.top + 28) pane.scrollTop -= 10; else if (y > b.bottom - 28) pane.scrollTop += 10;   // near an edge the list scrolls
  };
  const end = async (drop) => {
    const d = QDRAG; if (!d) return;
    QDRAG = null; clearTimeout(d.timer);
    let moved = false;
    if (d.on) {
      d.row.classList.remove("dragging"); document.body.classList.remove("qdragging"); clear();
      QSWALLOW = true; setTimeout(() => { QSWALLOW = false; }, 50);
      if (drop) moved = await moveQueued(d.row, d.before);
    }
    if (moved || d.stale) drawTasks();
  };
  $("#board").addEventListener("pointerdown", (e) => {
    const r = e.target.closest(".qrow.movable");
    if (!r || e.button || e.target.closest("button") || QDRAG) return;
    QDRAG = { row: r, pid: e.pointerId, y0: e.clientY, touch: e.pointerType !== "mouse", on: false, before: null, stale: false };
    if (QDRAG.touch) QDRAG.timer = setTimeout(() => { if (QDRAG && !QDRAG.on) { begin(); aim(QDRAG.y0); navigator.vibrate?.(10); } }, 350);
  });
  document.addEventListener("pointermove", (e) => {
    const d = QDRAG; if (!d || e.pointerId !== d.pid) return;
    if (!d.on) {
      if (Math.abs(e.clientY - d.y0) < (d.touch ? 8 : 5)) return;
      if (d.touch) return end(false);   // moved before the hold: it was a swipe, the list scrolls
      begin();
    }
    e.preventDefault(); aim(e.clientY);
  });
  document.addEventListener("pointerup", (e) => { if (QDRAG && e.pointerId === QDRAG.pid) end(true); });
  for (const n of ["pointercancel", "lostpointercapture"]) document.addEventListener(n, (e) => { if (QDRAG && e.pointerId === QDRAG.pid) end(false); });
  $("#board").addEventListener("touchmove", (e) => { if (QDRAG && QDRAG.on) e.preventDefault(); }, { passive: false });   // held: the finger drags, the list does not scroll
  $("#board").addEventListener("contextmenu", (e) => { if (QDRAG) e.preventDefault(); });   // a long press would open the menu
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && QDRAG && QDRAG.on) { e.preventDefault(); end(false); } });
  $("#board").addEventListener("keydown", async (e) => {   // Alt+↑/↓: one place up or down
    const r = e.target.closest?.(".qrow.movable");
    if (!r || !e.altKey || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
    e.preventDefault(); e.stopPropagation();
    const rows = qpeers(r), i = rows.indexOf(r), to = e.key === "ArrowUp" ? i - 1 : i + 2;
    if (to < 0 || i + 1 >= rows.length && e.key === "ArrowDown") return;
    if (await moveQueued(r, rows[to] ? rows[to].dataset.job : null)) {
      await drawTasks();
      document.querySelector(`#board .qrow[data-job="${CSS.escape(r.dataset.job)}"]`)?.focus();
    }
  });
}
let JUMP = "";   // the job a thread row was clicked for: sync scrolls to it after drawing the task's conversation
function toJob(jid) {   // the conversation scrolls to that message (instruction and reply flash). false: it is not drawn
  const b = document.querySelector(`#log .msg.bot[data-jid="${CSS.escape(jid)}"]`);
  if (!b) return false;
  const at = b._me || b; at.scrollIntoView({ block: "start" });
  document.querySelectorAll("#log .msg.flash").forEach((x) => x.classList.remove("flash"));
  void at.offsetWidth; at.classList.add("flash"); b.classList.add("flash");
  return true;
}
function tasksEvents() {
  queueDrag();
  const go = async (e) => {
    if (QSWALLOW) return;   // the click a drop leaves behind
    const act = e.target.closest("button[data-act]");
    if (act && act.dataset.act === "more") { MORE[act.dataset.sec] += PAST_STEP; return drawTasks(); }
    if (act && (act.dataset.act === "good" || act.dataset.act === "bad")) {   // 👍 / 👎 on a row of 👀: that task alone goes to ✅ Done (a folded session's row: its newest task; the next one takes the row)
      const row = act.closest(".qrow"), at = reviewRows().indexOf(row);
      row.querySelectorAll(".qclose").forEach((b) => { b.disabled = true; });   // a second press before the redraw would log it twice
      try { await markTasks([act.dataset.task], "done", act.dataset.act); } catch (err) { alert(`❌ ${err.message}`); return drawTasks(); }
      row.classList.add("closing"); await drawTasks(); return nextReview(at, [act.dataset.task]);
    }
    if (act && act.dataset.act === "thread") { const k = act.dataset.task; TOPEN.has(k) ? TOPEN.delete(k) : TOPEN.add(k); LS.aetherThreadOpen = JSON.stringify([...TOPEN].slice(-50)); return drawTasks(); }
    if (act && act.dataset.act === "unfold") { const k = act.dataset.sess; SOPEN.has(k) ? SOPEN.delete(k) : SOPEN.add(k); LS.aetherSessOpen = JSON.stringify([...SOPEN]); return drawTasks(); }
    if (act && act.dataset.act === "alldone") {   // 👀 To review › ✓ all: everything in it is marked done (one confirm)
      const ids = (await api("api/tasks?all=1")).filter((t) => t.status !== "done" && ENDED.concat("").includes(t.job)).map((t) => t.id);
      if (!ids.length || !confirm(`Mark all ${ids.length} tasks in To review as done?\nNo Good / Bad is given (a weak plus in the record). To rate one, press 👍 / 👎 on it first.`)) return;
      act.disabled = true; act.textContent = "…";
      try { await markTasks(ids, "done", "done"); } catch (err) { alert(`❌ ${err.message}`); }
      return drawTasks();
    }
    if (act) return rowMenu(act);   // …: the whole job is read first (the queue carries its first line only)
    const sh = e.target.closest(".qsess");
    if (sh) { const id = sh.dataset.sess; SFOLD.has(id) ? SFOLD.delete(id) : SFOLD.add(id); LS.aetherSessFold = JSON.stringify([...SFOLD]); return drawTasks(); }
    const r = e.target.closest(".qrow"); if (!r) return;
    if (e.metaKey || e.ctrlKey || TPICK.size && !e.shiftKey) return tpickToggle(r);   // picking: a click adds or drops it (a phone has no ⌘)
    if (e.shiftKey) return tpickRange(r);
    TANCHOR = r.dataset.task;
    const same = DEST && DEST.id === r.dataset.task && $("#log").firstChild;   // already open: no redraw comes, so it scrolls now
    JUMP = r.dataset.jid || "";
    HILITE = ""; openView({ id: r.dataset.task, title: r.dataset.title || r.dataset.task }); showLog();
    if (same && JUMP) { toJob(JUMP); JUMP = ""; }
  };
  $("#board").addEventListener("click", go);
  $("#board").addEventListener("keydown", (e) => { if ((e.key === "Enter" || e.key === " ") && !e.target.closest("button")) { e.preventDefault(); go(e); } else if (e.key === "Escape" && tpickClear()) e.preventDefault(); });
  $("#board").addEventListener("mousedown", (e) => { if (e.shiftKey && e.target.closest(".qrow")) e.preventDefault(); });   // Shift + click picks rows, not the text
  $("#tpick").addEventListener("click", quoteTasks);
  $("#tpickx").addEventListener("click", tpickClear);
  const m = el("div", { id: "qmenu", class: "qmenu", role: "menu", hidden: "" });
  document.body.append(m);
  m.addEventListener("keydown", (e) => {
    const bs = [...m.querySelectorAll("button")], i = bs.indexOf(document.activeElement);
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); bs[(i + (e.key === "ArrowDown" ? 1 : -1) + bs.length) % bs.length].focus(); }
    else if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); closeRowMenu(true); }
  });
  document.addEventListener("click", (e) => { if (!e.target.closest("#qmenu, .qdots")) closeRowMenu(); });
  $("#board").addEventListener("scroll", () => closeRowMenu(), { passive: true });
  addEventListener("resize", () => closeRowMenu());
}

// ---------- 📂 Files: explorer (lazy), folder / file / app views ----------
const OPEN = new Set(JSON.parse(LS.aetherOpen || "[]")), KIDS = new Map();
let FOCUS = "", CUR = JSON.parse(LS.aetherCur || "null"), treeStale = false, FRAME = null;   // CUR: {kind: dir|file|app, path, app?}
const saveOpen = () => { LS.aetherOpen = JSON.stringify([...OPEN]); };
// ⌘/Ctrl + click adds or drops a row, Shift + click / Shift + ↑↓ takes a range; 📎 n in the header quotes them all in ③
// (2026-10-24 "multi-select in EXPLORER with Shift or Cmd (Ctrl)" → "paste into the chat"). A plain click, ↑↓ or Esc ends it.
const PICK = new Map();   // path → row ({path, dir, app?}) picked with a modifier; empty = the open one is the selection
let ANCHOR = "";
// the mark of a file type: one Material icon in one colour (2026-10-24 ―― until then a coloured letter per type)
const EXT = { md: "Article", txt: "Article", log: "Article", pdf: "PictureAsPdf", pptx: "Slideshow", key: "Slideshow", docx: "Description", xlsx: "TableChart", csv: "TableChart",
  json: "DataObject", yaml: "Settings", yml: "Settings", toml: "Settings", py: "Code", js: "Code", ts: "Code", html: "Code", css: "Code", sh: "Terminal",
  png: "Image", jpg: "Image", jpeg: "Image", gif: "Image", webp: "Image", svg: "Image", mp4: "Movie", mov: "Movie", webm: "Movie", mp3: "AudioFile", wav: "AudioFile", m4a: "AudioFile" };
const extOf = (name) => (name.match(/\.([^./]+)$/) || ["", ""])[1].toLowerCase();
const icon = (name) => el("span", { class: "ic" }, mui(EXT[extOf(name)] || "InsertDriveFile"));
const kb = (n) => (n == null ? "" : n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`);
const parent = (p) => p.split("/").slice(0, -1).join("/");
// a long name gives up its middle, not its end: "Quarterly sales review (draft)_v4.pptx" → "Quarterly sales…_v4.pptx", so _v3 / _v4 stay apart.
// The kept end is the extension plus the last short piece after _ - space or （; with none, its last 4 characters
const nmEl = (n, attrs = {}) => {
  const d = n.lastIndexOf("."), ext = d > 0 && n.length - d <= 7 ? n.slice(d) : "", stem = n.slice(0, n.length - ext.length);
  const seg = /[_\-\s（(][^_\-\s（(]{1,10}$/.exec(stem), cut = stem.length - (seg ? seg[0].length : Math.min(4, stem.length));
  return el("span", { class: "nm mid", ...attrs }, el("span", { class: "nh" }, stem.slice(0, cut)), el("span", { class: "nt" }, stem.slice(cut) + ext));
};
const fileUrl = (p) => `files/${p.split("/").map(encodeURIComponent).join("/")}`;
async function kids(dir) {
  if (!KIDS.has(dir)) KIDS.set(dir, await api(`api/files?path=${encodeURIComponent(dir)}`));
  return KIDS.get(dir);
}
function drawTree() {
  const out = [];
  const walk = (dir, depth) => ((KIDS.get(dir) || {}).items || []).forEach((r) => {
    const open = r.dir && OPEN.has(r.path) && KIDS.has(r.path);
    const sel = PICK.size ? PICK.has(r.path) : CUR && r.path === CUR.path;
    out.push(el("div", { class: `frow${r.dir ? " dir" : ""}${sel ? " sel" : ""}${r.path === FOCUS ? " focus" : ""}`, "aria-selected": PICK.size ? String(sel) : null, role: "treeitem", "data-path": r.path, title: r.path, "aria-expanded": r.dir ? String(open) : null },
      ...Array.from({ length: depth }, () => el("span", { class: "ig" })), el("span", { class: "tw" }), r.dir ? (r.app ? el("span", { class: "fapp" }, "🧩") : null) : icon(r.name), nmEl(r.name), star(isFav(r.path))));
    out[out.length - 1]._r = r;
    if (open) walk(r.path, depth + 1);
  });
  walk("", 0);
  $("#frows").replaceChildren(...(out.length ? out : [el("p", { class: "fhint" }, "Empty folder.")]));
  $("#frows").setAttribute("aria-multiselectable", "true");
  const b = $("#fpick");
  b.hidden = !PICK.size;
  if (PICK.size) { b.replaceChildren(mui("AttachFile"), ` ${PICK.size}`); b.title = b.ariaLabel = `Quote the ${PICK.size} selected in ③ (Esc: clear the selection)`; }
  drawFav(); drawHist();
}
// ★ Favorites: rows starred in the tree stay listed above it (2026-10-25 "favorites in the EXPLORER"). The core keeps them per workspace
// (config favorites, 2026-10-26 "sync them across devices"): the phone and the desktop see the same stars; the open folders and the widths stay per browser.
// Only the path is kept: an app's manifest is read fresh when it opens. A star whose file has gone stays, greyed, until unstarred
let FAV = [];   // [{path, dir}] of this workspace, in the order starred
const GONE = new Set();
async function favLoad() {
  FAV = INFO.favorites || [];
  let old = {}; try { old = JSON.parse(LS.aetherFav || "{}"); } catch { /* unreadable: nothing to bring */ }
  const mine = old[INFO.workspace_path] || [];   // stars kept in this browser before 2026-10-26 go to the core once
  if (!mine.length) return;
  for (const f of mine) if (!FAV.some((x) => x.path === f.path)) FAV = INFO.favorites = (await api("api/config", { favorite: { path: f.path, dir: !!f.dir, on: true } })).favorites;
  delete old[INFO.workspace_path]; if (Object.keys(old).length) LS.aetherFav = JSON.stringify(old); else delete LS.aetherFav;
}
async function favSync() {   // back to the page (another device may have starred meanwhile)
  const f = (await api("api/info")).favorites || [];
  if (JSON.stringify(f) !== JSON.stringify(FAV)) { FAV = INFO.favorites = f; drawTree(); }
}
const isFav = (p) => FAV.some((f) => f.path === p);
const star = (on) => el("button", { type: "button", class: `fstar${on ? " on" : ""}`, tabindex: "-1", title: on ? "Remove from favorites" : "Add to favorites", "aria-label": on ? "Remove from favorites" : "Add to favorites", "aria-pressed": String(on) }, mui(on ? "Star" : "StarBorder"));
async function favToggle(r) {
  const on = !isFav(r.path), was = FAV;
  FAV = on ? [...FAV, { path: r.path, dir: !!r.dir }] : FAV.filter((f) => f.path !== r.path);   // the star turns at once; the core's answer settles it
  GONE.delete(r.path); drawTree();
  try { FAV = INFO.favorites = (await api("api/config", { favorite: { path: r.path, dir: !!r.dir, on } })).favorites; }
  catch (e) { FAV = was; alert(`★ not saved: ${e.message}`); }
  drawTree();
}
function drawFav() {
  $("#ffav").replaceChildren(...(FAV.length ? [] : [el("p", { class: "fhint" }, "Star a row (", mui("StarBorder", { class: "inl" }), ") to keep it here.")]), ...FAV.map((f) => {
    const name = f.path.split("/").pop(), gone = GONE.has(f.path);
    return el("div", { class: `frow ffrow${f.dir ? " dir" : ""}${gone ? " gone" : ""}${CUR && CUR.path === f.path ? " sel" : ""}`, role: "treeitem", "data-path": f.path, title: gone ? `${f.path} (no longer there)` : f.path },
      f.dir ? el("span", { class: "ic" }, mui("Folder")) : icon(name), nmEl(name), el("span", { class: "fwhere" }, parent(f.path)), star(true));
  }));
}
async function favOpen(path) {   // the row as its folder lists it now
  const r = ((await kids(parent(path)).catch(() => null))?.items || []).find((x) => x.path === path);
  if (!r) { GONE.add(path); drawFav(); return drawHist(); }
  GONE.delete(path); pickClear(); ANCHOR = path;
  if ((await openRow(r)) === false) return;
  reveal(path).catch(() => {});
}
// History: the files and apps opened last, newest first (2026-11-05 "EXPLORER expandable into FAVORITES, HISTORY, DOCUMENTS"). Kept per workspace in
// this browser, read again on each add so two tabs do not drop each other's. A row opens as a ★ does: from its folder as it lists it now
const HIST_MAX = 20;
let HIST = [];   // [{path, dir}] dir: an app (a folder)
function histAll() { try { return JSON.parse(LS.aetherHist || "{}"); } catch { return {}; } }
function histLoad() { HIST = INFO ? histAll()[INFO.workspace_path] || [] : []; }
function histPut(list) { const all = histAll(); all[INFO.workspace_path] = HIST = list; LS.aetherHist = JSON.stringify(all); }
function histAdd(c) { if (!INFO || c.kind === "dir") return; histLoad(); histPut([{ path: c.path, dir: c.kind === "app" }, ...HIST.filter((h) => h.path !== c.path)].slice(0, HIST_MAX)); }
function drawHist() {
  $("#fhclear").disabled = !HIST.length;
  $("#fhist").replaceChildren(...(HIST.length ? [] : [el("p", { class: "fhint" }, "Files you open show here.")]), ...HIST.map((h) => {
    const name = h.path.split("/").pop(), gone = GONE.has(h.path);
    return el("div", { class: `frow ffrow${gone ? " gone" : ""}${CUR && CUR.path === h.path ? " sel" : ""}`, role: "treeitem", "data-path": h.path, "data-dir": h.dir ? "1" : null, title: gone ? `${h.path} (no longer there)` : h.path },
      h.dir ? el("span", { class: "ic" }, mui("Extension")) : icon(name), nmEl(name), el("span", { class: "fwhere" }, parent(h.path)), star(isFav(h.path)));
  }));
}
// The three parts fold at their header; which are folded stays in this browser
const SHUT = new Set(JSON.parse(LS.aetherShut || "[]"));
function secDraw() { document.querySelectorAll("#ftree .fsec").forEach((x) => { const shut = SHUT.has(x.dataset.sec); x.classList.toggle("shut", shut); x.querySelector(".fsec-t").setAttribute("aria-expanded", String(!shut)); }); }
function secToggle(k) { SHUT.has(k) ? SHUT.delete(k) : SHUT.add(k); LS.aetherShut = JSON.stringify([...SHUT]); secDraw(); }
const shown = () => [...document.querySelectorAll("#frows .frow")];
function pickToggle(row) {   // ⌘/Ctrl + click: the row the person was on comes along, as in VS Code
  const at = shown().find((x) => x.dataset.path === FOCUS);
  if (!PICK.size && at && at !== row) PICK.set(at.dataset.path, at._r);
  PICK.has(row.dataset.path) ? PICK.delete(row.dataset.path) : PICK.set(row.dataset.path, row._r);
  ANCHOR = FOCUS = row.dataset.path; drawTree();
}
function pickRange(to) {   // Shift: from the anchor (the last row clicked) to this one, in the order the tree shows
  const rows = shown(), b = rows.findIndex((x) => x.dataset.path === to);
  let a = rows.findIndex((x) => x.dataset.path === (ANCHOR || FOCUS));
  if (b < 0) return;
  if (a < 0) a = b;
  ANCHOR = rows[a].dataset.path; PICK.clear();
  rows.slice(Math.min(a, b), Math.max(a, b) + 1).forEach((x) => PICK.set(x.dataset.path, x._r));
  FOCUS = to; drawTree(); toFocus();
}
function pickClear() { if (!PICK.size) return false; PICK.clear(); drawTree(); return true; }
function quotePick() {   // in the tree's order; a row inside a folder since closed keeps its place at the end
  const at = new Map(shown().map((x, i) => [x.dataset.path, i])), rows = [...PICK.values()];
  rows.sort((p, q) => (at.get(p.path) ?? 1e9) - (at.get(q.path) ?? 1e9));
  addQuotes(rows.map((r) => (r.dir ? folderQuote(r.path, r.app) : { label: `📄 ${r.path}`, text: "", path: r.path })));
  pickClear();
}
const toFocus = () => document.querySelector("#frows .frow.focus")?.scrollIntoView({ block: "nearest" });
async function loadOpen(under) { await Promise.all([...OPEN].filter((d) => under == null || d.startsWith(`${under}/`)).map((d) => kids(d).catch(() => OPEN.delete(d)))); }
async function toggle(path, want = !OPEN.has(path)) {
  if (want) { try { await kids(path); OPEN.add(path); await loadOpen(path); } catch { OPEN.delete(path); } } else OPEN.delete(path);
  saveOpen(); drawTree();
}
async function reveal(path, openSelf = false) {   // open every folder above it and move to its row
  const parts = path ? path.split("/") : [];
  await kids("");
  for (let i = 1; i < parts.length + (openSelf ? 1 : 0); i++) { const d = parts.slice(0, i).join("/"); await kids(d); OPEN.add(d); }
  saveOpen(); FOCUS = path; drawTree(); toFocus();
}
async function refreshTree() { KIDS.clear(); await kids(""); await loadOpen(); saveOpen(); drawTree(); }
const view = (on) => $(".fx").classList.toggle("viewing", on);   // narrow panel: the tree or the preview
const fbtn = (text, go, attrs = {}) => el("button", { type: "button", onclick: go, ...attrs }, text);
function crumb(path) {   // workspace › a › b (click to open that folder in the tree)
  const parts = path ? path.split("/") : [], c = el("div", { class: "fcrumb" }, fbtn(INFO.workspace, () => { view(false); openDir(""); }));
  parts.forEach((p, i) => c.append(el("span", { class: "sep" }, "›"), i === parts.length - 1 ? el("b", {}, p) : fbtn(p, () => { view(false); const d = parts.slice(0, i + 1).join("/"); reveal(d, true); openDir(d); })));
  return c;
}
function groupBar(nodes) {   // join contiguous plain buttons into .facts-group; keep ▼ split buttons (.fsplit) and non-button controls separate
  const out = [];
  let run = [];
  const flush = () => { if (run.length) { out.push(el("div", { class: "facts-group", role: "group" }, ...run)); run = []; } };
  for (const n of nodes) {
    if (!n) continue;
    if (n.tagName === "BUTTON") run.push(n);
    else { flush(); out.push(n); }
  }
  flush();
  return out;
}
function placeFmenu(menu) {   // flip to left-aligned when right-aligned would clip past the left edge (e.g., narrow mobile screens)
  menu.classList.remove("flip");
  if (menu.getBoundingClientRect().left < 8) menu.classList.add("flip");
}
function bar(path, ...acts) {
  $("#fbar").replaceChildren(
    fbtn(mui("ArrowBack"), () => { view(false); toFocus(); }, { class: "fback", title: "Back to Explorer", "aria-label": "Back to Explorer" }),
    crumb(path),
    el("div", { class: "facts" }, navBox(), ...groupBar(acts), el("span", { class: "fext", role: "group", "aria-label": "Controls of the open page" })));
}
// The page's own controls (spec/custom.md §3.1): text only, a few of them, and they die with the frame that sent them. The core's own (← → 📎 🔄) stay put
function extBar(items) {
  const box = $("#fbar .fext"); if (!box) return;
  const str = (v, n) => String(v ?? "").slice(0, n), fire = async (x, value = "", full = x.full) => {
    if (full && FRAME && !document.fullscreenElement) { try { await FRAME.requestFullscreen(); FULL = FRAME; FRAME.focus(); } catch { pseudoFull(true); } }   // no Fullscreen API (iPhone Safari): the frame covers the window instead
    post("bar", { id: x.id, value });
  };
  const nodes = (Array.isArray(items) ? items : []).slice(0, 6).filter((x) => x && typeof x.id === "string").map((x) => {
    const opts = (Array.isArray(x.options) ? x.options : []).slice(0, 12).filter((o) => o && typeof o === "object")
      .map((o) => ({ head: o.head != null ? str(o.head, 24) : null, value: str(o.value, 60), label: str(o.label, 24), icon: str(o.icon, 40), title: str(o.title, 200) || null, full: "full" in o ? !!o.full : !!x.full }));
    const label = str(x.label, 24), title = str(x.title, 200) || null, off = x.disabled ? "" : null;
    const words = (t, ic) => (ic && MUI[ic] ? [mui(ic, { class: t ? "lead" : "" }), t] : t);   // "icon": a Material name (spec/custom.md §3.1) ―― a head emoji in the label works too
    if (x.select) return el("label", { class: "fsel", title }, label || x.icon ? el("span", { class: "lbl" }, words(label, str(x.icon, 40))) : null,
      el("select", { "aria-label": label || title || x.id, disabled: off, onchange: (e) => fire(x, e.target.value, false) }, ...opts.filter((o) => o.head == null).map((o) => el("option", { value: o.value, title: o.title, selected: o.value === str(x.value, 60) ? "" : null }, o.label))));
    const [leadIc, rest] = muiLead(label, str(x.icon, 40));
    const ic = leadIc || (x.id === "clear" ? mui("Close") : null);
    const plain = (rest || label || x.id).trim();
    const tip = title ? (plain && !title.includes(plain) ? `${plain} — ${title}` : title) : plain;
    let body, iconOnly = false;
    if (ic) {
      const mNum = x.id === "quote" && /^(\d+)/.exec(plain);
      if (mNum) body = [ic, ` ${mNum[1]}`];
      else if (/\d/.test(plain)) body = [ic, plain];
      else { body = ic; iconOnly = true; }
    } else body = label || x.id;
    const pressed = typeof x.pressed === "boolean" ? String(x.pressed) : null;   // a toggle says its state (spec/preview.md: bar items)
    const cls = [x.primary ? "primary" : "", iconOnly ? "ficon" : ""].filter(Boolean).join(" ") || null;
    const main = fbtn(body, () => fire(x), { title: tip, disabled: off, class: cls, "aria-label": tip, "aria-pressed": pressed });
    if (!opts.length) return main;
    const menu = el("div", { class: "fmenu", role: "menu", hidden: "" }, ...opts.map((o) => (o.head != null ? el("div", { class: "fmhead", role: "presentation" }, o.head)
      : fbtn([el("span", { class: "fml" }, words(o.label, o.icon)), o.title ? el("small", {}, o.title) : null], () => { menu.hidden = true; fire(x, o.value, o.full); }, { role: "menuitem" }))));
    return el("span", { class: "fsplit" }, main, fbtn(mui("ArrowDropDown"), () => { const was = menu.hidden; document.querySelectorAll("#fbar .fmenu").forEach((m) => { m.hidden = true; }); menu.hidden = !was; if (!menu.hidden) placeFmenu(menu); },
      { class: "fmore", "aria-haspopup": "menu", title: `${plain}: more`, "aria-label": `${plain}: more`, disabled: off }), menu);
  });
  box.replaceChildren(...groupBar(nodes));
}
let FULL = null;   // the frame a "full" control put in full screen: tell it when it leaves (Esc)
// 2026-10-29 "can I present full screen on a phone turned sideways?": iPhone Safari has no element Fullscreen API (only <video>), so ▶ ran inside the small panel.
// Then the frame is laid over the whole window (body.pfull, iframe.pfull, 100dvh) until the page ends its show (the "fullscreen" off message below).
// 2026-10-29 "turned sideways, the tabs show and it is not full screen": a page cannot hide Safari's own bars (only a home-screen app has none: the
// manifest in index.html). What it can take is the strips beside the notch: viewport-fit=cover while it covers the window, the frame padded by the safe area
function pseudoFull(on) {
  if (on && !FRAME) return;
  const vp = document.querySelector('meta[name="viewport"]'), fit = ", viewport-fit=cover";
  if (vp) vp.content = vp.content.replace(fit, "") + (on ? fit : "");
  document.body.classList.toggle("pfull", on);
  document.querySelectorAll("iframe.pfull").forEach((f) => f.classList.remove("pfull"));
  if (on) { FRAME.classList.add("pfull"); FULL = FRAME; FRAME.focus(); } else if (FULL && !document.fullscreenElement) FULL = null;
}
document.addEventListener("fullscreenchange", () => { if (FULL && !document.fullscreenElement) { if (FULL === FRAME) post("fullscreen", { on: false }); FULL = null; } });
document.addEventListener("click", (e) => { if (!e.target.closest("#fbar .fsplit")) document.querySelectorAll("#fbar .fmenu").forEach((m) => { m.hidden = true; }); });
// Links inside a preview (page → core "file.open") and the rows of an open folder keep a history: ← → in the bar (2026-10-31 "a picture opened
// from the thumbnails has no way back"). Anything else that opens a file or folder clears it. A folder comes back where it was scrolled to
const NAV = { back: [], fwd: [], top: 0, going: false };
const here = () => CUR && { path: CUR.path, dir: CUR.kind === "dir", app: CUR.kind === "app" ? CUR.app : null, ...(CUR.hash ? { hash: CUR.hash } : {}), top: CUR.kind === "file" ? NAV.top : CUR.kind === "dir" ? $(".fmain").scrollTop : 0 };
function navBox() {
  const b = el("span", { class: "fnav", role: "group", "aria-label": "Link history", hidden: NAV.back.length || NAV.fwd.length ? null : "" },
    fbtn(mui("ArrowBack"), () => navGo("back"), { class: "ficon", title: "Back", "aria-label": "Back", disabled: NAV.back.length ? null : "" }),
    fbtn(mui("ArrowForward"), () => navGo("fwd"), { class: "ficon", title: "Forward", "aria-label": "Forward", disabled: NAV.fwd.length ? null : "" }));
  return b;
}
const navDraw = () => { const b = $("#fbar .fnav"); if (b) b.replaceWith(navBox()); };
async function navGo(dir) {
  const to = NAV[dir][NAV[dir].length - 1], from = here();
  if (!to) return;
  if (CUR && CUR.kind === "file" && to.path === CUR.path && !to.dir) { NAV[dir].pop(); (dir === "back" ? NAV.fwd : NAV.back).push(from); NAV.top = to.top; post("scroll.to", { top: to.top }); return navDraw(); }   // a jump inside the same file
  if (!(await leaveApp(to.app ? "app" : to.dir ? "dir" : "file", to.path))) return;
  NAV[dir].pop();
  (dir === "back" ? NAV.fwd : NAV.back).push(from);
  NAV.going = true;
  try { await (to.app ? openApp(to.path, to.app, to.hash || "") : to.dir ? openDir(to.path).then(() => { $(".fmain").scrollTop = to.top || 0; }) : openFile(to.path, { top: to.top })); reveal(to.path).catch(() => {}); } finally { NAV.going = false; }
}
async function linkOpen(rel, hash, push = true) {   // page → core "file.open": a workspace path the page resolved. Folder or file, through the guarded API
  const from = here();
  if (CUR && CUR.kind === "file" && rel === CUR.path) { if (push && from) { NAV.back.push(from); NAV.fwd = []; navDraw(); } return; }   // #anchor in the same file: the page scrolls itself
  const name = rel.split("/").pop(), d = await api(`api/files?path=${encodeURIComponent(parent(rel))}`), r = d.items.find((x) => x.name === name);
  if (!r) throw new Error("not found");
  NAV.going = push;
  LINKHASH = hash ? String(hash).replace(/^#/, "") : "";   // an app opened from a link gets it in its "open" message (2026-11-03 deep links)
  try { if ((await openRow(r)) === false) return; } finally { NAV.going = false; LINKHASH = ""; }
  if (push && from) { NAV.back.push(from); NAV.fwd = []; }
  navDraw(); reveal(rel, !!r.dir).catch(() => {});
}
function setCur(c) { if (!NAV.going) { NAV.back = []; NAV.fwd = []; } NAV.top = 0; CUR = c; LS.aetherCur = JSON.stringify(c); histAdd(c); FOCUS = c.path; drawTree(); view(true); $(".fmain").classList.toggle("frame", c.kind !== "dir"); $(".fmain").scrollTop = 0; }
const folderQuote = (path, app) => ({ label: `${app ? "🧩" : "📁"} ${path}/`, text: "", path, rules: app && app.rules ? `${path}/${app.rules}` : "" });
const quoteFolder = (path, app) => addQuotes([folderQuote(path, app)]);
const absPath = (path) => (path ? `${INFO.workspace_path}/${path}` : INFO.workspace_path);   // to paste into a terminal or another chat
const zipName = (path) => `${path.split("/").pop()}.folder.zip`;
// An app or an extension that uses files outside its folder (../, an absolute path, a link out) would not run from its zip: the person
// sees them first and may still take it (2026-10-24 "check what an app or an extension depends on before it is downloaded"), or 📥 have
// the agent copy them in: a prompt lands in ③ with the folder quoted, for the person to read and send (2026-10-24 "a button to bring them in")
const depLine = (d) => `${d.target}  ← ${d.file}${d.ref.startsWith("link") ? "" : ` (${d.ref})`}${d.more ? ` +${d.more} more` : ""}`;
function depAsk(path, deps) {   // → "take" · "dl" · anything else: no
  const d = $("#depdlg"), name = path.split("/").pop(), n = `${deps.length}${deps.length >= 50 ? "+" : ""}`;
  $("#depwhat").textContent = `“${name}” uses ${n} file${deps.length > 1 ? "s" : ""} outside its folder. Its ${zipName(path)} will not hold them, so it may not run elsewhere.`;
  $("#deplist").replaceChildren(...deps.map((x) => el("li", {}, el("code", {}, x.target), " ← ", x.file, x.more ? el("small", {}, ` +${x.more} more`) : null)));
  return new Promise((done) => { d.onclose = () => done(d.returnValue); d.returnValue = ""; d.showModal(); $("#depno").focus(); });   // the safe choice has the focus
}
function depTake(path, app, deps) {
  addQuotes([folderQuote(path, app)]);   // puts @n where the cursor of ③ is
  const ta = $("#say"), at = ta.selectionStart, kind = app ? "app" : "extension";
  const text = `← this ${kind} uses ${deps.length >= 50 ? "50 or more" : deps.length} file${deps.length > 1 ? "s" : ""} outside its folder, so its ${zipName(path)} would not run elsewhere. Bring them in:
- copy each one into the folder (a subfolder such as vendor/ or shared/ is fine), and point the code at the copy with a path relative to the folder (no ../, no absolute path)
- leave the originals where they are
- do not copy a whole project, a large folder, a venv or cache, or another program's data: list those and ask me instead
- then check that it still runs, and that nothing in it points outside its folder

${deps.map((d) => `- ${depLine(d)}`).join("\n")}
`;
  ta.value = LS.aetherDraft = ta.value.slice(0, at) + text + ta.value.slice(at);
  ta.focus(); ta.selectionStart = ta.selectionEnd = at + text.length; growSay();
}
async function zipGet(path, app, history = true) {   // the name in the URL and in download too: a relay that drops Content-Disposition would save it as "zip" (2026-10-24)
  const h = history ? "" : "&history=0";   // without the app's past data and venvs: what is checked is what the zip holds
  const deps = (await api(`api/zipdeps?path=${encodeURIComponent(path)}${h}`)).deps;
  const how = deps.length ? await depAsk(path, deps) : "dl";
  if (how === "take") return depTake(path, app, deps);
  if (how !== "dl") return;
  const a = el("a", { href: `api/zip/${encodeURIComponent(zipName(path))}?path=${encodeURIComponent(path)}&force=1${h}`, download: zipName(path) });
  document.body.append(a); a.click(); a.remove();
}
// A folder gets ▾ at the edge of ⬇: Push / Pull of the repository it is in ―― a listed one, or a clone of its own (the core's too: its
// own git settings and credentials, nothing in settings.json); not in one yet: ⚙ › Extensions › New repo opens with it. An app's ▾ also
// downloads with its past data or without it and its venvs (aether.json "history"), to try the app elsewhere where the venvs are made again
let LINK_ASK = null;   // {source, url}: the form ⚙ › Extensions opens with (after the GitHub sign-in, when there is none)
async function appGit(path, op) {
  try {
    let w = await api(`api/settings/where?path=${encodeURIComponent(path)}`);
    if (!w.name && w.inside) w = await api(`api/settings/where?path=${encodeURIComponent(w.inside)}`);   // inside another clone: that clone is what is linked
    if (!w.name && w.clone) return cloneGit(path, w.clone, op);
    if (!w.name) { LINK_ASK = { source: w.path, url: w.origin || "", candidates: w.candidates || [] }; return wsDialog(false, "ext"); }
    if (w.mirror) {   // the folder is copied into the repository's clone (w.mirror.to) and pushed; Pull brings what changed there back
      const to = `${w.repo}${w.mirror.to ? ` (${w.mirror.to}/)` : ""}`;
      const msg = op === "push" ? prompt(`Copy ${w.mirror.from} into ${to} and push.\nCommit message:`, `Update ${w.mirror.from.split("/").pop()}`) : "";
      if (op === "push" && msg === null) return;
      const r = await api("api/settings/mirror", { path, op, message: (msg || "").trim() });
      if (op === "pull") { refreshTree().catch(() => {}); return alert(r.files ? `Pulled ${to}: ${r.files} file(s) changed in ${w.mirror.from}` : `Nothing new in ${to}`); }
      return alert(r.pushed ? `Pushed ${w.mirror.from} to ${to} (${r.committed} file(s))` : `Nothing to push: ${to} has ${w.mirror.from} as it is`);
    }
    if (op === "pull") {
      const r = await api("api/settings/sync", { name: w.name, wait: true }), row = (r.extensions || []).find((x) => x.name === w.name);
      if (row?.state === "failed") throw new Error(row.message || "Pull failed");
      refreshTree().catch(() => {}); refreshInfo().catch(() => {});
      return alert(`Pulled ${w.repo}`);
    }
    const n = (w.git?.changed || []).length, ahead = w.git?.ahead || 0;
    if (!n && !ahead && w.git?.upstream) return alert(`Nothing to push: ${w.repo} has everything here`);
    const msg = n ? prompt(`${n} changed file(s) go to ${w.repo}.\nCommit message:`, "") : "";
    if (n && !(msg || "").trim()) return;
    const r = await api("api/settings/push", { name: w.name, message: (msg || "").trim() });
    alert(`Pushed ${r.pushed} commit(s) to ${w.repo}`);
  } catch (x) { alert(`${op === "pull" ? "Pull" : "Push"}: ${x.message}`); }
}
async function cloneGit(path, c, op) {   // a clone of its own: Pull merges its upstream in, Push commits and pushes where git pushes
  const where = c.root || "the workspace";
  if (op === "pull") {
    const r = await api("api/git/pull", { path });
    const p = r.pull;
    refreshTree().catch(() => {}); refreshInfo().catch(() => {});
    let say = !p.pulled ? `${where}: already up to date with ${c.upstream}` : `Pulled ${p.pulled} commit${p.pulled > 1 ? "s" : ""} from ${c.upstream} into ${where}${p.merged ? " (merged)" : ""}`;
    if (p.stash_conflict) say += "\nYour edits did not go back cleanly: see git stash list in the clone.";
    if (!r.core.changed) return alert(say);
    if (r.core.auto_reload) return alert(`${say}\nThe core's own code came with it: --reload swaps it in.`);
    if (!r.core.can_restart) return alert(`${say}\nThe core's own code came with it: restart AetherRSI to run it.`);
    if (!confirm(`${say}\n\nThe core's own code came with it. Restart AetherRSI now to run it?\nRunning agent jobs are kept alive.`)) return;
    await api("api/settings/core/restart", {});
    return setTimeout(() => location.reload(), 2500);
  }
  if (c.push_blocked) return alert(`Push: ${c.push_blocked}`);
  const n = (c.changed || []).length;
  if (!n && !c.ahead) return alert(`Nothing to push: ${c.push_to} has everything in ${where}`);
  let msg = "";
  if (n) {
    const list = c.changed.slice(0, 15).join("\n") + (n > 15 ? `\n… and ${n - 15} more` : "");
    msg = prompt(`Commit these ${n} file(s) of ${where} and push them to\n${c.push_to} (${c.push_url})?\n\n${list}\n\nCommit message:`, c.commit_message || "");
    if (msg === null) return;
    if (!msg.trim()) return alert("Push: a commit message is needed");
  } else if (!confirm(`Push ${c.ahead} commit(s) of ${where} to\n${c.push_to} (${c.push_url})?`)) return;
  const r = await api("api/git/push", { path, message: msg.trim() });
  alert(r.push.pushed ? `Pushed ${r.push.pushed} commit${r.push.pushed > 1 ? "s" : ""} to ${c.push_to}` : "Nothing to push");
}
function zipBtn(path, app, attrs = {}) {
  const go = (history) => zipGet(path, app, history).catch((err) => alert(err.message));
  const main = fbtn(mui("Download"), () => go(true), { class: "ficon", title: `Download this ${app ? "app" : "folder"} as ${zipName(path)}`, "aria-label": `Download this ${app ? "app" : "folder"} as zip`, ...attrs });
  const item = (id, icon, words, small, run) => fbtn([el("span", { class: "fml" }, mui(icon), words), el("small", {}, small)], () => { menu.hidden = true; run(); }, { role: "menuitem", id });
  const hist = (app?.history || []).length;
  const menu = el("div", { class: "fmenu fzipm", role: "menu", hidden: "" },
    ...(hist ? [item("fzipwith", "Download", "With past data", "everything in the folder", () => go(true)),
      item("fzipwithout", "Download", "Without past data", `leaves out ${app.history.join(", ")} and venvs (made again where it goes)`, () => go(false))] : []),
    item("fgitpush", "Upload", "Push", "send what changed to its Git repository (none yet: make or link one)", () => appGit(path, "push")),
    item("fgitpull", "Sync", "Pull", "bring in what its Git repository has new", () => appGit(path, "pull")));
  const told = async () => {   // what Push / Pull would do here, said in the menu when it opens (a clone of its own: from its git settings, no network)
    try {
      const w = await api(`api/settings/where?path=${encodeURIComponent(path)}`), c = w.clone;
      if (!c) return;
      const n = (c.changed || []).length, out = [c.ahead && `${c.ahead} commit${c.ahead > 1 ? "s" : ""}`, n && `${n} changed file${n > 1 ? "s" : ""}`].filter(Boolean).join(" · ");
      menu.querySelector("#fgitpush small").textContent = c.push_blocked ? `off here: ${c.push_blocked}` : out ? `${out} → ${c.push_to}` : `nothing to send to ${c.push_to}`;
      menu.querySelector("#fgitpull small").textContent = `merge what ${c.upstream} has new${c.behind ? ` (${c.behind} commit${c.behind > 1 ? "s" : ""} at the last fetch)` : ""}`;
    } catch {}
  };
  return el("span", { class: "fsplit" }, main, fbtn(mui("ArrowDropDown"), () => { const was = menu.hidden; document.querySelectorAll("#fbar .fmenu").forEach((m) => { m.hidden = true; }); menu.hidden = !was; if (!menu.hidden) { placeFmenu(menu); told(); } },
    { class: "fmore", id: `${attrs.id || "fzip"}more`, "aria-haspopup": "menu", title: hist ? "Download with or without its past data · Push / Pull" : "Push / Pull its Git repository", "aria-label": "More: download, Push, Pull" }), menu);
}
const copyPath = (path, attrs = {}) => copyBtn(() => absPath(path), `Copy the path: ${absPath(path)}`, { class: "ficon", ...attrs });
function mkdirTarget() {
  if (FOCUS) {
    const r = shown().find((x) => x.dataset.path === FOCUS);
    if (r) return r.classList.contains("dir") ? FOCUS : parent(FOCUS);
  }
  return CUR ? (CUR.kind === "file" ? parent(CUR.path) : CUR.path) : "";
}
function mkdirDialog(dir = mkdirTarget()) {
  const d = $("#mkdirdlg"), inp = $("#mkdirinp"), err = $("#mkdirerr"), ok = $("#mkdirok");
  $("#mkdirwhere").textContent = `Inside ${INFO.workspace}/${dir ? `${dir}/` : ""}`;
  inp.value = ""; err.hidden = true; ok.disabled = false;
  $("#mkdircancel").onclick = () => d.close();
  $("#mkdirform").onsubmit = async (e) => {
    e.preventDefault();
    const name = inp.value.trim();
    if (!name) return inp.focus();
    ok.disabled = true; err.hidden = true;
    try {
      const r = await api("api/mkdir", { path: dir, name });
      d.close();
      KIDS.clear(); await kids(""); await loadOpen();
      await reveal(r.path, true);
      await openDir(r.path);
    } catch (x) {
      err.replaceChildren(...lead(`❌ ${x.message}`));
      err.hidden = false; ok.disabled = false; inp.focus(); inp.select();
    }
  };
  d.showModal(); inp.focus();
}
async function openDir(path) {
  if (!(await leaveApp("dir", path))) return false;
  const d = await api(`api/files?path=${encodeURIComponent(path)}`);
  KIDS.set(path, d); dropFrame(); setCur({ kind: "dir", path });
  const nd = d.items.filter((r) => r.dir).length, nm = d.items.filter((r) => !r.dir && mediaOf(r.name)).length;
  const grid = nm > 0 && (LS.aetherGrid ? LS.aetherGrid === "1" : nm * 2 >= d.items.length - nd);   // the person's pick, else thumbnails when half the files or more are media
  bar(path, ...(d.app ? [fbtn(mui("PlayArrow"), () => openApp(path, d.app), { class: "ficon", title: `Open ${d.app.label}`, "aria-label": `Open ${d.app.label}` })] : []),
    fbtn(mui("CreateNewFolder"), () => mkdirDialog(path), { class: "ficon", id: "fmkdirbar", title: "New folder in this folder", "aria-label": "New folder in this folder" }),
    path ? fbtn(mui("AttachFile"), () => quoteFolder(path, d.app), { class: "ficon", id: "fquotedir", title: `Quote this ${d.app ? "app" : "folder"} in ③`, "aria-label": `Quote this ${d.app ? "app" : "folder"} in ③` }) : null,
    copyPath(path, { id: "fcopypath" }), path ? zipBtn(path, d.app, { id: "fzipdir" }) : null,
    nm ? fbtn(mui(grid ? "ViewList" : "GridView"), () => { LS.aetherGrid = grid ? "0" : "1"; openDir(path); }, { class: "ficon", id: "fgridbtn", title: grid ? "Show the files as a list" : "Show images and videos as thumbnails (remembered)", "aria-label": grid ? "Show as list" : "Show as thumbnails" }) : null,
    el("span", { class: "fcount" }, `${nd} folders · ${d.items.length - nd} files`));
  const go = (r) => async () => {   // a folder opens its contents (an app folder: the app), a file its preview; ← comes back to this folder
    const from = here();
    NAV.going = true;
    try { await openRow(r); } finally { NAV.going = false; }
    NAV.back.push(from); NAV.fwd = []; navDraw(); reveal(r.path).catch(() => {});
  };
  const lead = (r) => (r.dir ? el("span", { class: "fdi" }, r.app ? "🧩" : "📁") : icon(r.name));
  const row = (r) => el("li", {}, fbtn([lead(r), el("span", { class: "nm" }, r.name), el("span", { class: "fsz" }, r.dir ? "" : kb(r.size))], go(r)));
  if (!d.items.length) return $("#fbody").replaceChildren(el("p", { class: "fhint fempty" }, "Empty folder."));
  if (!grid) return $("#fbody").replaceChildren(el("ul", { class: "fdir" }, ...d.items.map(row)));
  const ul = el("ul", { class: "fgrid" }), more = el("p", { class: "fmore" });
  let shown = 0;
  const page = () => {
    ul.append(...d.items.slice(shown, shown + GRID_PAGE).map((r) => el("li", {}, fbtn([thumb(r) || el("span", { class: "fth" }, lead(r)), nmEl(r.name, { title: r.name }), el("span", { class: "fsz" }, r.dir ? "" : kb(r.size))], go(r), { title: r.name }))));
    shown = Math.min(d.items.length, shown + GRID_PAGE);
    more.replaceChildren(...(shown < d.items.length ? [fbtn(`Show ${Math.min(GRID_PAGE, d.items.length - shown)} more (${shown} / ${d.items.length})`, page)] : []));
  };
  page();
  $("#fbody").replaceChildren(ul, more);
}
// ▦ Thumbnails: the shell is not sandboxed, so an image or a video loads straight from files/ (no thumbnails are made: the original is read).
// Images load lazily; a video gets its src only when it scrolls near, and shows its first frame (files/ has no Range: the whole file is read).
const MEDIA = { img: new Set(["png", "jpg", "jpeg", "gif", "webp", "avif", "bmp", "ico", "svg", "apng"]), vid: new Set(["mp4", "m4v", "webm", "mov", "ogv"]) };
const mediaOf = (name) => { const x = extOf(name); return MEDIA.img.has(x) ? "img" : MEDIA.vid.has(x) ? "vid" : ""; };
const GRID_PAGE = 200;
const vidIO = new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) { e.target.src = e.target.dataset.src; vidIO.unobserve(e.target); } }), { rootMargin: "300px" });
function thumb(r) {
  const k = !r.dir && mediaOf(r.name), src = fileUrl(r.path);
  if (!k) return null;
  const fail = (e) => e.target.parentNode.replaceChildren(icon(r.name));
  if (k === "img") return el("span", { class: "fth" }, el("img", { src, alt: "", loading: "lazy", decoding: "async", draggable: "false", onerror: fail }));
  const v = el("video", { "data-src": `${src}#t=0.1`, muted: "", playsinline: "", preload: "metadata", disablepictureinpicture: "", onerror: fail,
    onmouseenter: (e) => { e.target.muted = true; e.target.play().catch(() => {}); }, onmouseleave: (e) => { e.target.pause(); e.target.currentTime = 0.1; } });   // hover plays it, silently
  vidIO.observe(v);
  return el("span", { class: "fth vid" }, v);
}
function snapFrame() {   // a page that fills its viewport (height: 100vh) in a frame of 713.5 px scrolls by half a pixel, on and off every frame
  const f = $("#fbody > iframe.fsite"), r = $("#fbody").getBoundingClientRect();   // (the scrollbar comes, the page shrinks, it goes): whole pixels only
  if (f && r.width) Object.assign(f.style, { flex: "none", width: `${Math.floor(r.width)}px`, height: `${Math.floor(r.height)}px` });
}
function dropFrame() {
  if (FRAME?._abort) FRAME._abort.abort();
  for (const ws of FRAME_WS.values()) try { ws.close(); } catch {}
  FRAME_WS.clear();
  FRAME = null;
}
function frame(src, title, onload, ext = null) {   // ext: the preview extension (it may read its own folder)
  dropFrame();
  const f = el("iframe", { class: "fsite", src, sandbox: "allow-scripts allow-modals", allow: "fullscreen", title });
  f._ext = ext;
  f.addEventListener("load", () => { post("theme", { dark: false }); onload(); post("dest", { task: DEST }); });
  FRAME = f; $("#fbody").replaceChildren(f); snapFrame();
}
async function bytes(path, signal, onProgress) {   // a "binary": true preview gets the file as an ArrayBuffer (pptx, images…), read through the same guarded tree
  // In Range pieces of CHUNK: Cloud Run answers 500 to one response over 32 MiB, so a 92 MB mp4 through the relay never opened (2026-11-04)
  const url = fileUrl(path);
  const wait = (ms) => new Promise((ok, no) => {
    const t = setTimeout(() => { signal?.removeEventListener("abort", onAbort); ok(); }, ms);
    const onAbort = () => { clearTimeout(t); no(new DOMException("Aborted", "AbortError")); };
    if (signal) {
      if (signal.aborted) return onAbort();
      signal.addEventListener("abort", onAbort, { once: true });
    }
  });
  const get = async (a, b) => {
    const delays = [1000, 2000, 4000, 8000];
    for (let i = 0; ; i++) {
      let r;
      try {
        r = await fetch(url, { headers: { Range: `bytes=${a}-${b}` }, signal });
      } catch (err) {
        if (signal?.aborted || i >= delays.length) throw err;
        await wait(delays[i]);
        continue;
      }
      if (r.status === 200 || r.status === 206 || r.status === 416) return r;
      if ([408, 429, 500, 502, 503, 504].includes(r.status) && i < delays.length) {
        await wait(delays[i]);
        continue;
      }
      return r;
    }
  };
  let r = await get(0, CHUNK - 1);
  if (r.status === 416) return new ArrayBuffer(0);   // an empty file has no byte 0
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.statusText);
  const max = AV.test(path) ? MAX_MEDIA : MAX_BINARY, total = r.status === 206 ? +(r.headers.get("Content-Range") || "").split("/")[1] : +r.headers.get("Content-Length");
  if (total > max) throw new Error(`file is larger than ${max / 1e6} MB`);
  if (r.status !== 206) return r.arrayBuffer();   // the Range was not honoured: the whole file came
  const out = new Uint8Array(total);
  for (let at = 0; ;) {
    const b = new Uint8Array(await r.arrayBuffer());
    out.set(b, at); at += b.length;
    onProgress?.(at, total);
    if (at >= total || !b.length) break;
    r = await get(at, Math.min(at + CHUNK, total) - 1);
    if (r.status !== 206) throw new Error(r.statusText || String(r.status));
  }
  return out.buffer;
}
async function headSize(path, signal) {   // file size for streaming media without downloading the file
  const url = fileUrl(path);
  const r = await fetch(url, { method: "HEAD", credentials: "include", signal });
  if (r.ok) { const n = +r.headers.get("Content-Length"); if (Number.isFinite(n)) return n; }
  const g = await fetch(url, { headers: { Range: "bytes=0-0" }, credentials: "include", signal });
  if (g.status === 416) return 0;
  if (!g.ok) throw new Error((await g.json().catch(() => ({}))).error || g.statusText);
  const cr = g.headers.get("Content-Range");
  if (cr) { const n = +cr.split("/")[1]; if (Number.isFinite(n)) return n; }
  const cl = +g.headers.get("Content-Length");
  return Number.isFinite(cl) ? cl : 0;
}
const MAX_BINARY = 1e9, MAX_MEDIA = 1e9,   // 50 MB / 500 MB → 1 GB both, as on the Mac (2026-11-12; 2026-11-15 a 117 MB deck would not open)
      CHUNK = 16 << 20, AV = /\.(mp4|m4v|webm|mov|ogv|mp3|wav|ogg|oga|opus|m4a|aac|flac|weba)$/i;
const xstate = (id) => { try { return JSON.parse(LS[`aetherX.${id}`] || "null"); } catch { return null; } };
function previewOf(name) {   // the longest ending a preview claims wins (.plan.md before .md); several claim it: the person's pick (config open_with), else the first found
  const low = name.toLowerCase(), claims = (m) => INFO.previews.filter((x) => x.match.includes(m)), ends = [];
  for (let i = low.indexOf("."); i >= 0; i = low.indexOf(".", i + 1)) ends.push(low.slice(i));   // "a.plan.md" → ".plan.md", ".md"
  const ext = ends.find((x) => claims(x).length) || `.${extOf(name)}`;
  const own = claims(ext), all = own.length ? own : claims("*");   // "*" only opens what no other preview takes
  return { ext, all, p: all.find((x) => x.id === (INFO.open_with || {})[ext]) || all[0] };
}
async function openFile(path, o = {}) {   // o.top: scroll position to restore (link history)
  if (!(await leaveApp("file", path))) return false;
  const name = path.split("/").pop(), { ext, all, p } = previewOf(name);
  setCur({ kind: "file", path });
  const pick = all.length > 1 ? el("select", { class: "fwith", title: `Open ${ext} files with (remembered for every ${ext} file)`, "aria-label": `Open ${ext} with`,
    onchange: async (e) => { try { INFO.open_with = (await api("api/config", { open_with: { [ext]: e.target.value } })).open_with; } catch (err) { alert(err.message); } openFile(path); } },
  ...all.map((x) => el("option", { value: x.id, selected: x === p ? "" : null }, `${x.label} · ${x.id}`))) : null;
  // the text is read once as the file opens, so the copy runs right in the click (Safari drops a copy that waits for the network) (2026-11-15)
  const read = p && !p.binary ? api(`api/read?path=${encodeURIComponent(path)}`) : null;
  let text = null, first = read; if (read) read.then((x) => { text = x.text; }, () => {});
  const readNow = async () => { const r = first || api(`api/read?path=${encodeURIComponent(path)}`); first = null; return (text = (await r).text); };   // the page loading again reads the file again
  const copyBody = read ? el("button", { type: "button", class: "copy ficon", title: "Copy the text of this file", "aria-label": "Copy the text of this file",
    onclick: (e) => { e.stopPropagation(); const b = e.currentTarget; text != null ? copyText(text, b) : read.then((x) => copyText(x.text, b), () => {}); } }, mui("Article")) : null;
  bar(path, pick, fbtn(mui("AttachFile"), () => addQuotes([{ label: `📄 ${path}`, text: "", path }]), { class: "ficon", title: "Quote this file in ③", "aria-label": "Quote this file in ③" }), copyPath(path), copyBody,
    fbtn(mui("Refresh"), () => reloadFile(path, p), { class: "ficon", title: p && p.render ? "Reload ―― the file again, and its pages drawn again" : "Reload", "aria-label": "Reload" }));
  const fext = $("#fbar .fext");
  if (fext) fext.replaceChildren(el("div", { class: "facts-group", role: "group" }, fbtn(mui("Download"), () => downloadFile(path), { class: "ficon", title: `Download ${name}`, "aria-label": `Download ${name}` })));
  if (!p) { dropFrame(); return $("#fbody").replaceChildren(el("p", { class: "fhint fempty" }, `No preview extension for “${extOf(name) ? `.${extOf(name)}` : name}”. Quote it (`, mui("AttachFile", { class: "inl" }), ") to hand it to the agent.")); }
  const asks = p.asks || [], grant = asks.length ? grantOf(p, path) : "";
  if (asks.length && !grant) return askGrant(p, path, o);
  if (asks.length) {
    const g = $("#fbar .facts .facts-group"), b = grantBadge(p, path, grant);
    if (g) g.append(b); else $("#fbar .facts").insertBefore(b, $("#fbar .fext"));
  }
  frame(`x/${p.id}/${p.entry}`, name, async () => {
    const f = FRAME, ac = (f._abort = new AbortController()), head = { path, name, ...(o.top ? { top: o.top } : {}), state: xstate(p.id) };
    try {
      if (p.stream && AV.test(path)) {
        const size = await headSize(path, ac.signal);
        if (FRAME === f) post("open", { ...head, url: new URL(fileUrl(path), location.href).href, size, relay: viaRelay() });
      } else if (p.binary && p.render) {   // pages drawn ahead (manifest "render"): "open" first without the bytes (pending), so the page shows the drawn
        post("open", { ...head, pending: true });   // pages at once; the bytes follow as "data" (a 117 MB deck of videos took tens of seconds, 2026-11-15)
        const data = await bytes(path, ac.signal);
        if (FRAME === f) post("data", { path, data });
      } else post("open", { ...head, ...(p.binary ? { data: await bytes(path, ac.signal) } : { text: await readNow() }) });
    }
    catch (err) { if (err?.name !== "AbortError" && FRAME === f) post("open", { path, name, error: err.message }); }
  }, p);
  FRAME._grant = grant && grant !== "view";   // what the person allowed it: near, ports and run work only then (spec/preview.md §1.1)
}
// A preview that asks for what an app may do (aether.json near, ports, run) opens only after the person allows it: always (this preview,
// every file) or for this file (both kept by the core in config.json, per machine), this time (until the page reloads) or view only
// (2026-11-15: ask the first time it opens ―― always, always for this file, just this time)
const GRANT_NOW = new Map();   // `${id}\n${path}` → "now" | "view": answers that are not kept
const absOf = (path) => `${INFO.workspace_real || INFO.workspace_path}/${path}`;
function grantOf(p, path) {   // "all" | "file" | "now" | "view" | ""
  const g = (INFO.grants || {})[p.id] || {};
  return g.all === true ? "all" : (g.files || []).includes(absOf(path)) ? "file" : GRANT_NOW.get(`${p.id}\n${path}`) || "";
}
const ASK_WORDS = (p) => [
  p.near && ["FolderOpen", "read the files beside it (this folder and below)"],
  p.ports?.length && ["Lan", `talk to a server on this machine (${p.ports.map((x) => `:${x}`).join(" ")})`],
  p.run && ["PlayArrow", `start a task when you click${p.rules ? ", with its rules" : ""}`]].filter(Boolean);
function askGrant(p, path, o) {
  dropFrame();
  const keep = async (file) => {
    try { INFO.grants = (await api("api/config", { grant: { id: p.id, ...(file ? { file: path } : {}), on: true } })).grants; openFile(path, o); }
    catch (err) { alert(err.message); }
  };
  const now = (v) => { GRANT_NOW.set(`${p.id}\n${path}`, v); openFile(path, o); };
  $("#fbody").replaceChildren(el("div", { class: "fhint fempty fwarn fask", role: "group", "aria-label": `Allow ${p.label}?` },
    el("p", {}, mui("Extension", { class: "inl" }), ` The preview “${p.label}” (${p.id}) asks to do more than show this file:`),
    el("ul", {}, ...ASK_WORDS(p).map(([i, t]) => el("li", {}, mui(i, { class: "inl" }), ` ${t}`))),
    el("div", { class: "faskrow" },
      fbtn("Always allow this preview", () => keep(false), { class: "primary", title: `Every file ${p.label} opens, on this machine` }),
      fbtn("Always allow for this file", () => keep(true), { title: `Only ${path} (asked again if it moves)` }),
      fbtn("Allow this time", () => now("now"), { title: "Until this page reloads" }),
      fbtn("View only", () => now("view"), { title: "Open it without what it asks" })),
    el("p", { class: "wshint" }, "Kept on this machine. ", mui("Settings", { class: "inl" }), " (the workspace dialog) lists what you allowed and takes it back.")));
}
function grantBadge(p, path, grant) {   // in the bar: what it may do now; a click asks again
  const words = { all: `${p.label} is allowed for every file`, file: `${p.label} is allowed for this file`, now: `${p.label} is allowed until this page reloads`, view: `${p.label} opened view only` }[grant];
  return fbtn(mui(grant === "view" ? "GppMaybe" : "VerifiedUser"), () => { GRANT_NOW.delete(`${p.id}\n${path}`); if (grant === "now" || grant === "view") openFile(path); else wsDialog(false); },
    { class: "ficon", title: `${words}. ${grant === "now" || grant === "view" ? "Click to choose again" : "Click to take it back (⚙)"}`, "aria-label": words });
}
// 🔄 reads the file again where it was scrolled to (keeping ← →). A preview that draws pages (manifest "render", spec/preview.md §3.2) gets them drawn again
// too: one button for both (2026-10-24 "merge Reload and the preview refresh"). The page shows the pages it has until the new ones come
async function reloadFile(path, p) {
  if (p && p.render) await api("api/render", { ext: p.id, path, force: true }).catch(() => {});   // not waited for: the page asks and waits itself
  const top = NAV.top;
  NAV.going = true;   // the ← → history stays: the same file, read again
  try { await openFile(path, { top }); } finally { NAV.going = false; }
}
const STARTED_APPS = new Set();   // apps seen up: leaving one with "stop" asks, whoever started it ―― a bundle's own start, or this core before a
// restart (it forgets what it ran) (2026-11-22 "the keep / stop dialog did not show when switching apps": the app was up but not owned)
function appAsk(app) {   // → "stop" · "keep" · anything else: cancel
  const d = $("#appdlg");
  $("#appwhat").textContent = `“${app.label}” is running. Close it before you leave, or keep it running?`;
  return new Promise((done) => {
    d.onclose = () => done(d.returnValue);
    d.returnValue = ""; d.showModal(); $("#appkeep").focus();
  });
}
async function leaveApp(nextKind, nextPath) {
  if (!CUR || CUR.kind !== "app" || !CUR.app?.stop || !STARTED_APPS.has(CUR.path)) return true;
  if (nextKind === "app" && nextPath === CUR.path) return true;
  const how = await appAsk(CUR.app);
  if (how === "keep") return true;
  if (how !== "stop") return false;
  const p = CUR.path;
  try {
    const r = await api("api/app/stop", { path: p });
    if (r.state === "untrusted" || r.error) { alert(r.error || "Could not stop the app"); return false; }
    STARTED_APPS.delete(p);
    return true;
  } catch (e) {
    alert(e.message);
    return false;
  }
}
const openRow = (r) => (r.app ? Promise.resolve(openApp(r.path, r.app)) : r.dir ? openDir(r.path) : openFile(r.path));   // clicking a folder that is an app runs it
async function openApp(path, app, hash = LINKHASH) {
  if (!(await leaveApp("app", path))) return false;
  setCur({ kind: "app", path, app, ...(hash ? { hash } : {}) });
  const targetUrl = app.url ? reachUrl(app.url) : fileUrl(`${path}/${app.entry}`);
  const openExternal = () => window.open(targetUrl, "_blank", "noopener");
  // One group, in this order: 📁 (📊 log) 📎 ↗ 🔄 ⬇▾
  const grp = el("div", { class: "facts-group facts-app", role: "group", "aria-label": "This app" },
    fbtn(mui("FolderOpen"), () => openDir(path), { class: "ficon", id: "fdirapp", title: "Show the files of this folder", "aria-label": "Show the files of this folder" }),
    fbtn(mui("AttachFile"), () => quoteFolder(path, app), { class: "ficon", id: "fquoteapp", title: "Quote this app in ③", "aria-label": "Quote this app in ③" }),
    fbtn(mui("OpenInNew"), openExternal, { class: "ficon", id: "fextapp", title: "Open in new tab", "aria-label": "Open in new tab" }),
    fbtn(mui("Refresh"), () => openApp(path, app, hash), { class: "ficon", id: "freloadapp", title: "Reload", "aria-label": "Reload" }),
    zipBtn(path, app, { id: "fzipapp" }));
  bar(path, el("span", { class: "fhint" }, `🧩 ${app.label}`), grp);
  appLog(path, grp, app);
  if (app.start && !(await started(path, app))) return;
  if (app.external) openExternal();
  if (app.url) return openServed(app);
  frame(fileUrl(`${path}/${app.entry}`), app.label, () => post("open", { path, name: app.label, folder: true, ...(hash ? { hash } : {}) }));
}
// 📊 Log: an app whose aether.json names its log ("log": a file inside the folder) gets a button beside 📁 that opens it, once the file
// is there (2026-11-22). Looked up after the bar is drawn
async function appLog(path, grp, app) {
  if (!app?.log) return;
  const p = `${path}/${app.log}`, at = p.lastIndexOf("/");
  const d = await api(`api/files?path=${encodeURIComponent(p.slice(0, at))}`).catch(() => null);
  if (!d?.items?.some((r) => !r.dir && r.name === p.slice(at + 1)) || CUR?.path !== path || !grp.isConnected || grp.querySelector("#flogapp")) return;
  const go = async () => { const from = here(); await openFile(p); NAV.back.push(from); NAV.fwd = []; navDraw(); reveal(p).catch(() => {}); };
  grp.firstElementChild.after(fbtn(mui("BarChart"), go, { class: "ficon", id: "flogapp", title: `Open the log of this app (${app.log})`, "aria-label": "Open the log of this app" }));   // the icon alone
}
// 🧩 An app with aether.json "start" starts on first use (2026-11-22 "apps start when first used"): its server not answering, the core runs
// its start command once and the page waits until every port answers. true: up, go on and open it.
async function started(path, app) {
  const body = $("#fbody"), q = `api/app?path=${encodeURIComponent(path)}`, still = () => CUR?.app === app;
  const fail = (e) => ({ state: "failed", error: e.message });
  let s = await api(q).catch(fail);
  if (!still()) return false;
  if (s.state === "up") { STARTED_APPS.add(path); return true; }
  dropFrame();
  const showStarting = (st) => body.replaceChildren(el("div", { class: "fhint fempty fstart" },
    el("p", {
      title: st.ports?.length ? `Running its start command (waiting for ${st.ports.map((p) => `:${p}`).join(" ")} to answer)` : "Running its start command",
    }, el("span", { class: "spin" }), ` Starting ${app.label}…`),
    st.log ? el("pre", { class: "fstartlog" }, st.log) : null));
  showStarting(s);
  s = await api("api/app/start", { path }).catch(fail);
  const startAt = Date.now();
  while (still() && s.state === "starting") {
    const limit = s.running ? 300_000 : 65_000;   // first-time install may take >1 min while start runs
    if (Date.now() - startAt >= limit) break;
    showStarting(s);
    await new Promise((r) => setTimeout(r, 700));
    s = await api(q).catch(fail);
  }
  if (!still()) return false;
  if (s.state === "up") { STARTED_APPS.add(path); return true; }
  STARTED_APPS.delete(path);
  const why = s.state === "starting" ? "it is still starting after waiting" : s.error || s.state;
  body.replaceChildren(el("div", { class: "fhint fempty fwarn fstart" },
    el("p", {}, mui("Error", { class: "inl" }), ` ${app.label} did not start: ${why}`),
    s.log ? el("pre", { class: "fstartlog" }, s.log) : null,
    el("p", {}, fbtn([mui("Refresh", { class: "inl" }), " Try again"], () => openApp(path, app), { class: "primary" }))));
  return false;
}
function appUrl(u) {   // a server on this machine, as this page reaches it: through a relay (…/proxy/<port>/) the same relay's /proxy/<its port>/
  const x = new URL(u), relay = location.pathname.match(/^(.*\/proxy\/)\d+\//);
  return relay ? `${location.origin}${relay[1]}${x.port || (x.protocol === "https:" ? 443 : 80)}${x.pathname}${x.search}${x.hash}` : x.href;
}
// A tab of its own for a server on this machine (an app's "open in a new tab", a link in a reply): from the domain this page is open on
// (2026-11-29 "on a phone, open a new tab from the domain open now") ―― on a phone 127.0.0.1 is the phone itself
function reachUrl(u) { return LOOPBACK.test(u) ? appUrl(u) : u; }   // a declaration: md() may draw before this line runs
async function openServed(app) {   // an app whose page a program on this machine serves (aether.json "url"): its own origin, so it runs as it would in a tab
  const src = appUrl(app.url), same = new URL(src).origin === location.origin, body = $("#fbody");
  dropFrame(); body.replaceChildren(el("p", { class: "fhint fempty" }, `Connecting to ${src} …`));
  const up = await fetch(src, { mode: "no-cors", cache: "no-store" }).then(() => true, () => false);
  if (CUR?.app !== app) return;   // another file was opened meanwhile
  if (!up) return body.replaceChildren(el("p", { class: "fhint fempty" }, `🔌 ${src} does not answer. Start the program that serves “${app.label}”, then press `, mui("Refresh", { class: "inl" }), "."));
  const show = () => { const f = el("iframe", { class: "fsite", src, title: app.label, allow: "fullscreen", sandbox: "allow-scripts allow-same-origin allow-forms allow-modals allow-popups allow-downloads" }); FRAME = f; body.replaceChildren(f); snapFrame(); };
  if (!same) return show();   // another origin than the shell: it cannot reach the shell's page or API
  body.replaceChildren(el("div", { class: "fhint fempty fwarn" },   // through a relay both sit on one origin: the page could call the shell's API, so the person decides each time
    el("p", {}, `⚠ Through this relay, “${app.label}” runs on the same origin as AetherRSI: its page could use AetherRSI's API (send messages, change the workspace).`),
    el("p", {}, fbtn("▶ Open it", show, { class: "primary" }), " ", el("a", { href: src, target: "_blank", rel: "noopener" }, "↗ or open it in its own tab"))));
}
function post(type, data = {}) {
  if (!FRAME || !FRAME.contentWindow) return;
  const xfer = [];
  if (data.data instanceof ArrayBuffer) xfer.push(data.data);
  else if (Array.isArray(data.data)) for (const x of data.data) if (x instanceof ArrayBuffer) xfer.push(x);
  FRAME.contentWindow.postMessage({ aether: INFO && INFO.protocol, type, ...data }, "*", xfer);
}
let filesUp = false;
async function filesStart() {   // first time the tab opens: the tree, then what was open before
  if (filesUp) { if (treeStale) { treeStale = false; refreshTree().catch(() => {}); } return; }
  filesUp = true;
  $("#froot").textContent = INFO.workspace; $("#froot").title = INFO.workspace_path;
  await favLoad().catch(() => {}); histLoad();
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") favSync().catch(() => {}); });
  await kids("").catch(() => {}); await loadOpen(); drawTree();
  const c = CUR;
  if (c) (c.kind === "deep" ? linkOpen(c.path, c.hash, false) : c.kind === "dir" ? openDir(c.path) : c.kind === "app" ? Promise.resolve(openApp(c.path, c.app, c.hash || "")) : openFile(c.path)).then(() => view(false)).catch(empty);
  else empty();
}
function empty() { dropFrame(); $("#fbar").replaceChildren(); $(".fmain").classList.remove("frame"); $("#fbody").replaceChildren(el("p", { class: "fhint fempty" }, "Pick a file in the explorer on the left to see it here.")); }
function filesEvents() {
  $("#frows").addEventListener("click", (e) => {
    const r = e.target.closest(".frow"); if (!r) return;
    if (e.target.closest(".fstar")) return favToggle(r._r);
    if (e.shiftKey) return pickRange(r.dataset.path);
    if (e.metaKey || e.ctrlKey) return pickToggle(r);
    pickClear(); ANCHOR = FOCUS = r.dataset.path;
    if (!r.classList.contains("dir")) return openFile(FOCUS);
    if (e.target.closest(".tw")) toggle(FOCUS); else openRow(r._r);   // the chevron opens and closes; the name shows the folder (an app folder runs the app)
  });
  $("#ftree").addEventListener("keydown", (e) => {
    const rows = [...document.querySelectorAll("#frows .frow")], i = rows.findIndex((r) => r.dataset.path === FOCUS), cur = rows[i];
    const go = (j) => { const r = rows[Math.max(0, Math.min(rows.length - 1, j))]; if (r) { PICK.clear(); ANCHOR = FOCUS = r.dataset.path; drawTree(); toFocus(); } };
    const grow = (j) => { const r = rows[Math.max(0, Math.min(rows.length - 1, j))]; if (r) { if (!PICK.size && cur) ANCHOR = FOCUS; pickRange(r.dataset.path); } };
    if (e.key === "Escape") { if (!pickClear()) return; }
    else if (e.shiftKey && e.key === "ArrowDown") grow(i + 1);
    else if (e.shiftKey && e.key === "ArrowUp") grow(i < 0 ? 0 : i - 1);
    else if (e.key === "Enter" && PICK.size) quotePick();
    else if (e.key === "ArrowDown") go(i + 1);
    else if (e.key === "ArrowUp") go(i < 0 ? 0 : i - 1);
    else if (!cur) return;
    else if (e.key === "ArrowRight") { if (cur.classList.contains("dir")) (cur.getAttribute("aria-expanded") === "true" ? go(i + 1) : toggle(FOCUS, true)); }
    else if (e.key === "ArrowLeft") { if (cur.getAttribute("aria-expanded") === "true") toggle(FOCUS, false); else if (FOCUS.includes("/")) { FOCUS = parent(FOCUS); drawTree(); toFocus(); } }
    else if (e.key === " ") (cur.classList.contains("dir") ? toggle(FOCUS) : openFile(FOCUS));
    else if (e.key === "Enter") openRow(cur._r);
    else return;
    e.preventDefault();
  });
  $("#fpick").addEventListener("click", quotePick);
  $("#ffav").addEventListener("click", (e) => {
    const r = e.target.closest(".frow"); if (!r) return;
    if (e.target.closest(".fstar")) return favToggle({ path: r.dataset.path });
    favOpen(r.dataset.path);
  });
  $("#fhist").addEventListener("click", (e) => {
    const r = e.target.closest(".frow"); if (!r) return;
    if (e.target.closest(".fstar")) return favToggle({ path: r.dataset.path, dir: r.dataset.dir === "1" });
    favOpen(r.dataset.path);
  });
  document.querySelectorAll("#ftree .fsec-t").forEach((b) => b.addEventListener("click", () => secToggle(b.closest(".fsec").dataset.sec)));
  $("#fhclear").append(mui("ClearAll"));
  $("#fhclear").addEventListener("click", () => { histPut([]); drawHist(); });
  secDraw();
  $("#fmkdir").replaceChildren(mui("CreateNewFolder"));
  $("#fws").replaceChildren(mui("Settings"));
  drawUpdates(UPDATES);   // a count that came before the icon
  $("#frefresh").replaceChildren(mui("Refresh"));
  $("#fcollapse").replaceChildren(mui("UnfoldLess"));
  $("#fmkdir").addEventListener("click", () => mkdirDialog());
  $("#fcollapse").addEventListener("click", () => { OPEN.clear(); saveOpen(); drawTree(); });
  $("#frefresh").addEventListener("click", () => refreshTree());
  $(".fsash").addEventListener("pointerdown", (e) => {   // drag to resize the tree
    e.preventDefault();
    const fx = $(".fx"), w0 = $("#ftree").getBoundingClientRect().width;
    const move = (ev) => fx.style.setProperty("--fw", `${Math.round(Math.max(140, Math.min(w0 + ev.clientX - e.clientX, fx.clientWidth * 0.6)))}px`);
    const up = () => { document.removeEventListener("pointermove", move); document.removeEventListener("pointerup", up); LS.aetherTreeW = fx.style.getPropertyValue("--fw"); };
    document.addEventListener("pointermove", move); document.addEventListener("pointerup", up);
  });
  treeDrop();
  if (LS.aetherTreeW) $(".fx").style.setProperty("--fw", LS.aetherTreeW);
  new ResizeObserver(() => { const w = $("#app-files").clientWidth; if (w) $("#fbar").classList.toggle("narrow", w <= 560); }).observe($("#app-files"));
  new ResizeObserver(snapFrame).observe($("#fbody"));
}
// Files and folders dropped from the desktop onto the explorer are added to the workspace (2026-10-24 "add files by dragging them onto the EXPLORER").
// On a folder: into it (a closed one opens after a moment's hover); on a file: beside it; on the empty space: the workspace root.
// Nothing is replaced: a taken name becomes "name (2).ext". A file dropped anywhere else does nothing (the browser would leave the page for it).
// A "<name>.folder.zip" (what ⬇ makes) comes back unpacked as the folder <name> (2026-10-24 "unzip a dropped .folder.zip"); one that cannot be stays a zip.
const isFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
function dropDir(e) {
  const r = e.target.closest?.("#frows .frow");
  return !r ? "" : r.classList.contains("dir") ? r.dataset.path : parent(r.dataset.path);
}
async function dropped(items) {   // [{path: folder under the target, file}] from the entries (folders walked)
  const out = [], files = (entry, at) => new Promise((done) => entry.file((f) => { out.push({ path: at, file: f }); done(); }, () => done()));
  const walk = async (entry, at) => {
    if (entry.name === ".DS_Store") return;
    if (entry.isFile) return files(entry, at);
    const rd = entry.createReader(), sub = at ? `${at}/${entry.name}` : entry.name;
    for (let got; (got = await new Promise((ok) => rd.readEntries(ok, () => ok([])))).length;) for (const c of got) await walk(c, sub);   // readEntries gives 100 at a time
  };
  for (const it of items) await (it.entry ? walk(it.entry, "") : (out.push({ path: "", file: it.file }), null));
  return out;
}
// The upload panel at the foot of the explorer: each dropped file as a row ―― waiting, sending (a bar and %), added, failed or
// stopped ―― with ✕ to stop one. Drops made while one is running join the same list. It goes away by itself when all went in;
// with a failure it stays until closed.
const UPS = [];   // {file, folder, big, state: wait|send|done|fail|stop, sent, why, xhr, row}
const mb = (n) => (n >= 1e9 ? `${(n / 1e9).toFixed(2)} GB` : n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`);
let upHide = null;
function upPanel() {
  let box = $("#fup");
  if (!box) {
    box = el("div", { id: "fup", role: "region", "aria-label": "Uploads" },
      el("div", { class: "fup-h" }, el("span", { class: "fup-t" }),
        el("button", { type: "button", class: "fup-x", title: "Close (running uploads go on)", "aria-label": "Close the upload list", onclick: () => upClear(true) }, mui("Close"))),
      el("div", { class: "fup-b" }));
    $("#ftree").append(box);
  }
  return box;
}
function upDraw(u) {   // one row, made once, then its parts set
  const dl = u.kind === "dl";
  if (!u.row) {
    u.row = el("div", { class: "fup-r" },
      el("span", { class: "fup-ic" }), el("bdi", { class: "fup-n", title: `${u.folder ? `${u.folder}/` : ""}${u.file.name}` }, u.file.name),
      el("span", { class: "fup-s" }),
      el("button", { type: "button", class: "fup-stop", title: dl ? "Stop this download" : "Stop this upload", "aria-label": `${dl ? "Stop downloading" : "Stop uploading"} ${u.file.name}`, onclick: () => upStop(u) }, mui("Close")),
      el("div", { class: "fup-bar" }, el("i")));
    upPanel().querySelector(".fup-b").append(u.row);
  }
  const ICON = dl
    ? { wait: ["HourglassEmpty", "Waiting"], send: ["Download", "Downloading"], done: ["CheckCircle", "Saved"], fail: ["Error", "Failed"], stop: ["Cancel", "Stopped"] }
    : { wait: ["HourglassEmpty", "Waiting"], send: ["Upload", "Sending"], done: ["CheckCircle", "Added"], fail: ["Error", "Not added"], stop: ["Cancel", "Stopped"] };
  const [ic, word] = ICON[u.state], pct = u.file.size ? Math.min(100, Math.floor((u.sent * 100) / u.file.size)) : 100;
  u.row.className = `fup-r ${u.state}`;
  u.row.querySelector(".fup-ic").replaceChildren(mui(ic, { title: u.why ? `${word}: ${u.why}` : word }));
  u.row.querySelector(".fup-s").textContent = u.state === "send" ? (u.note ? `${pct}% · ${u.note}` : `${pct}%`) : u.state === "fail" ? u.why : u.state === "stop" ? word : mb(u.file.size);
  u.row.querySelector(".fup-s").title = u.state === "send" ? `${mb(u.sent)}${u.file.size ? ` / ${mb(u.file.size)}` : ""}${u.note ? ` (${u.note})` : ""}` : u.why || "";
  u.row.querySelector(".fup-bar i").style.width = `${u.state === "done" ? 100 : pct}%`;
  u.row.querySelector(".fup-stop").hidden = !(u.state === "wait" || u.state === "send");
  const all = UPS.length, done = UPS.filter((x) => x.state === "done").length, left = UPS.filter((x) => x.state === "wait" || x.state === "send").length;
  const hasUp = UPS.some((x) => x.kind !== "dl"), hasDl = UPS.some((x) => x.kind === "dl");
  const activeWord = hasUp && hasDl ? "Transfers" : hasDl ? "Downloading" : "Uploading";
  const activeIcon = hasDl && !hasUp ? "Download" : "Upload";
  const doneWord = hasUp && hasDl ? "Done" : hasDl ? "Saved" : "Added";
  upPanel().querySelector(".fup-t").replaceChildren(mui(left ? activeIcon : "CheckCircle"), left ? ` ${activeWord} · ${left} of ${all} left` : ` ${doneWord} ${done} of ${all}`);
}
function upClear(force) {   // the panel away: finished rows go, running ones stay (and bring the panel back as they move)
  clearTimeout(upHide);
  for (let i = UPS.length - 1; i >= 0; i--) if (force || UPS[i].state === "done") if (!["wait", "send"].includes(UPS[i].state)) { UPS[i].row?.remove(); UPS.splice(i, 1); }
  if (!UPS.length) $("#fup")?.remove();
}
function upStop(u) {
  if (u.state === "wait") { u.state = "stop"; upDraw(u); }
  else if (u.state === "send") { u.stopped = true; u._cancelWait?.(); u.xhr?.abort(); u.abort?.abort(); }
}
function triggerDownload(href, name) {
  const a = el("a", { href, download: name });
  document.body.append(a);
  a.click();
  a.remove();
}
const viaRelay = () => /\/proxy\/\d+\//.test(location.pathname) || !/^(127\.0\.0\.1|localhost|\[::1\])$/.test(location.hostname);
const DL_PIECE = 8 * 1024 * 1024;
async function downloadFile(path, opts = {}) {
  const name = path.split("/").pop() || "download";
  if (!opts.chunked && !viaRelay() && !window.__AETHER_CHUNKED_DL__) return triggerDownload(fileUrl(path), name);
  const existing = UPS.find((x) => x.kind === "dl" && x.path === path && (x.state === "wait" || x.state === "send"));
  if (existing) { upPanel(); existing.row?.scrollIntoView({ block: "nearest" }); return; }
  clearTimeout(upHide);
  const ac = new AbortController();
  const u = { kind: "dl", path, folder: parent(path), file: { name, size: 0 }, state: "send", sent: 0, why: "", note: "", abort: ac };
  UPS.push(u); upDraw(u);
  const url = fileUrl(path);
  const sleep = (ms) => new Promise((ok, no) => {
    const t = setTimeout(() => { u._cancelWait = null; ok(); }, ms);
    u._cancelWait = () => { clearTimeout(t); u._cancelWait = null; no(new Error("stopped")); };
  });
  const fetchPiece = async (a, b) => {
    for (let i = 0; ; i++) {
      if (u.stopped) throw new Error("stopped");
      const reqAc = new AbortController();
      const onStop = () => reqAc.abort();
      ac.signal.addEventListener("abort", onStop, { once: true });
      const timer = setTimeout(() => reqAc.abort("timeout"), 120_000);
      try {
        const r = await fetch(url, { headers: { Range: `bytes=${a}-${b}` }, credentials: "include", signal: reqAc.signal });
        if (r.status === 200 || r.status === 206 || r.status === 416) {
          const body = r.status === 416 ? new Blob([]) : await r.blob();
          if (u.note) { u.note = ""; upDraw(u); }
          return { status: r.status, headers: r.headers, blob: body };
        }
        const err = new Error((await r.json().catch(() => ({}))).error || r.statusText || `HTTP ${r.status}`);
        err.retryable = [408, 429, 500, 502, 503, 504].includes(r.status);
        throw err;
      } catch (err) {
        if (u.stopped) throw new Error("stopped");
        const retryable = err?.retryable || err?.name === "AbortError" || err instanceof TypeError;
        if (!retryable || i >= UP_RETRY_WAIT.length) {
          u.note = "";
          throw err instanceof Error ? err : new Error(String(err));
        }
        u.note = `retrying (${i + 1}/${UP_RETRY_WAIT.length})`;
        upDraw(u);
        await sleep(UP_RETRY_WAIT[i]);
      } finally {
        clearTimeout(timer);
        ac.signal.removeEventListener("abort", onStop);
      }
    }
  };
  try {
    const first = await fetchPiece(0, DL_PIECE - 1);
    let outBlob;
    if (first.status === 416) {
      outBlob = new Blob([], { type: "application/octet-stream" });
    } else if (first.status !== 206) {
      u.file.size = first.blob.size;
      u.sent = first.blob.size;
      outBlob = first.blob;
    } else {
      const total = +(first.headers.get("Content-Range") || "").split("/")[1] || first.blob.size;
      const ctype = first.headers.get("Content-Type") || "application/octet-stream";
      u.file.size = total;
      u.sent = first.blob.size;
      upDraw(u);
      const parts = [first.blob];
      for (let at = first.blob.size; at < total;) {
        const piece = await fetchPiece(at, Math.min(at + DL_PIECE, total) - 1);
        if (piece.status !== 206 || !piece.blob.size) throw new Error("unexpected range response");
        parts.push(piece.blob);
        at += piece.blob.size;
        u.sent = at;
        upDraw(u);
      }
      outBlob = new Blob(parts, { type: ctype });
    }
    const objUrl = URL.createObjectURL(outBlob);
    triggerDownload(objUrl, name);
    setTimeout(() => URL.revokeObjectURL(objUrl), 60000);
    u.state = "done"; u.sent = u.file.size;
  } catch (err) {
    u.state = u.stopped ? "stop" : "fail";
    u.why = u.stopped ? "" : err.message;
  }
  u.abort = null; upDraw(u);
  if (UPS.every((x) => x.state === "done" || x.state === "stop")) upHide = setTimeout(() => upClear(true), 4000);
}
const UP_MAX = 1e9, UP_PIECE = 4 * 1024 * 1024;   // over UP_MAX only when the person says yes; smaller pieces keep tunnels responsive and cheap to retry
const UP_RETRY_WAIT = [1000, 2000, 4000, 8000, 12000, 15000, 20000, 30000];
function sendFile(u) {   // in pieces when large (an entrance refuses a large body: Cloud Run over 32 MB, Cloudflare over 100 MB) → the last answer; u.sent follows the bytes
  const baseUrl = `api/upload?path=${encodeURIComponent(u.folder)}&name=${encodeURIComponent(u.file.name)}`;
  const url = `${baseUrl}${u.big ? "&big=1" : ""}`;
  const sleep = (ms) => new Promise((ok, no) => {
    const t = setTimeout(() => { u._cancelWait = null; ok(); }, ms);
    u._cancelWait = () => { clearTimeout(t); u._cancelWait = null; no(new Error("stopped")); };
  });
  const post = (q, body, base, timeoutMs) => new Promise((ok, no) => {   // XMLHttpRequest, not fetch: only it tells how far the body went
    const x = (u.xhr = new XMLHttpRequest());
    x.open("POST", url + q);
    x.timeout = timeoutMs;
    x.setRequestHeader("Content-Type", "application/octet-stream"); x.setRequestHeader("X-Aether", "1");
    x.upload.onprogress = (e) => { u.sent = base + e.loaded; upDraw(u); };
    const retryErr = (msg) => { const e = new Error(msg); e.retryable = true; return e; };
    x.onload = () => {
      let j = {}; try { j = JSON.parse(x.responseText); } catch {}
      if (x.status >= 200 && x.status < 300) return ok(j);
      const err = new Error(j.error || (x.status === 413 ? "too large for the entrance" : x.statusText || `HTTP ${x.status}`));
      err.retryable = [408, 429, 502, 503, 504].includes(x.status);
      no(err);
    };
    x.onerror = () => no(retryErr("the connection broke"));
    x.ontimeout = () => no(retryErr("the connection timed out"));
    x.onabort = () => no(new Error("stopped"));
    x.send(body);
  });
  const withRetry = async (fn) => {
    for (let i = 0; ; i++) {
      if (u.stopped) throw new Error("stopped");
      try {
        const res = await fn(i);
        if (u.note) { u.note = ""; upDraw(u); }
        return res;
      } catch (err) {
        if (u.stopped || !err.retryable || i >= UP_RETRY_WAIT.length) {
          u.note = "";
          throw err;
        }
        u.note = `retrying (${i + 1}/${UP_RETRY_WAIT.length})`;
        upDraw(u);
        await sleep(UP_RETRY_WAIT[i]);
      }
    }
  };
  if (u.file.size <= UP_PIECE) return withRetry(() => post("", u.file, 0, 120000));
  const id = Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, "0")).join("");
  const abortRemote = () => fetch(`api/upload/abort?path=${encodeURIComponent(u.folder)}&name=${encodeURIComponent(u.file.name)}&id=${id}`, {
    method: "POST", headers: { "X-Aether": "1" }, keepalive: true,
  }).catch(() => {});
  const syncOffset = async (fallback) => {
    try {
      const r = await fetch(`${baseUrl}&id=${id}`, { headers: { "X-Aether": "1" } });
      if (r.ok) { const j = await r.json(); if (Number.isFinite(j.received) && j.received >= fallback && j.received <= u.file.size) return j.received; }
    } catch {}
    return fallback;
  };
  return (async () => {
    let at = 0, j = {};
    try {
      while (at < u.file.size) {
        j = await withRetry(async (attempt) => {
          if (attempt > 0) {
            at = await syncOffset(at);
            u.sent = at; upDraw(u);
            if (at >= u.file.size) return j;
          }
          const end = Math.min(at + UP_PIECE, u.file.size);
          const last = end === u.file.size;
          return post(`&id=${id}&offset=${at}&total=${u.file.size}`, u.file.slice(at, end), at, last ? 0 : 120000);
        });
        if (at >= u.file.size) break;
        const next = Math.min(at + UP_PIECE, u.file.size);
        at = Number.isFinite(j.received) && j.received >= at && j.received <= u.file.size ? j.received : next;
      }
      return j;
    } catch (err) {
      await abortRemote();
      throw err;
    }
  })();
}
async function upload(dir, items) {
  const list = await dropped(items);
  if (!list.length) return;
  const huge = list.filter(({ file }) => file.size > UP_MAX);
  const big = huge.length > 0 && confirm(`${huge.length} file(s) are over ${mb(UP_MAX)}:\n${huge.slice(0, 5).map(({ file }) => `${file.name} (${mb(file.size)})`).join("\n")}\n\nSend them anyway, without a size limit?`);
  clearTimeout(upHide);
  const mine = list.map(({ path, file }) => ({ file, path, folder: [dir, path].filter(Boolean).join("/"), big: file.size > UP_MAX, state: "wait", sent: 0, why: "" }));
  UPS.push(...mine); mine.forEach(upDraw);
  let first = null;
  for (const u of mine) {
    if (u.state !== "wait") continue;   // stopped before its turn
    if (u.file.size > UP_MAX && !big) { u.state = "fail"; u.why = `over ${mb(UP_MAX)}, not sent`; upDraw(u); continue; }
    u.state = "send"; upDraw(u);
    try {
      const j = await sendFile(u);
      u.state = "done"; u.sent = u.file.size;
      first ||= u.path ? `${dir ? `${dir}/` : ""}${u.path.split("/")[0]}` : j.path;
      if (j.unzip_error) { u.state = "fail"; u.why = `added, but not unpacked (${j.unzip_error})`; }
    } catch (err) { u.state = u.stopped ? "stop" : "fail"; u.why = u.stopped ? "" : err.message; }
    u.xhr = null; upDraw(u);
  }
  KIDS.clear(); await kids(""); await loadOpen();
  if (dir) await reveal(dir, true);
  if (first) { FOCUS = first; drawTree(); toFocus(); } else drawTree();
  if (CUR && CUR.kind === "dir" && CUR.path === dir) openDir(dir).catch(() => {});   // the folder on the right shows them too
  if (UPS.every((x) => x.state === "done" || x.state === "stop")) upHide = setTimeout(() => upClear(true), 4000);   // all went in: away by itself; a failure stays
}
function treeDrop() {
  const tree = $("#ftree"), mark = (dir) => {
    document.querySelectorAll("#frows .fdrop").forEach((x) => x.classList.remove("fdrop"));
    tree.classList.toggle("fdrop", dir === "");
    if (dir) document.querySelector(`#frows .frow[data-path="${CSS.escape(dir)}"]`)?.classList.add("fdrop");
  };
  let hold = null, depth = 0;   // hold: {path, timer} the closed folder under the pointer; depth: dragenter/leave of the children
  const stop = () => { clearTimeout(hold?.timer); hold = null; depth = 0; mark(null); };
  tree.addEventListener("dragenter", (e) => { if (isFiles(e)) depth++; });
  tree.addEventListener("dragleave", (e) => { if (isFiles(e) && --depth <= 0) stop(); });
  tree.addEventListener("dragover", (e) => {
    if (!isFiles(e)) return;
    e.preventDefault(); e.dataTransfer.dropEffect = "copy";
    const dir = dropDir(e), r = e.target.closest?.("#frows .frow.dir");
    mark(dir);
    const closed = r && r.getAttribute("aria-expanded") !== "true" ? r.dataset.path : null;
    if (hold?.path !== closed) { clearTimeout(hold?.timer); hold = closed ? { path: closed, timer: setTimeout(() => toggle(closed, true), 700) } : null; }
  });
  tree.addEventListener("drop", (e) => {
    if (!isFiles(e)) return;
    e.preventDefault();
    const dir = dropDir(e), items = [...e.dataTransfer.items].filter((x) => x.kind === "file").map((x) => ({ entry: x.webkitGetAsEntry?.(), file: x.getAsFile() }));   // entries only live during the event
    stop();
    if (items.length) upload(dir, items).catch((err) => alert(err.message));
  });
  for (const n of ["dragover", "drop"]) document.addEventListener(n, (e) => { if (isFiles(e) && !e.defaultPrevented && !e.target.closest?.("#ftree")) e.preventDefault(); });
}
window.addEventListener("message", async (e) => {   // only from the frame we opened
  if (!FRAME || e.source !== FRAME.contentWindow || !e.data || typeof e.data.type !== "string") return;
  const d = e.data, o = CUR;
  if (d.type === "quote.add") {   // link: a page's own DeepLink (http/https) ―― quoted as it is instead of its path, the chip and the agent read the link (2026-11-30)
    const link = /^https?:\/\/\S+$/i.test(String(d.link || "")) ? String(d.link).slice(0, 4000) : "";
    addQuotes([link ? { label: `🔗 ${link}`, text: String(d.text || "").slice(0, 20000) }
      : { label: `${o.kind === "app" ? "🧩" : "📄"} ${o.path}${d.label ? ` · ${String(d.label).slice(0, 60)}` : ""}`, text: String(d.text || "").slice(0, 20000), path: o.path,
        rules: o.kind === "app" && o.app.rules ? `${o.path}/${o.app.rules}` : "" }]);
  }
  else if (d.type === "send") { const ta = $("#say"); ta.value = LS.aetherDraft = (ta.value ? `${ta.value}\n` : "") + String(d.text || ""); growSay(); ta.focus(); }
  else if (d.type === "task.open") { const t = (await api("api/tasks?all=1")).find((x) => x.id === d.id); if (t) openView(t); }
  else if (d.type === "job.open") { const found = await openJob(String(d.job || (typeof d.id === "string" ? d.id : "") || "")); if (typeof d.id === "number") post("reply", { id: d.id, ok: true, found }); }
  else if (d.type === "task.run") {   // an app ("run": true) starts a task of its own on the person's click: a new session, so it runs beside the others. The view stays on the app
    const reply = (x) => post("reply", { id: d.id, ...x }), text = String(d.text || "").trim();
    const pv = o.kind === "file" && FRAME._grant && FRAME._ext?.run ? FRAME._ext : null;   // a preview the person allowed (spec/preview.md §1.1)
    if (!pv && (o.kind !== "app" || !o.app.run)) return reply({ ok: false, error: 'only an app whose aether.json says "run": true (or a preview with it that the person allowed) may start a task' });
    if (!text) return reply({ ok: false, error: "nothing to run" });
    const q = { n: 1, label: `${pv ? "📄" : "🧩"} ${o.path}${d.label ? ` · ${String(d.label).slice(0, 60)}` : ""}`, text: String(d.quote || "").slice(0, 20000), path: o.path,
      rules: pv ? pv.rules || "" : o.app.rules ? `${o.path}/${o.app.rules}` : "" };
    try { const r = await approved("api/send", { text, task: "", agent: AGENT, quotes: [q] }, "▶ Run starts it now, beside that job."); reply({ ok: true, ...(r ? { task: r.task, job: r.job } : {}) }); }
    catch (err) { reply({ ok: false, error: err.message }); }
  }
  else if (d.type === "read") {   // an app reads files of its own folder; a preview reads files of its extension folder (near: beside the open file, when allowed)
    const rel = String(d.path || ""), reply = (x) => post("reply", { id: d.id, ...x }), ext = FRAME._ext;
    if ((o.kind !== "app" && !ext) || !rel || rel.startsWith("/") || rel.split("/").includes("..")) return reply({ ok: false, error: "pages may read only inside their own folder" });
    if (d.near) {
      if (o.kind !== "file" || !ext?.near || !FRAME._grant) return reply({ ok: false, error: "only a preview with near that the person allowed reads beside the file" });
      try { return reply({ ok: true, text: (await api(`api/read?path=${encodeURIComponent([parent(o.path), rel].filter(Boolean).join("/"))}`)).text }); }
      catch (err) { return reply({ ok: false, error: err.message }); }
    }
    try {
      if (o.kind === "app") return reply({ ok: true, text: (await api(`api/read?path=${encodeURIComponent(`${o.path}/${rel}`)}`)).text });
      const r = await fetch(`x/${encodeURIComponent(ext.id)}/${rel.split("/").map(encodeURIComponent).join("/")}`);
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.statusText);
      reply({ ok: true, text: await r.text() });
    } catch (err) { reply({ ok: false, error: err.message }); }
  }
  else if (d.type === "render") {   // pages a preview's own command draws (manifest "render", spec/preview.md §3.2): the core runs it, the shell hands the images over
    const ext = FRAME._ext, f = FRAME, fail = (error) => post("reply", { id: d.id, ok: false, error });
    if (!ext || o.kind !== "file") return fail("only a preview whose aether.json names render");
    try {
      const b = { ext: ext.id, path: o.path, force: d.force === true, wait: d.wait === true, page: +d.page || 0, width: +d.width || 0 };
      const r = await api("api/render", b);
      const img = (key, name) => fetch(`api/render/img?${new URLSearchParams({ ext: ext.id, path: o.path, key, name })}`).then((x) => (x.ok ? x.arrayBuffer() : null), () => null);
      const data = b.page ? await img(r.key, r.name) : await Promise.all((r.pages || []).map((n) => img(r.key, n)));
      if (FRAME !== f || CUR !== o) return;   // another file opened meanwhile
      f.contentWindow.postMessage({ aether: INFO && INFO.protocol, type: "reply", id: d.id, ok: true, ...r, data }, "*", (Array.isArray(data) ? data : [data]).filter(Boolean));
    } catch (err) { fail(err.message); }
  }
  else if (d.type === "fetch") {   // an app asks the shell to fetch from a server of its own (manifest "ports"): through a cookie-authenticated relay the sandboxed page's own requests carry no cookie
    const fail = (error) => post("reply", { id: d.id, ok: false, error });
    let u; try { u = new URL(String(d.url || "")); } catch { return fail("not a URL"); }
    const port = +u.port, mine = +(location.pathname.match(/\/proxy\/(\d+)\//)?.[1] || location.port);
    const pv = o.kind === "file" && FRAME._grant ? FRAME._ext : null, no = "apps (and previews the person allowed) may fetch only from the ports their aether.json names";
    if ((o.kind !== "app" && !pv) || !LOOPBACK.test(u.href) || port === mine) return fail(no);
    const f = FRAME, ports = pv ? pv.ports || [] : await (f._ports ||= api(`api/files?path=${encodeURIComponent(o.path)}`).then((x) => x.app?.ports || [], () => []));   // the manifest as it is now, once per frame: CUR comes back from localStorage as it was saved
    if (!ports.includes(port)) return fail(no);
    const method = d.method === "POST" ? "POST" : "GET", type = d.contentType ? { "Content-Type": String(d.contentType) } : {};
    const relay = /\/proxy\/\d+\//.test(location.pathname), near = /^(127\.0\.0\.1|localhost|\[::1\])$/.test(location.hostname);
    const via = relay || near ? appUrl(u.href) : `api/port/${port}${u.pathname}${u.search}`;   // another host (Cloud Shell's web preview…): 127.0.0.1 is not reachable from this browser, so the core fetches it
    const head = relay || near ? type : { ...type, "X-Aether": "1", ...(pv ? { "X-Aether-Preview": pv.id, "X-Aether-File": encodeURIComponent(o.path) } : { "X-Aether-App": o.path }) };
    try {
      const r = await fetch(via, { method, headers: head, body: method === "POST" ? d.body : undefined, cache: "no-store", credentials: "include" });
      const data = await r.arrayBuffer();
      if (FRAME && CUR === o) FRAME.contentWindow.postMessage({ aether: INFO && INFO.protocol, type: "reply", id: d.id, ok: true, status: r.status, statusText: r.statusText, contentType: r.headers.get("Content-Type") || "", data }, "*", [data]);
    } catch (err) { fail(err.message); }
  }
  else if (d.type === "ws.open") {
    const wsFail = (reason) => {
      post("ws.event", { id: d.id, event: "error" });
      post("ws.event", { id: d.id, event: "close", code: 1008, reason: String(reason || ""), wasClean: false });
    };
    let u; try { u = new URL(String(d.url || "")); } catch { return wsFail("not a URL"); }
    const port = +u.port, mine = +(location.pathname.match(/\/proxy\/(\d+)\//)?.[1] || location.port);
    const pv = o.kind === "file" && FRAME._grant ? FRAME._ext : null, no = "apps (and previews the person allowed) may open WebSockets only to the ports their aether.json names";
    if ((o.kind !== "app" && !pv) || !LOOPBACK_WS.test(u.href) || port === mine) return wsFail(no);
    const f = FRAME, ports = pv ? pv.ports || [] : await (f._ports ||= api(`api/files?path=${encodeURIComponent(o.path)}`).then((x) => x.app?.ports || [], () => []));
    if (FRAME !== f || CUR !== o) return;
    if (!ports.includes(port)) return wsFail(no);
    const relay = /\/proxy\/\d+\//.test(location.pathname), near = /^(127\.0\.0\.1|localhost|\[::1\])$/.test(location.hostname);
    if (!relay && !near) return wsFail("WebSocket relay requires local or /proxy/");
    const target = appUrl(u.href.replace(/^ws/i, "http")).replace(/^http/i, "ws");
    let ws;
    try {
      ws = Array.isArray(d.protocols) && d.protocols.length ? new WebSocket(target, d.protocols) : new WebSocket(target);
      ws.binaryType = "arraybuffer";
    } catch (err) { return wsFail(err.message); }
    FRAME_WS.set(d.id, ws);
    ws.onopen = () => { if (FRAME === f && CUR === o) post("ws.event", { id: d.id, event: "open", protocol: ws.protocol || "", extensions: ws.extensions || "" }); };
    ws.onmessage = (ev) => {
      if (FRAME !== f || CUR !== o) return;
      if (ev.data instanceof ArrayBuffer) f.contentWindow.postMessage({ aether: INFO && INFO.protocol, type: "ws.event", id: d.id, event: "message", data: ev.data }, "*", [ev.data]);
      else post("ws.event", { id: d.id, event: "message", data: String(ev.data) });
    };
    ws.onerror = () => { if (FRAME === f && CUR === o) post("ws.event", { id: d.id, event: "error" }); };
    ws.onclose = (ev) => {
      if (FRAME_WS.get(d.id) === ws) FRAME_WS.delete(d.id);
      if (FRAME === f && CUR === o) post("ws.event", { id: d.id, event: "close", code: ev.code, reason: ev.reason, wasClean: ev.wasClean });
    };
  }
  else if (d.type === "ws.send") {
    const ws = FRAME_WS.get(d.id);
    if (ws && ws.readyState === 1) ws.send(d.data);
  }
  else if (d.type === "ws.close") {
    const ws = FRAME_WS.get(d.id);
    if (ws) {
      FRAME_WS.delete(d.id);
      try { d.code != null ? ws.close(d.code, d.reason || "") : ws.close(); } catch {}
    }
  }
  else if (d.type === "image") {   // a picture, video or HTML page a preview embeds: the frame's own <img>/<video>/<iframe> carries no cookie through a cookie-authenticated relay, so the shell reads it from files/
    const rel = String(d.path || "").replace(/^\/+/, ""), fail = (error) => post("reply", { id: d.id, ok: false, error }), f = FRAME;
    if (!f._ext || o.kind !== "file" || !rel || rel.split("/").includes("..") || !/\.(png|jpe?g|gif|webp|svg|avif|bmp|ico|apng|mp4|m4v|webm|mov|ogv|html?|xhtml)$/i.test(rel)) return fail("previews may read only pictures, videos or HTML in the data folder");
    try {
      let data, contentType = "";
      if (AV.test(rel)) {
        data = await bytes(rel);
        const x = extOf(rel);
        contentType = `video/${x === "mov" ? "quicktime" : x === "ogv" ? "ogg" : x === "m4v" ? "mp4" : x}`;
      } else {
        const r = await fetch(`files/${rel.split("/").map(encodeURIComponent).join("/")}`, { credentials: "include" });
        if (!r.ok) throw new Error(r.statusText || String(r.status));
        contentType = r.headers.get("Content-Type") || "";
        data = await r.arrayBuffer();
      }
      if (FRAME === f && CUR === o) f.contentWindow.postMessage({ aether: INFO && INFO.protocol, type: "reply", id: d.id, ok: true, contentType, data }, "*", [data]);
    } catch (err) { fail(err.message); }
  }
  else if (d.type === "bytes") {   // streaming preview fallback when the frame cannot load the URL directly (e.g. cookie-authenticated relay)
    const f = FRAME, fail = (error) => { if (FRAME === f && CUR === o) post("reply", { id: d.id, ok: false, error }); };
    if (!f._ext?.stream || o.kind !== "file") return fail("only streaming previews may ask for the file bytes");
    try {
      const data = await bytes(o.path, f._abort?.signal, (loaded, total) => {
        if (FRAME === f && CUR === o) post("bytes.progress", { id: d.id, loaded, total });
      });
      if (FRAME === f && CUR === o) post("reply", { id: d.id, ok: true, data });
    } catch (err) { if (err?.name !== "AbortError") fail(err.message); }
  }
  else if (d.type === "url.open") {   // an outside link in a preview (the frame has no allow-popups). ms-outlook: / googlegmail: = the Outlook / Gmail app on a phone, with a mail set up (2026-10-31): handed to the OS, not a tab
    const u = String(d.url || ""); if (/^(https?|mailto):/i.test(u)) window.open(reachUrl(u), "_blank", "noopener"); else if (/^(ms-outlook|googlegmail):/i.test(u)) location.href = u;
  }
  else if (d.type === "file.open") {   // a link in a preview: open that workspace file or folder here (the page resolved the path)
    const rel = String(d.path || "").replace(/^\/+|\/+$/g, ""), reply = (x) => post("reply", { id: d.id, ...x });
    if (rel.split("/").includes("..")) return reply({ ok: false, error: "outside the workspace" });
    try { await linkOpen(rel, d.hash); reply({ ok: true, text: "" }); } catch (err) { reply({ ok: false, error: err.message }); }
  }
  else if (d.type === "state" && FRAME._ext) { const v = JSON.stringify(d.value ?? null); if (v.length <= 4096) LS[`aetherX.${FRAME._ext.id}`] = v; }   // a preview's own small memory (unit picks…), kept in this browser
  else if (d.type === "scroll") NAV.top = Math.max(0, +d.top || 0);   // where the page is (for ← →)
  else if (d.type === "bar") extBar(d.items);
  else if (d.type === "ui.reply" && UIQ.has(d.id)) { const r = UIQ.get(d.id); UIQ.delete(d.id); d.ok ? r.ok(d.result) : r.ng(new Error(d.error)); }   // 🖱 the framed page answered
  else if (d.type === "fullscreen" && !d.on && FULL === FRAME && document.fullscreenElement) document.exitFullscreen().catch(() => {});   // the page ends its show (the frame cannot: the full-screen element is in this document)
  else if (d.type === "fullscreen" && !d.on && document.body.classList.contains("pfull")) pseudoFull(false);   // …or the window-covering stand-in (no Fullscreen API)
  else if (d.type === "download" && d.data instanceof ArrayBuffer) {   // bytes the page made (an MP4 it encoded…): the frame cannot download them itself
    const u = URL.createObjectURL(new Blob([d.data], { type: String(d.mime || "application/octet-stream") }));
    triggerDownload(u, String(d.name || "download").split(/[\\/]/).pop() || "download");
    setTimeout(() => URL.revokeObjectURL(u), 60000);
  }
  else if (d.type === "export") {   // an app saves an exported file (MP4, PPTX, PDF, zip…) into <workspace>/extensions/outputs/<app-id>/
    const reply = (x) => post("reply", { id: d.id, ...x });
    if (o.kind !== "app" || !(d.data instanceof ArrayBuffer)) return reply({ ok: false, error: "only apps may export an ArrayBuffer" });
    const name = String(d.name || "export").split(/[\\/]/).pop() || "export";
    const appId = String((o.app && o.app.id) || o.name || "app").replace(/[^A-Za-z0-9_.-]/g, "_") || "app";
    const outDir = `extensions/outputs/${appId}`;
    try {
      const r = await fetch(`api/upload?path=${encodeURIComponent(outDir)}&name=${encodeURIComponent(name)}`, {
        method: "POST", headers: { "Content-Type": String(d.mime || "application/octet-stream"), "X-Aether": "1" }, body: d.data,
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || r.statusText);
      refreshTree().catch(() => {});
      reply({ ok: true, path: j.path });
    } catch (err) { reply({ ok: false, error: err.message }); }
  }
  else if (d.type === "download" && o.kind === "file") downloadFile(o.path);
});

// ---------- start ----------
function composerEvents() {
  const ta = $("#say");
  ta.value = LS.aetherDraft || "";
  // While an IME is composing, the box is not touched (2026-10-29 "the dakuten turn into ☻"): iOS Safari commits the marked text when the
  // textarea's height or scroll is rewritten mid-composition, so the kana keyboard's dakuten key turned into its emoticon key (a ☻ went in) and text doubled.
  // It came back on 2026-11-21: e.isComposing alone let writes through (the ResizeObserver below, fitViewport as the candidate bar moves the
  // keyboard, and an input whose isComposing iOS leaves false) ―― so COMPOSING follows the composition events, and a keystroke writes only on a new line
  ta.addEventListener("compositionstart", () => { COMPOSING = true; });
  ta.addEventListener("input", (e) => { LS.aetherDraft = ta.value; if (COMPOSING || e.isComposing || e.inputType === "insertCompositionText") return; growSay(6, true); atSel = 0; drawAt(); });
  ta.addEventListener("compositionend", () => { COMPOSING = false; setTimeout(() => { growSay(); drawAt(); fitViewport(); }); });
  ta.addEventListener("click", () => { if (!$("#atmenu").hidden) drawAt(); });
  ta.addEventListener("blur", () => { COMPOSING = false; CARET = [ta.selectionStart, ta.selectionEnd]; closeAt(); });
  ta.addEventListener("paste", pasteImages);
  ta.addEventListener("keydown", (e) => {
    if (!$("#atmenu").hidden && !e.isComposing) {
      const os = $("#atmenu").querySelectorAll("button");
      if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); atSel = (atSel + (e.key === "ArrowDown" ? 1 : -1) + os.length) % os.length; return drawAt(); }
      if ((e.key === "Enter" && !e.metaKey && !e.ctrlKey) || e.key === "Tab") { e.preventDefault(); return insertAt(+os[atSel].dataset.n, 1); }
      if (e.key === "Escape") { e.preventDefault(); return closeAt(); }
    }
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && !e.isComposing) { e.preventDefault(); send(); }
  });
  $("#composer").addEventListener("submit", (e) => { e.preventDefault(); send(); });
  $("#send-more").addEventListener("click", (e) => { e.stopPropagation(); sendMenu($("#send-menu").hidden); });
  $("#mic").addEventListener("click", micToggle);
  $("#send-menu").addEventListener("click", (e) => {
    const f = e.target.closest("button[data-folder]");
    if (f) { sendMenu(false); return show({ path: f.dataset.folder, dir: true }); }   // 📁: the agent's folder in Files (the agent stays as it was)
    const a = e.target.closest("button[data-agent]");
    if (a && "axis" in a.dataset) {   // one option of one axis (a model, an effort): the others stay as picked, and the menu stays open for the next axis
      const ag = agentOf(a.dataset.agent), ids = (ag.variants || []).map((v) => v.id), dflt = (ag.variants || []).find((v) => v.default)?.id || ids[0] || "";
      const parts = (ids.includes(ag.variant) ? ag.variant : dflt).split(".");
      parts[+a.dataset.axis] = a.dataset.opt;
      setAgent(a.dataset.agent, true); setVariant(a.dataset.agent, parts.join(".")); return;
    }
    if (a) { setAgent(a.dataset.agent, true); if ("variant" in a.dataset) setVariant(a.dataset.agent, a.dataset.variant); sendMenu(false); return ta.focus(); }   // picking an agent (or one of its settings) does not send
    const b = e.target.closest("button[data-mode]"); if (b) { sendMenu(false); send(b.dataset.mode); }
  });
  document.addEventListener("click", (e) => { if (!e.target.closest("#sendbox")) sendMenu(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("#send-menu").hidden) { sendMenu(false); $("#send-more").focus(); } });
  drawAgents();
  setAgent(INFO.agent);
  window.addEventListener("focus", pullAgent);
  growSay(); new ResizeObserver(() => growSay()).observe($("#composer"));
  QUOTES = numbered(QUOTES); drawDest();
}
let busy = false;
var UPDATES = 0, EXT_UPDATES = 0, CORE_UPDATE = null, EXT_OUT = 0;   // var: filesEvents() may draw it before this line runs
function drawUpdates(n, extN = EXT_UPDATES, core = CORE_UPDATE, outN = EXT_OUT) {   // what waits to come in (↓ red: extension commits, a core update) and to go out (↑ blue: Push): badges on ⚙, Extensions, Core, and #verup
  UPDATES = n; EXT_UPDATES = extN; CORE_UPDATE = core; EXT_OUT = outN;
  const coreN = core?.available ? Math.max(1, +core.behind || 1) : 0;
  const tips = [];
  if (coreN) tips.push(`AetherRSI update available${core.version ? ` (v${core.version})` : core.commit ? ` (${core.commit})` : ""}: ⚙ › Core`);
  if (extN) tips.push(`${extN} new commit${extN > 1 ? "s" : ""} in the extension repositories: ⚙ › Extensions › Sync`);
  const outTip = outN ? `${outN} change${outN > 1 ? "s" : ""} not pushed yet (commits, or a clone with edits): ⚙ › Extensions › Push` : "";
  if (outN) tips.push(outTip);
  const tip = tips.join(" · ");
  const badge = (b, count, label, kind = "", arrow = "") => {   // kind "out": blue, what waits to go out; else red, what waits to come in
    if (!b) return;
    let c = b.querySelector(`.nbadge[data-k="${kind}"]`);
    if (!count) { c?.remove(); return; }
    if (!c) {   // ↓ before ↑, whichever came first
      c = el("span", { class: "nbadge", "data-k": kind });
      const out = kind !== "out" && b.querySelector('.nbadge[data-k="out"]');
      out ? out.before(c) : b.append(c);
    }
    c.classList.toggle("out", kind === "out");
    c.textContent = arrow + (count > 99 ? "99+" : String(count));
    c.title = label;
    c.setAttribute("aria-label", label);
  };
  const gear = $("#fws");   // one count on ⚙: what comes in when there is any (red), else what goes out (blue)
  if (gear) { gear.querySelectorAll(".nbadge").forEach((x) => x.remove()); badge(gear, n || outN, tip, n ? "" : "out"); }
  badge($('#setnav [role="tab"][data-pane="ext"]'), extN, extN ? `${extN} new commit${extN > 1 ? "s" : ""} in the extension repositories: Sync pulls them` : "", "", "↓");
  badge($('#setnav [role="tab"][data-pane="ext"]'), outN, outTip, "out", "↑");
  badge($('#setnav [role="tab"][data-pane="core"]'), coreN, coreN ? `AetherRSI update available` : "");
  const vu = $("#verup");
  if (vu) {
    vu.hidden = !coreN && !core?.restart;
    if (!coreN && core?.restart) {   // the code on disk changed under the running core (pip install / git pull in a terminal)
      vu.replaceChildren(mui("RestartAlt", { class: "inl" }), " Restart");
      vu.title = "AetherRSI was updated on disk while it ran — click to open Settings › Core and restart it";
    } else if (coreN) {
      const what = core.version ? `v${core.version}` : core.commit ? core.commit : "new";
      vu.replaceChildren(mui("Autorenew", { class: "inl" }), ` Update ${what}`);
      vu.title = "An update for AetherRSI is available — click to open Settings › Core";
    }
  }
}
async function poll() {
  tick();
  if (busy || document.hidden) return;
  busy = true;
  try {
    const { rev, reloading, hold = 0, taking = false, updates = 0, ext_updates = updates, core_update = null, ext_outgoing = 0 } = await api("api/poll");
    down(null);
    if (updates !== UPDATES || ext_updates !== EXT_UPDATES || ext_outgoing !== EXT_OUT || JSON.stringify(core_update) !== JSON.stringify(CORE_UPDATE)) {
      drawUpdates(updates, ext_updates, core_update, ext_outgoing);
    }
    if (hold !== HOLD.stamp || taking !== HOLD.taking) { const opened = hold && !HOLD.stamp; HOLD.stamp = hold; HOLD.taking = taking; holdRefresh(opened); }
    if (rev !== REV) {
      REV = rev; RELOADING = !!reloading;
      await sync();
      drawTasks();
      if (treeStale && filesUp) { treeStale = false; refreshTree().catch(() => {}); }
      post("rev", { rev });
    }
  } catch (err) { console.error(err); down(err); } finally { busy = false; }
}
// The core answers but cannot use its data (503 down: a full disk, 2026-10-25), or nothing answers: said in the header. Silent, the task list
// emptied and the titles looked broken
function down(err) {
  const w = $("#down");
  w.hidden = !err;
  if (err) { w.replaceChildren(...lead(`⚠ ${err.body?.down ? err.message : `The core does not answer (${err.message})`}`)); w.title = err.message; }
}
function drawAgents() {   // Send ▾: every agent not turned off (⚙ Settings › Agents), its settings indented under it
  $("#agents").replaceChildren(...INFO.agents.filter((a) => !a.off).flatMap((a) => [el("div", { class: "arow" }, el("button", { type: "button", role: "menuitemradio", "data-agent": a.id, "aria-checked": "false", disabled: a.disabled ? "" : null, title: a.disabled || null },
    a.label, a.disabled ? el("small", {}, a.disabled) : a.spare ? el("small", {}, "Spare copy from the core (this workspace has no extensions/ with it)") : null),
    a.folder ? el("button", { type: "button", class: "afold", "data-folder": a.folder, title: `Show its folder in Files: ${a.folder}`, "aria-label": `Show the folder of ${a.label} in Files` }, mui("FolderOpen")) : null),
    ...(a.axes?.length && !a.disabled ? a.axes.flatMap((x, k) => [el("div", { class: "avar-axis" }, x.label), ...x.options.map((o) => el("button", { type: "button", role: "menuitemradio", class: "avar-item",
      "data-agent": a.id, "data-axis": String(k), "data-opt": o.id, "aria-checked": "false", title: `${a.label}: ${x.label} ${o.label}` }, pickBadge(o), o.label))]) : []),
    ...((a.axes?.length ? a.variants?.filter((v) => v.id.split(".").length !== a.axes.length) : a.variants)?.length && !a.disabled
      ? [...(a.axes?.length ? [{ head: "This machine" }] : a.variants.some((v) => v.default) ? [] : [{ id: "", label: "Default" }]), ...(a.axes?.length ? a.variants.filter((v) => v.id.split(".").length !== a.axes.length) : a.variants)].map((v) => v.head ? el("div", { class: "avar-axis" }, v.head) : el("button", { type: "button", role: "menuitemradio", class: "avar-item", "data-agent": a.id, "data-variant": v.id, "aria-checked": "false",
      title: v.id ? `${a.label} with ${v.label}` : `${a.label} as it is (no setting of ⚙ Settings › Agents added)` }, pickBadge(v), v.label)) : [])]));   // each setting with the mark Send shows when it is picked
}
function drawWarn() {
  const w = $("#warn"), n = INFO.errors.length;
  w.hidden = !n;
  if (n) { w.replaceChildren(...lead(`⚠ ${n} extension(s) skipped`)); w.title = INFO.errors.join("\n"); }
}
async function refreshInfo() {   // ⚙ Settings changed the extensions: what Send ▾ and the files open with, without reloading the page
  const i = await api("api/info");
  Object.assign(INFO, { agents: i.agents, previews: i.previews, agent: i.agent, errors: i.errors });
  drawAgents(); setAgent(AGENT); drawWarn();
}
const envText = (env) => Object.entries(env || {}).map(([k, v]) => `${k}=${v}`).join("\n");
function envOf(text, what) {   // "NAME=value" per line (# and empty lines skipped) → {NAME: value}
  const out = {};
  for (const [n, line] of String(text || "").split("\n").entries()) {
    const t = line.trim(); if (!t || t.startsWith("#")) continue;
    const m = t.match(/^([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$/);
    if (!m) throw new Error(`${what}, line ${n + 1}: write NAME=value`);
    out[m[1]] = m[2].trim();
  }
  return out;
}
const slugOf = (s) => String(s).toLowerCase().normalize("NFKD").replace(/[^a-z0-9._-]+/g, "-").replace(/^[-._]+|-+$/g, "").slice(0, 40) || "setting";
function wsDialog(required, pane = "ws") {   // ⚙ Settings: the workspace folder (asked on a fresh install, no cancel; fixed by --workspace), and the panes the menu switches
  const d = $("#wsdlg"), err = $("#wserr"), note = $("#wsnote"), inp = $("#wspath"), ok = $("#wsok");
  const tabs = [...$("#setnav").querySelectorAll('[role="tab"]')], panes = [...d.querySelectorAll(".setpane")];
  for (const t of tabs) if (!t.querySelector(".mui")) t.prepend(mui(t.dataset.icon));
  if (!$("#setclose").firstChild) $("#setclose").append(mui("Close"));
  const showPane = (name) => {
    for (const t of tabs) { const on = t.dataset.pane === name; t.setAttribute("aria-selected", String(on)); t.tabIndex = on ? 0 : -1; }
    for (const p of panes) p.hidden = p.dataset.pane !== name;
    err.hidden = true; LS.aetherSetPane = name;
    if (["ext", "agents", "previews"].includes(name)) sxLoad();
    if (name === "core") coreLoad();
  };
  for (const t of tabs) t.onclick = () => showPane(t.dataset.pane);
  $("#setnav").onkeydown = (e) => {   // ↑ ↓ (← → when the menu is a row) move between the panes, as a tab list does
    const k = tabs.indexOf(document.activeElement); if (k < 0) return;
    const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key]; if (!step) return;
    e.preventDefault(); const t = tabs[(k + step + tabs.length) % tabs.length]; t.focus(); showPane(t.dataset.pane);
  };
  $("#setnav").hidden = required;   // the first setup is the folder alone
  $("#setclose").hidden = required;
  $("#setclose").onclick = () => d.close();
  inp.disabled = ok.disabled = !!INFO.workspace_fixed;   // --workspace fixed the folder: the header's name and the other panes still work
  inp.value = INFO.workspace_path || ""; err.hidden = true;
  note.hidden = !(required || INFO.workspace_error || INFO.workspace_fixed);
  note.replaceChildren(...lead(INFO.workspace_error ? `⚠ ${INFO.workspace_error}` : INFO.workspace_fixed ? "Given at start with --workspace (or AETHER_WORKSPACE): restart without it to change the folder here."
    : "No workspace is set yet. Enter the folder to work in; it is saved for the next start."));
  $("#wscancel").hidden = required;
  d.oncancel = (e) => { if (required) e.preventDefault(); };   // Esc cannot skip the first setup
  $("#wscancel").onclick = () => d.close();
  const use = async (path) => {
    ok.disabled = true; err.hidden = true;
    try { await api("api/config", { workspace: path }); location.reload(); }   // everything (tree, extensions, open files) belongs to the old folder
    catch (x) { err.replaceChildren(...lead(`❌ ${x.message}`)); err.hidden = false; ok.disabled = false; inp.focus(); }
  };
  $("#wsform").onsubmit = (e) => { e.preventDefault(); use(inp.value); };
  const recent = INFO.recent || [];   // the folders used last (the core keeps them): one click switches
  $("#wsrecent").hidden = !recent.length || INFO.workspace_fixed;
  $("#wslist").replaceChildren(...recent.map((p) => {
    const at = p.lastIndexOf("/"), cur = p === INFO.workspace_path;
    return el("button", { type: "button", title: p, disabled: cur ? "" : null, onclick: () => use(p) },
      el("b", {}, p.slice(at + 1)), el("small", {}, el("bdi", {}, p.slice(0, at) || "/")), cur ? el("em", {}, "current") : null);
  }));
  const tr = $("#wstrust"), tlist = $("#wstlist");   // run permission: what `aether trust` does in a terminal, granted by the person here
  const drawTrust = (st) => {
    tr.hidden = false;
    $("#wsttext").replaceChildren(muiText(st.workspace_trusted
      ? "{LockOpen} The workspace is trusted: its own code may run."
      : "{Lock} The workspace is not trusted: its own extensions/ do not run, and agents start without its settings, hooks and MCP servers."));
    tlist.replaceChildren(...st.trusted.map((p) => el("div", { class: "wst", role: "listitem" }, el("bdi", { title: p }, p),
      el("button", { type: "button", title: `Stop trusting ${p}`, "aria-label": `Stop trusting ${p}`, onclick: () => setTrust(p, false) }, mui("Close")))));
    tlist.hidden = !st.trusted.length;
  };
  const setTrust = async (path, on) => {
    if (on && !confirm(`Allow the code in this folder to run?\n\n${path}\n\nIts extensions/ may run commands, and agents load its settings, hooks and MCP servers. Trust only folders whose code you know.`)) return;
    err.hidden = true;
    try { drawTrust(await api("api/trust", { path, on })); location.reload(); }   // the extensions were scanned under the old permission
    catch (x) { err.replaceChildren(...lead(`❌ ${x.message}`)); err.hidden = false; }
  };
  $("#wstrustbtn").onclick = () => setTrust(inp.value.trim() || INFO.workspace_path, true);
  $("#wstrustbtn").title = inp.value.trim() || INFO.workspace_path || "";
  const drawGrants = () => {   // previews allowed to do more than show a file (spec/preview.md §1.1): one row per preview or file, × takes it back
    const rows = Object.entries(INFO.grants || {}).flatMap(([id, g]) => [...(g.all ? [[id, null]] : []), ...(g.files || []).map((f) => [id, f])]);
    $("#wsgrant").hidden = !rows.length;
    $("#wsglist").replaceChildren(...rows.map(([id, f]) => {
      const label = (INFO.previews.find((x) => x.id === id) || { label: id }).label, what = f ? `${label} · ${f}` : `${label} · every file`;
      return el("div", { class: "wst", role: "listitem" }, el("bdi", { title: what }, what),
        el("button", { type: "button", title: `Take back: ${what}`, "aria-label": `Take back: ${what}`, onclick: async () => {
          try { INFO.grants = (await api("api/config", { grant: { id, ...(f ? { file: f } : {}), on: false } })).grants; drawGrants(); if (CUR?.kind === "file") openFile(CUR.path); }
          catch (x) { err.replaceChildren(...lead(`❌ ${x.message}`)); err.hidden = false; }
        } }, mui("Close")));
    }));
  };
  drawGrants();
  api("api/trust").then(drawTrust).catch(() => { tr.hidden = true; });
  const tname = $("#wstname"), tok = $("#wstok");   // the header's name (config title): shared by every device, like the stars
  tname.value = INFO.title || ""; tok.textContent = "";
  tname.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); $("#wstsave").click(); } };   // not the folder form's submit
  $("#wstsave").onclick = async () => {
    err.hidden = true; tok.textContent = "";
    try { INFO.title = (await api("api/config", { title: tname.value })).title || ""; tname.value = INFO.title; drawTitle(); tok.textContent = "Saved."; }
    catch (x) { err.replaceChildren(...lead(`❌ ${x.message}`)); err.hidden = false; }
  };
  const vok = $("#wsvok"), vkey = $("#wsvkey");   // model access: what `aether setup vertex` does in a terminal, set by the person here
  const pick = (p) => { $("#wsvai").hidden = $("#wsvaim").hidden = p !== "aistudio"; $("#wsvvx").hidden = p !== "vertex"; if (p === "aistudio") loadModels(); };   // the provider's own fields
  let modelsFor = "";   // the key the list was asked with (asked again when the key changes)
  const loadModels = async (force) => {   // every model the key may call, as Google lists them; the one in use first
    const sel = $("#wsvaimodel"), cur = (INFO.vertex || {}).aistudio_model || "", key = (INFO.vertex || {}).aistudio_key || "";
    if (!key) { sel.replaceChildren(el("option", { value: "" }, "Save your key first to see its models")); return; }
    if (!force && modelsFor === key && sel.options.length > 1) return;
    sel.replaceChildren(el("option", { value: "" }, "Asking Google for the models…"));
    try {
      const r = await api("api/vertex/models"); modelsFor = key;
      sel.replaceChildren(el("option", { value: "" }, cur ? `Keep: ${cur}` : "Keep: the agent's default (gemini-3.8-flash)"),
        ...r.models.map((m) => el("option", { value: m.id }, m.label ? `${m.id} · ${m.label}` : m.id)));
    } catch (x) { sel.replaceChildren(el("option", { value: "" }, `Could not list the models: ${x.message}`)); }
  };
  const drawVertex = (st) => {
    $("#wsvertex").hidden = false;
    const prov = st.provider || (st.auth === "none" ? "none" : "vertex");
    $("#wsvtext").textContent = prov === "aistudio" ? `Google AI Studio · a personal key ${st.aistudio_key || ""} · model ${st.aistudio_model || "gemini-3.8-flash (default)"}` :
      st.auth === "none" ? "Not set: agents use their own defaults" :
      `Vertex AI · project ${st.project} · ${st.region || "global"} · signed in with ${st.auth === "key" ? `the key file ${st.key || ""}` : "your own account (ADC)"}`;
    for (const r of document.querySelectorAll('input[name="wsvprov"]')) r.checked = r.value === prov;
    pick(prov);
    $("#wsvproject").value = st.project || ""; $("#wsvregion").value = st.region || "global";
    vkey.replaceChildren(el("option", { value: "" }, st.key ? `Keep: ${st.key}` : "Keep as it is"),
      ...st.keys.filter((k) => !(st.key_in_keys && k === st.key)).map((k) => el("option", { value: k }, `Key file: ${k}`)),
      el("option", { value: "adc" }, "Your own sign-in (ADC)"));
  };
  const vfail = (x) => { vok.textContent = ""; err.replaceChildren(...lead(`❌ ${x.message}`)); err.hidden = false; };
  for (const id of ["#wsvproject", "#wsvregion"]) $(id).onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); $("#wsvsave").click(); } };   // not the folder form's submit
  $("#wsvsave").onclick = async () => {
    err.hidden = true; vok.textContent = "";
    try { drawVertex(INFO.vertex = await api("api/vertex", { provider: "vertex", project: $("#wsvproject").value.trim(), region: $("#wsvregion").value.trim(), key: vkey.value })); vok.textContent = "Saved: agents use it from their next task."; }
    catch (x) { vfail(x); }
  };
  for (const r of document.querySelectorAll('input[name="wsvprov"]')) r.onchange = () => pick(r.value);   // shown, not saved, until Save
  $("#wsvaikey").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); $("#wsvaisave").click(); } };
  $("#wsvaisave").onclick = async () => {
    err.hidden = true; vok.textContent = "";
    try {
      const model = $("#wsvaimodel").value;
      drawVertex(INFO.vertex = await api("api/vertex", { provider: "aistudio", api_key: $("#wsvaikey").value.trim(), model }));
      $("#wsvaikey").value = ""; loadModels(true);
      const ag = INFO.vertex.agent;
      vok.textContent = `Saved: agents use AI Studio${model ? ` (${model})` : ""} from their next task (${ag === "gemini" ? "Gemini is the default agent now" : `the default agent stays ${agentOf(ag).label || ag}`}).`;
    } catch (x) { vfail(x); }
  };
  $("#wsvaitest").onclick = async () => {   // one tiny call now: free-tier models are often busy
    const m = $("#wsvaimodel").value || (INFO.vertex || {}).aistudio_model || "gemini-3.8-flash", res = $("#wsvaires");
    res.className = ""; res.textContent = `Trying ${m} (then the fallbacks)…`;
    try { const r = await api("api/vertex/models/test", { model: m }); res.className = r.ok ? "ok" : "ng"; res.textContent = r.ok ? `OK: ${r.message}` : `${m}: ${r.message}`; }   // ok when any of the fallbacks answers
    catch (x) { res.className = "ng"; res.textContent = `${m}: ${x.message}`; }
  };
  $("#wsvup").onclick = () => $("#wsvfile").click();
  $("#wsvfile").onchange = async () => {   // the file goes as it is to the core (never into the workspace); then pick it and Save
    const f = $("#wsvfile").files[0]; $("#wsvfile").value = ""; if (!f) return;
    err.hidden = true; vok.textContent = "";
    try {
      const r = await fetch(`api/vertex/key?name=${encodeURIComponent(f.name)}`, { method: "POST", headers: { "Content-Type": "application/json", "X-Aether": "1" }, body: f });
      const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(j.error || r.statusText);
      drawVertex(j); vkey.value = f.name; vok.textContent = `Brought in ${f.name}: Save to use it.`;
    } catch (x) { vfail(x); }
  };
  drawVertex({ auth: "none", keys: [], ...INFO.vertex });
  api("api/vertex").then((st) => drawVertex(INFO.vertex = st)).catch(() => {});

  // ---- Extensions · Agents · Previews: settings.json, written by the core (GET/POST api/settings) ----
  const fail = (x) => { err.replaceChildren(...lead(`❌ ${x.message}`)); err.hidden = false; };
  let SX = null, again = null, saved = "", ghTimer = null, ghFlow = null;
  const opened = new Set();   // agents whose settings are open: they stay open when the list is drawn again (after a save)
  const sxLoad = async () => {
    clearTimeout(again);
    try {
      const was = SX && SX.extensions.some((r) => r.state === "syncing");
      SX = await api("api/settings"); drawSx(); takeLinkAsk();
      const busy = SX.extensions.some((r) => r.state === "syncing");
      if (busy && d.open) again = setTimeout(sxLoad, 1000);   // a clone runs beside the requests: its state is asked again until it ends
      if (was && !busy) { refreshInfo().catch(() => {}); refreshTree().catch(() => {}); $("#sxok").textContent = ""; }   // the row says Synced or Failed now
    } catch (x) { fail(x); }
  };
  const post = async (body, done) => {
    err.hidden = true;
    try { SX = await api("api/settings", body); drawSx(); await refreshInfo(); if (done) done(); if (SX.extensions.some((r) => r.state === "syncing")) again = setTimeout(sxLoad, 1000); }
    catch (x) { saved = ""; fail(x); }
  };
  const sw = (on, label, onclick) => el("button", { type: "button", role: "switch", class: "switch", "aria-checked": String(on), "aria-label": label, title: on ? `On ―― click to turn it off on this machine` : "Off ―― click to turn it on", onclick });
  const stateChip = (r) => r.state === "syncing" ? el("span", { class: "sstate wait" }, mui("Sync"), "Syncing…")
    : r.state === "failed" ? el("span", { class: "sstate ng" }, mui("Error"), "Failed") : r.state === "waiting" ? el("span", { class: "sstate wait" }, mui("HourglassEmpty"), "Not synced yet")
    : el("span", { class: "sstate", title: r.at ? `Synced ${new Date(r.at * 1000).toLocaleString()}` : null }, mui("CheckCircle"), r.repo ? "Synced" : "Found");
  const AUTH = { none: "public", ssh: "SSH key", token_file: "token", token_env: "token from env", github: "GitHub" };
  const sxauth = $("#sxauth");
  const drawAuth = () => { $("#sxtok").hidden = !["token_file", "token_env"].includes(sxauth.value); $("#sxtoken").hidden = sxauth.value !== "token_file"; $("#sxenv").hidden = sxauth.value !== "token_env"; };
  const loadGhRepos = async (accId) => {
    const pick = $("#sxghpick"), sel = $("#sxghrepo"), gok = $("#sxghok");
    err.hidden = true; gok.className = ""; gok.textContent = "Loading repositories…";
    try {
      const r = await api(`api/github/repos?account=${encodeURIComponent(accId)}`);
      sel.replaceChildren(...(r.repos || []).map((x) => el("option", { value: x.clone_url, "data-branch": x.default_branch || "", "data-acc": r.account },
        `${x.full_name}${x.private ? " (private)" : ""}`)));
      pick.hidden = !(r.repos || []).length;
      if ((r.repos || []).length) {
        gok.textContent = `${r.repos.length} repositories loaded for @${accId}.`;
      } else {
        const acc = (SX?.github?.accounts || []).find((a) => a.id === accId);
        const isApp = acc?.kind === "app";
        const hasRepo = /(^|[\s,])repo([\s,]|$)/.test(acc?.scope || "");
        gok.className = !isApp && !hasRepo ? "ng" : "";
        gok.textContent = !isApp && !hasRepo
          ? `Signed-in token for @${accId} lacks 'repo' scope — sign out and sign in again.`
          : isApp ? `No repositories found for @${accId} (check GitHub App installation & permissions).`
          : `No repositories found for @${accId} (check repository access or organization OAuth app approval).`;
      }
    } catch (x) { gok.textContent = ""; fail(x); }
  };
  const drawGh = () => {
    const gh = SX?.github || { accounts: [], client_id: "", host: "github.com", has_default: false };
    if (!$("#sxghcid").value && gh.client_id) $("#sxghcid").value = gh.client_id;
    if (gh.host && $("#sxghhost").value === "github.com" && gh.host !== "github.com") $("#sxghhost").value = gh.host;
    if (!gh.client_id && !gh.has_default && !gh.accounts.length) $("#sxghcfg").hidden = false;
    const gl = $("#sxghlist");
    gl.hidden = !gh.accounts.length;
    gl.replaceChildren(...gh.accounts.map((a) => {
      const isApp = a.kind === "app";
      const missingRepo = !isApp && !/(^|[\s,])repo([\s,]|$)/.test(a.scope || "");
      return el("div", { class: "wst", role: "listitem" },
        el("bdi", { title: `${a.login} (${a.host}) · ${isApp ? "GitHub App: the repositories it is installed on" : `OAuth App: every repository you may (scope: ${a.scope || "none"})`}` },
          `@${a.login}${a.host !== "github.com" ? ` · ${a.host}` : ""} · ${isApp ? "GitHub App" : "OAuth App"}${a.has_refresh ? " · auto-refresh" : ""}${missingRepo ? " · no repo scope (re-sign in)" : ""}`),
        el("button", { type: "button", title: `List repositories visible to @${a.login}`, onclick: () => loadGhRepos(a.id) }, mui("FolderOpen"), "Repos"),
        el("button", { type: "button", title: `Make a new GitHub repository for @${a.login} and push a workspace folder to it`, onclick: () => openNewRepo(a) }, mui("Add"), "New repo"),
        el("button", { type: "button", class: "del", title: `Sign out @${a.login}`, "aria-label": `Sign out @${a.login}`, onclick: async () => {
          err.hidden = true; $("#sxghok").textContent = "";
          try { const r = await api("api/github/logout", { account: a.id }); SX.github = r.github; $("#sxghpick").hidden = true; drawGh(); }
          catch (x) { fail(x); }
        } }, mui("Close")));
    }));
    const curAuth = sxauth.value;
    sxauth.replaceChildren(
      el("option", { value: "none" }, "Public"),
      ...gh.accounts.map((a) => el("option", { value: `github:${a.id}` }, `Private: GitHub (@${a.login}${a.host !== "github.com" ? ` · ${a.host}` : ""} · ${a.kind === "app" ? "GitHub App" : "OAuth App"})`)),
      el("option", { value: "ssh" }, "Private: this machine's SSH key (git@…)"),
      el("option", { value: "token_file" }, "Private: a token pasted here"),
      el("option", { value: "token_env" }, "Private: a token in an environment variable"),
    );
    if ([...sxauth.options].some((o) => o.value === curAuth)) sxauth.value = curAuth;
    else if (gh.accounts.length && curAuth === "none") sxauth.value = `github:${gh.accounts[0].id}`;
    drawAuth();
  };
  const ghSwitch = (r, i) => {   // a repository on one person's GitHub sign-in: which of their sign-ins (GitHub App / OAuth App) it uses
    if (!r.github || typeof r.entry !== "object") return null;
    const login = r.github.split("--")[0], same = (SX?.github?.accounts || []).filter((a) => a.id.split("--")[0] === login);
    if (same.length < 2 && same.some((a) => a.id === r.github)) return null;
    const sel = el("select", { "aria-label": `Sign-in used for ${r.repo}`, title: "Which sign-in this repository uses (Sync and Push)", onchange: () =>
      post({ extensions: SX.extensions.map((x, k) => k === i ? { ...x.entry, github: sel.value } : x.entry) }) },
      ...same.map((a) => el("option", { value: a.id }, `@${a.login} · ${a.kind === "app" ? "GitHub App" : "OAuth App"}`)),
      ...(same.some((a) => a.id === r.github) ? [] : [el("option", { value: r.github }, `${r.github} (not signed in)`)]));
    sel.value = r.github;
    return sel;
  };
  const behind = (r) => {   // what the repository has and the clone not yet (the core's last check): Sync pulls it
    const b = r.git?.behind || 0;
    return b ? `${b} new commit${b > 1 ? "s" : ""} in the repository: Sync pulls ${b > 1 ? "them" : "it"}` : "";
  };
  const unpushed = (r) => {   // what is in the clone and not in the repository yet
    const n = r.git?.changed?.length || 0, a = r.git?.ahead || 0;
    return [a && `${a} commit${a > 1 ? "s" : ""} not pushed`, n && `${n} changed file${n > 1 ? "s" : ""}`].filter(Boolean).join(" · ");
  };
  const defaultCommitMessage = (r) => {
    if (r.git?.commit_message) return r.git.commit_message;
    const changed = r.git?.changed || [];
    if (!changed.length) return "";
    return changed.length <= 3 ? `Update ${changed.join(", ")}` : `Update ${changed.slice(0, 2).join(", ")} and ${changed.length - 2} more`;
  };
  const pushRepo = async (r) => {
    const changed = r.git?.changed || [];
    let message = "";
    if (changed.length) {
      const list = changed.slice(0, 15).join("\n") + (changed.length > 15 ? `\n… and ${changed.length - 15} more` : "");
      message = prompt(`Commit these ${changed.length} file(s) and push them to\n${r.repo}?\n\n${list}\n\nCommit message:`, defaultCommitMessage(r));
      if (message === null) return;
      if (!message.trim()) return fail(new Error("a commit message is needed"));
    } else if (!confirm(`Push ${r.git.ahead} commit(s) to\n${r.repo}?`)) return;
    err.hidden = true;
    try {
      SX = await api("api/settings/push", { name: r.name, message });
      drawSx();
      $("#sxghok").className = ""; $("#sxghok").textContent = SX.pushed ? `Pushed ${SX.pushed} commit(s) to ${r.repo}.` : "Nothing to push.";
    } catch (x) { fail(x); sxLoad(); }
  };
  const drawSx = () => {
    drawGh();
    const xl = $("#sxlist"); xl.className = "setlist"; xl.dataset.empty = "Nothing yet: only the workspace's own extensions/ and the core's spares are read.";
    xl.replaceChildren(...SX.extensions.map((r, i) => el("div", { class: "setrow", role: "listitem" }, mui(r.repo ? "AccountTree" : "Folder"),
      el("div", { class: "what" }, el("b", { title: r.repo || r.folder, class: "path" }, el("bdi", {}, r.repo || r.folder)),
        r.repo ? el("small", { title: r.folder }, [r.writable ? "writable (workspace)" : "read-only (data)", r.branch && `branch ${r.branch}`, r.path && `folder ${r.path}`, AUTH[r.auth] + (r.github ? ` @${r.github}` : r.token ? ` ${r.token}` : r.token_env ? ` ${r.token_env}` : ""), r.folder].filter(Boolean).join(" · ")) : null,
        r.message ? el("small", { class: "ng" }, r.message) : null,
        unpushed(r) ? el("small", { class: "wait", title: (r.git.changed || []).join("\n") || null }, unpushed(r)) : null,
        behind(r) ? el("small", { class: "news", title: r.checked?.at ? `Checked ${new Date(r.checked.at * 1000).toLocaleString()}` : null }, behind(r)) : null),
      stateChip(r),
      el("span", { class: "tools" },
        ghSwitch(r, i),
        r.repo && !r.entry?.folder ? el("button", { type: "button", role: "switch", class: "sxplace", "aria-checked": String(!!r.writable),   // the icon is the state now (as the core's 🔓/🔒), the tip says what a click does
          title: r.writable ? "Writable now (unlocked): the clone is in the workspace's extensions/ ―― editable, apps open in Files, Push sends changes back.\nClick to make it read-only (the clone moves back to the core's data folder, hidden from Files and agents)."
            : "Read-only now (locked): the clone is in the core's data folder (repos/), hidden from Files and agents.\nClick to make it writable (the clone moves into the workspace's extensions/).",
          "aria-label": `Writable: ${r.repo}`,
          onclick: async () => {
            const to = !r.writable;
            if (!confirm(to ? `Make ${r.repo} writable?\n\nIts clone moves to the workspace: extensions/${r.name}` : `Make ${r.repo} read-only?\n\nIts clone moves back to the core's data folder (repos/${r.name}).${(r.git?.changed || []).length || r.git?.ahead ? "\nChanges not pushed yet go with it." : ""}`)) return;
            err.hidden = true;
            try { SX = await api("api/settings/place", { name: r.name, writable: to }); drawSx(); refreshInfo().catch(() => {}); refreshTree().catch(() => {}); if (SX.extensions.some((x) => x.state === "syncing")) again = setTimeout(sxLoad, 1000); }
            catch (x) { fail(x); }
          } }, mui(r.writable ? "LockOpen" : "Lock")) : null,
        unpushed(r) ? el("button", { type: "button", title: "Send what changed here to the repository (needs write access)", "aria-label": `Push ${r.repo}`, onclick: () => pushRepo(r) }, mui("Upload"), "Push") : null,
        r.repo ? el("button", { type: "button", class: behind(r) ? "hot" : null, title: behind(r) || "Pull it now", "aria-label": `Sync ${r.repo}`, onclick: async () => { err.hidden = true; try { SX = await api("api/settings/sync", { name: r.name }); drawSx(); again = setTimeout(sxLoad, 800); } catch (x) { fail(x); } } }, mui("Sync")) : null,
        el("button", { type: "button", class: "del", title: "Remove from the list", "aria-label": `Remove ${r.repo || r.folder}`, onclick: () => {
          if (!confirm(`Stop reading the extensions of\n${r.repo || r.folder}?${r.repo ? (r.writable ? "\n\nIts clone stays in the workspace (extensions/)." : "\n\nIts clone stays in the core's data folder (repos/).") : ""}`)) return;
          post({ extensions: SX.extensions.filter((_, k) => k !== i).map((x) => x.entry) });
        } }, mui("Close"))))));
    const al = $("#salist"); al.className = "setlist"; al.dataset.empty = "No agent found.";
    al.replaceChildren(...SX.agents.map((a) => {
      const box = el("div", { class: "sedit", hidden: "" }), ed = el("button", { type: "button", "aria-expanded": "false", title: "Its environment and its settings for Send ▾" }, mui("Settings"), a.variants.length ? `${a.variants.length}` : "");
      ed.onclick = () => { box.hidden = !box.hidden; ed.setAttribute("aria-expanded", String(!box.hidden)); box.hidden ? opened.delete(a.id) : opened.add(a.id); if (!box.hidden && !box.firstChild) fillAgent(box, a); };
      if (opened.has(a.id)) { box.hidden = false; ed.setAttribute("aria-expanded", "true"); fillAgent(box, a); }
      return el("div", { class: "sagent", role: "listitem" },
        el("div", { class: `setrow${a.off ? " off" : ""}` }, a.icon ? el("img", { class: "amark", src: a.icon, alt: "" }) : mui("SmartToy"),
          el("div", { class: "what" }, el("b", {}, a.label), el("small", { title: a.folder }, [a.id, a.spare ? "spare copy from the core" : "", a.folder].filter(Boolean).join(" · ")),
            a.disabled ? el("small", { class: "ng" }, a.disabled) : null),
          el("span", { class: "tools" }, ed), sw(!a.off, `${a.label} on`, () => post({ agent: { id: a.id, off: !a.off } }))),
        box);
    }));
    const pl = $("#splist"); pl.className = "setlist"; pl.dataset.empty = "No preview found.";
    pl.replaceChildren(...SX.previews.map((p) => el("div", { class: `setrow${p.off ? " off" : ""}`, role: "listitem" }, mui("Visibility"),
      el("div", { class: "what" }, el("b", {}, p.label), el("small", { title: p.folder }, [p.match.join(" "), p.id, p.spare ? "spare copy from the core" : ""].filter(Boolean).join(" · "))),
      sw(!p.off, `${p.label} on`, () => post({ preview: { id: p.id, off: !p.off } })))));
  };
  const fillAgent = (box, a) => {   // its env for every task, the settings that come with it (read only) and this machine's own (editable)
    const env = el("textarea", { rows: "2", spellcheck: "false", "aria-label": `Environment for every task of ${a.label}`, placeholder: "NAME=value (one per line)" }, envText(a.env));
    const own = el("div", {}), res = el("span", { role: "status", class: "wshint" }, saved === a.id ? "Saved: its next task uses it." : "");
    if (saved === a.id) saved = "";
    const ownRow = (v = { id: "", label: "", env: {} }) => {
      const row = el("div", { class: "svrow", "data-id": v.id },
        el("input", { type: "text", value: v.label, placeholder: "Name in Send ▾ (e.g. Fast)", "aria-label": "Name of the setting", spellcheck: "false" }),
        el("textarea", { rows: String(Math.max(2, Object.keys(v.env).length)), spellcheck: "false", placeholder: "MY_MODEL=…", "aria-label": "Its environment" }, envText(v.env)),
        el("button", { type: "button", title: "Remove this setting", "aria-label": "Remove this setting", onclick: () => row.remove() }, mui("Close")));
      own.append(row);
      return row;
    };
    for (const v of a.variants.filter((v) => a.own.includes(v.id))) ownRow(v);
    const fixed = a.variants.filter((v) => !a.own.includes(v.id)).map((v) => el("div", { class: "svrow fixed" }, el("b", { title: v.id }, v.label), el("code", {}, envText(v.env).replace(/\n/g, "  ") || "(no env)")));
    box.append(el("label", {}, "Environment for every task"), env,
      el("label", {}, "Settings picked under Send ▾"), ...(fixed.length ? [el("small", { class: "wshint" }, "Come with the agent:"), ...fixed] : []), own,
      el("div", { class: "wsv" }, el("button", { type: "button", class: "lnk", onclick: () => ownRow().querySelector("input").focus() }, mui("Add", { class: "inl" }), "Add a setting"),
        el("button", { type: "button", onclick: async () => {
          let body;
          try {
            const taken = new Set(a.variants.filter((v) => !a.own.includes(v.id)).map((v) => v.id));
            const vs = [...own.children].map((row) => {
              const [name, text] = [row.querySelector("input").value.trim(), row.querySelector("textarea").value];
              if (!name) throw new Error("each setting needs a name");
              let id = row.dataset.id || slugOf(name); while (!row.dataset.id && taken.has(id)) id = `${id}-2`; taken.add(id);
              return { id, label: name, env: envOf(text, name) };
            });
            body = { agent: { id: a.id, env: envOf(env.value, "Environment"), variants: vs } };
          } catch (x) { return fail(x); }
          saved = a.id; await post(body);
        } }, "Save"), res));
  };
  sxauth.onchange = drawAuth; drawAuth();
  $("#sxghcfgbtn").onclick = () => { $("#sxghcfg").hidden = !$("#sxghcfg").hidden; };
  const stopGhFlow = (cancel) => {
    clearTimeout(ghTimer); ghTimer = null;
    if (cancel && ghFlow) api("api/github/cancel", { flow: ghFlow.flow }).catch(() => {});
    ghFlow = null; $("#sxghflow").hidden = true; $("#sxghbtn").disabled = false;
  };
  const pollGh = async () => {
    if (!ghFlow || !d.open) return;
    try {
      const r = await api("api/github/poll", { flow: ghFlow.flow });
      if (r.status === "ok") {
        stopGhFlow(false);
        SX.github = r.github;
        $("#sxghok").className = ""; $("#sxghok").textContent = `Signed in as @${r.account.login}.`;
        drawGh();
        sxauth.value = `github:${r.account.id}`; drawAuth();
        loadGhRepos(r.account.id);
        takeLinkAsk();   // an app's Push / Pull waited for this sign-in
        return;
      }
      if (r.status === "error") { stopGhFlow(false); fail(new Error(r.error || "GitHub sign-in failed")); return; }
      const ms = Math.max(2, +(r.interval || ghFlow.interval || 5)) * 1000;
      $("#sxghstat").textContent = r.status === "slow_down" ? `Waiting for authorization (slowing down)…` : `Waiting for authorization on GitHub…`;
      ghTimer = setTimeout(pollGh, ms);
    } catch (x) { stopGhFlow(false); fail(x); }
  };
  $("#sxghbtn").onclick = async () => {
    err.hidden = true; $("#sxghok").textContent = ""; stopGhFlow(true);
    $("#sxghbtn").disabled = true;
    try {
      const r = await api("api/github/start", { client_id: $("#sxghcid").value.trim(), host: $("#sxghhost").value.trim(), scope: $("#sxghmode").value });
      ghFlow = r;
      $("#sxghcode").textContent = r.user_code;
      $("#sxghuri").href = r.verification_uri; $("#sxghuri").textContent = r.verification_uri.replace(/^https?:\/\//, "");
      $("#sxghstat").textContent = "Waiting for authorization on GitHub…";
      $("#sxghflow").hidden = false;
      ghTimer = setTimeout(pollGh, Math.max(2, +r.interval || 5) * 1000);
    } catch (x) {
      $("#sxghbtn").disabled = false;
      if (/Client ID/i.test(x.message)) $("#sxghcfg").hidden = false;
      fail(x);
    }
  };
  $("#sxghcopy").onclick = async () => {
    if (!ghFlow) return;
    try { await navigator.clipboard.writeText(ghFlow.user_code); $("#sxghstat").textContent = `Copied ${ghFlow.user_code} — paste it in the GitHub tab…`; } catch {}
    window.open(ghFlow.verification_uri, "_blank", "noopener");
  };
  $("#sxghcancel").onclick = () => stopGhFlow(true);
  const HINT_NEW = "GitHub makes the repository, it is listed as writable (workspace extensions/<owner>-<name>), and the folder is copied in (at the folder in the repository, or its top) and pushed; the folder stays linked (⬇ ▾ Push / Pull) unless moved. Files that look like secrets (.env, credentials*.json, keys) stop the push. A GitHub App sign-in needs Administration (write) and All repositories; an OAuth App sign-in needs the repo scope.";
  const HINT_OLD = "A folder that is a clone of that repository already is listed where it is (nothing copied). Any other folder (a clone of its own too: its .git stays out) is copied into the repository ―― one in the list, or cloned now into extensions/<owner>-<repo> ―― at the folder in the repository, and pushed. The folder stays where it is and stays linked: its ⬇ ▾ Push copies it again, Pull brings back what changed. Its .gitignore, venvs and past data (aether.json history) stay out; files that look like secrets stop the push.";
  const drawNewMode = () => {
    const old = $("#sxnewmode").value === "existing";
    $("#sxnewnew").hidden = old; $("#sxnewold").hidden = !old;
    $("#sxnewgo").textContent = old ? "Link & push" : "Create & push";
    $("#sxnewhint").textContent = old ? HINT_OLD : HINT_NEW;
  };
  $("#sxnewmode").onchange = drawNewMode;
  const openNewRepo = (a, ask = {}) => {   // a: the sign-in (null: the first); ask: {source, url} from an app's Push / Pull
    const accs = SX?.github?.accounts || [];
    $("#sxnewacc").replaceChildren(...accs.map((x) => el("option", { value: x.id }, `@${x.login} · ${x.kind === "app" ? "GitHub App" : "OAuth App"}`)),
      el("option", { value: "" }, "No sign-in (SSH key / public)"));
    $("#sxnewacc").value = a ? a.id : (accs.find((x) => x.kind !== "app") || accs[0] || { id: "" }).id;   // an OAuth App's sign-in may make repositories
    $("#sxnew").hidden = false; $("#sxnewok").textContent = ""; $("#sxnewok").className = "";
    const me = accs.find((x) => x.id === $("#sxnewacc").value);
    $("#sxnewowner").placeholder = me ? `${me.login} (or an organization)` : "owner";
    if (ask.source !== undefined) { $("#sxnewsrc").value = ask.source; $("#sxnewsrc").oninput(); }
    const cands = ask.candidates || (SX?.extensions || []).filter((x) => x.repo && !x.entry?.folder).map((x) => ({ repo: x.repo, github: x.github, empty: false }));
    $("#sxnewurls").replaceChildren(...cands.map((c) => el("option", { value: c.repo }, c.empty ? "empty ―― a good place" : "in the list")));
    const pick = !ask.url && ask.source !== undefined ? cands.find((c) => c.empty) : null;   // a listed repository with nothing in it yet: where the folder most likely goes
    const url = ask.url || (pick ? pick.repo : "");
    $("#sxnewmode").value = url ? "existing" : "new"; $("#sxnewurl").value = url;
    if (pick && pick.github && accs.some((x) => x.id === pick.github)) $("#sxnewacc").value = pick.github;
    const base = (ask.source || "").replace(/\/+$/, "").split("/").pop() || "";
    $("#sxnewsub").value = url && !ask.url ? base : "";   // into a listed repository: its own folder there; a new one or its own clone: the top
    if (!url && ask.source !== undefined && $("#sxnewacc").value) {   // nothing listed fits: the sign-in's repositories on GitHub, an empty one picked
      const acc = $("#sxnewacc").value;
      api(`api/github/repos?account=${encodeURIComponent(acc)}`).then((r) => {
        const repos = r.repos || [], known = new Set(cands.map((c) => c.repo));
        $("#sxnewurls").append(...repos.filter((x) => !known.has(x.clone_url)).map((x) => el("option", { value: x.clone_url }, `${x.full_name}${x.empty ? " ―― empty" : ""}`)));
        const e = repos.find((x) => x.empty && x.full_name.split("/").pop().toLowerCase() === base.toLowerCase()) || repos.find((x) => x.empty);
        if (e && $("#sxnewmode").value === "new" && !$("#sxnewurl").value && $("#sxnewacc").value === acc) {
          $("#sxnewmode").value = "existing"; $("#sxnewurl").value = e.clone_url; $("#sxnewsub").value = base; drawNewMode();
          $("#sxnewok").className = ""; $("#sxnewok").textContent = `${e.full_name} is empty on GitHub: picked for ${base} (change it if not)`;
        }
      }).catch(() => {});
    }
    drawNewMode();
    $("#sxnew").scrollIntoView({ block: "nearest" });
    (ask.url ? $("#sxnewgo") : $("#sxnewname")).focus();
  };
  const takeLinkAsk = () => {   // an app's Push / Pull opened ⚙ for a folder with no repository: the form, or the GitHub sign-in first
    if (!LINK_ASK || !d.open) return;
    const accs = SX?.github?.accounts || [];
    if (!accs.length && !/^(git@|ssh:\/\/)/.test(LINK_ASK.url)) {
      const gok = $("#sxghok"); gok.className = "ng"; gok.textContent = `Sign in to GitHub first: then ${LINK_ASK.source} gets its repository here.`;
      $("#sxghbtn").scrollIntoView({ block: "nearest" }); $("#sxghbtn").focus();
      return;   // kept: the sign-in's end opens the form
    }
    const ask = LINK_ASK; LINK_ASK = null; openNewRepo(null, ask);
  };
  $("#sxnewcancel").onclick = () => { $("#sxnew").hidden = true; };
  $("#sxnewsrc").oninput = () => {   // the folder's own name is a good name for its repository
    const n = $("#sxnewname"), base = $("#sxnewsrc").value.trim().replace(/\/+$/, "").split("/").pop() || "";
    if (!n.value || n.dataset.auto === n.value) { n.value = n.dataset.auto = base.replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^-+|-+$/g, ""); }
  };
  $("#sxnewgo").onclick = async () => {
    const ok = $("#sxnewok"), go = $("#sxnewgo"), old = $("#sxnewmode").value === "existing";
    const name = $("#sxnewname").value.trim(), url = $("#sxnewurl").value.trim(), source = $("#sxnewsrc").value.trim().replace(/^\/+|\/+$/g, "");
    const account = $("#sxnewacc").value, owner = $("#sxnewowner").value.trim(), move = $("#sxnewmove").checked;
    const me = (SX?.github?.accounts || []).find((x) => x.id === account);
    if (old && !url) { ok.className = "ng"; ok.textContent = "Give the repository's URL"; return $("#sxnewurl").focus(); }
    if (!old && !me) { ok.className = "ng"; ok.textContent = "A new repository needs a GitHub sign-in"; return $("#sxnewacc").focus(); }
    if (!old && !/^[A-Za-z0-9._-]{1,100}$/.test(name)) { ok.className = "ng"; ok.textContent = "Name: letters, digits, . _ -"; return $("#sxnewname").focus(); }
    const where = old ? url : `${owner || me.login}/${name}`;
    const into = $("#sxnewsub").value.trim() ? ` into ${$("#sxnewsub").value.trim().replace(/^\/+|\/+$/g, "")}/` : " at its top";
    const ask = old ? `Link ${where}${source ? ` with ${source} (a clone of it stays where it is; any other folder is copied${into} and pushed${move ? ", then removed" : ", and stays linked: its ⬇ ▾ Push / Pull copy again"})` : ""}?`
      : `Create ${$("#sxnewpriv").checked ? "private" : "PUBLIC"} repository ${where} on GitHub${source ? ` and push ${source}${move ? " (then remove the original folder)" : ""}` : ""}?`;
    if (!confirm(ask)) return;
    err.hidden = true; ok.className = ""; ok.textContent = old ? "Linking…" : "Creating…"; go.disabled = true;
    try {
      const sub = $("#sxnewsub").value.trim().replace(/^\/+|\/+$/g, "");
      const body = old ? { account, url, source, move, sub, message: $("#sxnewmsg").value.trim() }
        : { account, name, owner, private: $("#sxnewpriv").checked, source, move, sub, message: $("#sxnewmsg").value.trim() };
      const r = await api("api/settings/create", body);
      SX = r; drawSx(); refreshInfo().catch(() => {}); refreshTree().catch(() => {});
      ok.textContent = `${r.created ? `Created ${r.created}` : `Linked ${r.linked}`}${r.in_place ? " · where it is (Push / Pull from the app's ▾)" : r.pushed ? ` · pushed ${r.committed} file(s)` : source ? "" : " (put files in, then Push)"}${r.moved ? " · original moved" : ""}`;
      for (const id of ["#sxnewname", "#sxnewsrc", "#sxnewmsg", "#sxnewurl", "#sxnewsub"]) $(id).value = "";
      $("#sxnewmove").checked = false;
    } catch (x) { ok.textContent = ""; fail(x); sxLoad(); }
    finally { go.disabled = false; }
  };
  $("#sxghuse").onclick = () => {
    const opt = $("#sxghrepo").selectedOptions[0]; if (!opt) return;
    $("#sxurl").value = opt.value;
    if (opt.dataset.acc) { sxauth.value = `github:${opt.dataset.acc}`; drawAuth(); }
    $("#sxurl").focus();
  };
  $("#sxurl").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); $("#sxadd").click(); } };
  $("#sxadd").onclick = async () => {
    const url = $("#sxurl").value.trim(), sxok = $("#sxok"); sxok.textContent = ""; sxok.className = ""; err.hidden = true;
    if (!url || !SX) return $("#sxurl").focus();
    const repo = /^(https?:\/\/|git@|ssh:\/\/|git:\/\/)/.test(url) || url.endsWith(".git");
    let entry = url;
    if (repo) {
      const e = { repo: url, branch: $("#sxbranch").value.trim(), path: $("#sxpath").value.trim() };
      if ($("#sxplace").value === "workspace") e.writable = true;
      try {
        if (sxauth.value.startsWith("github:")) e.github = sxauth.value.slice(7);
        if (sxauth.value === "token_file") {   // the token goes to the core's keys/ first; settings.json names it
          const tok = $("#sxtoken").value.trim(); if (!tok) throw new Error("paste the token first");
          const r = await fetch(`api/settings/token?name=${encodeURIComponent(slugOf(url.replace(/\.git$/, "").split(/[/:]/).slice(-2).join("-")))}`, { method: "POST", headers: { "Content-Type": "text/plain", "X-Aether": "1" }, body: tok });
          const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(j.error || r.statusText);
          e.token_file = j.token_saved;
        }
        if (sxauth.value === "token_env") e.token_env = $("#sxenv").value.trim() || "GITHUB_TOKEN";
      } catch (x) { return fail(x); }
      for (const k of Object.keys(e)) if (!e[k]) delete e[k];
      entry = Object.keys(e).length === 1 ? url : e;   // nothing but the URL: kept as a plain string
    }
    await post({ extensions: [...SX.extensions.map((x) => x.entry), entry] }, () => {
      for (const id of ["#sxurl", "#sxbranch", "#sxpath", "#sxtoken"]) $(id).value = "";
      sxok.textContent = repo ? "Added: cloning it now…" : "Added.";
    });
  };
  $("#sxsync").onclick = async () => { err.hidden = true; try { SX = await api("api/settings/sync", {}); drawSx(); again = setTimeout(sxLoad, 800); } catch (x) { fail(x); } };

  // ---- Core & updates (PyPI or pip install git+<repo>) ----
  let CORE = null, coreTimer = null, restartBoot = null, coreBusy = false;
  const KIND = {
    pypi: "PyPI package (pip)",
    git: "Git repository via pip",
    source: "Git clone (local source)",
    editable: "Editable install (pip -e)",
    local: "Local folder install (pip)",
    archive: "Archive URL (pip)",
  };
  const syncPollBadges = async () => {
    try { const p = await api("api/poll"); drawUpdates(p.updates || 0, p.ext_updates ?? (p.updates || 0), p.core_update || null, p.ext_outgoing || 0); } catch {}
  };
  const waitRestart = async (oldBoot) => {
    clearTimeout(coreTimer);
    let sawDown = false;
    for (let i = 0; i < 90; i++) {
      if (!d.open) return;
      await new Promise((r) => setTimeout(r, 700));
      try {
        const st = await api("api/settings/core");
        if ((oldBoot && st.boot && st.boot !== oldBoot) || sawDown) return location.reload();
      } catch {
        sawDown = true;
      }
    }
    $("#coreok").className = "ng";
    $("#coreok").textContent = "Restart timed out — reload the page manually.";
    $("#corechk").disabled = false;
  };
  const drawCore = () => {
    if (!CORE) return;
    const inst = CORE.install || {}, news = CORE.news || {}, upd = CORE.update || {};
    const busyUpd = upd.state === "updating" || upd.state === "restarting" || coreBusy;
    const title = KIND[inst.kind] || inst.kind || "Unknown";
    const meta = [
      `v${inst.version || INFO.version}`,
      inst.branch ? `branch ${inst.branch}` : inst.ref ? `ref ${inst.ref}` : "",
      inst.commit ? `commit ${inst.commit.slice(0, 7)}` : "",
      inst.url || "",
    ].filter(Boolean).join(" · ");
    let statusChip = null;
    if (busyUpd) statusChip = el("span", { class: "sstate wait" }, mui("Sync"), upd.state === "restarting" ? "Restarting…" : "Updating…");
    else if (upd.state === "failed" || news.error) statusChip = el("span", { class: "sstate ng" }, mui("Error"), "Error");
    else if (news.available) statusChip = el("span", { class: "sstate wait" }, mui("Autorenew"), "Update available");
    else if (news.at && inst.can_check) statusChip = el("span", { class: "sstate", title: `Checked ${new Date(news.at * 1000).toLocaleString()}` }, mui("CheckCircle"), "Up to date");   // a git clone is not checked here: no "Up to date" it did not ask
    const newsLine = news.available
      ? (inst.kind === "git"
        ? `${news.behind > 1 ? `${news.behind} new commits` : "New commit"} in repository (${(inst.commit || "").slice(0, 7) || "?"} → ${(news.remote_commit || "").slice(0, 7)})`
        : `New version available: v${news.latest_version} (current v${inst.version || INFO.version})`)
      : (news.at && !news.error && inst.can_check ? `Up to date (checked ${new Date(news.at * 1000).toLocaleTimeString()})` : "");
    const commitLines = (news.commits || []).map((c) => el("small", {}, `${c.sha} ${c.message}`));
    $("#coreinfo").replaceChildren(el("div", { class: "setrow", role: "listitem" },
      mui(inst.kind === "git" ? "AccountTree" : "Autorenew"),
      el("div", { class: "what" },
        el("b", { title: inst.url || title }, title),
        el("small", { title: meta }, meta),
        newsLine ? el("small", { class: news.available ? "news" : null }, newsLine) : null,
        ...commitLines,
        news.error ? el("small", { class: "ng" }, news.error) : null,
        CORE.code_changed ? el("small", { class: "wait say" }, "The code on disk changed after this AetherRSI started (pip install or git pull in a terminal): restart it to run the new code.") : null,
        upd.state === "failed" && upd.message ? el("small", { class: "ng" }, upd.message) : null),
      statusChip));
    const chk = $("#corechk"), btn = $("#coreupd"), okEl = $("#coreok"), logEl = $("#corelog"), hint = $("#corehint");
    chk.hidden = !inst.can_check;
    chk.disabled = busyUpd;
    const rs = $("#corerestart");
    rs.hidden = !CORE.code_changed || !CORE.can_restart;
    rs.disabled = busyUpd;
    rs.className = CORE.code_changed ? "hot" : "";
    rs.title = "Run the code on disk; running agent jobs are kept alive";
    rs.replaceChildren(mui("RestartAlt"), upd.state === "restarting" ? " Restarting…" : " Restart");
    btn.hidden = !inst.updatable;
    btn.disabled = busyUpd;
    btn.className = news.available ? "hot" : "";
    btn.replaceChildren(mui("Download"), busyUpd ? (upd.state === "restarting" ? " Restarting…" : " Updating…")
      : (CORE.can_restart ? " Update & restart" : " Update with pip"));
    if (upd.state === "updating" || upd.state === "restarting") { okEl.className = ""; okEl.textContent = upd.message || ""; }
    else if (upd.state === "restarted") { okEl.className = ""; okEl.textContent = upd.message || "Updated."; }
    else if (upd.state === "failed") { okEl.className = "ng"; okEl.textContent = upd.message || "Update failed."; }
    logEl.hidden = !upd.log;
    if (upd.log) logEl.textContent = upd.log;
    hint.textContent = !inst.can_check ? (inst.reason ? `${inst.reason}.` : "")
      : !inst.pip_available ? "pip is not installed in this Python environment. Upgrade using the tool that installed it (for example: uv tool upgrade aether-rsi or pipx upgrade aether-rsi)."
      : inst.kind === "git" ? "Runs pip install --upgrade --force-reinstall from the installed Git repository and restarts AetherRSI cleanly while keeping running agent jobs alive."
      : "Runs pip install --upgrade aether-rsi and restarts AetherRSI cleanly while keeping running agent jobs alive.";
  };
  const coreLoad = async () => {
    clearTimeout(coreTimer);
    try {
      try { CORE = await api("api/settings/core"); }
      catch (x) {
        if (x.message !== "not found") throw x;   // a process older than its page: pip install / git pull in a terminal while it ran
        ["#corechk", "#coreupd", "#corerestart"].forEach((s) => { $(s).hidden = true; });
        $("#corehint").textContent = "";
        $("#coreinfo").replaceChildren(el("div", { class: "setrow", role: "listitem" }, mui("RestartAlt"),
          el("div", { class: "what" }, el("b", {}, "Restart AetherRSI"),
            el("small", { class: "wait say" }, "This AetherRSI process is older than its page: it was updated on disk (pip install or git pull in a terminal) while it ran. Stop it and start it again to use the new version."))));
        return;
      }
      drawCore();
      const st = CORE.update?.state;
      if (st === "updating") coreTimer = setTimeout(coreLoad, 800);
      else if (st === "restarting") waitRestart(restartBoot || CORE.boot);
    } catch (x) { fail(x); }
  };
  $("#corechk").onclick = async () => {
    err.hidden = true; $("#coreok").className = ""; $("#coreok").textContent = "Checking…";
    $("#corechk").disabled = true;
    try {
      CORE = await api("api/settings/core/check", {});
      drawCore();
      $("#coreok").textContent = CORE.news?.error ? "" : (CORE.news?.available ? "Update available." : "Up to date.");
      await syncPollBadges();
    } catch (x) { $("#coreok").textContent = ""; fail(x); }
    finally { $("#corechk").disabled = false; }
  };
  $("#coreupd").onclick = async () => {
    if (!CORE) return;
    const inst = CORE.install || {};
    const what = inst.kind === "git" ? (inst.url || "the installed Git repository") : (inst.package || "aether-rsi");
    if (!confirm(`Update AetherRSI from\n${what}\nusing pip${CORE.can_restart ? " and restart the core" : ""}?`)) return;
    err.hidden = true; $("#coreok").className = ""; $("#coreok").textContent = "Starting pip update…";
    restartBoot = CORE.boot;
    try {
      CORE = await api("api/settings/core/update", {});
      drawCore();
      if (CORE.update?.state === "updating") coreTimer = setTimeout(coreLoad, 800);
      else if (CORE.update?.state === "restarting") waitRestart(restartBoot);
    } catch (x) { $("#coreok").textContent = ""; fail(x); }
  };
  const coreAct = async (label, call) => {   // Restart: one at a time, the answer in #coreok
    err.hidden = true; $("#coreok").className = ""; $("#coreok").textContent = label;
    coreBusy = true; drawCore();
    restartBoot = CORE.boot;
    try { CORE = await call(); }
    catch (x) { $("#coreok").textContent = ""; fail(x); coreBusy = false; return coreLoad().then(syncPollBadges); }
    coreBusy = false; drawCore(); await syncPollBadges();
    return CORE;
  };
  $("#corerestart").onclick = async () => {
    if (!confirm("Restart AetherRSI to run the code on disk?\nRunning agent jobs are kept alive.")) return;
    const r = await coreAct("Restarting…", () => api("api/settings/core/restart", {}));
    if (r?.update?.state === "restarting") waitRestart(restartBoot);
  };
  d.addEventListener("close", () => { clearTimeout(again); clearTimeout(coreTimer); stopGhFlow(true); }, { once: true });

  d.showModal();
  drawUpdates(UPDATES, EXT_UPDATES, CORE_UPDATE, EXT_OUT);
  showPane(required ? "ws" : pane);
  if (!$("#wsform").hidden && !inp.disabled) { inp.focus(); inp.select(); }
}
function drawTitle() {   // config title, or a hint to set it (the tab then keeps the core's name); the core's name stays faint beside the version
  $("#title").textContent = INFO.title || "Your project name"; document.title = INFO.title || "AetherRSI";
}
function iconizeStatic(root = document.body) {   // index.html's own words: a head emoji → its icon (once, before anything is drawn into it)
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, { acceptNode: (t) => (t.parentElement.closest("textarea, script, style") ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT) }), ts = [];
  while (w.nextNode()) ts.push(w.currentNode);
  for (const t of ts) {
    const v = t.nodeValue, i = v.search(/\S/), parts = i < 0 ? [] : lead(v.slice(i));
    if (parts.length && typeof parts[0] !== "string") t.replaceWith(v.slice(0, i), ...parts);
  }
}
async function start() {
  iconizeStatic();
  INFO = await api("api/info");
  drawTitle();
  $("#ver").textContent = `AetherRSI v${INFO.version}`;
  $("#ver").title = `AetherRSI ${INFO.version} · protocol ${INFO.protocol} · ${INFO.locked ? "core locked" : "core unlocked"} (${INFO.lock_reason}) · click: the public repository on GitHub`;   // the lock is one hover away
  $("#verup").onclick = () => wsDialog(false, "core");
  $("#fws").title = `Settings: the workspace folder (${INFO.workspace_fixed ? `${INFO.workspace_path}, given at start with --workspace` : `now ${INFO.workspace_path || "not set"}`}), model access, extensions, agents, previews`;
  $("#fws").onclick = () => wsDialog(false, LS.aetherSetPane || "ws");
  if (!INFO.workspace) return wsDialog(true);   // nothing else works without a folder (the API answers 409)
  drawWarn();
  $("#phead").insertBefore($("#fbar"), $("#pctrls") || $("#panel-full"));
  panelControls(); splitControls(); composerEvents(); tasksEvents(); filesEvents();
  const deep = openDeepArg();   // DeepLink: #open=<file, dir, or app#hash> opens it in 📂 Files (and forwards #hash to the app)
  if (deep) { CUR = { kind: "deep", path: deep.path, hash: deep.hash }; LS.aetherCur = JSON.stringify(CUR); if (LS.aetherPane === "closed") setPane("open"); }
  window.addEventListener("hashchange", async () => {
    const d = openDeepArg(), id = hashArg("task"), m = hashArg("msg");
    if (d && (CUR?.path !== d.path || (d.hash && CUR?.hash !== d.hash))) { if (LS.aetherPane === "closed") setPane("open"); await linkOpen(d.path, d.hash, true).catch(() => {}); }
    if (id !== ((DEST && DEST.id) || "")) await linked(id);
    prefill(m);
  });
  setTab(); drawTasks();
  const msg = hashArg("msg");   // read before linked(): setDest() rewrites the hash
  const p0 = api("api/poll").catch(() => null);
  await linked(hashArg("task")); prefill(msg);
  const s0 = await p0;
  if (s0 && typeof s0.rev === "number" && REV < 0) REV = s0.rev;
  setInterval(poll, POLL);
}
function decodeHashVal(s) {
  return s.replace(/%[0-7][0-9A-F]|%[CD][0-9A-F]%[89AB][0-9A-F]|%E[0-9A-F](?:%[89AB][0-9A-F]){2}|%F[0-7](?:%[89AB][0-9A-F]){3}/gi, (c) => { try { return decodeURIComponent(c); } catch { return c; } });   // one UTF-8 character at a time: a broken one stays, the ones around it still decode
}
function openDeepArg() {
  const h = location.hash, m = h.match(/[#&]open=/); if (!m) return null;
  let rest = h.slice(m.index + m[0].length);
  const msgM = rest.match(/&msg=/); if (msgM) rest = rest.slice(0, msgM.index);
  const i = rest.indexOf("#");
  if (i >= 0) return { path: decodeHashVal(rest.slice(0, i)), hash: rest.slice(i + 1) };
  const amp = rest.indexOf("&");
  return { path: decodeHashVal(amp >= 0 ? rest.slice(0, amp) : rest), hash: "" };
}
function hashArg(k) {   // msg= is the last one and takes the rest, so an LLM writing the link only has to escape newline, space, % and ( ): a raw & # or kana stays as it is, a stray % is kept
  const om = location.hash.match(/[#&]open=[^&]*/), si = om ? om[0].indexOf("#", 1) : -1;
  const h = si >= 0 ? location.hash.slice(0, om.index + si) : location.hash;
  const m = h.match(new RegExp(`[#&]${k}=`)); if (!m) return "";
  const rest = h.slice(m.index + m[0].length), raw = k === "msg" ? rest : rest.split("&")[0];
  return decodeHashVal(raw);
}
function prefill(text) {   // DeepLink: #msg=<text> lands in ③ unsent; a draft already there is kept above it. The URL drops it so a reload does not add it again
  if (/[#&]msg=/.test(location.hash)) history.replaceState(null, "", DEST ? `#task=${encodeURIComponent(DEST.id)}` : location.pathname + location.search);
  if (!text) return;
  const ta = $("#say"), v = ta.value.trimEnd();
  ta.value = LS.aetherDraft = v && v !== text ? `${v}\n${text}` : text;
  growSay(); focusSay(); ta.selectionStart = ta.selectionEnd = ta.value.length;
}
async function linked(id) {   // DeepLink: #task=<id>
  const t = id ? (await api("api/tasks?all=1")).find((x) => x.id === id) : null;
  setDest(t); await sync(true, true);
  if (id && !t) bubble("bot", muiText("{Warning} The linked task was not found (deleted, or a wrong id). Showing {Explore} All."));
}
// A phone's keyboard: iOS keeps 100vh at the full height and slides the page up under it, header and all ―― fit the page to what is left and bring its top back.
// A pinch zoom shrinks the visual viewport too; that is the person looking closer, not less room, so it is left alone
function fitViewport() {
  const vv = window.visualViewport;
  if (!vv || vv.scale > 1.01 || COMPOSING) return;   // mid-composition the candidate bar resizes the keyboard: fitted at compositionend instead
  document.documentElement.style.setProperty("--vvh", `${Math.round(vv.height)}px`);
  if (vv.offsetTop > 0 || window.scrollY > 0) window.scrollTo(0, 0);
}
window.visualViewport?.addEventListener("resize", fitViewport);
window.visualViewport?.addEventListener("scroll", fitViewport);
fitViewport();
start().catch((e) => bubble("bot", `❌ Could not load: ${e.message}`));
