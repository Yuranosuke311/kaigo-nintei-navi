// 要介護認定 申請準備ナビ（デモ）のフロント。
// 状態（聞き取りの途中経過）はブラウザが持ち、毎回サーバーに送る。
// 公開デモ（静的サイト）では window.localApi（web/local_api.js）がサーバーの代わりをする。

const $ = (sel) => document.querySelector(sel);

// 根拠の種類ごとの表示名と Material Symbols のアイコン
const SOURCE = {
  utterance: { label: "発話", icon: "record_voice_over" },
  photo: { label: "写真", icon: "photo_camera" },
  choice: { label: "選択", icon: "touch_app" },
  rule: { label: "ルール", icon: "rule" },
};

let state = null;
let next = null;
let done = false;
let lastPlan = null;
let prevFilled = new Set();
let busy = false;
let mode = "mock";

/** 要素を作る。文字は textContent で入れる（HTML として解釈しない）。 */
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "text") node.textContent = v;
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

/** Material Symbols のアイコン。 */
function icon(name, extraClass = "") {
  return el("span", { class: `material-symbols-outlined ${extraClass}`.trim(), "aria-hidden": "true", text: name });
}

/** 根拠の表示（.md-evidence）。 */
function evidence(iconName, text) {
  return el("div", { class: "md-evidence" }, icon(iconName), el("span", { text }));
}

/** 状態を示す小さなラベル（.md-tag）。 */
function tag(text, iconName, variant = "") {
  return el("span", { class: `md-tag ${variant ? `md-tag--${variant}` : ""}`.trim() }, icon(iconName), text);
}

async function api(path, body, isForm = false) {
  const opts = { method: "POST" };
  if (isForm) opts.body = body;
  else {
    opts.headers = { "Content-Type": "application/json" };
    opts.body = JSON.stringify(body ?? {});
  }
  const res = window.localApi ? await window.localApi(path, opts.body) : await fetch(path, opts);
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail ?? detail; } catch { /* 本文が JSON でないとき */ }
    throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return res;
}

let snackTimer = null;
function snackbar(text) {
  const bar = $("#snackbar");
  bar.textContent = text;
  bar.hidden = false;
  clearTimeout(snackTimer);
  snackTimer = setTimeout(() => { bar.hidden = true; }, 3000);
}

function scrollChat() {
  const chat = $("#chat");
  chat.scrollTop = chat.scrollHeight;
}

function addMsg(role, text, extraClass = "") {
  const node = el("div", { class: `msg ${role} ${extraClass}`.trim() });
  if (extraClass === "guard") node.append(icon("info"), el("span", { text }));
  else node.textContent = text;
  $("#chat").append(node);
  scrollChat();
}

function addExtracted(items) {
  if (!items?.length) return;
  $("#chat").append(
    el("div", { class: "extracted" },
      el("div", { class: "extracted-title md-label-large" }, icon("playlist_add_check"), `下書きに${items.length}件の項目を入れました`),
      el("ul", { class: "md-list" }, items.map((i) =>
        el("li", { class: "md-list-item compact-item" },
          el("div", { class: "md-list-item__body" },
            el("div", { class: "md-list-item__headline", text: `${i.label}：${i.value}` }),
            i.quote ? evidence("format_quote", `「${i.quote}」`) : null))))));
  scrollChat();
}

/** サーバーの応答（チャット・反映・スキップ）を画面に反映する。 */
async function handleNavi(resp) {
  state = resp.state;
  next = resp.next;
  done = resp.done;
  for (const r of resp.replies) addMsg("ai", r, resp.guarded ? "guard" : "");
  addExtracted(resp.extracted);
  if (next) addMsg("ai", next.question, "question");
  renderControls();
  await refreshDraft();
}

function setBusy(on) {
  busy = on;
  $("#busy").hidden = !on;
  document.querySelectorAll("#controls button, #controls textarea").forEach((b) => { b.disabled = on; });
}

async function sendMessage(text) {
  const message = text.trim();
  if (!message || busy) return;
  addMsg("user", message);
  setBusy(true);
  try {
    const res = await api("/api/chat", { state, message });
    await handleNavi(await res.json());
  } catch (e) {
    addMsg("ai", `エラー：${e.message}`, "guard");
    setBusy(false);
  }
}

async function skip() {
  if (busy) return;
  addMsg("user", "あとで確認する");
  setBusy(true);
  try {
    await handleNavi(await (await api("/api/skip", { state })).json());
  } catch (e) {
    addMsg("ai", `エラー：${e.message}`, "guard");
    setBusy(false);
  }
}

async function sendPhoto({ file = null, sampleId = "" }) {
  if (busy) return;
  const form = new FormData();
  form.append("slot", next.slot);
  form.append("sample_id", sampleId);
  if (file) form.append("file", file);
  const localUrl = file ? URL.createObjectURL(file) : "";
  const thumbUrl = localUrl || `/samples/images/${sampleId}.png`;
  $("#chat").append(el("div", { class: "msg user" }, el("img", { src: thumbUrl, alt: "送った写真" })));
  scrollChat();
  setBusy(true);
  try {
    const ocr = await (await api("/api/ocr", form, true)).json();
    showOcrCard(ocr, ocr.image_url || thumbUrl);
  } catch (e) {
    addMsg("ai", `エラー：${e.message}`, "guard");
  }
  setBusy(false);
}

/** 写真の読み取り結果を出し、人が確認してから反映する。 */
function showOcrCard(ocr, imgUrl) {
  if (!ocr.items.length) {
    addMsg("ai", ocr.note || "写真から読み取れる項目がありませんでした。", "guard");
    addMsg("ai", "架空のサンプル画像を使うか、「あとで確認する」を押してください。");
    return;
  }
  const checks = [];
  const card = el("section", { class: "md-card md-card--outlined ocr" },
    el("div", { class: "md-card__header" },
      icon("document_scanner"),
      el("div", {},
        el("h3", { class: "md-card__title", text: `${ocr.photo_label}から${ocr.items.length}件を読み取りました` }),
        el("p", {
          class: "md-card__subtitle",
          text: mode === "live"
            ? "Gemini が読み取った内容です。合っている項目だけ選んで反映してください。"
            : "デモでは、架空のサンプル画像の読み取り結果を出しています。合っている項目だけ選んで反映してください。",
        }))),
    el("div", { class: "ocr-body" },
      el("img", { src: imgUrl, alt: ocr.photo_label }),
      el("ul", { class: "md-list" }, ocr.items.map((item) => {
        const cb = el("input", { type: "checkbox", checked: true, "aria-label": `${item.label}を反映する` });
        checks.push([cb, item]);
        return el("li", { class: "md-list-item compact-item" },
          cb,
          el("div", { class: "md-list-item__body" },
            el("div", { class: "md-list-item__headline", text: `${item.label}：${item.value}` }),
            evidence("image", `写真の文字「${item.quote}」`)));
      }))),
    ocr.note ? el("p", { class: "ocr-note md-body-medium" }, icon("info"), ocr.note) : null);
  const actions = el("div", { class: "md-card__actions" });
  const lock = () => {
    actions.querySelectorAll("button").forEach((b) => { b.disabled = true; });
    checks.forEach(([cb]) => { cb.disabled = true; });
  };
  const retryBtn = el("button", {
    class: "md-btn md-btn--text md-state", type: "button", text: "反映しない",
    onclick: () => {
      lock();
      addMsg("ai", "反映しませんでした。もう一度写真を送るか、「あとで確認する」を押してください。");
    },
  });
  const applyBtn = el("button", {
    class: "md-btn md-btn--tonal md-state", type: "button",
    onclick: async () => {
      const items = checks.filter(([cb]) => cb.checked).map(([, i]) => ({ key: i.key, value: i.value, quote: i.quote }));
      lock();
      setBusy(true);
      try {
        await handleNavi(await (await api("/api/apply", { state, items, photo_label: ocr.photo_label })).json());
      } catch (e) {
        addMsg("ai", `エラー：${e.message}`, "guard");
        setBusy(false);
      }
    },
  }, icon("check"), "選んだ項目を反映する");
  actions.append(retryBtn, applyBtn);
  card.append(actions);
  $("#chat").append(card);
  scrollChat();
}

/** 音声入力（ブラウザの機能。対応していなければボタンを出さない）。 */
function micButton(textarea) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) return null;
  const btn = el("button", {
    class: "md-icon-btn md-icon-btn--tonal md-state mic-btn", type: "button", title: "話して入力", "aria-label": "話して入力",
  }, icon("mic"));
  let rec = null;
  btn.addEventListener("click", () => {
    if (rec) { rec.stop(); return; }
    rec = new SR();
    rec.lang = "ja-JP";
    rec.interimResults = true;
    const base = textarea.value;
    rec.onresult = (ev) => {
      textarea.value = base + Array.from(ev.results).map((r) => r[0].transcript).join("");
    };
    const stop = () => { btn.classList.remove("is-listening"); btn.setAttribute("aria-pressed", "false"); rec = null; };
    rec.onend = stop;
    rec.onerror = stop;
    btn.classList.add("is-listening");
    btn.setAttribute("aria-pressed", "true");
    rec.start();
  });
  return btn;
}

function renderControls() {
  const box = $("#controls");
  box.replaceChildren();
  busy = false;
  $("#busy").hidden = true;
  if (done || !next) {
    box.append(el("p", { class: "md-body-medium md-on-surface-variant", text: "聞き取りは終わりです。「申請書の下書きと次にやることを作る」ボタンを押してください。" }));
    return;
  }
  const sub = el("div", { class: "md-row" });

  if (next.kind === "choice") {
    box.append(el("div", { class: "md-row", role: "group", "aria-label": "選択肢" },
      next.choices.map((c) => el("button", {
        class: "md-chip md-state", type: "button", "aria-pressed": "false", onclick: () => sendMessage(c),
      }, c))));
  }
  if (next.kind === "photo") {
    const file = el("input", {
      type: "file", accept: "image/*", capture: "environment", hidden: true,
      onchange: (ev) => { if (ev.target.files[0]) sendPhoto({ file: ev.target.files[0] }); },
    });
    box.append(file, el("div", { class: "md-card md-card--outlined photo-input" },
      el("div", { class: "md-card__header" },
        icon("photo_camera"),
        el("div", {},
          el("h3", { class: "md-card__title", text: "書類の写真を追加" }),
          el("p", { class: "md-card__subtitle", text: "文字が読めるように、明るい場所で真上から撮ってください" }))),
      el("div", { class: "md-card__actions" },
        next.sample_id
          ? el("button", { class: "md-btn md-btn--outlined md-state", type: "button", onclick: () => sendPhoto({ sampleId: next.sample_id }) },
            icon("image"), "架空のサンプル画像を使う")
          : null,
        el("button", { class: "md-btn md-btn--tonal md-state", type: "button", onclick: () => file.click() },
          icon("add_a_photo"), "写真を撮る・選ぶ"))));
  }
  if (next.kind === "text") {
    const ta = el("textarea", { class: "md-field__input", placeholder: "話すか、文字で入力してください", rows: 2, "aria-label": "回答" });
    ta.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) {
        ev.preventDefault();
        sendMessage(ta.value);
      }
    });
    box.append(el("div", { class: "input-row" },
      micButton(ta),
      el("label", { class: "md-field" }, ta),
      el("button", {
        class: "md-icon-btn md-icon-btn--filled md-state", type: "button", "aria-label": "送る", title: "送る",
        onclick: () => sendMessage(ta.value),
      }, icon("send"))));
    if (next.example) {
      sub.append(el("button", {
        class: "md-chip md-state", type: "button",
        onclick: () => { ta.value = next.example; ta.focus(); },
      }, icon("edit_note"), "例文を入れる"));
    }
    ta.focus();
  }
  sub.append(el("button", { class: "md-btn md-btn--text md-state", type: "button", onclick: skip }, icon("schedule"), "あとで確認する"));
  box.append(sub);
}

/** 右側の下書き（途中経過）を更新する。 */
async function refreshDraft() {
  lastPlan = await (await api("/api/plan", state)).json();
  const box = $("#live-draft");
  box.replaceChildren();
  let total = 0;
  let filled = 0;
  const nowFilled = new Set();
  for (const sec of lastPlan.sections) {
    const rows = sec.rows.map((r) => {
      total += 1;
      if (r.status !== "missing") filled += 1;
      if (r.status === "filled") nowFilled.add(r.key);
      const fresh = r.status === "filled" && prevFilled.size + nowFilled.size > 0 && !prevFilled.has(r.key);
      const value = r.status === "missing"
        ? el("span", { class: "value" }, sourceTag(r))
        : el("span", { class: "value" }, sourceTag(r), el("span", { text: r.value }));
      return el("div", { class: `live-row${fresh ? " fresh" : ""}` }, el("span", { class: "label", text: r.label }), value);
    });
    box.append(el("div", { class: "live-section" }, el("h3", { text: sec.title }), rows));
  }
  prevFilled = nowFilled;
  $("#progress").textContent = `${filled} / ${total} 項目`;
  $("#progress-fill").style.width = `${Math.round((filled / total) * 100)}%`;
  $("#plan-btn").disabled = !done && filled < total * 0.6;
}

/** 項目の状態・根拠の種類を示すラベル。色だけでなくアイコンと文言で伝える。 */
function sourceTag(row) {
  if (row.status === "counter") return tag("窓口", "storefront");
  if (row.status === "missing") return tag("未確認", "help", "tertiary");
  const s = SOURCE[row.source?.type ?? "rule"] ?? SOURCE.rule;
  return tag(s.label, s.icon, row.source?.type === "rule" ? "" : "primary");
}

function sourceText(row) {
  if (row.source) return `${row.source.ref}${row.source.quote ? `「${row.source.quote}」` : ""}`;
  return row.hint ? `確かめる場所：${row.hint}` : "";
}

/** 下書き・次にやること・予定を出す。 */
function renderResult(plan) {
  const draft = $("#draft-full");
  draft.replaceChildren();
  for (const sec of plan.sections) {
    const items = [];
    sec.rows.forEach((r, i) => {
      if (i > 0) items.push(el("hr", { class: "md-divider" }));
      const locked = r.status === "counter" || r.status === "not_required";
      const confirm = el("button", {
        class: "md-icon-btn md-state confirm-btn", type: "button", "aria-pressed": "false",
        "aria-label": `${r.label}を確認済みにする`, title: "確認済みにする",
      }, icon("check_circle"));
      confirm.addEventListener("click", () => {
        const on = confirm.getAttribute("aria-pressed") !== "true";
        confirm.setAttribute("aria-pressed", String(on));
        confirm.setAttribute("aria-label", `${r.label}を${on ? "未確認に戻す" : "確認済みにする"}`);
      });
      const srcIcon = r.source ? (SOURCE[r.source.type]?.icon ?? "rule") : "search";
      const note = sourceText(r);
      items.push(el("li", { class: "md-list-item draft-item" },
        el("div", { class: "md-list-item__body" },
          el("div", { class: "field-head" },
            el("span", { class: "md-label-large", text: r.label }),
            sourceTag(r)),
          el("input", {
            class: "md-field__input", type: "text", value: r.value, "aria-label": r.label,
            placeholder: r.status === "missing" ? "未確認" : "", disabled: locked,
          }),
          note ? evidence(srcIcon, note) : null),
        confirm));
    });
    draft.append(el("section", { class: "draft-section" },
      el("h3", { text: sec.title }),
      el("ul", { class: "md-list" }, items)));
  }

  const steps = $("#steps");
  steps.replaceChildren();
  plan.steps.forEach((s, i) => {
    if (i > 0) steps.append(el("hr", { class: "md-divider" }));
    const li = el("li", { class: "md-list-item md-list-item--two-line step-item" });
    const doneBtn = el("button", {
      class: "md-icon-btn md-state", type: "button", "aria-pressed": "false", "aria-label": `「${s.title}」を済みにする`, title: "済みにする",
    }, icon("check_box_outline_blank"));
    doneBtn.addEventListener("click", () => {
      const on = doneBtn.getAttribute("aria-pressed") !== "true";
      doneBtn.setAttribute("aria-pressed", String(on));
      doneBtn.firstChild.textContent = on ? "check_box" : "check_box_outline_blank";
      li.classList.toggle("is-done", on);
    });
    li.append(doneBtn, el("div", { class: "md-list-item__body" },
      el("div", { class: "md-list-item__headline", text: `${i + 1}. ${s.title}` }),
      el("div", { class: "md-row" }, tag(s.due, "schedule", "tertiary"), el("span", { class: "md-body-small md-on-surface-variant", text: `誰が：${s.who}` })),
      el("div", { class: "md-list-item__supporting", text: s.why }),
      s.items.length ? el("ul", {}, s.items.map((t) => el("li", { text: t }))) : null,
      s.event ? el("a", { class: "md-btn md-btn--text md-state", href: s.event.gcal_url, target: "_blank", rel: "noopener" },
        icon("calendar_add_on"), "Google カレンダーに追加") : null));
    steps.append(li);
  });

  const list = $("#events");
  list.replaceChildren();
  plan.events.forEach((ev, i) => {
    if (i > 0) list.append(el("hr", { class: "md-divider" }));
    const time = ev.start_time ? `${ev.start_time}〜${ev.end_time}` : "終日";
    list.append(el("li", { class: "md-list-item md-list-item--two-line" },
      icon(ev.tentative ? "event_upcoming" : "event", "md-list-item__leading"),
      el("div", { class: "md-list-item__body" },
        el("div", { class: "md-list-item__headline", text: ev.title }),
        el("div", { class: "md-list-item__supporting", text: `${ev.date}　${time}` })),
      el("a", {
        class: "md-icon-btn md-state", href: ev.gcal_url, target: "_blank", rel: "noopener",
        "aria-label": `「${ev.title}」を Google カレンダーに追加`, title: "Google カレンダーに追加",
      }, icon("calendar_add_on"))));
  });
  $("#events-json").textContent = JSON.stringify(
    plan.events.map(({ gcal_url: _u, ...rest }) => rest), null, 2);

  const result = $("#result");
  result.hidden = false;
  result.scrollIntoView({ behavior: "smooth", block: "start" });
}

async function downloadIcs() {
  if (!lastPlan) return;
  const res = await api("/api/ics", { events: lastPlan.events });
  const blob = await res.blob();
  const a = el("a", { href: URL.createObjectURL(blob), download: "kaigo-nintei-plan.ics" });
  document.body.append(a);
  a.click();
  a.remove();
  snackbar(`${lastPlan.events.length}件の予定を .ics で保存しました`);
}

async function init() {
  const loading = window.localApi
    ? el("div", { class: "msg ai" }, icon("hourglass_top"), " 準備しています（初めて開いたときは数秒かかります）…")
    : null;
  if (loading) {
    $("#chat").append(loading);
    $("#demo-local").hidden = false;
  }
  try {
    const cfgRes = window.localApi ? await window.localApi("/api/config") : await fetch("/api/config");
    const cfg = await cfgRes.json();
    mode = cfg.mode;
    $("#mode-tag").replaceChildren(cfg.mode === "live"
      ? tag(`Gemini：${cfg.model}`, "cloud", "primary")
      : tag("デモ：ルールで読み取り", "science"));
  } catch { /* 表示が出なくても使える */ }
  loading?.remove();
  $("#about-btn").addEventListener("click", () => $("#about").showModal());
  window.addEventListener("scroll", () => $("#app-bar").classList.toggle("is-scrolled", window.scrollY > 0));
  $("#plan-btn").addEventListener("click", async () => {
    await refreshDraft();
    renderResult(lastPlan);
  });
  $("#print-btn").addEventListener("click", () => window.print());
  $("#ics-btn").addEventListener("click", downloadIcs);
  await handleNavi(await (await api("/api/start", {})).json());
}

init();
