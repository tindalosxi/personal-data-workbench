/* 文档工厂 Agent — 前端逻辑（无框架、无构建；通用层见 js/base.js） */
const state = { sessionId: localStorage.getItem("df.session") || "", online: false, busy: false, pending: [], queue: [], showArchived: false, skills: [], favPicks: [] };


const IMG_EXT = /\.(png|jpe?g|gif|webp|bmp)(\?.*)?$/i;

function imgSrc(src) {
  const s = String(src || "").trim();
  if (/^(https?:|data:|blob:)/i.test(s)) return s;
  if (s.startsWith("/api/file")) return s;
  // 项目内相对路径 → 走后端的文件接口
  return "/api/file?path=" + encodeURIComponent(s.replace(/^[Dd]:[\\/]/, ""));
}

function imgTag(src, alt = "") {
  return `<img class="md-img" src="${imgSrc(src)}" alt="${alt}" loading="lazy" data-zoom="1">`;
}

function inline(s) {
  return s
    .replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, (_, alt, src) => imgTag(src, alt))
    .replace(/`([^`\s]+\.(?:png|jpe?g|gif|webp|bmp))`/gi, (_, p) => imgTag(p))
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\[([^\]]+)\]\((https?:[^)]+)\)/g, '<a href="$2" target="_blank" rel="noreferrer">$1</a>');
}
function renderMd(raw) {
  const lines = esc(raw).split("\n");
  const out = [];
  let i = 0, inCode = false, code = [], listType = null, table = null;

  const flushList = () => { if (listType) { out.push(`</${listType}>`); listType = null; } };
  const flushTable = () => {
    if (!table) return;
    const [head, ...rows] = table;
    out.push("<table><thead><tr>" + head.map(c => `<th>${inline(c)}</th>`).join("") + "</tr></thead><tbody>");
    rows.forEach(r => { out.push("<tr>" + r.map(c => `<td>${inline(c)}</td>`).join("") + "</tr>"); });
    out.push("</tbody></table>");
    table = null;
  };

  for (; i < lines.length; i++) {
    const line = lines[i];

    if (line.trim().startsWith("```")) {
      flushList(); flushTable();
      if (!inCode) { inCode = true; code = []; }
      else { out.push(`<pre><code>${code.join("\n")}</code></pre>`); inCode = false; }
      continue;
    }
    if (inCode) { code.push(line); continue; }

    // 表格
    if (/^\s*\|.*\|\s*$/.test(line)) {
      flushList();
      const cells = line.trim().replace(/^\||\|$/g, "").split("|").map(c => c.trim());
      if (cells.every(c => /^:?-{2,}:?$/.test(c))) { continue; }
      (table = table || []).push(cells);
      continue;
    } else flushTable();

    const h = line.match(/^(#{1,4})\s+(.*)$/);
    if (h) { flushList(); out.push(`<h3>${inline(h[2])}</h3>`); continue; }

    const ul = line.match(/^\s*[-*]\s+(.*)$/);
    const ol = line.match(/^\s*\d+[.)]\s+(.*)$/);
    if (ul || ol) {
      const want = ul ? "ul" : "ol";
      if (listType !== want) { flushList(); out.push(`<${want}>`); listType = want; }
      out.push(`<li>${inline((ul || ol)[1])}</li>`);
      continue;
    }
    flushList();

    if (!line.trim()) { continue; }
    out.push(`<p>${inline(line)}</p>`);
  }
  flushList(); flushTable();
  if (inCode) out.push(`<pre><code>${code.join("\n")}</code></pre>`);
  return out.join("");
}

/* ---------------- 消息渲染 ---------------- */
function startAssistantRow() {
  const row = document.createElement("div");
  row.className = "row assistant";
  row.innerHTML = `<div class="body">
      <div class="tools" hidden>
        <button class="tools-toggle" type="button" aria-expanded="false">
          <span class="tt-text">正在调用工具…</span><span class="tt-chev" aria-hidden="true"></span>
        </button>
        <div class="tools-body"></div>
      </div>
      <div class="md"><span class="typing"><i></i><i></i><i></i></span></div>
      <div class="msg-meta">
        <span class="msg-time"></span>
        <div class="msg-actions"><button class="regen" title="重新生成这条回答">重新生成</button><button class="fork" title="从这条回答开一个新会话">分支</button><button class="quote" title="把这条回答引用到输入框">引用</button><button class="copy" title="复制这条回答">复制</button></div>
      </div></div>`;
  $("#messages").appendChild(row);
  scrollBottom(true);
  return row;
}

function fmtTime(ts) {
  if (!ts) return "";
  const d = new Date(ts * 1000);
  const p = (n) => String(n).padStart(2, "0");
  return `${p(d.getHours())}:${p(d.getMinutes())}`;
}

function setAssistantText(row, text, ts) {
  const md = row.querySelector(".md");
  md.innerHTML = renderMd(text);
  addCodeCopyButtons(md);
  const t = row.querySelector(".msg-meta .msg-time");
  if (t && ts) t.textContent = fmtTime(ts);
  scrollBottom();
}

function addCodeCopyButtons(container) {
  container.querySelectorAll("pre").forEach((pre) => {
    if (pre.querySelector(".code-copy")) return;
    const b = document.createElement("button");
    b.className = "code-copy";
    b.textContent = "复制";
    b.onclick = async (e) => {
      e.stopPropagation();
      const code = pre.querySelector("code");
      try {
        await navigator.clipboard.writeText(code ? code.innerText : pre.innerText);
        b.textContent = "已复制";
      } catch {
        b.textContent = "失败";
      }
      setTimeout(() => (b.textContent = "复制"), 1200);
    };
    pre.appendChild(b);
  });
}

const TOOL_LABELS = {
  list_templates: "列出模板",
  template_fields: "查看字段",
  generate_document: "生成文档",
  search_knowledge: "检索知识库",
  ingest_inbox: "知识入库",
  list_outputs: "列出产出物",
  make_document_from_rules: "按规则生成",
  set_profile: "写入档案",
};

function applyToolDetail() {
  const mode = localStorage.getItem("df.tools") || "standard";
  document.querySelectorAll(".tool").forEach((d) => {
    const st = d.querySelector(".st");
    if (st) st.hidden = mode === "compact";
    if (mode === "full") d.open = true;
  });
}

function showToolPending(row, name) {
  const wrap = row.querySelector(".tools");
  if (!wrap) return;
  wrap.hidden = false;
  wrap.classList.add("open");
  const toggle = wrap.querySelector(".tools-toggle");
  if (toggle) {
    toggle.setAttribute("aria-expanded", "true");
    const t = toggle.querySelector(".tt-text");
    if (t && !t.dataset.running) { t.dataset.running = "1"; t.textContent = "正在调用工具…"; }
  }
  const body = wrap.querySelector(".tools-body");
  const label = TOOL_LABELS[name] || name;
  let el = body.querySelector(".tool.pending");
  if (!el) {
    el = document.createElement("div");
    el.className = "tool pending";
    body.appendChild(el);
  }
  el.innerHTML = `<span class="nm">${label}</span><span class="st">运行中…</span>`;
}

/* ---------------- 产出文件卡片 ---------------- */
const FILE_RE = /(?:[A-Za-z]:[\\/]|data[\\/]outputs[\\/])[^\s`"'<>|]*?\.(?:docx|xlsx|pptx|pdf)/gi;

function extractFiles(text) {
  const out = [];
  const seen = new Set();
  for (const m of String(text || "").matchAll(FILE_RE)) {
    let p = m[0];
    if (/^[A-Za-z]:/.test(p)) {
      const idx = p.toLowerCase().indexOf("\\data\\outputs");
      if (idx >= 0) p = "data" + p.slice(idx + 5).replace(/\\/g, "/");
      else continue;
    } else {
      p = p.replace(/\\/g, "/");
    }
    if (seen.has(p)) continue;
    seen.add(p);
    out.push({ path: p, name: p.split("/").pop() });
  }
  return out;
}

function kindOf(name) {
  const ext = (name.split(".").pop() || "").toLowerCase();
  return { docx: "Word", xlsx: "Excel", pptx: "PPT", pdf: "PDF" }[ext] || "文件";
}

function ensureFileCard(row) {
  let card = row.querySelector(".file-card");
  if (card) return card;
  card = document.createElement("div");
  card.className = "file-card";
  card.innerHTML = `<div class="fc-head">
      <span class="fc-ico">
        <svg viewBox="0 0 16 16" aria-hidden="true" width="13" height="13">
          <path d="M4 2.4h4.6L12 5.6v8H4z" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/>
          <path d="M8.6 2.6v3.2h3" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/>
        </svg>
      </span>
      <span class="fc-title">已生成 0 个文件</span>
    </div><div class="fc-list"></div>`;
  const md = row.querySelector(".md");
  row.querySelector(".body").insertBefore(card, md);
  return card;
}

function collectFiles(row, resultText) {
  const files = extractFiles(resultText);
  if (!files.length) return;
  const card = ensureFileCard(row);
  const list = card.querySelector(".fc-list");
  let added = 0;
  for (const f of files) {
    if (list.querySelector(`[data-path="${CSS.escape(f.path)}"]`)) continue;
    const item = document.createElement("div");
    item.className = "fc-row";
    item.dataset.path = f.path;
    item.innerHTML = `<span class="fc-kind">${kindOf(f.name)}</span>
      <span class="fc-name" title="${esc(f.path)}">${esc(f.name)}</span>
      <span class="fc-path">${esc(f.path.replace(/^data\/outputs\//, ""))}</span>
      <button class="fc-btn fc-open">打开</button>
      <button class="fc-btn fc-preview">预览</button>
      <button class="fc-btn fc-reveal" title="在资源管理器里显示">文件夹</button>`;
    const openIt = () => {
      const api = window.desktop && window.desktop.open;
      if (api) api(f.path);
      else window.open("/api/file?path=" + encodeURIComponent(f.path), "_blank");
    };
    item.querySelector(".fc-open").onclick = openIt;
    item.querySelector(".fc-name").onclick = openIt;
    item.querySelector(".fc-preview").onclick = () =>
      previewFile({ name: f.name, size: 0, path: f.path });
    item.querySelector(".fc-reveal").onclick = () => {
      const api = window.desktop && window.desktop.reveal;
      if (api) api(f.path);
      else navigator.clipboard.writeText(f.path).then(() => setComposerHint("路径已复制：" + f.path));
    };
    list.appendChild(item);
    added += 1;
  }
  if (added) {
    const count = list.children.length;
    card.querySelector(".fc-title").textContent = `已生成 ${count} 个文件`;
    card.classList.toggle("multi", count > 3);
  }
}

function appendTool(row, name, args, result, ms) {
  const wrap = row.querySelector(".tools");
  if (!wrap) return;
  wrap.hidden = false;
  const tools = wrap.querySelector(".tools-body");
  const pending = tools.querySelector(".tool.pending");
  if (pending) pending.remove();
  const short = (() => {
    try {
      const s = JSON.stringify(args || {});
      if (!s || s === "{}") return "";
      return s.length > 60 ? s.slice(0, 57) + "…" : s;
    } catch { return ""; }
  })();
  const d = document.createElement("details");
  d.className = "tool";
  const rc = (String(result || "").match(/退出码\s*(\d+)/) || [])[1];
  const status = rc === undefined ? "" : (rc === "0" ? "成功" : `退出码 ${rc}`);
  const label = TOOL_LABELS[name] || name;
  const took = typeof ms === "number" ? ` · ${(ms / 1000).toFixed(1)}s` : "";
  d.innerHTML = `<summary><span class="nm">${label}${took}</span>
      <span class="st">${short}</span></summary>
      <div class="cnt"><pre>${esc(result || "")}</pre></div>`;
  tools.appendChild(d);
  applyToolDetail();
  if (result) collectFiles(row, result);
  if (status) {
    const tag = document.createElement("span");
    tag.className = "st";
    tag.textContent = status;
    d.querySelector("summary").appendChild(tag);
  }
  scrollBottom();
}

function fileChips(files) {
  return (files || []).map((f) => `<span class="file-chip" title="${esc(f.name || "")}">
      <svg viewBox="0 0 16 16" aria-hidden="true" width="13" height="13">
        <path d="M4 2.4h4.6L12 5.6v8H4z" fill="none" stroke="currentColor"
              stroke-width="1.2" stroke-linejoin="round"/>
        <path d="M8.6 2.6v3.2h3" fill="none" stroke="currentColor"
              stroke-width="1.2" stroke-linejoin="round"/>
      </svg>
      <span class="fn">${esc((f.name || "文件").slice(0, 22))}</span>
    </span>`).join("");
}

function addUser(text, images = [], ts, files = []) {
  const row = document.createElement("div");
  row.className = "row user";
  const pics = (images || []).map((im) =>
    `<img src="${imgSrc(im.path)}" alt="${esc(im.name || "图片")}" loading="lazy" data-zoom="1">`).join("");
  row.innerHTML = `<div class="bubble">${
    pics ? `<div class="msg-images">${pics}</div>` : ""
  }${files && files.length ? `<div class="msg-files">${fileChips(files)}</div>` : ""}${
    esc(text)
  }${ts ? `<div class="msg-time">${fmtTime(ts)}</div>` : ""}</div>`;
  $("#messages").appendChild(row);
  scrollBottom(true);
  return row;
}

function scrollBottom(force = false) {
  const m = $("#messages");
  const near = m.scrollHeight - m.scrollTop - m.clientHeight < 90;
  if (force || near) {
    m.scrollTop = m.scrollHeight;
    $("#jump").hidden = true;
  } else {
    $("#jump").hidden = false;
  }
}

/* ---------------- 会话（含搜索、重命名、删除） ---------------- */
/* ---------------- 会话：重命名 / 删除 / 右键菜单 ---------------- */
function askInput({ title, value, okText, placeholder }) {
  return new Promise((resolve) => {
    $("#input-title").textContent = title;
    const field = $("#input-value");
    field.value = value || "";
    field.placeholder = placeholder || "";
    const ok = $("#input-ok");
    ok.textContent = okText || "确定";
    $("#input-modal").hidden = false;
    const done = (v) => {
      $("#input-modal").hidden = true;
      document.removeEventListener("keydown", onKey, true);
      ok.onclick = null;
      $("#input-cancel").onclick = null;
      resolve(v);
    };
    const onKey = (e) => {
      if (e.key === "Escape") { e.stopPropagation(); done(null); }
      if (e.key === "Enter") { e.stopPropagation(); done(field.value.trim()); }
    };
    document.addEventListener("keydown", onKey, true);
    ok.onclick = () => done(field.value.trim());
    $("#input-cancel").onclick = () => done(null);
    $("#input-modal").onclick = (e) => { if (e.target.id === "input-modal") done(null); };
    setTimeout(() => { field.focus(); field.select(); }, 0);
  });
}

async function renameSession(s) {
  const title = await askInput({ title: "重命名会话", value: s.title, okText: "保存" });
  if (title === null) return;
  const t = title.trim();
  if (!t) return;
  await api("/api/session/rename", { method: "POST", body: JSON.stringify({ id: s.id, title: t }) });
  if (s.id === state.sessionId) $("#chat-title").textContent = t;
  await refreshSessions();
}

function askConfirm({ title, text, okText }) {
  return new Promise((resolve) => {
    $("#confirm-title").textContent = title;
    $("#confirm-text").textContent = text;
    const ok = $("#confirm-ok");
    ok.textContent = okText || "确定";
    $("#confirm-modal").hidden = false;
    const done = (v) => {
      $("#confirm-modal").hidden = true;
      document.removeEventListener("keydown", onKey, true);
      ok.onclick = null;
      $("#confirm-cancel").onclick = null;
      resolve(v);
    };
    const onKey = (e) => {
      if (e.key === "Escape") { e.stopPropagation(); done(false); }
      if (e.key === "Enter") { e.stopPropagation(); done(true); }
    };
    document.addEventListener("keydown", onKey, true);
    ok.onclick = () => done(true);
    $("#confirm-cancel").onclick = () => done(false);
    $("#confirm-modal").onclick = (e) => { if (e.target.id === "confirm-modal") done(false); };
    setTimeout(() => ok.focus(), 0);
  });
}

async function deleteSession(s) {
  const ok = await askConfirm({
    title: "删除会话",
    text: `「${s.title}」的聊天记录会一起删掉，不能恢复。`,
    okText: "删除",
  });
  if (!ok) return;
  await api("/api/session/delete", { method: "POST", body: JSON.stringify({ id: s.id }) });
  if (s.id === state.sessionId) {
    state.sessionId = "";
    localStorage.removeItem("df.session");
    clearMessages();
    welcome();
    $("#chat-title").textContent = "新会话";
  }
  await refreshSessions();
}

let ctxSession = null;
function openCtxMenu(x, y, s) {
  ctxSession = s;
  const m = $("#ctx-menu");
  m.hidden = false;
  const pinLabel = $("#ctx-pin-label");
  const arcLabel = $("#ctx-archive-label");
  if (pinLabel) pinLabel.textContent = s.pinned ? "取消置顶" : "置顶会话";
  if (arcLabel) arcLabel.textContent = s.archived ? "取消归档" : "归档会话";
  const r = m.getBoundingClientRect();
  m.style.left = Math.min(x, window.innerWidth - r.width - 8) + "px";
  m.style.top = Math.min(y, window.innerHeight - r.height - 8) + "px";
}
function closeCtxMenu() {
  ctxSession = null;
  const m = $("#ctx-menu");
  if (m) m.hidden = true;
}

$("#ctx-menu").addEventListener("click", (e) => {
  const item = e.target.closest(".ctx-item");
  if (!item || !ctxSession) return;
  const s = ctxSession;
  closeCtxMenu();
  if (item.dataset.act === "rename") renameSession(s);
  if (item.dataset.act === "delete") deleteSession(s);
  if (item.dataset.act === "pin") {
    api("/api/session/meta", {
      method: "POST",
      body: JSON.stringify({ id: s.id, pinned: !s.pinned }),
    }).then(() => refreshSessions());
  }
  if (item.dataset.act === "archive") {
    api("/api/session/meta", {
      method: "POST",
      body: JSON.stringify({ id: s.id, archived: !s.archived }),
    }).then(() => refreshSessions());
  }
  if (item.dataset.act === "export") {
    window.open("/api/session/export?id=" + encodeURIComponent(s.id), "_blank");
  }
  if (item.dataset.act === "copyid") {
    navigator.clipboard.writeText(s.id).then(() => {
      setComposerHint("Session ID 已复制：" + s.id);
    }).catch(() => setComposerHint("复制失败，ID 是：" + s.id));
  }
});
document.addEventListener("click", (e) => { if (!e.target.closest("#ctx-menu")) closeCtxMenu(); });
document.addEventListener("contextmenu", (e) => { if (!e.target.closest(".sess")) closeCtxMenu(); });
window.addEventListener("blur", closeCtxMenu);
window.addEventListener("resize", closeCtxMenu);

async function refreshSessions() {
  const { sessions } = await api("/api/sessions");
  const q = ($("#search").value || "").trim();
  const ql = q.toLowerCase();
  const nav = $("#sessions");
  nav.innerHTML = "";

  const archived = sessions.filter((s) => s.archived);
  const pool = state.showArchived ? sessions : sessions.filter((s) => !s.archived);
  const shown = ql ? pool.filter((s) => s.title.toLowerCase().includes(ql)) : pool;
  if (!sessions.length) {
    nav.innerHTML = `<div class="empty">还没有会话。<br>发第一条消息就会自动建一个。</div>`;
    return;
  }
  if (!shown.length) {
    nav.innerHTML = `<div class="empty">${
      ql ? `标题里没有「${esc(q)}」。` : "没有显示中的会话。"
    }</div>`;
  }

  const renderSessionItem = (s) => {
    // 用 div 而不是 button：里面还要放操作按钮，button 不能嵌套
    const b = document.createElement("div");
    b.className = "sess" + (s.id === state.sessionId ? " active" : "") +
      (s.archived ? " archived" : "");
    b.setAttribute("role", "button");
    b.tabIndex = 0;
    b.innerHTML = `<span class="t">${s.pinned ? `<span class="pin" title="已置顶">📌</span>` : ""}${esc(s.title)}${
      s.archived ? `<span class="tag">已归档</span>` : ""
    }</span>
      <span class="m">${s.count} 条 · ${s.updated || ""}</span>
      <span class="sess-actions">
        <button class="act ren" title="重命名" aria-label="重命名">
          <svg viewBox="0 0 16 16" aria-hidden="true" width="14" height="14">
            <path d="M11.4 2.6l2 2L6 12l-2.6.6L4 10z" fill="none" stroke="currentColor"
                  stroke-width="1.3" stroke-linejoin="round"/>
          </svg>
        </button>
        <button class="act del danger" title="删除会话" aria-label="删除会话">
          <svg viewBox="0 0 16 16" aria-hidden="true" width="14" height="14">
            <path d="M3 4.6h10M6.4 4.6V3.2h3.2v1.4M4.6 4.6l.6 8.2h5.6l.6-8.2" fill="none"
                  stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"/>
          </svg>
        </button>
      </span>`;
    b.onclick = (e) => {
      if (e.target.closest(".act")) return;
      openSession(s.id);
    };
    b.onkeydown = (e) => {
      if (e.key === "Enter" || e.key === " ") {
        if (e.target === b) { e.preventDefault(); openSession(s.id); }
      }
    };
    b.oncontextmenu = (e) => {
      e.preventDefault();
      e.stopPropagation();
      openCtxMenu(e.clientX, e.clientY, s);
    };
    b.querySelector(".ren").onclick = (e) => {
      e.stopPropagation();
      renameSession(s);
    };
    b.querySelector(".del").onclick = (e) => {
      e.stopPropagation();
      deleteSession(s);
    };
    nav.appendChild(b);
  };

  // 按时间分组渲染：置顶 → 今天 → 昨天 → 近 7 天 → 更早
  const bucketOf = (s) => {
    if (s.pinned) return "置顶";
    const raw = s.updated || "";
    const t = raw ? new Date(raw.replace(" ", "T")) : null;
    if (!t || isNaN(t.getTime())) return "更早";
    const now = new Date();
    const day0 = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    const that = new Date(t.getFullYear(), t.getMonth(), t.getDate());
    const days = Math.round((day0 - that) / 86400000);
    if (days <= 0) return "今天";
    if (days === 1) return "昨天";
    if (days < 7) return "近 7 天";
    return "更早";
  };
  const order = ["置顶", "今天", "昨天", "近 7 天", "更早"];
  const groups = new Map();
  shown.forEach((s) => {
    const k = bucketOf(s);
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(s);
  });
  order.forEach((name) => {
    const list = groups.get(name);
    if (!list || !list.length) return;
    const label = document.createElement("div");
    label.className = "side-label";
    label.textContent = name;
    nav.appendChild(label);
    list.forEach(renderSessionItem);
  });

  // 归档折叠：默认不显示，给一个入口
  if (archived.length && !ql) {
    const toggle = document.createElement("button");
    toggle.className = "archived-toggle";
    toggle.textContent = state.showArchived
      ? "收起已归档"
      : `显示 ${archived.length} 个已归档`;
    toggle.onclick = () => {
      state.showArchived = !state.showArchived;
      refreshSessions();
    };
    nav.appendChild(toggle);
  }

  // 标题没命中时，再搜会话正文，给一组"内容命中"
  if (ql.length >= 2) {
    try {
      const { results } = await api("/api/session/search?q=" + encodeURIComponent(q));
      if (results.length) {
        const head = document.createElement("div");
        head.className = "side-label";
        head.textContent = "内容命中";
        nav.appendChild(head);
        results.slice(0, 8).forEach((r) => {
          const b = document.createElement("div");
          b.className = "sess";
          b.setAttribute("role", "button");
          b.tabIndex = 0;
          b.innerHTML = `<span class="t">${esc(r.title)}</span>
            <span class="m">${esc(r.snippet)}</span>`;
          b.onclick = () => openSession(r.id);
          b.onkeydown = (e) => {
            if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openSession(r.id); }
          };
          nav.appendChild(b);
        });
      }
    } catch {}
  }
}

function clearMessages() {
  $("#messages").innerHTML = "";
}

function welcome() {
  const nav = $("#turn-nav");
  if (nav) nav.hidden = true;
  const tpl = `
    <div class="welcome">
      <h1>从模板生成文档</h1>
      <p>选一个模板，填入新内容，生成 Word、Excel 或 PowerPoint。</p>
      <div class="template-start" id="template-start"></div>
      <div class="suggestions">
        <button class="sug" data-send="查 年假">查「年假」</button>
        <button class="sug" id="welcome-outputs">查看生成记录</button>
      </div>
      <p class="welcome-foot">${state.online ? "也可以在下方用自然语言提需求。" : "模板表单和知识检索可以离线使用。"}</p>
    </div>`;
  $("#messages").innerHTML = tpl;
  bindSuggestions();
  $("#welcome-outputs").onclick = openOutputs;
  loadTemplatePicker($("#template-start"));
}

function bindSuggestions() {
  document.querySelectorAll(".sug[data-send]").forEach(b => {
    b.onclick = () => {
      $("#input").value = b.dataset.send || b.textContent.trim();
      $("#input").focus();
      send();
    };
  });
}

function templateElement(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function templateButton(text, className = "btn-ghost") {
  const button = templateElement("button", text, className);
  button.type = "button";
  return button;
}

async function loadTemplatePicker(root) {
  root.textContent = "正在读取模板…";
  try {
    const { templates } = await api("/api/templates");
    const picker = templateElement("div", "", "template-picker");
    picker.setAttribute("role", "group");
    picker.setAttribute("aria-label", "选择模板");
    const panel = templateElement("div");
    for (const name of templates) {
      const button = templateButton(name);
      button.setAttribute("aria-pressed", "false");
      button.onclick = () => {
        for (const peer of picker.children) peer.setAttribute("aria-pressed", String(peer === button));
        loadTemplateForm(panel, name);
      };
      picker.append(button);
    }
    root.replaceChildren(picker, panel);
    if (!templates.length) panel.textContent = "暂无模板。";
  } catch {
    const retry = templateButton("重新读取模板");
    retry.onclick = () => loadTemplatePicker(root);
    root.replaceChildren(templateElement("p", "模板读取失败。"), retry);
  }
}

async function loadTemplateForm(panel, name) {
  const loading = templateElement("p", "正在读取字段…");
  panel.replaceChildren(loading);
  const ref = panel.closest(".template-start");
  try {
    const data = await api("/api/templates?name=" + encodeURIComponent(name));
    if (!loading.isConnected || !ref.isConnected) return;
    if (data.error) throw new Error(data.error);
    renderTemplateForm(panel, data.form);
  } catch {
    if (!loading.isConnected) return;
    const retry = templateButton("重新读取字段");
    retry.onclick = () => loadTemplateForm(panel, name);
    panel.replaceChildren(templateElement("p", "模板字段读取失败。"), retry);
  }
}

function renderTemplateForm(panel, template) {
  const form = templateElement("form", "", "template-form");
  const fields = templateElement("div", "", "template-fields");
  const fieldsByName = new Map();
  const result = templateElement("div", "", "template-result");
  result.setAttribute("role", "status");
  for (const field of template.fields) {
    const label = templateElement("label");
    const caption = templateElement("span", field.label + (field.required ? "（必填）" : ""));
    const input = templateElement("input");
    input.name = field.name;
    input.required = field.required;
    input.type = field.type === "date" || field.type === "number" ? field.type : "text";
    if (input.type === "number") input.step = "any";
    const source = templateElement("small", "", "template-field-source");
    input.addEventListener("input", () => { source.textContent = ""; });
    fieldsByName.set(field.name, { input, source });
    label.append(caption, input, source);
    fields.append(label);
  }
  const actions = templateElement("div", "", "template-actions");
  const generate = templateButton("生成文档", "btn-primary");
  generate.type = "submit";
  actions.append(generate);
  function fillFrom(key, caption) {
    const button = templateButton(caption);
    button.onclick = () => {
      let filled = 0;
      for (const field of template.fields) {
        const { input, source } = fieldsByName.get(field.name);
        const value = field[key];
        if (input.value || value == null || value === "") continue;
        input.value = String(value);
        if (!input.value) continue;
        source.textContent = key === "previous" ? "来自上次填写" : "示例值";
        filled++;
      }
      result.textContent = filled ? "已填入 " + filled + " 项，请核对后生成。" : "没有可填入的空白项。";
    };
    actions.append(button);
  }
  if (template.fields.some(field => field.example != null && field.example !== "")) fillFrom("example", "填入示例");
  if (template.fields.some(field => field.previous != null && field.previous !== "")) fillFrom("previous", "带入上次填写");
  form.append(templateElement("h2", template.name), fields, actions, result);
  form.onsubmit = async event => {
    event.preventDefault();
    const values = Object.fromEntries([...new FormData(form)].map(([key, value]) => [key, value.trim()]));
    const controls = [...form.querySelectorAll("input,button")];
    controls.forEach(control => { control.disabled = true; });
    result.textContent = "正在生成并校验…";
    try {
      const data = await api("/api/templates/generate", { method: "POST", body: JSON.stringify({ template: template.name, values }) });
      if (data.error) {
        result.textContent = data.error;
        return;
      }
      const { file, verification } = data;
      const status = { passed: "已生成，结构校验通过", failed: "已生成，结构校验失败。请检查后再使用。",
        skipped: "已生成，未执行结构校验" }[verification];
      result.replaceChildren(templateElement("strong", status), templateElement("span", file.name));
      for (const issue of data.issues || []) result.append(templateElement("span", issue));
      const preview = templateButton("查看文字预览");
      preview.onclick = () => previewFile(file);
      result.append(preview);
      const layout = templateButton("对照原件版式");
      const expected = template.fields.filter(field => field.type === "string")
        .map(field => values[field.name]).filter(Boolean);
      layout.onclick = () => reviewTemplateLayout(file, template.name, expected, layout);
      result.append(layout);
      if (verification !== "failed") {
        const download = templateElement("a", "下载文件");
        download.href = "/api/file?path=" + encodeURIComponent(file.path);
        download.download = file.name;
        result.append(download);
      }
    } catch {
      result.textContent = "无法取得生成结果。请先查看生成记录，再决定是否重试。";
    } finally {
      controls.forEach(control => { control.disabled = false; });
    }
  };
  panel.replaceChildren(form);
}

const PAGE_SIZE = 30;

function renderHistorySlice(display, from, to) {
  for (let i = from; i < to; i++) {
    const m = display[i];
    let row;
    if (m.role === "user") {
      row = addUser(m.text, m.images || [], m.ts, m.files || []);
    } else {
      row = startAssistantRow();
      const tools = m.tools || [];
      tools.forEach(t => appendTool(row, t.name, t.args, t.result, t.ms));
      if (tools.length) {
        const wrap = row.querySelector(".tools");
        wrap.hidden = false;
        wrap.classList.remove("open");
        const tt = wrap.querySelector(".tt-text");
        if (tt) tt.textContent = `已完成 · ${tools.length} 次工具调用`;
        const btn = wrap.querySelector(".tools-toggle");
        if (btn) btn.setAttribute("aria-expanded", "false");
      }
      setAssistantText(row, m.text || "", m.ts);
    }
    if (row) row.dataset.displayIndex = String(i);
  }
}

function updateLoadOlder(display, shownFrom) {
  const old = $("#load-older");
  if (old) old.remove();
  if (shownFrom <= 0) return;
  const btn = document.createElement("button");
  btn.id = "load-older";
  btn.className = "load-older";
  btn.textContent = `加载更早（还有 ${shownFrom} 条）`;
  btn.onclick = () => {
    const next = Math.max(0, shownFrom - PAGE_SIZE);
    const before = $("#messages").querySelectorAll(".row").length;
    const anchorTop = $("#messages").scrollHeight;
    renderHistorySlice(display, next, shownFrom);
    const rows = [...$("#messages").querySelectorAll(".row")];
    const fresh = rows.slice(before);
    const anchor = $("#load-older");
    // 老消息要插到最上面，保持时间顺序
    fresh.forEach((r) => $("#messages").insertBefore(r, anchor || $("#messages").firstChild));
    updateLoadOlder(display, next);
    $("#messages").scrollTop = $("#messages").scrollHeight - anchorTop;
  };
  $("#messages").prepend(btn);
}

async function openSession(id) {
  const { session, usage: sessionUsage } = await api(`/api/session?id=${encodeURIComponent(id)}`);
  state.sessionId = id;
  localStorage.setItem("df.session", id);
  toggleDrawer(false);
  clearMessages();
  const display = session.display || [];
  if (!display.length) { welcome(); }
  const from = Math.max(0, display.length - PAGE_SIZE);
  renderHistorySlice(display, from, display.length);
  updateLoadOlder(display, from);
  state.turns = display.filter((m) => m.role === "user").length;
  updateTurnNav();
  showContextCard(display.length, from);
  $("#chat-title").textContent = (display.find(m => m.role === "user")?.text || "新会话").slice(0, 32);
  showUsage(sessionUsage);
  await refreshSessions();
  $("#messages").scrollTop = $("#messages").scrollHeight;
}

function showContextCard(total, from) {
  const old = $("#ctx-card");
  if (old) old.remove();
  if (total < 20) return;
  const d = document.createElement("div");
  d.id = "ctx-card";
  d.className = "context-card";
  const shownCount = total - from;
  d.innerHTML = `<span class="cc-dot"></span>本会话共 <b>${total}</b> 条消息，当前显示最近 <b>${shownCount}</b> 条${
    from > 0 ? "；更早的内容用上方「加载更早」查看" : ""
  }`;
  $("#messages").prepend(d);
}

/* ---------------- 轮次导航 ---------------- */
function updateTurnNav() {
  const el = $("#turn-nav");
  if (!el) return;
  const users = [...document.querySelectorAll(".row.user")];
  el.hidden = users.length < 2;
  if (users.length < 2) return;
  $("#turn-count").textContent = `${state.turnIndex || users.length}/${users.length} 轮`;
}

function jumpTurn(dir) {
  const users = [...document.querySelectorAll(".row.user")];
  if (!users.length) return;
  const m = $("#messages");
  const top = m.scrollTop + 8;
  let idx = users.findIndex((u) => u.offsetTop >= top);
  if (idx < 0) idx = users.length - 1;
  if (dir < 0) {
    idx = users.findIndex((u) => u.offsetTop >= top);
    idx = idx <= 0 ? 0 : idx - 1;
  } else {
    idx = users.findIndex((u) => u.offsetTop > top + 24);
    idx = idx < 0 ? users.length - 1 : idx;
  }
  m.scrollTo({ top: users[idx].offsetTop - 8, behavior: "smooth" });
  state.turnIndex = idx + 1;
  updateTurnNav();
}

async function newChat() {
  const { session } = await api("/api/session/new", { method: "POST", body: "{}" });
  state.sessionId = session.id;
  localStorage.setItem("df.session", session.id);
  $("#chat-title").textContent = "新会话";
  clearMessages();
  welcome();
  await refreshSessions();
  $("#input").focus();
}

/* ---------------- 发送（SSE） ---------------- */
function finishMeta(row, seconds, toolCount) {
  if (!row) return;
  const wrap = row.querySelector(".tools");
  const timeEl = row.querySelector(".msg-meta .msg-time");
  const text = `已完成，用时 ${seconds.toFixed(1)}s${toolCount ? ` · ${toolCount} 次工具调用` : ""}`;
  if (wrap && toolCount) {
    const toggle = wrap.querySelector(".tools-toggle .tt-text");
    if (toggle) toggle.textContent = text;
    // 默认收起；设成「一直展开」就保持打开
    const mode = localStorage.getItem("df.collapse") || "completion";
    wrap.classList.toggle("open", mode === "never" || mode === "nextInput");
    wrap.querySelector(".tools-toggle").setAttribute(
      "aria-expanded", wrap.classList.contains("open") ? "true" : "false");
  } else if (timeEl) {
    timeEl.classList.add("with-done");
    timeEl.textContent = `${timeEl.textContent ? timeEl.textContent + " · " : ""}${text}`;
  }
  applyCollapse(row, toolCount);
}

function applyCollapse(row, toolCount = 0) {
  const mode = localStorage.getItem("df.collapse") || "completion";
  const wrap = row.querySelector(".tools");
  if (wrap && toolCount) {
    const open = mode === "never" || mode === "nextInput";
    wrap.classList.toggle("open", open);
    const btn = wrap.querySelector(".tools-toggle");
    if (btn) btn.setAttribute("aria-expanded", open ? "true" : "false");
  }
  if (mode !== "never") {
    row.querySelectorAll(".tool[open]").forEach((d) => { d.open = false; });
  }
}

function collapseAllTools() {
  const mode = localStorage.getItem("df.collapse") || "completion";
  if (mode !== "nextInput") return;
  document.querySelectorAll(".tools.open").forEach((t) => {
    t.classList.remove("open");
    const b = t.querySelector(".tools-toggle");
    if (b) b.setAttribute("aria-expanded", "false");
  });
}

// 点「已完成，用时…」展开/收起工作步骤
document.addEventListener("click", (e) => {
  const btn = e.target.closest(".tools-toggle");
  if (!btn) return;
  const wrap = btn.closest(".tools");
  const open = wrap.classList.toggle("open");
  btn.setAttribute("aria-expanded", open ? "true" : "false");
});

/* ---------------- 排队发送 ---------------- */
function queueMessage(text, pending) {
  if (pending.some((i) => i.status === "uploading")) {
    setComposerHint("附件还在上传，稍后再排队");
    return;
  }
  const images = pending.filter((i) => i.kind !== "file" && i.uploaded).map((i) => i.uploaded);
  const files = pending.filter((i) => i.kind === "file" && i.uploaded).map((i) => i.uploaded);
  const item = { text, images, files, error: pending.some((i) => i.status === "error") ? "有附件没传上" : "" };
  state.queue.push(item);
  $("#input").value = "";
  autoGrow();
  if (pending.length) {
    state.pending = [];
    renderPending();
  }
  renderQueue();
}

async function uploadQueueImages(item) {
  if (!item.pending.length) return;
  try {
    item.images = await uploadPending(item.pending);
    item.pending = [];
  } catch (err) {
    item.error = err.message || "图片上传失败";
  }
  renderQueue();
}

function renderQueue() {
  const el = $("#queue");
  if (!el) return;
  if (!state.queue.length) {
    el.hidden = true;
    el.innerHTML = "";
    return;
  }
  el.hidden = false;
  el.innerHTML = state.queue
    .map((q, i) => `<span class="q-item">
      <span class="q-txt" data-edit="${i}" title="点击编辑">排队 ${i + 1}：${esc((q.text || "（图片）").slice(0, 20))}${
        q.error ? `（${esc(q.error)}）` : ""
      }</span>
      <button class="q-x" data-i="${i}" title="取消这条" aria-label="取消">×</button>
    </span>`)
    .join("");
  el.querySelectorAll(".q-txt").forEach((t) => {
    t.onclick = async () => {
      const i = Number(t.dataset.edit);
      const cur = state.queue[i];
      if (!cur) return;
      const next = await askInput({ title: "编辑排队消息", value: cur.text || "", okText: "保存" });
      if (next === null) return;
      cur.text = next.trim();
      renderQueue();
    };
  });
  el.querySelectorAll(".q-x").forEach((b) => {
    b.onclick = () => {
      state.queue.splice(Number(b.dataset.i), 1);
      renderQueue();
    };
  });
}

function drainQueue() {
  if (state.busy || !state.queue.length) return;
  const q = state.queue.shift();
  renderQueue();
  addUser(q.text, q.images, undefined, q.files || []);
  runStream({ session_id: state.sessionId, message: q.text, images: q.images, files: q.files || [] });
}

/* 重新生成上一条回答 */
async function regenerate() {
  if (state.busy) return;
  const rows = [...document.querySelectorAll(".row.assistant")];
  if (!rows.length) {
    setComposerHint("这条会话还没有可重新生成的回答");
    return;
  }
  rows[rows.length - 1].remove();
  await runStream({ session_id: state.sessionId, regenerate: true });
}

async function send() {
  const input = $("#input");
  const text = input.value.trim();
  const pending = state.pending.slice();
  if (!text && !pending.length) return;
  if (state.busy) { queueMessage(text, pending); return; }
  collapseAllTools();

  if (!state.sessionId) {
    const { session } = await api("/api/session/new", { method: "POST", body: "{}" });
    state.sessionId = session.id;
    localStorage.setItem("df.session", session.id);
    clearMessages();
  }

  input.value = "";
  autoGrow();

  let images = [];
  let files = [];
  if (pending.length) {
    if (pending.some((i) => i.status === "uploading")) {
      setComposerHint("附件还在上传，稍等一下再发");
      return;
    }
    if (pending.some((i) => i.status === "error")) {
      setComposerHint("有附件没传上：点它重试，或点 × 移除");
      return;
    }
    images = pending.filter((i) => i.kind !== "file" && i.uploaded).map((i) => i.uploaded);
    files = pending.filter((i) => i.kind === "file" && i.uploaded).map((i) => i.uploaded);
    state.pending = [];
    renderPending();
  }

  const favs = state.favPicks.map((f) => f.name);
  if (favs.length) {
    state.favPicks = [];
    renderFavChips();
  }

  addUser(text, images, undefined, files);
  if (text && $("#chat-title").textContent === "新会话") {
    $("#chat-title").textContent = text.slice(0, 32);
  }

  await runStream({ session_id: state.sessionId, message: text, images, files, favorites: favs });
}

/* 思考中：一行会呼吸的提示 + 计时，字随阶段变化 */
const THINK_WORDS = ["深度思考中", "正在理解你的问题", "正在核对资料", "正在组织答案"];

function startThinking(row, t0) {
  const md = row.querySelector(".md");
  md.innerHTML = `<span class="thinking">
      <span class="th-text">深度思考中</span>
      <span class="th-dots"><i></i><i></i><i></i></span>
      <span class="th-time">0.0s</span>
    </span>`;
  const textEl = md.querySelector(".th-text");
  const timeEl = md.querySelector(".th-time");
  let i = 0;
  const rot = setInterval(() => {
    i = (i + 1) % THINK_WORDS.length;
    if (textEl.isConnected) textEl.textContent = THINK_WORDS[i];
  }, 2600);
  const tick = setInterval(() => {
    if (!timeEl.isConnected) return;
    timeEl.textContent = ((Date.now() - t0) / 1000).toFixed(1) + "s";
  }, 100);
  row._thinking = { rot, tick };
}

function stopThinking(row) {
  const t = row && row._thinking;
  if (!t) return;
  clearInterval(t.rot);
  clearInterval(t.tick);
  row._thinking = null;
}

function setThinkingLabel(row, text) {
  const el = row.querySelector(".th-text");
  if (el) el.textContent = text;
}

async function runStream(payload) {
  state.busy = true;
  setBusy(true);
  const t0 = Date.now();
  const tick = setInterval(() => {
    const s = ((Date.now() - t0) / 1000).toFixed(1);
    setComposerHint(`生成中 · ${s}s（Enter 排队，点 ■ 停止）`);
  }, 500);
  const ctrl = new AbortController();
  state.controller = ctrl;
  const row = startAssistantRow();
  startThinking(row, t0);
  let acc = "";
  let gotSomething = false;
  let toolCount = 0;

  try {
    const resp = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: ctrl.signal,
      body: JSON.stringify(payload),
    });
    if (!resp.ok || !resp.body) throw new Error(`HTTP ${resp.status}`);

    const reader = resp.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    const consume = (chunk) => {
      buf += chunk;
      let idx;
      while ((idx = buf.indexOf("\n\n")) >= 0) {
        const raw = buf.slice(0, idx).trim();
        buf = buf.slice(idx + 2);
        if (!raw.startsWith("data:")) continue;
        let ev;
        try { ev = JSON.parse(raw.slice(5).trim()); } catch { continue; }
        handle(ev);
      }
    };
    const handle = (ev) => {
      if (ev.type === "start") {
        if (ev.session_id && ev.session_id !== state.sessionId) {
          state.sessionId = ev.session_id;
          localStorage.setItem("df.session", ev.session_id);
        }
      } else if (ev.type === "tool_start") {
        stopThinking(row);
        setThinkingLabel(row, `正在调用工具：${TOOL_LABELS[ev.name] || ev.name}`);
        showToolPending(row, ev.name);
      } else if (ev.type === "tool") {
        appendTool(row, ev.name, ev.args, ev.result, ev.ms);
        toolCount += 1;
        gotSomething = true;
      } else if (ev.type === "delta") {
        if (!acc) stopThinking(row);
        acc += ev.text || "";
        gotSomething = true;
        scheduleRender();
      } else if (ev.type === "usage") {
        showUsage(ev.usage);
      } else if (ev.type === "retry") {
        setComposerHint(`接口繁忙，${ev.seconds || 2} 秒后自动重试…`);
      }
    };

    let raf = null;
    const scheduleRender = () => {
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = null;
        setAssistantText(row, acc);
      });
    };

    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      consume(dec.decode(value, { stream: true }));
    }
    consume("\n\n");
    if (!gotSomething) setAssistantText(row, "（没有收到内容）");
    else setAssistantText(row, acc);
    refreshSessions().catch(() => {});
  } catch (err) {
    if (err.name === "AbortError") {
      setAssistantText(row, acc ? acc + "\n\n（已停止）" : "（已停止）");
    } else {
      setAssistantText(row, `请求失败：${err.message}。检查服务是否还在运行。`);
    }
  } finally {
    clearInterval(tick);
    stopThinking(row);
    const elapsed = (Date.now() - t0) / 1000;
    if (gotSomething || acc) {
      const timeEl = row.querySelector(".msg-meta .msg-time");
      if (timeEl) timeEl.textContent = fmtTime(Date.now() / 1000);
      finishMeta(row, elapsed, toolCount);
    }
    state.controller = null;
    setBusy(false);
    refreshSessions().catch(() => {});
    $("#input").focus();
    if (state.queue.length && !state.busy) setTimeout(drainQueue, 120);
  }
}

/* ---------------- 图片：选择 / 粘贴 / 拖入 ---------------- */
function renderPending() {
  const box = $("#pending");
  box.innerHTML = "";
  box.hidden = state.pending.length === 0;
  state.pending.forEach((item, i) => {
    const d = document.createElement("div");
    const isFile = item.kind === "file";
    d.className = (isFile ? "chip-file" : "chip-img") + (item.status === "error" ? " failed" : "");
    const pct = typeof item.progress === "number" && item.progress < 1
      ? `<span class="pg">${Math.round(item.progress * 100)}%</span>` : "";
    const label = item.status === "error"
      ? "上传失败，点一下重试"
      : esc(item.file.name.slice(0, isFile ? 24 : 18));
    const sizeKb = Math.max(1, Math.round(item.file.size / 1024));
    if (isFile) {
      d.innerHTML = `<svg class="fi" viewBox="0 0 16 16" aria-hidden="true" width="15" height="15">
          <path d="M4 2.4h4.6L12 5.6v8H4z" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/>
          <path d="M8.6 2.6v3.2h3" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/>
        </svg>
        <span class="nm">${label}</span>
        <span class="sz">${sizeKb}KB</span>
        <button class="rm" title="移除" aria-label="移除">×</button>${pct}`;
    } else {
      d.innerHTML = `<img src="${imgSrc(item.url)}" alt="">
        <button class="rm" title="移除" aria-label="移除">×</button>
        ${pct}
        <span class="nm">${label}</span>`;
    }
    d.querySelector(".rm").onclick = () => {
      if (item.url) URL.revokeObjectURL(item.url);
      state.pending.splice(i, 1);
      renderPending();
      $("#input").focus();
    };
    d.title = item.status === "error" ? "上传失败，点击重试" : item.file.name;
    if (item.status === "error") {
      d.onclick = () => (isFile ? uploadDocItem(item) : uploadItem(item));
    }
    box.appendChild(d);
  });
}

const CHUNK_SIZE = 4 * 1024 * 1024;   // 大文件按 4MB 分片，断了只补缺片

async function uploadWithRetry(url, payload, onProgress, tries = 3) {
  let lastErr;
  for (let i = 0; i < tries; i++) {
    try {
      const r = await uploadWithProgress(url, payload, onProgress);
      if (r && r.ok === false && /分片/.test(r.error || "")) throw new Error(r.error);
      return r;
    } catch (err) {
      lastErr = err;
      await new Promise((res) => setTimeout(res, 600 * (i + 1)));
    }
  }
  throw lastErr || new Error("上传失败");
}

async function uploadDocItem(item) {
  item.status = "uploading";
  item.progress = 0;
  renderPending();
  try {
    const file = item.file;
    let r;
    if (file.size > CHUNK_SIZE * 1.5) {
      const total = Math.ceil(file.size / CHUNK_SIZE);
      const uploadId = (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random())
        .replace(/[^A-Za-z0-9_-]/g, "").slice(0, 32);
      for (let i = 0; i < total; i++) {
        const slice = file.slice(i * CHUNK_SIZE, Math.min(file.size, (i + 1) * CHUNK_SIZE));
        const dataUrl = await fileToDataUrl(slice);
        r = await uploadWithRetry("/api/upload/chunk", {
          uploadId, name: file.name, index: i, total, dataUrl,
        }, (p) => { item.progress = (i + p) / total; renderPending(); });
        if (!r.ok) throw new Error(r.error || `第 ${i + 1} 片上传失败`);
        item.progress = (i + 1) / total;
        renderPending();
      }
    } else {
      const dataUrl = await fileToDataUrl(file);
      r = await uploadWithRetry("/api/upload_file", { name: file.name, dataUrl },
        (p) => { item.progress = p; renderPending(); });
    }
    if (!r || !r.ok) throw new Error((r && r.error) || "上传失败");
    item.uploaded = { path: r.path, name: r.name || file.name, size: r.size || file.size };
    item.status = "done";
    item.progress = 1;
  } catch (err) {
    item.status = "error";
    item.error = err.message || "上传失败";
  }
  renderPending();
}

function addFiles(fileList) {
  const all = Array.from(fileList || []);
  const images = all.filter((f) => f.type.startsWith("image/"));
  const docs = all.filter((f) => !f.type.startsWith("image/"));
  const addedImages = [];
  for (const f of images.slice(0, 8 - state.pending.filter((i) => i.kind !== "file").length)) {
    if (f.size > 12 * 1024 * 1024) {
      setComposerHint("单张图片不能超过 12MB");
      continue;
    }
    const item = { kind: "image", file: f, url: URL.createObjectURL(f), status: "uploading", progress: 0 };
    state.pending.push(item);
    addedImages.push(item);
  }
  const addedDocs = [];
  for (const f of docs.slice(0, 5 - state.pending.filter((i) => i.kind === "file").length)) {
    if (f.size > 20 * 1024 * 1024) {
      setComposerHint(`${f.name} 超过 20MB，没加上`);
      continue;
    }
    const item = { kind: "file", file: f, status: "uploading", progress: 0 };
    state.pending.push(item);
    addedDocs.push(item);
  }
  renderPending();
  addedImages.forEach((item) => uploadItem(item));
  addedDocs.forEach((item) => uploadDocItem(item));
  $("#input").focus();
}

async function uploadItem(item) {
  item.status = "uploading";
  item.progress = 0;
  renderPending();
  try {
    const dataUrl = await fileToDataUrl(item.file);
    const r = await uploadWithProgress(
      "/api/upload",
      { session_id: state.sessionId, files: [{ name: item.file.name, dataUrl }] },
      (p) => { item.progress = p; renderPending(); },
    );
    const img = (r.images || [])[0];
    if (!img) throw new Error((r.errors || [])[0] || "上传失败");
    item.uploaded = img;
    item.status = "done";
    item.progress = 1;
  } catch (err) {
    item.status = "error";
    item.error = err.message || "上传失败";
  }
  renderPending();
}

function setComposerHint(text) {
  const el = $("#composer-hint");
  if (!el) return;
  el.textContent = text;
  clearTimeout(setComposerHint._t);
  setComposerHint._t = setTimeout(() => { el.textContent = state.online ? "" : "本地模式：试试「模板」「查 年假」「生成请假条 姓名=王五 …」"; }, 4000);
}

function uploadWithProgress(url, payload, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url);
    xhr.setRequestHeader("Content-Type", "application/json");
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total);
    };
    xhr.onload = () => {
      let data = null;
      try { data = JSON.parse(xhr.responseText || "{}"); } catch { /* ignore */ }
      if (xhr.status >= 400) {
        reject(new Error((data && data.error) || `HTTP ${xhr.status}`));
        return;
      }
      resolve(data || {});
    };
    xhr.onerror = () => reject(new Error("网络错误"));
    xhr.ontimeout = () => reject(new Error("上传超时"));
    xhr.send(JSON.stringify(payload));
  });
}

async function uploadPending(items) {
  const files = await Promise.all(items.map(async (it) => ({
    name: it.file.name,
    dataUrl: await fileToDataUrl(it.file),
  })));
  items.forEach((it) => { it.status = "uploading"; it.progress = 0; });
  renderPending();
  let r;
  try {
    r = await uploadWithProgress({ session_id: state.sessionId, files }, (p) => {
      items.forEach((it) => { it.progress = p; });
      renderPending();
    });
  } catch (err) {
    items.forEach((it) => { it.status = "error"; });
    renderPending();
    throw err;
  }
  items.forEach((it) => { it.status = "done"; it.progress = 1; });
  renderPending();
  if (r.errors && r.errors.length) setComposerHint("部分图片没传上：" + r.errors.join("；"));
  return r.images || [];
}

/* ---------------- 用量 / 主题 / 预览 ---------------- */
function showUsage(u) {
  const bar = $("#usage-bar");
  const chip = $("#usage");
  if (chip) chip.hidden = true;
  if (!bar) return;
  if (!u || !u.total) { bar.hidden = true; return; }

  // 紧凑数字：50k / 1.2M / 355M，去掉多余的 .0
  const k = (n) => {
    const fmt = (v, unit) => {
      const s = v >= 10 ? String(Math.round(v)) : v.toFixed(1).replace(/\.0$/, "");
      return s + unit;
    };
    if (n >= 1e9) return fmt(n / 1e9, "B");
    if (n >= 1e6) return fmt(n / 1e6, "M");
    if (n >= 1e3) return fmt(n / 1e3, "k");
    return String(n);
  };
  const dot = '<i class="ub-dot" aria-hidden="true"></i>';
  const group = (cls, title, icon, body) =>
    `<span class="ub ${cls}" title="${esc(title)}">${icon}<span class="ub-body">${body}</span></span>`;
  const clock = `<svg viewBox="0 0 16 16" aria-hidden="true" width="14" height="14">
      <circle cx="8" cy="8" r="6" fill="none" stroke="currentColor" stroke-width="1.3"/>
      <path d="M8 4.6V8l2.3 1.5" fill="none" stroke="currentColor" stroke-width="1.3"
            stroke-linecap="round"/></svg>`;
  const db = `<svg viewBox="0 0 16 16" aria-hidden="true" width="14" height="14">
      <ellipse cx="8" cy="4.4" rx="5.2" ry="1.8" fill="none" stroke="currentColor" stroke-width="1.3"/>
      <path d="M2.8 4.4v7.2c0 1 2.3 1.8 5.2 1.8s5.2-.8 5.2-1.8V4.4" fill="none"
            stroke="currentColor" stroke-width="1.3"/></svg>`;

  const parts = [];
  const steps = u.steps ? `${dot}<b>${u.steps}</b> 步` : "";
  const speed = u.tps ? `${dot}<b>${u.tps}</b> tok/s` : "";
  parts.push(group("", "本会话轮次 / 工具步数 / 最近速度", clock,
    `<b>${u.rounds || 0}</b> 轮${steps}${speed}`));

  const cache = u.cache_rate ? `${dot}缓存命中 <b>${u.cache_rate}%</b>` : "";
  parts.push(group("", `本会话累计：输入 ${u.prompt} / 输出 ${u.completion}${
    u.cached ? ` / 命中 ${u.cached}` : ""}`, db, `<b>${k(u.total)}</b> tok${cache}`));

  if (u.window) {
    const pct = u.percent || 0;
    const tone = pct >= 85 ? "hot" : pct >= 60 ? "warm" : "";
    const dash = (pct / 100 * 33.9).toFixed(1);
    const ring = `<svg class="ring" viewBox="0 0 16 16" aria-hidden="true" width="14" height="14">
        <circle class="ring-track" cx="8" cy="8" r="5.4" fill="none" stroke="currentColor"
                stroke-width="1.8" opacity=".2"/>
        <circle cx="8" cy="8" r="5.4" fill="none" stroke="currentColor" stroke-width="1.8"
                stroke-dasharray="${dash} 33.9" stroke-linecap="round"
                transform="rotate(-90 8 8)"/></svg>`;
    parts.push(group(tone, `上下文：${u.context || 0} / ${u.window} tokens`, ring, `<b>${pct}%</b>`));
  }
  bar.innerHTML = parts.join("");
  bar.hidden = parts.length === 0;
  if (u.compacted) {
    bar.innerHTML += `<span class="ub ub-compact" title="早期对话已压缩成摘要，界面历史不受影响"><i class="ub-dot"></i>已压缩 <b>${u.compacted}</b> 条</span>`;
    bar.hidden = false;
  }
}

const THEME_KEY = "df.theme";
const TITLEBAR_COLORS = {
  dark: { color: "#1d1d1f", symbolColor: "#c9c9cf" },
  light: { color: "#f3f3f4", symbolColor: "#4a4a51" },
};
function applyTheme(t, persist) {
  document.documentElement.dataset.theme = t;
  localStorage.setItem(THEME_KEY, t);
  // 桌面壳：把系统窗口按钮区域的背景一起换掉，否则浅色主题右上角还是黑的
  const c = TITLEBAR_COLORS[t] || TITLEBAR_COLORS.dark;
  if (window.desktop) {
    if (window.desktop.setTitleBar) window.desktop.setTitleBar(c.color, c.symbolColor);
    // 只有用户主动切换才落盘；启动时的默认值不能覆盖已保存的偏好
    if (persist && window.desktop.ui && window.desktop.ui.set) {
      window.desktop.ui.set({ theme: t });
    }
  }
}
const urlTheme = new URLSearchParams(location.search).get("theme");
applyTheme(urlTheme || localStorage.getItem(THEME_KEY) || "dark", false);

// 桌面壳里以文件里的偏好为准（端口每次不同，localStorage 会丢）
if (window.desktop && window.desktop.ui && window.desktop.ui.get) {
  window.desktop.ui
    .get()
    .then((s) => {
      if (s && (s.theme === "light" || s.theme === "dark")) {
        document.documentElement.dataset.theme = s.theme;
        localStorage.setItem(THEME_KEY, s.theme);
        const c = TITLEBAR_COLORS[s.theme];
        if (window.desktop.setTitleBar) window.desktop.setTitleBar(c.color, c.symbolColor);
      }
    })
    .catch(() => {});
}

let previewVersion = 0;

function openPreview(title, meta, bodyHtml, filePath) {
  $("#preview-title").textContent = title;
  $("#preview-meta").textContent = meta || "";
  $("#preview-body").innerHTML = bodyHtml;
  $("#preview-modal").classList.remove("layout-comparison");
  $("#preview-note").textContent = "";
  $("#preview-download").href = "/api/file?path=" + encodeURIComponent(filePath || "");
  $("#preview-modal").hidden = false;
  return ++previewVersion;
}

async function reviewTemplateLayout(file, template, expected, trigger) {
  trigger.disabled = true;
  openPreview(file.name, "正在渲染原件和生成件", "", file.path);
  const body = $("#preview-body");
  const request = templateElement("p", "正在准备 PDF 预览…");
  request.setAttribute("role", "status");
  body.append(request);
  try {
    const data = await api("/api/templates/layout", {
      method: "POST", body: JSON.stringify({path: file.path, template, expected}),
    });
    if (!request.isConnected || $("#preview-modal").hidden) return;
    if (data.error) {
      request.textContent = data.error;
      $("#preview-meta").textContent = "版式复核未完成";
      return;
    }
    const {report} = data;
    const grid = templateElement("div", "", "layout-pair");
    for (const [label, url, pdf, count] of [
      ["模板原件", data.source_url, data.source_pdf, report?.original_pages],
      ["生成件", data.target_url, data.target_pdf, report?.generated_pages],
    ]) {
      const pane = templateElement("section");
      const heading = templateElement("h3", label);
      const link = templateElement("a", "单独打开 PDF");
      link.href = imgSrc(url);
      link.target = "_blank";
      link.rel = "noopener";
      pane.append(heading, link);
      if (count) {
        let page = 1;
        const pages = templateElement("div", "", "layout-pagination");
        const previous = templateButton("上一页");
        const next = templateButton("下一页");
        const position = templateElement("span");
        const image = templateElement("img", "", "layout-page-image");
        const showPage = () => {
          image.src = "/api/layout/page?pdf=" + encodeURIComponent(pdf) + "&number=" + page;
          image.alt = label + "，第 " + page + " 页";
          position.textContent = page + " / " + count;
          previous.disabled = page <= 1;
          next.disabled = page >= count;
        };
        previous.onclick = () => { page--; showPage(); };
        next.onclick = () => { page++; showPage(); };
        pages.append(previous, position, next);
        pane.append(pages, image);
        showPage();
      } else {
        const frame = templateElement("iframe", "", "pdf-frame");
        frame.src = link.href;
        frame.title = label;
        pane.append(frame);
      }
      grid.append(pane);
    }
    const meta = $("#preview-meta");
    meta.textContent = report
      ? "LibreOffice · 原件 " + report.original_pages + " 页 / 生成件 " + report.generated_pages + " 页"
      : "LibreOffice · PDF 对照";
    $("#preview-modal").classList.add("layout-comparison");
    const summary = templateElement("div", "", "layout-summary");
    summary.setAttribute("role", "status");
    if (data.review_error) {
      summary.textContent = data.review_error;
    } else if (report.findings.length) {
      const list = templateElement("ul");
      for (const finding of report.findings) list.append(templateElement("li", finding));
      summary.append(templateElement("strong", "需要复核"), list);
    } else {
      summary.textContent = "自动检查未发现异常。可对照 PDF 确认最终版式。";
    }
    body.replaceChildren(summary, grid);
  } catch {
    if (request.isConnected) {
      $("#preview-meta").textContent = "版式复核未完成";
      request.textContent = "没有收到渲染结果，请重试。";
    }
  } finally {
    trigger.disabled = false;
  }
}

async function previewFile(file) {
  const version = openPreview(file.name, "加载中…", `<div class="empty">正在解析…</div>`, file.path);
  const isCurrent = () => previewVersion === version && !$("#preview-modal").hidden;
  try {
    const r = await api("/api/preview?path=" + encodeURIComponent(file.path));
    if (!isCurrent()) return;
    if (r.kind === "image") {
      openPreview(file.name, `${file.size} KB · 图片`,
        `<img src="${imgSrc(r.url)}" alt="${esc(file.name)}">`, file.path);
      return;
    }
    if (r.kind !== "text") {
      openPreview(file.name, "无法预览", `<div class="empty">${esc(r.error || "不支持的类型")}</div>`, file.path);
      return;
    }
    const office = /\.(docx?|xlsx?|pptx?)$/i.test(file.name);
    const displayed = openPreview(file.name, `${r.type} · ${r.chars} 字 · ${file.size} KB`,
      `<pre>${esc(r.text || "（没有可显示的文本）")}</pre>`, file.path);
    if (office) {
      const meta = $("#preview-meta");
      const btn = document.createElement("button");
      btn.className = "btn-ghost";
      btn.textContent = "看真实版式";
      btn.style.marginLeft = "8px";
      btn.onclick = async () => {
        btn.disabled = true;
        btn.textContent = "渲染中…";
        const pdf = await api("/api/preview/pdf?path=" + encodeURIComponent(file.path));
        if (previewVersion !== displayed || $("#preview-modal").hidden) return;
        if (!pdf.ok) {
          btn.textContent = "看真实版式";
          btn.disabled = false;
          $("#preview-note").textContent = pdf.error;
          return;
        }
        $("#preview-body").innerHTML =
          `<iframe class="pdf-frame" src="${imgSrc(pdf.url)}" title="版式预览"></iframe>`;
        btn.remove();
        $("#preview-meta").textContent = "PDF 渲染（LibreOffice）";
      };
      meta.appendChild(btn);
    }
  } catch (e) {
    if (isCurrent()) openPreview(file.name, "预览失败", `<div class="empty">${esc(e.message)}</div>`, file.path);
  }
}
function openLightbox(src) {
  $("#lightbox-img").src = src;
  $("#lightbox").hidden = false;
}

/* ---------------- 生成中：按钮变停止 ---------------- */
function setBusy(busy) {
  state.busy = busy;
  const btn = $("#send");
  btn.disabled = false;
  if (busy) {
    btn.classList.add("stop");
    btn.title = "停止生成";
    btn.setAttribute("aria-label", "停止生成");
    btn.innerHTML = `<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
      <rect x="4" y="4" width="8" height="8" rx="2" fill="currentColor"/></svg>`;
    setComposerHint("生成中 · Enter 排队发送，点 ■ 停止");
  } else {
    btn.classList.remove("stop");
    btn.title = "发送";
    btn.setAttribute("aria-label", "发送");
    btn.innerHTML = `<svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
      <path d="M8 13V3.4M4.2 7.2 8 3.4l3.8 3.8" fill="none" stroke="currentColor"
            stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  }
}

// 桌面壳标记：刷新后也要自己重新识别，不能只靠主进程注入一次
if (/Electron/i.test(navigator.userAgent)) {
  document.documentElement.classList.add("desktop");
}

/* ---------------- 提示气泡 ---------------- */
const TIP = { el: null, showTimer: null, hideTimer: null, target: null };

function tipElement() {
  if (!TIP.el) {
    TIP.el = document.createElement("div");
    TIP.el.id = "tooltip";
    TIP.el.setAttribute("role", "tooltip");
    document.body.appendChild(TIP.el);
  }
  return TIP.el;
}

function showTip(target, text) {
  const el = tipElement();
  el.textContent = text;
  el.classList.remove("below");
  el.style.visibility = "hidden";
  el.classList.add("on");

  const r = target.getBoundingClientRect();
  const box = el.getBoundingClientRect();
  const gap = 8;
  let top = r.top - box.height - gap;
  let below = false;
  if (top < 6) {
    top = r.bottom + gap;
    below = true;
    el.classList.add("below");
  }
  let left = r.left + r.width / 2 - box.width / 2;
  left = Math.max(6, Math.min(left, window.innerWidth - box.width - 6));
  el.style.top = `${Math.round(top)}px`;
  el.style.left = `${Math.round(left)}px`;
  el.style.visibility = "visible";
  TIP.target = target;
}

function hideTip() {
  clearTimeout(TIP.showTimer);
  clearTimeout(TIP.hideTimer);
  TIP.showTimer = null;
  TIP.hideTimer = null;
  TIP.target = null;
  if (TIP.el) TIP.el.classList.remove("on");
}

function scheduleTip(target, text) {
  clearTimeout(TIP.showTimer);
  clearTimeout(TIP.hideTimer);
  TIP.showTimer = setTimeout(() => showTip(target, text), 280);
}

// 移出时先等 120ms 再隐藏：避免"离开旧按钮"把"进入新按钮"的计时器清掉
function scheduleTipHide() {
  clearTimeout(TIP.showTimer);
  clearTimeout(TIP.hideTimer);
  TIP.hideTimer = setTimeout(hideTip, 120);
}

function tipText(el) {
  if (el.dataset.noTip === "1") return "";
  const native = el.getAttribute("title");
  if (native) el.removeAttribute("title");   // 用自绘气泡，去掉系统 tooltip
  return el.dataset.tip || native || el.getAttribute("aria-label") || "";
}

const TIP_SELECTOR = 'button, a, [role="button"], input[type="checkbox"]';

document.addEventListener("mouseover", (e) => {
  const el = e.target.closest(TIP_SELECTOR);
  if (!el || el.disabled) return hideTip();
  const text = tipText(el);
  if (!text) return hideTip();
  scheduleTip(el, text);
});

document.addEventListener("mouseout", (e) => {
  const el = e.target.closest(TIP_SELECTOR);
  if (!el) return;
  if (el.contains(e.relatedTarget)) return;
  scheduleTipHide();
});

document.addEventListener("focusin", (e) => {
  const el = e.target.closest(TIP_SELECTOR);
  if (!el) return;
  const text = tipText(el);
  if (text) showTip(el, text);
});

document.addEventListener("focusout", hideTip);
document.addEventListener("click", hideTip);
window.addEventListener("scroll", hideTip, true);
window.addEventListener("resize", hideTip);

/* ---------------- 界面自动刷新：服务端静态文件一变就重载 ---------------- */
(function watchAssets() {
  let current = null;
  async function ping() {
    try {
      const r = await api("/api/version");
      if (!r || !r.v) return;
      const label = $("#ui-version");
      if (label) label.textContent = `v${r.version || "1.0.0"} · 界面 ${r.v}`;
      if (current === null) {
        current = r.v;
        return;
      }
      if (r.v !== current) {
        current = r.v;
        location.reload();
      }
    } catch {}
  }
  setInterval(ping, 4000);
  ping();
})();

// 手动刷新入口（改完样式立即看到效果，不用重启窗口）
const reloadBtn = $("#reload-ui");
if (reloadBtn) reloadBtn.addEventListener("click", () => location.reload());

/* ---------------- 桌面壳：自绘窗口按钮 ---------------- */
if (window.desktop && window.desktop.windowControls) {
  const wc = window.desktop.windowControls;
  const maxBtn = $("#win-max");
  $("#win-min").addEventListener("click", () => wc.min());
  maxBtn.addEventListener("click", () => wc.max());
  $("#win-close").addEventListener("click", () => wc.close());
  if (wc.onState) {
    wc.onState((isMax) => {
      maxBtn.title = isMax ? "还原" : "最大化";
      maxBtn.setAttribute("aria-label", maxBtn.title);
      maxBtn.dataset.tip = maxBtn.title;
      maxBtn.innerHTML = isMax
        ? `<svg viewBox="0 0 12 12" aria-hidden="true" width="12" height="12">
             <rect x="2.4" y="3.6" width="6" height="6" fill="none" stroke="currentColor" stroke-width="1.1"/>
             <path d="M4.2 3.6V2.4h5.4v5.4H8.4" fill="none" stroke="currentColor" stroke-width="1.1"/>
           </svg>`
        : `<svg viewBox="0 0 12 12" aria-hidden="true" width="12" height="12">
             <rect x="2.6" y="2.6" width="6.8" height="6.8" fill="none" stroke="currentColor" stroke-width="1.1"/>
           </svg>`;
    });
  }
}

/* ---------------- 输入框 ---------------- */
function autoGrow() {
  const t = $("#input");
  t.style.height = "auto";
  t.style.height = Math.min(t.scrollHeight, 180) + "px";
}

/* 窄屏下换一条更短的占位提示，避免挤成两行 */
function syncPlaceholder() {
  const narrow = window.innerWidth <= 820;
  $("#input").placeholder = narrow
    ? "说点什么…（可粘贴截图）"
    : "说点什么…（Enter 发送，Shift+Enter 换行，可直接粘贴截图）";
}
window.addEventListener("resize", syncPlaceholder);
syncPlaceholder();

/* ---------------- 设置 ---------------- */
/* ---------------- 自绘下拉：包住原生 select，值仍走 select.value ---------------- */
function enhanceSelect(sel) {
  if (!sel || sel.dataset.enhanced) return;
  sel.dataset.enhanced = "1";
  const wrap = document.createElement("div");
  wrap.className = "cselect";
  sel.parentNode.insertBefore(wrap, sel);
  wrap.appendChild(sel);

  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "cselect-trigger";
  btn.setAttribute("aria-haspopup", "listbox");
  btn.setAttribute("aria-expanded", "false");
  btn.innerHTML = `<span class="cs-label"></span><i class="cs-chev" aria-hidden="true"></i>`;

  const menu = document.createElement("div");
  menu.className = "cselect-menu";
  menu.setAttribute("role", "listbox");
  menu.hidden = true;
  wrap.append(btn, menu);

  const label = btn.querySelector(".cs-label");
  const current = () => {
    const opt = sel.options[sel.selectedIndex];
    if (!opt) return sel.dataset.placeholder || "请选择…";
    return opt.textContent.trim() || (sel.dataset.placeholder || "请选择…");
  };
  const sync = () => { label.textContent = current(); };

  const draw = () => {
    menu.innerHTML = "";
    [...sel.options].forEach((opt, i) => {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "cs-option";
      item.setAttribute("role", "option");
      item.setAttribute("aria-selected", i === sel.selectedIndex ? "true" : "false");
      item.innerHTML = `<span>${opt.textContent.trim()}</span><i class="cs-check" aria-hidden="true"></i>`;
      item.onclick = () => {
        sel.selectedIndex = i;
        sel.dispatchEvent(new Event("change", { bubbles: true }));
        sync();
        close();
        btn.focus();
      };
      menu.appendChild(item);
    });
  };

  const open = () => {
    draw();
    sync();
    menu.hidden = false;
    wrap.classList.add("open");
    btn.setAttribute("aria-expanded", "true");
    const active = menu.querySelector('[aria-selected="true"]') || menu.firstElementChild;
    if (active) active.classList.add("active");
  };
  const close = () => {
    menu.hidden = true;
    wrap.classList.remove("open");
    btn.setAttribute("aria-expanded", "false");
  };

  btn.onclick = () => (menu.hidden ? open() : close());
  btn.onkeydown = (e) => {
    if (e.key === "ArrowDown" || e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      if (menu.hidden) open();
      else {
        const idx = Math.min(sel.selectedIndex + 1, sel.options.length - 1);
        sel.selectedIndex = idx;
        sel.dispatchEvent(new Event("change", { bubbles: true }));
        sync();
        draw();
      }
    } else if (e.key === "Escape") {
      close();
    }
  };
  document.addEventListener("click", (e) => {
    if (!wrap.contains(e.target)) close();
  });
  sel.addEventListener("change", sync);
  sync();
  sel._syncCustom = sync;
}

function enhanceAllSelects() {
  document.querySelectorAll("select").forEach(enhanceSelect);
}

function syncCustomSelects() {
  document.querySelectorAll("select[data-enhanced]").forEach((s) => {
    if (s._syncCustom) s._syncCustom();
  });
}

function switchSettingsPane(name) {
  document.querySelectorAll(".set-tab").forEach((t) => {
    const on = t.dataset.pane === name;
    t.classList.toggle("active", on);
    t.setAttribute("aria-selected", on ? "true" : "false");
  });
  document.querySelectorAll(".set-pane").forEach((p) => {
    p.hidden = p.dataset.pane !== name;
  });
}

async function openSettings() {
  const cfg = await api("/api/config");
  $("#cfg-base").value = cfg.base_url || "";
  $("#cfg-model").value = cfg.model || "";
  $("#cfg-key").value = "";
  $("#cfg-key").placeholder = cfg.has_key ? `已保存（${cfg.key_hint}），留空则不修改` : "sk-…";
  $("#cfg-note").textContent = "";
  $("#cfg-enter").value = localStorage.getItem("df.enter") || "enter";
  $("#cfg-tools").value = localStorage.getItem("df.tools") || "standard";
  $("#cfg-collapse").value = localStorage.getItem("df.collapse") || "completion";
  syncCustomSelects();
  $("#settings-modal").hidden = false;
  switchSettingsPane(state.settingsPane || "general");
  await refreshSkills();
  await loadProviders().catch(() => {});
  refreshPlugins().catch(() => {});
  refreshBackups().catch(() => {});
  loadDesktopPrefs().catch(() => {});
  $("#cfg-base").focus();
}

async function saveSettings() {
  let base = $("#cfg-base").value.trim().replace(/\/+$/, "");
  // 只填域名时自动补 /v1，省得记路径
  if (base && !/\/v\d+[a-z0-9]*$/i.test(base) && !/\/chat\/completions$/i.test(base)) {
    base += "/v1";
  }
  const body = {
    base_url: base,
    model: $("#cfg-model").value.trim(),
  };
  const key = $("#cfg-key").value.trim();
  if (key) body.api_key = key;
  const note = $("#cfg-note");

  // 保存前先探一次：地址错 / key 错就别把坏配置写进去
  if (base) {
    note.textContent = "正在校验地址与 key…";
    const probe = await api("/api/models/probe", {
      method: "POST",
      body: JSON.stringify({ base_url: base, api_key: key, provider: $("#cfg-provider").value || "" }),
    }).catch((err) => ({ ok: false, error: err.message }));
    if (!probe.ok && !(probe.models && probe.models.length)) {
      note.textContent = "未保存：" + (probe.error || "这个地址拉不到模型列表，检查地址和 key");
      return;
    }
    if (!body.model && probe.models && probe.models.length) {
      body.model = probe.models[0];
      $("#cfg-model").value = body.model;
    }
  }

  const r = await api("/api/config", { method: "POST", body: JSON.stringify(body) });
  localStorage.setItem("df.enter", $("#cfg-enter").value);
  localStorage.setItem("df.tools", $("#cfg-tools").value);
  localStorage.setItem("df.collapse", $("#cfg-collapse").value);
  applyToolDetail();
  $("#cfg-note").textContent = r.online ? "已保存，正在切换进入对话模式…" : "已保存（没有 key，仍是本地规则模式）";
  await loadState();
  if (r.online) setTimeout(() => { $("#settings-modal").hidden = true; newChat(); }, 700);
}

/* ---------------- 产出物 ---------------- */
async function openOutputs() {
  const { files } = await api("/api/outputs");
  const box = $("#outputs-list");
  box._files = files;
  box.innerHTML = files.length
    ? `<div class="out-toolbar">
         <label class="out-all"><input type="checkbox" id="out-all"> 全选</label>
         <span class="out-count" id="out-count">已选 0 项</span>
         <span class="spacer"></span>
         <button id="out-zip" class="btn-ghost" disabled>打包下载</button>
         <button id="out-del" class="btn-ghost danger" disabled>删除</button>
       </div>` + files.map((f, i) => `<div class="out-row">
        <input type="checkbox" class="out-pick" data-i="${i}" aria-label="选择 ${esc(f.name)}">
        <span class="n">${esc(f.name)}</span>
        <span class="meta">${f.size} KB · ${f.time}</span>
        <button class="btn-ghost preview" data-i="${i}">预览</button>
        <button class="btn-ghost fav" data-i="${i}">收藏</button>
        <a href="/api/file?path=${encodeURIComponent(f.path)}" target="_blank" rel="noreferrer">打开</a>
      </div>`).join("")
    : `<div class="out-row"><span class="n">还没有生成记录</span></div>`;

  box.querySelectorAll(".preview").forEach((b) => {
    b.onclick = () => {
      const f = box._files[Number(b.dataset.i)];
      $("#outputs-modal").hidden = true;
      previewFile(f);
    };
  });
  box.querySelectorAll(".fav").forEach((b) => {
    b.onclick = () => favoriteFile(box._files[Number(b.dataset.i)]);
  });

  const picked = () => [...box.querySelectorAll(".out-pick:checked")].map((c) => box._files[Number(c.dataset.i)].path);
  const sync = () => {
    const n = picked().length;
    $("#out-count").textContent = `已选 ${n} 项`;
    $("#out-zip").disabled = n === 0;
    $("#out-del").disabled = n === 0;
    $("#out-all").checked = n > 0 && n === box._files.length;
  };
  box.querySelectorAll(".out-pick").forEach((c) => (c.onchange = sync));
  if ($("#out-all")) {
    $("#out-all").onchange = (e) => {
      box.querySelectorAll(".out-pick").forEach((c) => (c.checked = e.target.checked));
      sync();
    };
  }
  if ($("#out-zip")) {
    $("#out-zip").onclick = async () => {
      const btn = $("#out-zip");
      btn.disabled = true;
      btn.textContent = "打包中…";
      const r = await api("/api/outputs/zip", { method: "POST", body: JSON.stringify({ paths: picked() }) });
      btn.textContent = "打包下载";
      btn.disabled = false;
      if (r.ok) {
        window.open("/api/file?path=" + encodeURIComponent(r.path), "_blank");
        setComposerHint(`已打包 ${picked().length} 个文件`);
      } else {
        setComposerHint("打包失败：" + (r.error || ""));
      }
    };
  }
  if ($("#out-del")) {
    $("#out-del").onclick = async () => {
      const list = picked();
      const ok = await askConfirm({ title: "删除产出物", text: `删除选中的 ${list.length} 个文件？不可恢复。`, okText: "删除" });
      if (!ok) return;
      const r = await api("/api/outputs/delete", { method: "POST", body: JSON.stringify({ paths: list }) });
      if (r.ok) {
        setComposerHint(`已删除 ${r.removed} 个文件`);
        $("#outputs-modal").hidden = true;
        openOutputs();
      }
    };
  }
  $("#outputs-modal").hidden = false;
}

/* ---------------- 技能管理（在设置里） ---------------- */
async function openSkills() {
  await openSettings();
  $("#skills-list").scrollIntoView({ block: "nearest" });
}

async function refreshSkills() {
  const box = $("#skills-list");
  let skills = [];
  try {
    skills = (await api("/api/skills")).skills || [];
  } catch (err) {
    box.innerHTML = `<div class="empty">读取技能失败：${esc(err.message)}</div>`;
    return;
  }
  if (!skills.length) {
    box.innerHTML = `<div class="empty">还没有技能。点「安装技能」选一个 <code>SKILL.md</code>，或把 .md / .zip 拖进来。</div>`;
    return;
  }
  box.innerHTML = skills.map((s) => `
    <div class="skill-row" data-id="${esc(s.id)}">
      <div class="sk-main">
        <div class="sk-name">${esc(s.name)}</div>
        <div class="sk-desc">${esc(s.description || "（没有描述）")}${s.chars ? ` · ${s.chars} 字` : ""}</div>
      </div>
      <button class="sk-btn sk-view">查看</button>
      <button class="sk-btn sk-del danger">删除</button>
      <button class="sk-switch${s.enabled ? " on" : ""}" role="switch"
              aria-checked="${s.enabled}" title="${s.enabled ? "已启用，点一下停用" : "已停用，点一下启用"}">
        <span></span>
      </button>
    </div>`).join("");

  box.querySelectorAll(".skill-row").forEach((row) => {
    const id = row.dataset.id;
    row.querySelector(".sk-switch").onclick = async () => {
      const on = !row.querySelector(".sk-switch").classList.contains("on");
      const r = await api("/api/skills/toggle", {
        method: "POST",
        body: JSON.stringify({ id, enabled: on }),
      });
      if (r.skills) {
        await refreshSkills();
        setComposerHint(on ? `已启用：${id}` : `已停用：${id}`);
      }
    };
    row.querySelector(".sk-view").onclick = async () => {
      const r = await api("/api/skills/read?id=" + encodeURIComponent(id));
      openPreview(id, "SKILL.md", `<pre>${esc(r.text || "（空）")}</pre>`, "");
      $("#preview-download").style.display = "none";
    };
    row.querySelector(".sk-del").onclick = async (e) => {
      e.stopPropagation();
      const ok = await askConfirm({
        title: "删除技能",
        text: `删除「${id}」？目录会被整个移除，不能恢复。`,
        okText: "删除",
      });
      if (!ok) return;
      await api("/api/skills/delete", { method: "POST", body: JSON.stringify({ id }) });
      await refreshSkills();
      setComposerHint("已删除技能：" + id);
    };
  });
}

async function installSkillFile(file) {
  if (!file) return;
  const dataUrl = await fileToDataUrl(file);
  const r = await api("/api/skills/install", {
    method: "POST",
    body: JSON.stringify({ name: file.name, filename: file.name, dataUrl }),
  });
  if (!r.ok) {
    setComposerHint("安装失败：" + (r.error || "未知错误"));
    return;
  }
  await refreshSkills();
  setComposerHint("已安装技能：" + (r.id || ""));
  $("#settings-modal").hidden = true;
}

/* ---------------- 全局快捷键 ---------------- */
document.addEventListener("keydown", (e) => {
  const mod = e.ctrlKey || e.metaKey;
  if (!mod) return;
  const key = (e.key || "").toLowerCase();
  if (key === "k") {
    e.preventDefault();
    $("#search").focus();
    $("#search").select();
  } else if (key === "n" && !e.shiftKey) {
    e.preventDefault();
    newChat();
  } else if (key === "n" && e.shiftKey) {
    e.preventDefault();
    openSettings();
    switchSettingsPane("general");
  } else if (key === "/") {
    e.preventDefault();
    openSettings();
    switchSettingsPane("general");
  }
});

/* ---------------- 桌面偏好（托盘 / 自启） ---------------- */
function paintSwitch(btn, on) {
  if (!btn) return;
  btn.classList.toggle("on", !!on);
  btn.setAttribute("aria-checked", on ? "true" : "false");
}

async function loadDesktopPrefs() {
  const box = $("#desk-prefs");
  const api = window.desktop && window.desktop.app;
  if (!box || !api) return;
  box.hidden = false;
  const openBtn = $("#backup-open");
  if (openBtn && window.desktop && window.desktop.reveal) openBtn.hidden = false;
  try {
    const p = await api.prefs();
    paintSwitch($("#pref-tray"), p.closeToTray);
    paintSwitch($("#pref-autostart"), p.autoStart);
  } catch { /* 老版本主进程没有这个接口就忽略 */ }
}

async function toggleDesktopPref(key, btn) {
  const api = window.desktop && window.desktop.app;
  if (!api) return;
  const next = !btn.classList.contains("on");
  paintSwitch(btn, next);
  try {
    await api.setPref({ [key]: next });
    setComposerHint(next ? "已开启" : "已关闭");
  } catch (err) {
    paintSwitch(btn, !next);
    setComposerHint("设置失败：" + err.message);
  }
}

/* ---------------- 模型快切 ---------------- */
let modelCache = null;

function renderModelList(filter) {
  const box = $("#model-list");
  if (!modelCache) {
    box.innerHTML = `<div class="mp-empty">读取模型列表…</div>`;
    return;
  }
  if (!modelCache.ok) {
    box.innerHTML = `<div class="mp-empty">${esc(modelCache.error || "拉不到模型列表")}</div>`;
    return;
  }
  const q = (filter || "").trim().toLowerCase();
  const rows = modelCache.rows || modelCache.models.map((m) => ({ id: m }));
  const items = rows.filter((r) => !q || r.id.toLowerCase().includes(q));
  if (!items.length) {
    box.innerHTML = `<div class="mp-empty">没有匹配的模型</div>`;
    return;
  }
  const initial = (name) => (name.replace(/[^a-zA-Z\u4e00-\u9fa5]/g, "")[0] || "?").toUpperCase();
  box.innerHTML = items.slice(0, 200).map((r) => {
    const on = r.id === modelCache.current;
    return `<button class="mp-item${on ? " on" : ""}" data-model="${esc(r.id)}">
      <span class="mp-ico">${esc(initial(r.id))}</span>
      <span class="mp-name">${esc(r.id)}</span>
      <i class="mp-check" aria-hidden="true"></i>
    </button>`;
  }).join("");

  box.querySelectorAll(".mp-item").forEach((btn) => {
    btn.onclick = async () => {
      const model = btn.dataset.model;
      btn.disabled = true;
      const r = await api("/api/config", { method: "POST", body: JSON.stringify({ model }) });
      btn.disabled = false;
      if (r.online !== undefined) {
        $("#model-chip").textContent = model;
        $("#model-chip").className = "chip" + (r.online ? " on" : "");
        modelCache.current = model;
        setComposerHint("已切换模型：" + model);
        closeModelPop();
        await loadState().catch(() => {});
      }
    };
  });
  const cur = box.querySelector(".mp-item.on");
  if (cur) cur.scrollIntoView({ block: "nearest" });

  const custom = $("#mp-custom");
  if (custom) {
    custom.onclick = () => {
      closeModelPop();
      openSettings();
      switchSettingsPane("model");    };
  }
}

async function openModelPop() {
  const pop = $("#model-pop");
  pop.hidden = false;
  $("#model-chip").setAttribute("aria-expanded", "true");
  hideTip();
  modelCache = null;
  renderModelList("");
  $("#model-search").value = "";
  setTimeout(() => $("#model-search").focus(), 30);
  try {
    modelCache = await api("/api/models");
  } catch (err) {
    modelCache = { ok: false, error: err.message, models: [], current: "" };
  }
  renderModelList($("#model-search").value);
}

function closeModelPop() {
  const pop = $("#model-pop");
  if (pop) pop.hidden = true;
  const chip = $("#model-chip");
  if (chip) chip.setAttribute("aria-expanded", "false");
}

/* 设置里拉取模型：随便填地址和 key 都能试，不用先保存 */
/* 供应商预设：选一个自动填地址与内置模型清单 */
let providersCache = null;

async function loadProviders() {
  if (providersCache) return providersCache;
  try {
    providersCache = (await api("/api/providers")).providers || [];
  } catch {
    providersCache = [];
  }
  const sel = $("#cfg-provider");
  if (sel && !sel.options.length) {
    sel.innerHTML = providersCache.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("");
    syncCustomSelects();
  }
  return providersCache;
}

function applyProvider(pid) {
  const p = (providersCache || []).find((x) => x.id === pid);
  if (!p) return;
  if (p.base) $("#cfg-base").value = p.base;
  const list = $("#model-options");
  if (list && p.models && p.models.length) {
    list.innerHTML = p.models.map((m) => `<option value="${esc(m)}"></option>`).join("");
    const cur = ($("#cfg-model").value || "").trim();
    if (!cur || !p.models.includes(cur)) $("#cfg-model").value = p.models[0];
  }
  const note = $("#cfg-model-count");
  if (note) {
    note.textContent = p.models && p.models.length
      ? `${p.name}：${p.models.length} 个常见型号可选，也可点「拉取模型列表」向官方要全量`
      : (p.hint || "填中转站地址与 key 后点「拉取模型列表」");
  }
}

async function fetchModelsForSettings(auto) {
  const btn = $("#cfg-fetch-models");
  const note = $("#cfg-model-count");
  const base = ($("#cfg-base").value || "").trim();
  const key = ($("#cfg-key").value || "").trim();
  if (!base) {
    if (!auto) note.textContent = "先填接口地址";
    return;
  }
  if (btn) { btn.disabled = true; btn.textContent = "拉取中…"; }
  if (note) note.textContent = "";
  const r = await api("/api/models/probe", {
    method: "POST",
    body: JSON.stringify({ base_url: base, api_key: key, provider: $("#cfg-provider").value || "" }),
  });
  if (btn) { btn.disabled = false; btn.textContent = "拉取模型列表"; }
  if (!r.ok) {
    if (note) note.textContent = "没拉到：" + (r.error || "接口不支持 /models");
    return;
  }
  const list = $("#model-options");
  if (list) list.innerHTML = r.models.map((m) => `<option value="${esc(m)}"></option>`).join("");
  if (note) {
    const extra = r.note ? `（${r.note}）` : "";
    note.textContent = `识别到 ${r.models.length} 个模型${r.base_url ? "（" + r.base_url + "）" : ""}${extra}，点模型名输入框可选`;
  }
  if (!$("#cfg-model").value.trim() && r.models.length) {
    $("#cfg-model").value = r.models[0];
  }
}

/* ---------------- 收藏夹 ---------------- */
let favData = null;

async function openFavorites() {
  $("#fav-modal").hidden = false;
  $("#fav-search").value = "";
  $("#fav-list").innerHTML = `<div class="empty">读取中…</div>`;
  try {
    favData = (await api("/api/favorites")).favorites || [];
  } catch (err) {
    $("#fav-list").innerHTML = `<div class="empty">读取失败：${esc(err.message)}</div>`;
    return;
  }
  renderFavorites("");
  $("#fav-search").focus();
}

const FAV_KIND = { docx: "Word", xlsx: "Excel", pptx: "PPT", pdf: "PDF" };

function renderFavorites(filter) {
  const box = $("#fav-list");
  if (!favData) return;
  const q = (filter || "").trim().toLowerCase();
  const list = favData.filter((f) => !q || f.name.toLowerCase().includes(q) || (f.note || "").toLowerCase().includes(q));
  $("#fav-count").textContent = list.length ? `共 ${list.length} 个收藏` : "";
  if (!list.length) {
    box.innerHTML = `<div class="empty">还没有收藏。生成文件后，在「历史记录」里点「收藏」就能存进来。</div>`;
    return;
  }
  box.innerHTML = list.map((f) => `
    <div class="fav-row" data-id="${esc(f.id)}">
      <span class="fav-kind">${esc(FAV_KIND[f.kind] || f.kind || "")}</span>
      <div class="fav-main">
        <div class="fav-name">${esc(f.name)}</div>
        <div class="fav-note">${esc(f.note || "（没有说明）")} · ${esc(f.created || "")}</div>
      </div>
      <button class="sk-btn fav-use">使用</button>
      <button class="sk-btn danger fav-del">删除</button>
    </div>`).join("");

  box.querySelectorAll(".fav-row").forEach((row) => {
    const item = list.find((f) => f.id === row.dataset.id);
    row.querySelector(".fav-use").onclick = () => useFavorite(item);
    row.querySelector(".fav-del").onclick = async () => {
      const ok = await askConfirm({ title: "删除收藏", text: `删除「${item.name}」？样本文件也会一起删掉。`, okText: "删除" });
      if (!ok) return;
      await api("/api/favorites/delete", { method: "POST", body: JSON.stringify({ id: item.id }) });
      favData = (await api("/api/favorites")).favorites || [];
      renderFavorites($("#fav-search").value);
    };
  });
}

/* 点「使用」：模板以附件卡片的形式挂在输入框上方，发给模型时带上它 */
function useFavorite(item) {
  if (!item) return;
  $("#fav-modal").hidden = true;
  if (!state.favPicks.some((f) => f.id === item.id)) {
    state.favPicks.push({ id: item.id, name: item.name, kind: item.kind });
  }
  renderFavChips();
  $("#input").focus();
  setComposerHint(`已选用模板：${item.name}（${FAV_KIND[item.kind] || item.kind}）`);
}

function renderFavChips() {
  const box = $("#fav-chips");
  if (!box) return;
  const list = state.favPicks || [];
  box.hidden = list.length === 0;
  box.innerHTML = list.map((f) => `
    <span class="fav-chip" data-id="${esc(f.id)}">
      <svg class="fav-chip-ico" viewBox="0 0 16 16" aria-hidden="true" width="13" height="13">
        <path d="M4.4 3.6h4.2c1 0 1.6.7 1.6 1.6v6.2H6c-1 0-1.6-.6-1.6-1.6z" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/>
        <path d="M10.2 5.2H12v6.2c0 1-.6 1.6-1.6 1.6H8.4" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/>
        <path d="M6.4 1.6v3" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>
      </svg>
      <span class="fav-chip-tag">引用模板</span>
      <span class="fav-chip-name">${esc(f.name)}</span>
      <button class="fav-chip-x" title="移除" aria-label="移除">×</button>
    </span>`).join("");
  box.querySelectorAll(".fav-chip-x").forEach((b) => {
    b.onclick = (e) => {
      e.stopPropagation();
      const id = b.closest(".fav-chip").dataset.id;
      state.favPicks = state.favPicks.filter((f) => f.id !== id);
      renderFavChips();
    };
  });
}

async function favoriteFile(file) {
  const name = await askInput({
    title: "收藏这个成品",
    value: file.name.replace(/\.[^.]+$/, ""),
    placeholder: "给这份模板起个名字，比如：请假条标准版",
    okText: "收藏",
  });
  if (name === null) return;
  const r = await api("/api/favorites/add", {
    method: "POST",
    body: JSON.stringify({ path: file.path, name: name.trim() || file.name }),
  });
  if (!r.ok) {
    setComposerHint("收藏失败：" + (r.error || ""));
    return;
  }
  setComposerHint("已收藏：" + (name.trim() || file.name));
  favData = r.favorites || favData;
}

/* ---------------- 会话导入导出 ---------------- */
async function exportSessions() {
  const r = await api("/api/sessions/export");
  if (!r.ok) {
    setComposerHint("导出失败：" + (r.error || "没有会话"));
    return;
  }
  window.open("/api/file?path=" + encodeURIComponent(r.path), "_blank");
  setComposerHint(`已导出 ${r.count} 个会话`);
}

async function importSessionsFile(file) {
  if (!file) return;
  const dataUrl = await fileToDataUrl(file);
  const r = await api("/api/sessions/import", { method: "POST", body: JSON.stringify({ dataUrl }) });
  if (!r.ok) {
    setComposerHint("导入失败：" + (r.error || ""));
    return;
  }
  setComposerHint(`导入完成：新增 ${r.added} 个，跳过 ${r.skipped} 个`);
  await refreshSessions();
}

/* ---------------- 插件 ---------------- */
async function refreshPlugins() {
  const box = $("#plugin-list");
  let list = [];
  try {
    list = (await api("/api/plugins")).plugins || [];
  } catch (err) {
    box.innerHTML = `<div class="empty">读取插件失败：${esc(err.message)}</div>`;
    return;
  }
  $("#plugin-hint").textContent = list.length ? `共 ${list.length} 个插件` : "还没有插件";
  if (!list.length) {
    box.innerHTML = `<div class="empty">把插件压缩包拖进来，或点「安装（.zip）」。<br>一个插件 = plugin.json + tool.py。</div>`;
    return;
  }
  box.innerHTML = list.map((p) => `
    <div class="skill-row" data-id="${esc(p.id)}">
      <div class="sk-main">
        <div class="sk-name">${esc(p.name)}${p.exists ? "" : "（缺少入口脚本）"}</div>
        <div class="sk-desc">${esc(p.description || "（没有描述）")} · ${esc(p.entry)}</div>
      </div>
      <button class="sk-btn pl-del danger">删除</button>
      <button class="sk-switch${p.enabled ? " on" : ""}" role="switch" aria-checked="${p.enabled}"><span></span></button>
    </div>`).join("");

  box.querySelectorAll(".skill-row").forEach((row) => {
    const id = row.dataset.id;
    row.querySelector(".sk-switch").onclick = async () => {
      const on = !row.querySelector(".sk-switch").classList.contains("on");
      const r = await api("/api/plugins/toggle", { method: "POST", body: JSON.stringify({ id, enabled: on }) });
      if (r.ok) {
        await refreshPlugins();
        setComposerHint(`${on ? "已启用" : "已停用"}插件：${id}`);
      }
    };
    row.querySelector(".pl-del").onclick = async () => {
      const ok = await askConfirm({ title: "删除插件", text: `删除「${id}」？目录会被整个移除。`, okText: "删除" });
      if (!ok) return;
      await api("/api/plugins/delete", { method: "POST", body: JSON.stringify({ id }) });
      await refreshPlugins();
      setComposerHint("已删除插件：" + id);
    };
  });
}

async function installPluginFile(file) {
  if (!file) return;
  const dataUrl = await fileToDataUrl(file);
  const r = await api("/api/plugins/install", {
    method: "POST",
    body: JSON.stringify({ name: file.name, filename: file.name, dataUrl }),
  });
  if (!r.ok) {
    setComposerHint("安装失败：" + (r.error || "未知错误"));
    return;
  }
  await refreshPlugins();
  setComposerHint("已安装插件：" + (r.id || ""));
}

/* ---------------- 备份与恢复 ---------------- */
function fmtSize(n) {
  if (!n) return "0 KB";
  return n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
}

async function refreshBackups() {
  const box = $("#backup-list");
  let list = [];
  try {
    list = (await api("/api/backups")).backups || [];
  } catch (err) {
    box.innerHTML = `<div class="empty">读取备份失败：${esc(err.message)}</div>`;
    return;
  }
  $("#backup-hint").textContent = list.length ? `共 ${list.length} 份备份` : "还没有备份";
  if (!list.length) {
    box.innerHTML = `<div class="empty">点「立即备份」生成第一份。</div>`;
    return;
  }
  box.innerHTML = list.map((b) => `
    <div class="backup-row" data-name="${esc(b.name)}">
      <div class="bk-main">
        <div class="bk-name">${esc(b.time)}</div>
        <div class="bk-sub">${esc(b.name)} · ${fmtSize(b.size)}</div>
      </div>
      <button class="sk-btn bk-restore">恢复</button>
    </div>`).join("");

  box.querySelectorAll(".backup-row").forEach((row) => {
    const name = row.dataset.name;
    row.querySelector(".bk-restore").onclick = async () => {
      const ok = await askConfirm({
        title: "恢复这份备份",
        text: `用 ${name} 覆盖当前 data/ ？恢复前会自动备份当前数据，恢复后需要刷新界面。`,
        okText: "恢复",
      });
      if (!ok) return;
      row.querySelector(".bk-restore").disabled = true;
      const r = await api("/api/backup/restore", { method: "POST", body: JSON.stringify({ name }) });
      row.querySelector(".bk-restore").disabled = false;
      if (!r.ok) {
        setComposerHint("恢复失败：" + (r.error || "未知错误"));
        return;
      }
      setComposerHint("已恢复：" + name);
      await refreshBackups();
    };
  });
}

async function openLogsPanel() {
  const r = await api("/api/logs?name=main");
  openPreview("运行日志", "desktop-main.log", `<pre class="log-pre">${esc(r.text || "（空）")}</pre>`, "");
  const dl = $("#preview-download");
  if (dl) dl.style.display = "none";
}

async function createBackup() {
  const btn = $("#backup-now");
  btn.disabled = true;
  btn.textContent = "备份中…";
  const r = await api("/api/backup/create", { method: "POST" });
  btn.disabled = false;
  btn.textContent = "立即备份";
  if (!r.ok) {
    setComposerHint("备份失败：" + (r.error || "未知错误"));
    return;
  }
  setComposerHint("备份完成");
  await refreshBackups();
}

/* ---------------- 弹窗统一关闭 ---------------- */
function ensureModalClose() {
  document.querySelectorAll(".modal-card").forEach((card) => {
    // 已经有自己关闭按钮的（如设置的 .set-x）不再重复加
    if (card.querySelector(".modal-x, .set-x, [data-modal-close]")) return;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "modal-x";
    btn.textContent = "✕";
    btn.setAttribute("aria-label", "关闭");
    btn.addEventListener("click", () => {
      const modal = card.closest(".modal");
      if (modal) modal.hidden = true;
    });
    card.appendChild(btn);
  });
}

function closeTopModal() {
  const open = [...document.querySelectorAll(".modal")].filter((m) => !m.hidden);
  if (!open.length) return false;
  open[open.length - 1].hidden = true;
  return true;
}

/* ---------------- 启动 ---------------- */
async function loadState() {
  const s = await api("/api/state");
  state.online = s.online;
  const badge = $("#mode-badge");
  if (badge) {
    // 在线时顶栏的模型 chip 已经说明一切，底部不再重复；只在离线降级时才提示
    badge.hidden = !!s.online;
    badge.className = "mode-badge " + (s.online ? "online" : "offline");
    badge.textContent = s.online ? "" : "○ 本地规则模式（未配模型）";
  }
  $("#model-chip").textContent = s.online ? s.model : "未配置模型";
  $("#model-chip").className = "chip" + (s.online ? " on" : "");
  $("#welcome-foot") && ($("#welcome-foot").textContent =
    s.online ? "也可以在下方用自然语言提需求。" : "模板表单和知识检索可以离线使用。");
  $("#composer-hint").textContent = s.online
    ? ""
    : "本地模式：试试「模板」「查 年假」「生成请假条 姓名=王五 …」";
}

async function boot() {
  try {
    await loadState();
  } catch (e) {
    $("#messages").innerHTML = `<div class="welcome"><h1>服务没连上</h1>
      <p>请确认 <code>agent/server.py</code> 还在运行，然后刷新页面。</p></div>`;
    return;
  }
  await refreshSessions();
  if (state.sessionId && localStorage.getItem("df.session")) {
    try { await openSession(state.sessionId); return; } catch { /* 会话不存在就新建 */ }
  }
  welcome();
}

$("#send").addEventListener("click", () => {
  if (state.busy && state.controller) {
    state.controller.abort();
    setComposerHint("已请求停止…");
    return;
  }
  send();
});
$("#input").addEventListener("input", autoGrow);

async function forkSession(displayIndex) {
  const { session } = await api("/api/session/fork", {
    method: "POST",
    body: JSON.stringify({ id: state.sessionId, index: displayIndex }),
  });
  if (!session) {
    setComposerHint("分支失败：目标消息不可用");
    return;
  }
  await openSession(session.id);
  setComposerHint("已分支到新会话：" + session.title);
}

/* 复制回答 / 重新生成 / 分支 */
document.addEventListener("click", async (e) => {
  const regen = e.target.closest(".msg-actions .regen");
  if (regen) {
    regenerate();
    return;
  }
  const fork = e.target.closest(".msg-actions .fork");
  if (fork) {
    const rows = [...document.querySelectorAll(".row.assistant")];
    const idx = rows.indexOf(fork.closest(".row"));
    const displayIndex = fork.closest(".row").dataset.displayIndex;
    await forkSession(idx >= 0 ? displayIndex : undefined);
    return;
  }
  const quote = e.target.closest(".msg-actions .quote");
  if (quote) {
    const row = quote.closest(".row");
    const mdEl = row ? row.querySelector(".md") : null;
    let text = "";
    if (mdEl) {
      const clone = mdEl.cloneNode(true);
      clone.querySelectorAll(".thinking, .tools, .md-tools, .tool").forEach((n) => n.remove());
      text = clone.textContent || "";
    }
    const short = text.replace(/\s+/g, " ").trim().slice(0, 160);
    if (!short) return;
    const input = $("#input");
    input.value = (input.value ? input.value + "\n\n" : "") + `> 引用：${short}\n\n`;
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
    autoGrow(input);
    return;
  }
  const btn = e.target.closest(".msg-actions .copy");
  if (!btn) return;
  const row = btn.closest(".row");
  const text = row ? row.querySelector(".md").innerText : "";
  try {
    await navigator.clipboard.writeText(text);
    btn.textContent = "已复制";
    setTimeout(() => (btn.textContent = "复制"), 1400);
  } catch {
    btn.textContent = "复制失败";
    setTimeout(() => (btn.textContent = "复制"), 1400);
  }
});

/* 回到底部 */
$("#jump").addEventListener("click", () => scrollBottom(true));
$("#messages").addEventListener("scroll", () => {
  const m = $("#messages");
  if (m.scrollHeight - m.scrollTop - m.clientHeight < 90) $("#jump").hidden = true;
});

/* 窄屏：侧栏抽屉 */
function toggleDrawer(open) {
  const sb = document.querySelector(".sidebar");
  const bd = $("#drawer-backdrop");
  sb.classList.toggle("open", open);
  bd.hidden = !open;
}
$("#menu").addEventListener("click", () => toggleDrawer(!document.querySelector(".sidebar").classList.contains("open")));
$("#drawer-backdrop").addEventListener("click", () => toggleDrawer(false));

/* 搜索（标题即时过滤 + 正文异步搜） */
let searchTimer = null;
$("#search").addEventListener("input", () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => refreshSessions().catch(() => {}), 180);
});

/* 主题 */
$("#theme-toggle").addEventListener("click", () => {
  applyTheme(document.documentElement.dataset.theme === "light" ? "dark" : "light", true);
});

/* 预览关闭 */
$("#preview-close").addEventListener("click", () => ($("#preview-modal").hidden = true));

/* 图片：按钮 / 粘贴 / 拖入 */
$("#attach").addEventListener("click", () => $("#file-input").click());
$("#file-input").addEventListener("change", (e) => {
  addFiles(e.target.files);
  e.target.value = "";
});
$("#input").addEventListener("paste", (e) => {
  const files = e.clipboardData && e.clipboardData.files;
  if (files && files.length) {
    e.preventDefault();
    addFiles(files);
  }
});
(() => {
  // 整窗拖拽：拖到窗口任何位置都能加附件
  const ov = $("#drop-overlay");
  let depth = 0;
  const show = (on) => ov && ov.classList.toggle("on", on);
  window.addEventListener("dragenter", (e) => {
    if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes("Files")) return;
    e.preventDefault();
    depth += 1;
    show(true);
  });
  window.addEventListener("dragover", (e) => {
    if (e.dataTransfer) e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
  });
  window.addEventListener("dragleave", () => {
    depth -= 1;
    if (depth <= 0) { depth = 0; show(false); }
  });
  window.addEventListener("drop", (e) => {
    e.preventDefault();
    depth = 0;
    show(false);
    addFiles(e.dataTransfer && e.dataTransfer.files);
  });
})();

/* 正文里的外链：交给系统浏览器，不要顶掉当前窗口 */
document.addEventListener("click", (e) => {
  const a = e.target.closest(".md a[href]");
  if (!a) return;
  const href = a.getAttribute("href") || "";
  if (!/^https?:/i.test(href)) return;
  e.preventDefault();
  window.open(href, "_blank");
});

/* 点图放大 */
document.addEventListener("click", (e) => {
  const img = e.target.closest("[data-zoom], .msg-images img, .md-img");
  if (img && img.tagName === "IMG") {
    e.preventDefault();
    openLightbox(img.src);
  }
});
$("#lightbox-close").addEventListener("click", () => ($("#lightbox").hidden = true));
$("#lightbox").addEventListener("click", (e) => {
  if (e.target.id === "lightbox") $("#lightbox").hidden = true;
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    ["#lightbox", "#settings-modal", "#outputs-modal", "#preview-modal", "#fav-modal"].forEach((sel) => {
      const el = $(sel);
      if (el) el.hidden = true;
    });
  }
});
$("#input").addEventListener("keydown", (e) => {
  if (e.key !== "Enter") return;
  const mode = localStorage.getItem("df.enter") || "enter";
  if (mode === "ctrl") {
    if (e.ctrlKey || e.metaKey) { e.preventDefault(); send(); }
    return;
  }
  if (!e.shiftKey && !e.ctrlKey && !e.metaKey) { e.preventDefault(); send(); }
});

/* 轮次导航按钮 */
$("#turn-prev").addEventListener("click", () => jumpTurn(-1));
$("#turn-next").addEventListener("click", () => jumpTurn(1));
$("#messages").addEventListener("scroll", () => {
  clearTimeout(updateTurnNav._t);
  updateTurnNav._t = setTimeout(() => {
    const users = [...document.querySelectorAll(".row.user")];
    if (!users.length) return;
    const top = $("#messages").scrollTop + 8;
    let idx = users.findIndex((u) => u.offsetTop >= top);
    if (idx < 0) idx = users.length - 1;
    state.turnIndex = idx + 1;
    updateTurnNav();
  }, 120);
});
$("#new-chat").addEventListener("click", newChat);
$("#open-settings").addEventListener("click", openSettings);
$("#open-settings-2").addEventListener("click", openSettings);
$("#cfg-cancel").addEventListener("click", () => ($("#settings-modal").hidden = true));
$("#cfg-close").addEventListener("click", () => ($("#settings-modal").hidden = true));
document.querySelectorAll(".set-tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    state.settingsPane = tab.dataset.pane;
    switchSettingsPane(tab.dataset.pane);
  });
});
$("#cfg-fetch-models").addEventListener("click", () => fetchModelsForSettings(false));
$("#cfg-provider").addEventListener("change", (e) => applyProvider(e.target.value));
$("#cfg-base").addEventListener("blur", () => {
  const v = ($("#cfg-base").value || "").trim();
  if (v && /^https?:\/\//i.test(v) && !$("#model-options").children.length) {
    fetchModelsForSettings(true);
  }
});
$("#cfg-save").addEventListener("click", saveSettings);

/* 测试连接：用表单里的值试一次极短的补全 */
$("#cfg-test").addEventListener("click", async () => {
  const btn = $("#cfg-test");
  const note = $("#cfg-note");
  btn.disabled = true;
  note.textContent = "正在测试…";
  try {
    const r = await api("/api/test", {
      method: "POST",
      body: JSON.stringify({
        base_url: $("#cfg-base").value.trim() || undefined,
        model: $("#cfg-model").value.trim() || undefined,
        api_key: $("#cfg-key").value.trim() || undefined,
      }),
    });
    note.textContent = r.ok
      ? `连接正常：${r.ms}ms，模型 ${r.model}，回复「${r.reply || "（空）"}」`
      : `连接失败：${r.error}`;
  } catch (e) {
    note.textContent = "测试失败：" + e.message;
  } finally {
    btn.disabled = false;
  }
});
$("#open-outputs").addEventListener("click", openOutputs);
$("#outputs-close").addEventListener("click", () => ($("#outputs-modal").hidden = true));
document.addEventListener("click", (e) => {
  if (e.target.classList.contains("modal")) e.target.hidden = true;
});

document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  const modelPop = $("#model-pop");
  if (modelPop && !modelPop.hidden) return closeModelPop();
  closeTopModal();
});

enhanceAllSelects();
ensureModalClose();
$("#model-chip").addEventListener("click", (e) => {
  e.stopPropagation();
  if ($("#model-pop").hidden) openModelPop();
  else closeModelPop();
});
$("#model-search").addEventListener("input", (e) => renderModelList(e.target.value));
$("#model-search").addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeModelPop();
  if (e.key === "Enter") {
    const first = document.querySelector("#model-list .mp-item");
    if (first) first.click();
  }
});
document.addEventListener("click", (e) => {
  if (!e.target.closest("#model-pop") && !e.target.closest("#model-chip")) closeModelPop();
});
$("#open-favorites").addEventListener("click", openFavorites);
$("#fav-close").addEventListener("click", () => ($("#fav-modal").hidden = true));
$("#fav-search").addEventListener("input", (e) => renderFavorites(e.target.value));
$("#sessions-export").addEventListener("click", exportSessions);
$("#sessions-import").addEventListener("click", () => $("#sessions-file").click());
$("#sessions-file").addEventListener("change", async (e) => {
  const f = e.target.files && e.target.files[0];
  e.target.value = "";
  await importSessionsFile(f);
});
$("#backup-now").addEventListener("click", createBackup);
$("#logs-open").addEventListener("click", openLogsPanel);
$("#backup-open").addEventListener("click", () => {
  if (window.desktop && window.desktop.reveal) window.desktop.reveal("backups");
});
$("#pref-tray").addEventListener("click", (e) => toggleDesktopPref("closeToTray", e.currentTarget));
$("#pref-autostart").addEventListener("click", (e) => toggleDesktopPref("autoStart", e.currentTarget));
$("#plugin-install").addEventListener("click", () => $("#plugin-file").click());
$("#plugin-file").addEventListener("change", async (e) => {
  const f = e.target.files && e.target.files[0];
  e.target.value = "";
  await installPluginFile(f);
});
$("#skill-install").addEventListener("click", () => $("#skill-file").click());
$("#skill-file").addEventListener("change", async (e) => {
  const f = e.target.files && e.target.files[0];
  e.target.value = "";
  await installSkillFile(f);
});
(() => {
  const box = $("#skills-list");
  ["dragenter", "dragover"].forEach((ev) => box.addEventListener(ev, (e) => {
    e.preventDefault();
    box.classList.add("dragover");
  }));
  box.addEventListener("dragleave", () => box.classList.remove("dragover"));
  box.addEventListener("drop", async (e) => {
    e.preventDefault();
    box.classList.remove("dragover");
    const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    await installSkillFile(f);
  });
})();
boot();
