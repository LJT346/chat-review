/**
 * 前端编辑器逻辑（原生 JS，无构建步骤）。
 *
 * 页面结构：
 * - 左侧边栏：对话列表 / 知识库文档列表切换；
 * - 编辑器视图：对话设置 + 消息编辑 + 导出（左），iframe 实时预览（右）；
 * - 知识库视图：选中语料的切片与清洗详情；
 * - AI 生成弹窗：提交方向后轮询生成状态。
 *
 * 时间约定：API 传输 UTC ISO 字符串；界面展示/编辑用北京时间（UTC+8）。
 */

"use strict";

const USER_STORAGE_KEY = "chat_user_id";
let currentUserId = "";

// ── 通用工具 ─────────────────────────────────────────────────────────

/**
 * 消息编辑器内置的分类 Emoji 快捷库。
 *
 * 这里提供常用 Unicode Emoji 的快速选择；系统键盘和粘贴仍可输入完整 Emoji
 * 集合，包括后续 Unicode 版本新增的字符和任意复合序列。
 */
const MESSAGE_EMOJI_GROUPS = [
  {
    label: "常用", icon: "😀", emojis: [
      "😀", "😄", "😊", "😂", "🤣", "🥰", "😍", "😘", "🤔", "😅",
      "😭", "😤", "😎", "🤗", "🥳", "😴", "🙏", "👍", "👏", "💪",
      "👌", "✌️", "🤝", "🎉", "❤️", "🧡", "💛", "💚", "💙", "💜",
      "🔥", "✨", "🌹", "✅", "❌", "💯", "🎁", "💰", "📦", "☕",
    ],
  },
  {
    label: "表情", icon: "🥰", emojis: [
      "😀", "😃", "😄", "😁", "😆", "😅", "😂", "🤣", "😊", "😇",
      "🙂", "🙃", "😉", "😌", "😍", "🥰", "😘", "😗", "😙", "😚",
      "😋", "😛", "😝", "😜", "🤪", "🤨", "🧐", "🤓", "😎", "🥸",
      "🤩", "🥳", "😏", "😒", "😞", "😔", "😟", "😕", "🙁", "☹️",
      "😣", "😖", "😫", "😩", "🥺", "😢", "😭", "😤", "😠", "😡",
      "🤬", "🤯", "😳", "🥵", "🥶", "😱", "😨", "😰", "😥", "😓",
      "🤗", "🤔", "🫣", "🤭", "🫢", "🫡", "🤫", "🫠", "😶", "😐",
      "😑", "😬", "🙄", "😯", "😦", "😧", "😮", "😲", "🥱", "😴",
      "🤤", "😪", "😵", "🤐", "🥴", "🤢", "🤮", "🤧", "😷", "🤒",
    ],
  },
  {
    label: "手势", icon: "👍", emojis: [
      "👋", "🤚", "🖐️", "✋", "🖖", "🫱", "🫲", "🫳", "🫴", "👌",
      "🤌", "🤏", "✌️", "🤞", "🫰", "🤟", "🤘", "🤙", "👈", "👉",
      "👆", "👇", "☝️", "🫵", "👍", "👎", "✊", "👊", "🤛", "🤜",
      "👏", "🙌", "🫶", "👐", "🤲", "🤝", "🙏", "✍️", "💅", "🤳",
      "💪", "🦾", "🦵", "🦶", "👂", "👃", "👀", "👁️", "🧠", "🫀",
      "👍🏻", "👍🏼", "👍🏽", "👍🏾", "👍🏿", "🙏🏻", "🙏🏼", "🙏🏽", "🙏🏾", "🙏🏿",
    ],
  },
  {
    label: "人物", icon: "👨‍👩‍👧", emojis: [
      "👶", "🧒", "👦", "👧", "🧑", "👱", "👨", "🧔", "👩", "🧓",
      "👴", "👵", "🙍", "🙎", "🙅", "🙆", "💁", "🙋", "🧏", "🙇",
      "🤦", "🤷", "👮", "👷", "💂", "🕵️", "👩‍⚕️", "👩‍🏫", "👩‍💻", "👩‍🍳",
      "👩‍🎓", "👩‍🎤", "👩‍🔬", "👩‍🚀", "👩‍🚒", "🧙", "🧚", "🧛", "🧜", "🧝",
      "🧑‍🤝‍🧑", "👭", "👫", "👬", "💏", "💑", "👪", "👨‍👩‍👧", "👨‍👩‍👧‍👦", "👩‍👩‍👧‍👦",
      "🚶", "🏃", "💃", "🕺", "🧘", "🛌", "🗣️", "👤", "👥", "🫂",
    ],
  },
  {
    label: "动物", icon: "🐶", emojis: [
      "🐶", "🐱", "🐭", "🐹", "🐰", "🦊", "🐻", "🐼", "🐻‍❄️", "🐨",
      "🐯", "🦁", "🐮", "🐷", "🐸", "🐵", "🙈", "🙉", "🙊", "🐒",
      "🐔", "🐧", "🐦", "🐤", "🦆", "🦅", "🦉", "🦇", "🐺", "🐗",
      "🐴", "🦄", "🐝", "🪱", "🐛", "🦋", "🐌", "🐞", "🐜", "🪰",
      "🐢", "🐍", "🦎", "🦂", "🦀", "🐙", "🦑", "🦐", "🐠", "🐟",
      "🐬", "🐳", "🦈", "🐊", "🐅", "🐆", "🦓", "🦍", "🦧", "🐘",
      "🌵", "🎄", "🌲", "🌳", "🌴", "🌱", "🌿", "🍀", "🌹", "🌸",
    ],
  },
  {
    label: "食物", icon: "🍎", emojis: [
      "🍏", "🍎", "🍐", "🍊", "🍋", "🍌", "🍉", "🍇", "🍓", "🫐",
      "🍈", "🍒", "🍑", "🥭", "🍍", "🥥", "🥝", "🍅", "🥑", "🥦",
      "🥬", "🥒", "🌶️", "🫑", "🌽", "🥕", "🧄", "🧅", "🥔", "🍠",
      "🥐", "🥯", "🍞", "🥖", "🥨", "🧀", "🥚", "🍳", "🥞", "🧇",
      "🍔", "🍟", "🍕", "🌭", "🥪", "🌮", "🍜", "🍲", "🍛", "🍣",
      "🥟", "🍤", "🍚", "🍙", "🍘", "🍥", "🥮", "🍡", "🍧", "🍨",
      "🍦", "🥧", "🧁", "🍰", "🎂", "🍮", "🍭", "🍬", "🍫", "🍿",
      "☕", "🍵", "🧋", "🥤", "🍺", "🍻", "🥂", "🍷", "🥛", "🍼",
    ],
  },
  {
    label: "活动", icon: "🎉", emojis: [
      "⚽", "🏀", "🏈", "⚾", "🥎", "🎾", "🏐", "🏉", "🥏", "🎱",
      "🏓", "🏸", "🏒", "🏑", "🥍", "🏏", "⛳", "🏹", "🎣", "🤿",
      "🥊", "🥋", "🎽", "🛹", "🛼", "🛷", "⛸️", "🎿", "🏂", "🏋️",
      "🤸", "⛹️", "🤺", "🤾", "🏊", "🚴", "🏆", "🥇", "🥈", "🥉",
      "🎮", "🕹️", "🎲", "♟️", "🎯", "🎳", "🎨", "🎭", "🎤", "🎧",
      "🎼", "🎹", "🥁", "🎷", "🎺", "🎸", "🎻", "🎬", "🎪", "🎉",
    ],
  },
  {
    label: "物品", icon: "🎁", emojis: [
      "⌚", "📱", "💻", "⌨️", "🖥️", "🖨️", "🖱️", "📷", "📸", "📹",
      "🎥", "📞", "☎️", "📺", "📻", "⏰", "⌛", "🔋", "🔌", "💡",
      "🔦", "🕯️", "🧯", "💵", "💴", "💶", "💷", "💰", "💳", "💎",
      "⚖️", "🧰", "🔧", "🔨", "🛠️", "⛏️", "🔩", "⚙️", "🧱", "⛓️",
      "🔫", "🛡️", "🔮", "🧿", "💊", "💉", "🩹", "🩺", "🚪", "🪑",
      "🛏️", "🛋️", "🚿", "🧴", "🧹", "🧺", "🧻", "🧼", "🪥", "🧽",
      "🎁", "🎈", "🎀", "🛍️", "📦", "✉️", "📧", "📚", "📝", "📌",
    ],
  },
  {
    label: "符号", icon: "❤️", emojis: [
      "❤️", "🧡", "💛", "💚", "💙", "💜", "🖤", "🤍", "🤎", "💔",
      "❣️", "💕", "💞", "💓", "💗", "💖", "💘", "💝", "💟", "☮️",
      "✝️", "☪️", "🕉️", "☸️", "✡️", "🔯", "🕎", "☯️", "☦️", "🛐",
      "⛎", "♈", "♉", "♊", "♋", "♌", "♍", "♎", "♏", "♐",
      "♑", "♒", "♓", "🆔", "⚛️", "☢️", "☣️", "📴", "📳", "🈶",
      "🈚", "🈸", "🈺", "🈷️", "✴️", "🆚", "💮", "㊙️", "㊗️", "🈴",
      "🈵", "🈹", "🈲", "🅰️", "🅱️", "🆎", "🆑", "⭕", "✅", "❌",
      "❗", "❓", "‼️", "⁉️", "💯", "♻️", "🔔", "🔕", "🔒", "🔓",
    ],
  },
];

/**
 * 构建指定分类的 Emoji 按钮。
 *
 * @param {Array<string>} emojis - 当前分类的 Emoji 序列。
 * @returns {string} Emoji 按钮 HTML。
 */
function buildEmojiOptions(emojis) {
  return emojis.map((emoji) =>
    `<button type="button" class="message-emoji-option" data-emoji="${escapeHtml(emoji)}" title="插入 ${escapeHtml(emoji)}">${escapeHtml(emoji)}</button>`
  ).join("");
}

/**
 * 请求 JSON API 的轻量封装。
 *
 * @param {string} url - 接口地址。
 * @param {object} [options] - fetch 选项；body 为对象时自动 JSON 序列化。
 * @returns {Promise<any>} 解析后的 JSON；非 2xx 时抛出含 detail 的 Error。
 */
async function api(url, options = {}) {
  options.headers = { ...(options.headers || {}) };
  if (currentUserId) {
    options.headers["X-User-ID"] = encodeURIComponent(currentUserId);
  }
  if (options.body && typeof options.body === "object" && !(options.body instanceof FormData)) {
    options.headers = { "Content-Type": "application/json", ...(options.headers || {}) };
    options.body = JSON.stringify(options.body);
  }
  const resp = await fetch(url, options);
  if (!resp.ok) {
    let detail = resp.statusText;
    let payload = null;
    try {
      payload = await resp.json();
      detail = payload.detail || detail;
    } catch (_) { /* 忽略解析失败 */ }
    const message = typeof detail === "object" ? (detail.message || JSON.stringify(detail)) : detail;
    const error = new Error(message);
    error.status = resp.status;
    error.details = detail;
    throw error;
  }
  if (resp.status === 204) return null;
  const type = resp.headers.get("content-type") || "";
  return type.includes("json") ? resp.json() : resp.text();
}

/**
 * UTC ISO 字符串 → datetime-local 输入框值（北京时间）。
 *
 * @param {string} iso - UTC 时间 ISO 字符串（无时区后缀视为 UTC）。
 * @returns {string} 形如 "2026-07-21T14:41" 的本地输入框值。
 */
function utcToLocalInput(iso) {
  const utc = new Date(iso.endsWith("Z") ? iso : iso + "Z");
  const beijing = new Date(utc.getTime() + 8 * 3600 * 1000);
  return beijing.toISOString().slice(0, 16);
}

/**
 * datetime-local 输入框值（北京时间）→ UTC ISO 字符串。
 *
 * @param {string} localValue - 输入框值，如 "2026-07-21T14:41"。
 * @returns {string} UTC ISO 字符串（不带 Z，与后端 naive UTC 对齐）。
 */
function localInputToUtc(localValue) {
  const asUtc = new Date(localValue + ":00Z"); // 先按 UTC 解析
  return new Date(asUtc.getTime() - 8 * 3600 * 1000).toISOString().slice(0, 19);
}

/**
 * 防抖：延迟执行，期间重复调用重置计时。
 *
 * @param {Function} fn - 目标函数。
 * @param {number} ms - 延迟毫秒数。
 * @returns {Function} 防抖包装后的函数。
 */
function debounce(fn, ms) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
}

// ── 全局状态 ─────────────────────────────────────────────────────────

/** @type {number|null} 当前打开的对话 ID */
let currentId = null;
/** @type {string|null} 当前选中的知识库文档 ID */
let currentCorpusId = null;
/** @type {string|null} 当前个微聊天背景图路径 */
let currentChatBackground = null;
/** @type {number} 当前对话乐观锁版本 */
let currentRevision = 1;
/** @type {"draft"|"approved"} 当前人工审核状态 */
let currentReviewStatus = "draft";
/** @type {Array<object>} 当前消息快照 */
let currentMessages = [];
/** @type {Promise<any>} 串行写队列，防止多个防抖请求互相覆盖 */
let mutationQueue = Promise.resolve();
/** @type {Array<object>} 机型预设缓存 */
let devices = [];
/** @type {number} 消息编辑区与实时预览共享的滚动进度，范围为 0～1。 */
let synchronizedScrollRatio = 0;
/** @type {null|(() => void)} 当前双向滚动监听的清理函数。 */
let releaseScrollSync = null;
/** @type {"self"|"customer"|null} 新图片消息文件选择器对应的发送方。 */
let pendingImageRole = null;
/** @type {number|null} 新图片消息要引用的原消息 ID；普通图片消息为空。 */
let pendingImageQuoteMessageId = null;
/** @type {"quick-reply"|"sticker"} 当前打开的消息素材库类型。 */
let messageLibraryMode = "quick-reply";
/** @type {number|null} 当前要被素材库内容替换的消息 ID。 */
let messageLibraryTargetId = null;
/** @type {Array<string>} 最近一次完成导出的图片地址。 */
let exportedImageUrls = [];
/** @type {number} 大图预览当前图片下标。 */
let exportPreviewIndex = 0;

const $ = (sel) => document.querySelector(sel);

/**
 * 从写响应中同步当前 revision。
 *
 * @param {object|null} result - API 写响应。
 * @returns {void}
 */
function syncRevision(result) {
  if (!result) return;
  if (Number.isInteger(result.revision)) currentRevision = result.revision;
  if (Number.isInteger(result.dialogue_revision)) currentRevision = result.dialogue_revision;
  if (result.review_status === "draft" || result.review_status === "approved") {
    currentReviewStatus = result.review_status;
  }
}

/**
 * 打开指定导出图片的大图预览。
 *
 * @param {number} index - 图片下标。
 * @returns {void}
 */
function openExportPreview(index) {
  if (!exportedImageUrls.length) return;
  exportPreviewIndex = Math.min(exportedImageUrls.length - 1, Math.max(0, index));
  $("#exportPreviewImage").src = exportedImageUrls[exportPreviewIndex];
  $("#exportPreviewCaption").textContent = `第 ${exportPreviewIndex + 1} / ${exportedImageUrls.length} 张`;
  $("#exportPreviewPrev").disabled = exportPreviewIndex === 0;
  $("#exportPreviewNext").disabled = exportPreviewIndex === exportedImageUrls.length - 1;
  $("#exportLightbox").classList.remove("hidden");
}

/**
 * 关闭导出图片大图预览。
 *
 * @returns {void}
 */
function closeExportPreview() {
  $("#exportLightbox").classList.add("hidden");
  $("#exportPreviewImage").src = "";
}

/**
 * 渲染导出缩略图、单张下载与批量 ZIP 下载入口。
 *
 * @param {object} record - 已完成的导出记录。
 * @returns {void}
 */
function renderExportResult(record) {
  exportedImageUrls = record.urls;
  const countText = `${record.urls.length} 张 PNG`;
  $("#exportResult").innerHTML = `
    <div class="export-result-head">
      <span class="muted">${countText}</span>
      <a class="btn primary sm" href="/api/exports/${record.id}/download-all" download>批量下载 ZIP</a>
    </div>
    <div class="export-gallery">
      ${record.urls.map((url, index) => `
        <button class="export-thumb" type="button" data-export-preview="${index}" title="点击预览第${index + 1}张图片">
          <svg viewBox="0 0 48 48" aria-hidden="true">
            <path d="M9 4h21l9 9v31H9z" fill="#f7f8f9" stroke="currentColor" stroke-width="2"/>
            <path d="M30 4v10h9" fill="none" stroke="currentColor" stroke-width="2"/>
            <rect x="14" y="19" width="20" height="16" rx="2" fill="#dff4e8" stroke="currentColor" stroke-width="1.7"/>
            <circle cx="28.5" cy="23.5" r="2.2" fill="currentColor"/>
            <path d="m15.5 33 5.5-6 4 4 2.5-2.5 5 4.5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>
          </svg>
          <span>PNG ${index + 1}</span>
        </button>`).join("")}
    </div>
    <div class="export-download-links">
      ${record.urls.map((url, index) => `<a href="${escapeHtml(url)}" download>下载第${index + 1}张</a>`).join("")}
    </div>`;
  document.querySelectorAll("[data-export-preview]").forEach((button) => {
    button.addEventListener("click", () => openExportPreview(Number(button.dataset.exportPreview)));
  });
}

/**
 * 更新保存状态文字。
 *
 * @param {"saved"|"saving"|"error"} state - 保存状态。
 * @param {string} [message] - 错误补充文字。
 * @returns {void}
 */
function setSaveState(state, message = "") {
  const el = $("#saveStatus");
  if (!el) return;
  el.className = `save-state ${state}`;
  el.textContent = state === "saving" ? "保存中…" : state === "error" ? `保存失败：${message}` : "已保存";
}

/**
 * 串行执行一次对话写操作并统一处理 revision 冲突。
 *
 * @param {() => Promise<any>} operation - 真正的 API 调用。
 * @returns {Promise<any>} 当前写队列。
 */
function enqueueMutation(operation) {
  setSaveState("saving");
  mutationQueue = mutationQueue
    .then(async () => {
      const result = await operation();
      syncRevision(result);
      updateReviewUi();
      setSaveState("saved");
      return result;
    })
    .catch(async (error) => {
      setSaveState("error", error.message);
      if (error.status === 409 && currentId != null) {
        await openDialogue(currentId, true);
      }
      return null;
    });
  return mutationQueue;
}

// ── 视图切换 ─────────────────────────────────────────────────────────

/**
 * 切换主区域视图。
 *
 * @param {"empty"|"editor"|"corpus"} name - 目标视图名。
 * @returns {void}
 */
function showView(name) {
  $("#viewEmpty").classList.toggle("hidden", name !== "empty");
  $("#viewEditor").classList.toggle("hidden", name !== "editor");
  $("#viewCorpus").classList.toggle("hidden", name !== "corpus");
  $(".sidebar").classList.toggle("corpus-mode", name === "corpus");
}

document.querySelectorAll(".side-tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll(".side-tab").forEach((t) => t.classList.remove("active"));
    tab.classList.add("active");
    if (tab.dataset.view === "corpus") {
      showView("corpus");
      loadCorpus().then(() => {
        if (!currentCorpusId) {
          const first = $("#corpusList li");
          if (first?.dataset.id) selectCorpusDocument(first.dataset.id);
        }
      });
    } else {
      showView(currentId ? "editor" : "empty");
    }
  });
});

// ── 对话列表 ─────────────────────────────────────────────────────────

/**
 * 拉取并渲染左侧对话列表。
 *
 * @returns {Promise<void>}
 */
async function loadDialogues() {
  const list = await api("/api/dialogues");
  const ul = $("#dialogueList");
  ul.innerHTML = "";
  for (const d of list) {
    const li = document.createElement("li");
    li.className = d.id === currentId ? "active" : "";
    const badge =
      d.gen_status === "pending" ? '<span class="badge pending">生成中</span>' :
      d.gen_status === "failed" ? '<span class="badge failed">失败</span>' :
      d.review_status === "approved" ? '<span class="badge approved">已确认</span>' :
      `<span class="badge">${d.ui_type === "wechat" ? "个微" : "企微"}</span>`;
    li.innerHTML = `<span class="name">${escapeHtml(d.title)}</span>${badge}<span class="del" title="删除">✕</span>`;
    li.querySelector(".name").onclick = () => openDialogue(d.id);
    li.querySelector(".badge").onclick = () => openDialogue(d.id);
    li.querySelector(".del").onclick = async (e) => {
      e.stopPropagation();
      if (!confirm(`删除对话「${d.title}」？`)) return;
      await api(`/api/dialogues/${d.id}`, { method: "DELETE" });
      if (currentId === d.id) { currentId = null; showView("empty"); }
      loadDialogues();
    };
    ul.appendChild(li);
  }
}

/**
 * HTML 转义，防止对话标题注入。
 *
 * @param {string} s - 原始文本。
 * @returns {string} 转义后的文本。
 */
function escapeHtml(s) {
  return (s || "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// ── 编辑器 ───────────────────────────────────────────────────────────

/**
 * 打开对话进入编辑器视图。
 *
 * @param {number} id - 对话 ID。
 * @param {boolean} [skipQueue] - 冲突恢复时跳过等待当前写队列。
 * @returns {Promise<void>}
 */
async function openDialogue(id, skipQueue = false) {
  if (!skipQueue) await mutationQueue;
  currentId = id;
  const d = await api(`/api/dialogues/${id}`);
  currentRevision = d.revision;
  currentReviewStatus = d.review_status;
  $("#fTitle").value = d.title;
  $("#fSelfName").value = d.self_name || "我方";
  $("#fUiType").value = d.ui_type;
  $("#fDevice").value = d.device_id;
  loadMessageFontSize(d.message_font_size, d.ui_type);
  loadMessageFontFamily(d.message_font_family);
  loadStatusBarSettings(d.status_bar);
  loadChatBackground(d.chat_background, d.ui_type);
  syncScaleForDevice();
  synchronizedScrollRatio = 0;
  $("#messageList").scrollTop = 0;
  // 先显示编辑视图，再测量 textarea 的 scrollHeight，隐藏元素无法取得内容高度。
  showView("editor");
  renderMessages(d.messages);
  exportedImageUrls = [];
  closeExportPreview();
  $("#exportResult").innerHTML = "";
  $("#exportStatus").textContent = "";
  updateReviewUi();
  setSaveState("saved");
  refreshPreview();
  loadDialogues();
}

/**
 * 返回指定界面的原生消息正文字号。
 *
 * @param {"wechat"|"wecom"} uiType - 对话界面类型。
 * @returns {number} 默认字号，单位 px。
 */
function getDefaultMessageFontSize(uiType) {
  return uiType === "wecom" ? 16 : 17;
}

/**
 * 把后端字号设置写入表单，并记录当前值是否继承界面默认值。
 *
 * @param {number|null} fontSize - 对话级字号；空值表示使用界面默认值。
 * @param {"wechat"|"wecom"} uiType - 当前界面类型。
 * @returns {void}
 */
function loadMessageFontSize(fontSize, uiType) {
  const input = $("#fMessageFontSize");
  input.value = String(fontSize ?? getDefaultMessageFontSize(uiType));
  input.dataset.inheritsDefault = fontSize == null ? "true" : "false";
}

/**
 * 把后端字体设置写入下拉框。
 *
 * @param {string|null|undefined} fontFamily - 对话级字体键；空值表示系统默认。
 * @returns {void}
 */
function loadMessageFontFamily(fontFamily) {
  const select = $("#fMessageFontFamily");
  const allowed = new Set([
    "system", "pingfang", "yahei", "heiti", "songti", "kaiti", "milanting",
  ]);
  select.value = allowed.has(fontFamily) ? fontFamily : "milanting";
}

/**
 * 同步个微聊天背景表单显示与当前值。
 *
 * @param {string|null|undefined} background - 背景图路径。
 * @param {"wechat"|"wecom"} uiType - 当前界面类型。
 * @returns {void}
 */
function loadChatBackground(background, uiType) {
  currentChatBackground = background || null;
  const field = $("#chatBackgroundField");
  const label = $("#fChatBackgroundLabel");
  const clearBtn = $("#btnClearChatBackground");
  const isWechat = uiType === "wechat";
  field.classList.toggle("hidden", !isWechat);
  label.textContent = currentChatBackground ? "已选择背景图" : "未选择";
  clearBtn.disabled = !currentChatBackground;
}

/**
 * 根据人工审核状态锁定编辑区并控制导出。
 *
 * @returns {void}
 */
function updateReviewUi() {
  const approved = currentReviewStatus === "approved";
  $("#panelSettings").classList.toggle("locked", approved);
  $("#panelMessages").classList.toggle("locked", approved);
  $("#reviewStatus").textContent = approved ? `已确认 · revision ${currentRevision}` : `待确认 · revision ${currentRevision}`;
  $("#reviewStatus").classList.toggle("approved", approved);
  $("#btnReview").textContent = approved ? "重新打开编辑" : "确认当前版本";
  $("#btnExport").disabled = !approved;
}

/**
 * 根据机型预设同步导出倍率；固定尺寸画布只能使用声明的推荐倍率。
 *
 * @returns {void}
 */
function syncScaleForDevice() {
  const device = devices.find((item) => item.id === $("#fDevice").value);
  const scale = $("#fScale");
  if (device?.recommended_scale) {
    scale.value = String(device.recommended_scale);
    scale.disabled = true;
  } else {
    scale.disabled = false;
  }
  const statusSupported = Boolean(device?.status_bar);
  document.querySelectorAll(".status-settings input, .status-settings select")
    .forEach((control) => { control.disabled = !statusSupported; });
}

/**
 * 读取当前机型的默认状态栏值。
 *
 * @returns {object} 可直接写入状态栏表单的默认设置。
 */
function getDefaultStatusBarSettings() {
  const device = devices.find((item) => item.id === $("#fDevice").value);
  const status = device?.status_bar || {};
  return {
    network: ["4G", "5G", "5GA", "5G+"].includes(status.network) ? status.network : "5G",
    carrier: status.carrier || "",
    wifi: Boolean(status.wifi),
    battery: Number.isInteger(status.battery) ? status.battery : 80,
  };
}

/**
 * 把后端状态栏设置写入表单；空值时使用机型默认配置。
 *
 * @param {object|null} settings - 对话级状态栏覆盖设置。
 * @returns {void}
 */
function loadStatusBarSettings(settings) {
  const value = { ...getDefaultStatusBarSettings(), ...(settings || {}) };
  $("#fStatusNetwork").value = value.network;
  $("#fStatusCarrier").value = value.carrier;
  $("#fStatusWifi").checked = value.wifi;
  $("#fStatusBattery").value = String(value.battery);
}

/**
 * 从表单收集并规范化状态栏设置。
 *
 * @returns {object} 状态栏 API 请求值。
 */
function collectStatusBarSettings() {
  return {
    network: $("#fStatusNetwork").value,
    carrier: $("#fStatusCarrier").value.trim(),
    wifi: $("#fStatusWifi").checked,
    battery: Math.min(100, Math.max(0, Number.parseInt($("#fStatusBattery").value, 10) || 0)),
  };
}

/**
 * 保存当前状态栏设置并刷新同源预览。
 *
 * @returns {Promise<void>}
 */
async function saveStatusBarSettings() {
  const result = await enqueueMutation(() => api(`/api/dialogues/${currentId}`, {
    method: "PATCH",
    body: { status_bar: collectStatusBarSettings(), base_revision: currentRevision },
  }));
  if (result) refreshPreview();
}

/**
 * 根据消息内容自动调整编辑框高度。
 *
 * 短消息保持紧凑的单行高度；内容增加时向下扩展，达到 CSS 声明的
 * ``max-height`` 后仅在当前编辑框内滚动，避免单条消息占满编辑面板。
 *
 * @param {HTMLTextAreaElement} textarea - 需要调整高度的消息文本框。
 * @returns {void}
 */
function resizeMessageTextarea(textarea) {
  const styles = getComputedStyle(textarea);
  const minimumHeight = Number.parseFloat(styles.minHeight) || 0;
  const maximumHeight = Number.parseFloat(styles.maxHeight);
  const borderHeight = (Number.parseFloat(styles.borderTopWidth) || 0)
    + (Number.parseFloat(styles.borderBottomWidth) || 0);

  // 先压缩到最小测量基线，scrollHeight 才能稳定返回全部文本所需高度。
  textarea.style.height = "0px";
  const contentHeight = textarea.scrollHeight + borderHeight;
  const hasMaximum = Number.isFinite(maximumHeight) && maximumHeight > 0;
  const boundedHeight = hasMaximum ? Math.min(contentHeight, maximumHeight) : contentHeight;
  const targetHeight = Math.max(minimumHeight, boundedHeight);
  textarea.style.height = `${targetHeight}px`;
  textarea.style.overflowY = hasMaximum && contentHeight > maximumHeight ? "auto" : "hidden";
}

/**
 * 关闭消息编辑区内已展开的 Emoji 选择面板。
 *
 * @param {HTMLElement|null} [except] - 需要保留展开状态的面板。
 * @returns {void}
 */
function closeEmojiPickers(except = null) {
  document.querySelectorAll(".message-emoji-picker:not(.hidden)").forEach((picker) => {
    if (picker !== except) picker.classList.add("hidden");
  });
}

document.addEventListener("click", () => closeEmojiPickers());

/**
 * 在文本框当前选区插入 Emoji，并触发原有的自动保存和实时预览刷新。
 *
 * @param {HTMLTextAreaElement} textarea - 当前消息文本框。
 * @param {string} emoji - 要插入的 Emoji 字符或复合序列。
 * @returns {void}
 */
function insertEmoji(textarea, emoji) {
  const start = textarea.selectionStart ?? textarea.value.length;
  const end = textarea.selectionEnd ?? start;
  textarea.setRangeText(emoji, start, end, "end");
  textarea.focus();
  textarea.dispatchEvent(new Event("input", { bubbles: true }));
}

/**
 * 刷新一条引用消息在编辑器中的只读摘要。
 *
 * @param {object} quoteMessage - 携带 quote_author / quote_content 的引用消息。
 * @returns {void}
 */
function refreshReadonlyQuote(quoteMessage) {
  const quoteElement = document.querySelector(
    `#messageList [data-message-id="${quoteMessage.id}"] .quote-readonly`,
  );
  if (quoteElement) {
    const messagesById = new Map(currentMessages.map((message) => [message.id, message]));
    quoteElement.outerHTML = buildReadonlyQuoteHtml(quoteMessage, messagesById);
  }
}

/**
 * 构建与真机媒体引用样式一致的编辑器只读引用条。
 *
 * @param {object} quoteMessage - 当前引用回复消息。
 * @param {Map<number, object>} messagesById - 当前对话消息索引。
 * @returns {string} 已转义的引用条 HTML。
 */
function buildReadonlyQuoteHtml(quoteMessage, messagesById) {
  const source = messagesById.get(quoteMessage.quote_message_id);
  const author = escapeHtml(quoteMessage.quote_author || "");
  if (source?.msg_type === "image") {
    return `<div class="quote-readonly media" title="引用内容不可编辑">
      <span class="quote-summary"><span class="quote-author">${author}：</span></span>
      <img class="quote-thumb" src="${escapeHtml(source.content)}" alt="引用图片缩略图">
    </div>`;
  }
  if (source?.msg_type === "miniprogram") {
    const title = escapeHtml(String(source.card?.title || quoteMessage.quote_content || "小程序"));
    const thumbnail = source.card?.image
      ? `<img class="quote-thumb" src="${escapeHtml(source.card.image)}" alt="引用小程序缩略图">`
      : "";
    return `<div class="quote-readonly media" title="引用内容不可编辑">
      <span class="quote-summary"><span class="quote-author">${author}：</span>
        <svg class="quote-mini-icon" viewBox="0 0 1025 1024" aria-hidden="true"><path d="M740.672 37.504c156.352 0 283.52 115.584 283.52 258.496 0 44.416-13.056 87.872-36.608 127.04-35.648 57.216-92.672 99.584-161.664 119.744a161.408 161.408 0 0 1-45.184 7.36 52.8 52.8 0 0 1-53.76-52.928c0-29.76 23.68-52.864 53.76-52.864 2.112 0 6.528 0 11.904-2.048 46.336-12.8 82.944-39.168 103.424-74.24 13.952-22.144 20.48-46.72 20.48-72.064 0-83.84-78.72-152.512-174.72-152.512a197.76 197.76 0 0 0-94.72 24.32c-50.816 28.544-80.896 76.16-80.896 128.192v443.904c0 89.984-50.752 172.672-134.848 219.328-45.184 25.408-96 38.272-147.712 38.272-156.288 0-283.52-115.648-283.52-258.56 0-44.352 13.12-87.872 36.608-127.04 35.648-57.216 92.736-99.584 161.664-119.68 19.328-5.312 32.384-7.36 45.184-7.36 30.272 0 53.824 23.36 53.824 52.864a52.8 52.8 0 0 1-53.76 52.928c-2.176 0-6.592 0-11.904 2.048-46.4 13.76-82.944 40.32-103.424 74.176-14.016 22.208-20.48 46.72-20.48 72.128 0 83.84 78.72 152.448 175.616 152.448a197.76 197.76 0 0 0 94.784-24.256c50.752-28.608 80.832-76.224 80.832-128.192V296.192c0-89.984 50.752-172.608 134.848-219.328a283.52 283.52 0 0 1 146.752-39.36z" fill="currentColor"/></svg>
        <span class="quote-media-title">${title}</span></span>${thumbnail}
    </div>`;
  }
  return `<div class="quote-readonly" title="引用内容不可编辑"><span>${author}：${escapeHtml(quoteMessage.quote_content || "")}</span></div>`;
}

/**
 * 原消息正文变化后同步当前编辑器中的全部关联引用。
 *
 * @param {number} sourceMessageId - 被引用的原消息 ID。
 * @param {string} content - 原消息最新正文。
 * @returns {void}
 */
function syncReadonlyQuoteContent(sourceMessageId, content) {
  currentMessages.forEach((quoteMessage) => {
    if (quoteMessage.quote_message_id !== sourceMessageId) return;
    quoteMessage.quote_content = content;
    refreshReadonlyQuote(quoteMessage);
  });
}

/**
 * 返回原消息在引用条中使用的摘要。
 *
 * @param {object} sourceMessage - 被引用的文字、图片或小程序消息。
 * @returns {string} 引用摘要。
 */
function getQuoteSummary(sourceMessage) {
  if (sourceMessage.msg_type === "image") return "[图片]";
  if (sourceMessage.msg_type === "miniprogram") {
    const title = String(sourceMessage.card?.title || "").trim();
    return title || "小程序";
  }
  return sourceMessage.content;
}

/**
 * 原消息可见内容变化后同步当前编辑器中的全部关联引用摘要。
 *
 * @param {object} sourceMessage - 内容刚发生变化的原消息。
 * @returns {void}
 */
function syncReadonlyQuoteSource(sourceMessage) {
  syncReadonlyQuoteContent(sourceMessage.id, getQuoteSummary(sourceMessage));
}

/**
 * 对话双方名称变化后同步当前编辑器中的引用作者。
 *
 * @returns {void}
 */
function syncReadonlyQuoteAuthors() {
  const messagesById = new Map(currentMessages.map((message) => [message.id, message]));
  currentMessages.forEach((quoteMessage) => {
    const source = messagesById.get(quoteMessage.quote_message_id);
    if (!source) return;
    quoteMessage.quote_author = source.role === "self"
      ? ($("#fSelfName").value.trim() || "我方")
      : ($("#fTitle").value.trim() || "客户");
    refreshReadonlyQuote(quoteMessage);
  });
}

/**
 * 渲染消息编辑列表。
 *
 * @param {Array<object>} messages - 消息数组（API 返回结构）。
 * @returns {void}
 */
function renderMessages(messages) {
  currentMessages = messages;
  const messagesById = new Map(messages.map((message) => [message.id, message]));
  const box = $("#messageList");
  if (box.children.length > 0) {
    synchronizedScrollRatio = getElementScrollRatio(box);
  }
  box.innerHTML = "";
  for (const [messageIndex, m] of messages.entries()) {
    const item = document.createElement("div");
    item.className = `msg-item ${m.role}`;
    item.dataset.messageId = String(m.id);
    const who = m.role === "self" ? "我方" : "客户";
    const type = m.msg_type === "miniprogram"
      ? "（小程序卡片）"
      : m.msg_type === "image"
        ? "（图片）"
        : m.quote_content ? "（引用回复）" : "";
    const gapMinutes = messageIndex === 0
      ? null
      : Math.max(0, Math.round((new Date(m.sent_at + (m.sent_at.endsWith("Z") ? "" : "Z")) - new Date(messages[messageIndex - 1].sent_at + (messages[messageIndex - 1].sent_at.endsWith("Z") ? "" : "Z"))) / 60000));
    const gapHtml = gapMinutes == null
      ? ""
      : `<label class="gap-label">间隔 <input type="number" data-gap min="0" max="10080" value="${gapMinutes}"> 分</label>`;

    let bodyHtml;
    if (m.msg_type === "miniprogram") {
      const c = m.card || {};
      bodyHtml = `
        <div class="card-fields">
          <div class="form-row">
            <label>品牌</label><input type="text" data-card="brand" value="${escapeHtml(c.brand || "")}" style="width:110px;flex:0">
            <label>底栏</label><input type="text" data-card="footer" value="${escapeHtml(c.footer || "小程序")}" style="width:80px;flex:0">
          </div>
          <div class="form-row">
            <label>标题</label><input type="text" data-card="title" value="${escapeHtml(c.title || "")}">
          </div>
          <div class="form-row">
            <label>产品图</label><input type="file" data-cardimg accept="image/*">
            <label>Logo</label><input type="file" data-cardlogo accept="image/*">
          </div>
        </div>`;
    } else if (m.msg_type === "image") {
      const quoteHtml = m.quote_author && m.quote_content
        ? buildReadonlyQuoteHtml(m, messagesById)
        : "";
      bodyHtml = `
        <div class="image-fields">
          <img src="${escapeHtml(m.content)}" alt="图片消息缩略图">
          <label>替换图片<input type="file" data-message-image accept="image/*"></label>
        </div>${quoteHtml}`;
    } else {
      const quoteHtml = m.quote_author && m.quote_content
        ? buildReadonlyQuoteHtml(m, messagesById)
        : "";
      const emojiTabs = MESSAGE_EMOJI_GROUPS.map((group, index) =>
        `<button type="button" class="message-emoji-tab${index === 0 ? " active" : ""}" data-emoji-group="${index}" title="${group.label}" aria-label="${group.label}" aria-pressed="${index === 0}">${group.icon}</button>`
      ).join("");
      bodyHtml = `<div class="message-text-editor">
        <textarea rows="1" data-content>${escapeHtml(m.content)}</textarea>
        <button type="button" class="message-emoji-toggle" data-emoji-toggle title="选择 Emoji" aria-label="选择 Emoji">😊</button>
        <button type="button" class="message-library-toggle" data-open-library="quick-reply" title="选择快捷消息">快捷消息</button>
        <button type="button" class="message-library-toggle" data-open-library="sticker" title="选择图片表情包">图片表情包</button>
        <div class="message-emoji-picker hidden" role="group" aria-label="Emoji 表情选择器">
          <div class="message-emoji-picker-heading">表情分类</div>
          <div class="message-emoji-tabs">${emojiTabs}</div>
          <div class="message-emoji-grid">${buildEmojiOptions(MESSAGE_EMOJI_GROUPS[0].emojis)}</div>
        </div>
      </div>${quoteHtml}`;
    }

    const quoteActionHtml =
      `<button class="icon-btn quote-source" data-quote-source data-quote-role="self" title="我方引用本条消息">我方引</button>
       <button class="icon-btn quote-source" data-quote-source data-quote-role="customer" title="客户引用本条消息">客户引</button>
       <button class="icon-btn quote-source" data-quote-image-source data-quote-role="self" title="我方发送图片并引用本条消息">我方图</button>
       <button class="icon-btn quote-source" data-quote-image-source data-quote-role="customer" title="客户发送图片并引用本条消息">客户图</button>`;

    item.innerHTML = `
      <div class="head">
        <span class="who">${who}${type}</span>
        ${gapHtml}
        <input type="datetime-local" data-time value="${utcToLocalInput(m.sent_at)}">
        ${quoteActionHtml}
        <span class="order-actions">
          <button class="icon-btn" data-move="up" title="上移" ${messageIndex === 0 ? "disabled" : ""}>↑</button>
          <button class="icon-btn" data-move="down" title="下移" ${messageIndex === messages.length - 1 ? "disabled" : ""}>↓</button>
        </span>
        <button class="icon-btn rm" title="删除本条">×</button>
      </div>
      ${bodyHtml}`;

    // 文本编辑：防抖保存
    const ta = item.querySelector("[data-content]");
    if (ta) {
      ta.addEventListener("input", () => resizeMessageTextarea(ta));
      ta.addEventListener("input", debounce(async () => {
        const result = await enqueueMutation(() => api(`/api/messages/${m.id}`, {
          method: "PATCH",
          body: { content: ta.value, base_revision: currentRevision },
        }));
        if (result) {
          m.content = ta.value;
          syncReadonlyQuoteSource(m);
          refreshPreview();
        }
      }, 500));

      const emojiPicker = item.querySelector(".message-emoji-picker");
      item.querySelector("[data-emoji-toggle]").addEventListener("click", (event) => {
        event.stopPropagation();
        const willOpen = emojiPicker.classList.contains("hidden");
        closeEmojiPickers(willOpen ? emojiPicker : null);
        emojiPicker.classList.toggle("hidden", !willOpen);
      });
      item.querySelectorAll("[data-open-library]").forEach((button) => {
        button.addEventListener("click", () => openMessageLibrary(button.dataset.openLibrary, m.id));
      });
      emojiPicker.addEventListener("click", (event) => {
        event.stopPropagation();
        const groupButton = event.target.closest("[data-emoji-group]");
        if (groupButton) {
          const groupIndex = Number.parseInt(groupButton.dataset.emojiGroup, 10);
          const group = MESSAGE_EMOJI_GROUPS[groupIndex];
          if (!group) return;
          emojiPicker.querySelectorAll("[data-emoji-group]").forEach((button) => {
            button.classList.toggle("active", button === groupButton);
            button.setAttribute("aria-pressed", String(button === groupButton));
          });
          emojiPicker.querySelector(".message-emoji-grid").innerHTML = buildEmojiOptions(group.emojis);
          return;
        }
        const emojiButton = event.target.closest("[data-emoji]");
        if (emojiButton) {
          insertEmoji(ta, emojiButton.dataset.emoji);
          emojiPicker.classList.add("hidden");
        }
      });
    }

    // 绝对时间编辑：保持当前及后续消息的相对间隔。
    item.querySelector("[data-time]").addEventListener("change", async (e) => {
      const result = await enqueueMutation(() => api(`/api/dialogues/${currentId}/timeline`, {
        method: "POST",
        body: {
          message_id: m.id,
          sent_at: localInputToUtc(e.target.value),
          shift_following: true,
          base_revision: currentRevision,
        },
      }));
      if (result) {
        currentReviewStatus = result.review_status;
        renderMessages(result.messages);
        refreshPreview();
      }
    });
    // 相对间隔编辑：换算目标时间并同步平移后续消息。
    const gapInput = item.querySelector("[data-gap]");
    if (gapInput) {
      gapInput.addEventListener("change", async () => {
        const previous = currentMessages[messageIndex - 1];
        const previousUtc = new Date(previous.sent_at + (previous.sent_at.endsWith("Z") ? "" : "Z"));
        const targetUtc = new Date(previousUtc.getTime() + Number(gapInput.value) * 60000);
        const result = await enqueueMutation(() => api(`/api/dialogues/${currentId}/timeline`, {
          method: "POST",
          body: {
            message_id: m.id,
            sent_at: targetUtc.toISOString(),
            shift_following: true,
            base_revision: currentRevision,
          },
        }));
        if (result) {
          renderMessages(result.messages);
          refreshPreview();
        }
      });
    }
    // 卡片字段编辑：合并当前值整体提交
    item.querySelectorAll("[data-card]").forEach((input) => {
      input.addEventListener("input", debounce(async () => {
        const card = { ...(m.card || {}) };
        item.querySelectorAll("[data-card]").forEach((i) => { card[i.dataset.card] = i.value; });
        m.card = card;
        const result = await enqueueMutation(() => api(`/api/messages/${m.id}`, {
          method: "PATCH",
          body: { card, base_revision: currentRevision },
        }));
        if (result) {
          syncReadonlyQuoteSource(m);
          refreshPreview();
        }
      }, 500));
    });
    // 卡片图片上传（产品图 / Logo）
    const bindCardUpload = (selector, field) => {
      const input = item.querySelector(selector);
      if (!input) return;
      input.addEventListener("change", async () => {
        if (!input.files[0]) return;
        const asset = await uploadAsset(input.files[0], field === "image" ? "card_image" : "logo");
        const card = { ...(m.card || {}), [field]: asset.url };
        m.card = card;
        const result = await enqueueMutation(() => api(`/api/messages/${m.id}`, {
          method: "PATCH",
          body: { card, base_revision: currentRevision },
        }));
        if (result) {
          syncReadonlyQuoteSource(m);
          refreshPreview();
        }
      });
    };
    bindCardUpload("[data-cardimg]", "image");
    bindCardUpload("[data-cardlogo]", "logo");
    // 图片消息替换：上传新素材后只更新当前消息的受管图片路径。
    const messageImageInput = item.querySelector("[data-message-image]");
    if (messageImageInput) {
      messageImageInput.addEventListener("change", async () => {
        if (!messageImageInput.files[0]) return;
        const asset = await uploadAsset(messageImageInput.files[0], "message_image");
        const result = await enqueueMutation(() => api(`/api/messages/${m.id}`, {
          method: "PATCH",
          body: { content: asset.url, base_revision: currentRevision },
        }));
        if (result) {
          m.content = asset.url;
          item.querySelector(".image-fields img").src = asset.url;
          syncReadonlyQuoteSource(m);
          refreshPreview();
        }
      });
    }
    // 从文字、图片或小程序消息创建指定角色的引用回复。
    item.querySelectorAll("[data-quote-source]").forEach((quoteSourceButton) => {
      quoteSourceButton.addEventListener("click", async () => {
        const result = await enqueueMutation(() => api(`/api/dialogues/${currentId}/messages`, {
          method: "POST",
          body: {
            role: quoteSourceButton.dataset.quoteRole,
            msg_type: "text",
            content: "点击编辑回复文字…",
            quote_message_id: m.id,
            base_revision: currentRevision,
          },
        }));
        if (result) {
          const dialogue = await api(`/api/dialogues/${currentId}`);
          currentRevision = dialogue.revision;
          renderMessages(dialogue.messages);
          refreshPreview();
        }
      });
    });
    // 选择图片后创建带当前引用关系的图片回复。
    item.querySelectorAll("[data-quote-image-source]").forEach((quoteImageButton) => {
      quoteImageButton.addEventListener("click", () => {
        pendingImageRole = quoteImageButton.dataset.quoteRole;
        pendingImageQuoteMessageId = m.id;
        const input = $("#fNewMessageImage");
        input.value = "";
        input.click();
      });
    });
    // 删除消息
    item.querySelector(".rm").addEventListener("click", async () => {
      const result = await enqueueMutation(() => api(`/api/messages/${m.id}?base_revision=${currentRevision}`, { method: "DELETE" }));
      if (result) {
        const d = await api(`/api/dialogues/${currentId}`);
        currentRevision = d.revision;
        renderMessages(d.messages);
        refreshPreview();
      }
    });

    item.querySelectorAll("[data-move]").forEach((button) => {
      button.addEventListener("click", async () => {
        const direction = button.dataset.move === "up" ? -1 : 1;
        const ids = currentMessages.map((message) => message.id);
        const index = ids.indexOf(m.id);
        const target = index + direction;
        if (index < 0 || target < 0 || target >= ids.length) return;
        [ids[index], ids[target]] = [ids[target], ids[index]];
        const result = await enqueueMutation(() => api(`/api/dialogues/${currentId}/messages/reorder`, {
          method: "POST",
          body: { message_ids: ids, base_revision: currentRevision },
        }));
        if (result) {
          renderMessages(result.messages);
          refreshPreview();
        }
      });
    });

    box.appendChild(item);
  }
  // 所有消息插入后，列表滚动条宽度才稳定；此时统一测量可避免长文本多换一行。
  box.querySelectorAll("[data-content]")
    .forEach((textarea) => resizeMessageTextarea(textarea));
  applyElementScrollRatio(box, synchronizedScrollRatio);
}

/**
 * 刷新右侧 iframe 预览（加时间戳绕过缓存）。
 *
 * @returns {void}
 */
function refreshPreview() {
  if (currentId == null) return;
  $("#previewFrame").src = `/api/dialogues/${currentId}/preview?ts=${Date.now()}`;
}

/**
 * 将固定逻辑宽度的手机画布等比缩放到预览栏，不改变模板内部排版。
 *
 * @returns {void}
 */
function fitPreview() {
  const frame = $("#previewFrame");
  const doc = frame.contentDocument;
  const phone = doc?.querySelector(".phone");
  if (!doc || !phone) return;
  phone.style.transform = "none";
  phone.style.marginBottom = "0";
  const naturalWidth = phone.offsetWidth;
  const naturalHeight = phone.offsetHeight;
  const scale = Math.min(1, Math.max(.5, (frame.clientWidth - 24) / naturalWidth));
  phone.style.transformOrigin = "top center";
  phone.style.transform = `scale(${scale})`;
  phone.style.marginBottom = `${-naturalHeight * (1 - scale)}px`;
  doc.body.style.padding = "12px";
  doc.body.style.overflowX = "hidden";
}

/**
 * 读取滚动容器当前的归一化进度。
 *
 * @param {HTMLElement} element - 可滚动元素。
 * @returns {number} 0～1 的滚动进度；不可滚动时返回 0。
 */
function getElementScrollRatio(element) {
  const maximum = Math.max(0, element.scrollHeight - element.clientHeight);
  return maximum === 0 ? 0 : Math.min(1, Math.max(0, element.scrollTop / maximum));
}

/**
 * 按归一化进度设置滚动容器位置。
 *
 * @param {HTMLElement} element - 可滚动元素。
 * @param {number} ratio - 目标滚动进度，超出范围时自动截断。
 * @returns {void}
 */
function applyElementScrollRatio(element, ratio) {
  const normalized = Math.min(1, Math.max(0, ratio));
  const maximum = Math.max(0, element.scrollHeight - element.clientHeight);
  element.scrollTop = maximum * normalized;
}

/**
 * 绑定消息编辑列表与 iframe 聊天区的双向滚动同步。
 *
 * 使用归一化滚动进度适配两侧不同的内容高度；方向锁防止程序设置
 * ``scrollTop`` 后触发反向监听形成循环。
 *
 * @returns {void}
 */
function bindScrollSynchronization() {
  if (releaseScrollSync) {
    releaseScrollSync();
    releaseScrollSync = null;
  }
  const editorList = $("#messageList");
  const previewChat = $("#previewFrame").contentDocument?.querySelector(".chat");
  if (!editorList || !previewChat) return;

  let syncingFromEditor = false;
  let syncingFromPreview = false;
  let editorFrame = 0;
  let previewFrame = 0;

  const handleEditorScroll = () => {
    if (syncingFromPreview) return;
    synchronizedScrollRatio = getElementScrollRatio(editorList);
    syncingFromEditor = true;
    applyElementScrollRatio(previewChat, synchronizedScrollRatio);
    cancelAnimationFrame(editorFrame);
    editorFrame = requestAnimationFrame(() => { syncingFromEditor = false; });
  };
  const handlePreviewScroll = () => {
    if (syncingFromEditor) return;
    synchronizedScrollRatio = getElementScrollRatio(previewChat);
    syncingFromPreview = true;
    applyElementScrollRatio(editorList, synchronizedScrollRatio);
    cancelAnimationFrame(previewFrame);
    previewFrame = requestAnimationFrame(() => { syncingFromPreview = false; });
  };

  editorList.addEventListener("scroll", handleEditorScroll, { passive: true });
  previewChat.addEventListener("scroll", handlePreviewScroll, { passive: true });
  applyElementScrollRatio(editorList, synchronizedScrollRatio);
  applyElementScrollRatio(previewChat, synchronizedScrollRatio);

  releaseScrollSync = () => {
    editorList.removeEventListener("scroll", handleEditorScroll);
    previewChat.removeEventListener("scroll", handlePreviewScroll);
    cancelAnimationFrame(editorFrame);
    cancelAnimationFrame(previewFrame);
  };
}

$("#previewFrame").addEventListener("load", () => {
  fitPreview();
  bindScrollSynchronization();
});
window.addEventListener("resize", debounce(fitPreview, 100));

// 对话设置项变更即保存
$("#fTitle").addEventListener("input", debounce(async () => {
  const result = await enqueueMutation(() => api(`/api/dialogues/${currentId}`, {
    method: "PATCH",
    body: { title: $("#fTitle").value, base_revision: currentRevision },
  }));
  if (result) {
    syncReadonlyQuoteAuthors();
    loadDialogues();
    refreshPreview();
  }
}, 500));
$("#fSelfName").addEventListener("input", debounce(async () => {
  const selfName = $("#fSelfName").value.trim();
  if (!selfName) {
    setSaveState("error", "我方名称不能为空");
    return;
  }
  const result = await enqueueMutation(() => api(`/api/dialogues/${currentId}`, {
    method: "PATCH",
    body: { self_name: selfName, base_revision: currentRevision },
  }));
  if (result) {
    syncReadonlyQuoteAuthors();
    refreshPreview();
  }
}, 500));
$("#fUiType").addEventListener("change", async () => {
  const fontSizeInput = $("#fMessageFontSize");
  if (fontSizeInput.dataset.inheritsDefault === "true") {
    fontSizeInput.value = String(getDefaultMessageFontSize($("#fUiType").value));
  }
  loadChatBackground(currentChatBackground, $("#fUiType").value);
  const result = await enqueueMutation(() => api(`/api/dialogues/${currentId}`, {
    method: "PATCH",
    body: { ui_type: $("#fUiType").value, base_revision: currentRevision },
  }));
  if (result) { loadDialogues(); refreshPreview(); }
});
$("#fMessageFontSize").addEventListener("input", debounce(async () => {
  const input = $("#fMessageFontSize");
  const parsed = Number.parseInt(input.value, 10);
  if (!Number.isFinite(parsed) || parsed < 12 || parsed > 36) return;
  input.dataset.inheritsDefault = "false";
  const result = await enqueueMutation(() => api(`/api/dialogues/${currentId}`, {
    method: "PATCH",
    body: { message_font_size: parsed, base_revision: currentRevision },
  }));
  if (result) refreshPreview();
}, 300));
$("#fMessageFontFamily").addEventListener("change", async () => {
  const family = $("#fMessageFontFamily").value || "milanting";
  const result = await enqueueMutation(() => api(`/api/dialogues/${currentId}`, {
    method: "PATCH",
    body: { message_font_family: family, base_revision: currentRevision },
  }));
  if (result) refreshPreview();
});
$("#fDevice").addEventListener("change", async () => {
  syncScaleForDevice();
  const result = await enqueueMutation(() => api(`/api/dialogues/${currentId}`, {
    method: "PATCH",
    body: { device_id: $("#fDevice").value, base_revision: currentRevision },
  }));
  if (result) refreshPreview();
});
for (const selector of [
  "#fStatusNetwork",
  "#fStatusWifi",
  "#fStatusBattery",
]) {
  $(selector).addEventListener("change", saveStatusBarSettings);
}
$("#fStatusCarrier").addEventListener("input", debounce(saveStatusBarSettings, 400));
/**
 * 上传素材文件。
 *
 * @param {File} file - 图片文件。
 * @param {"avatar"|"message_image"|"card_image"|"logo"} kind - 素材类型。
 * @returns {Promise<{id:number,url:string}>} 素材记录。
 */
async function uploadAsset(file, kind) {
  const fd = new FormData();
  fd.append("file", file);
  fd.append("kind", kind);
  return api("/api/assets", { method: "POST", body: fd });
}

// 头像上传：上传素材后写回对话
for (const [inputId, field] of [["#fSelfAvatar", "self_avatar"], ["#fCustomerAvatar", "customer_avatar"]]) {
  $(inputId).addEventListener("change", async (e) => {
    if (!e.target.files[0]) return;
    const asset = await uploadAsset(e.target.files[0], "avatar");
    const result = await enqueueMutation(() => api(`/api/dialogues/${currentId}`, {
      method: "PATCH",
      body: { [field]: asset.url, base_revision: currentRevision },
    }));
    if (result) refreshPreview();
  });
}

// 个微聊天背景：选择图片后写回对话
$("#fChatBackground").addEventListener("change", async (e) => {
  if (!e.target.files[0] || !currentId) return;
  if ($("#fUiType").value !== "wechat") {
    e.target.value = "";
    return;
  }
  try {
    const asset = await uploadAsset(e.target.files[0], "message_image");
    const result = await enqueueMutation(() => api(`/api/dialogues/${currentId}`, {
      method: "PATCH",
      body: { chat_background: asset.url, base_revision: currentRevision },
    }));
    if (result) {
      loadChatBackground(asset.url, "wechat");
      refreshPreview();
    }
  } finally {
    e.target.value = "";
  }
});

$("#btnClearChatBackground").addEventListener("click", async () => {
  if (!currentId || !currentChatBackground) return;
  const result = await enqueueMutation(() => api(`/api/dialogues/${currentId}`, {
    method: "PATCH",
    body: { chat_background: null, base_revision: currentRevision },
  }));
  if (result) {
    loadChatBackground(null, $("#fUiType").value);
    refreshPreview();
  }
});

/**
 * 追加消息并刷新编辑列表与实时预览。
 *
 * @param {object} body - 不含 base_revision 的消息创建请求体。
 * @returns {Promise<void>}
 */
async function appendMessage(body) {
  const result = await enqueueMutation(() => api(`/api/dialogues/${currentId}/messages`, {
    method: "POST",
    body: { ...body, base_revision: currentRevision },
  }));
  if (!result) return;
  const dialogue = await api(`/api/dialogues/${currentId}`);
  currentRevision = dialogue.revision;
  renderMessages(dialogue.messages);
  refreshPreview();
}

/** 关闭快捷消息或图片表情包选择面板。 */
function closeMessageLibrary() {
  $("#modalMessageLibrary").classList.add("hidden");
  $("#messageLibraryStatus").textContent = "";
  messageLibraryTargetId = null;
}

/** 拉取并渲染快捷消息列表。 */
async function loadQuickReplies() {
  const replies = await api("/api/quick-replies");
  const list = $("#quickReplyList");
  $("#quickReplyCount").textContent = `${replies.length} 条`;
  list.innerHTML = replies.length ? replies.map((reply, index) => `
    <div class="quick-reply-item" data-quick-reply-id="${reply.id}">
      <button type="button" class="quick-reply-select" data-select-quick-reply="${reply.id}"><span class="quick-reply-index">${index + 1}</span><span>${escapeHtml(reply.content)}</span></button>
      <button type="button" class="library-delete" data-delete-quick-reply="${reply.id}" title="删除快捷消息">×</button>
    </div>`).join("") : '<div class="quick-reply-empty">还没有快捷消息，请先添加</div>';
}

/** 拉取并渲染图片表情包列表。 */
async function loadStickers() {
  const stickers = await api("/api/assets?kind=sticker");
  const grid = $("#stickerGrid");
  $("#stickerCount").textContent = `${stickers.length} 张`;
  grid.innerHTML = stickers.length ? stickers.map((sticker) => `
    <div class="sticker-item" data-sticker-id="${sticker.id}">
      <button type="button" class="sticker-select" data-select-sticker="${sticker.id}" data-url="${escapeHtml(sticker.url)}" title="发送此表情包">
        <img src="${escapeHtml(sticker.url)}" alt="${escapeHtml(sticker.filename)}">
      </button>
      <button type="button" class="library-delete" data-delete-sticker="${sticker.id}" title="删除图片表情包">×</button>
    </div>`).join("") : '<div class="sticker-empty">还没有图片表情包，请先上传</div>';
}

/** 打开指定消息素材库。 */
async function openMessageLibrary(mode, messageId) {
  messageLibraryMode = mode;
  messageLibraryTargetId = messageId;
  const quick = mode === "quick-reply";
  $("#messageLibraryTitle").textContent = quick ? "选择快捷消息" : "选择图片表情包";
  $("#messageLibrarySubtitle").textContent = quick ? "选择一条内容，替换当前消息" : "选择一张图片，替换当前消息";
  $("#quickReplyLibrary").classList.toggle("hidden", !quick);
  $("#stickerLibrary").classList.toggle("hidden", quick);
  $("#messageLibraryStatus").textContent = "加载中…";
  $("#modalMessageLibrary").classList.remove("hidden");
  try {
    if (quick) await loadQuickReplies(); else await loadStickers();
    $("#messageLibraryStatus").textContent = "";
    if (quick) $("#quickReplyInput").focus();
  } catch (error) {
    $("#messageLibraryStatus").textContent = `加载失败：${error.message}`;
  }
}

$("#messageLibraryClose").addEventListener("click", closeMessageLibrary);
$("#modalMessageLibrary").addEventListener("click", (event) => {
  if (event.target === $("#modalMessageLibrary")) closeMessageLibrary();
});

$("#quickReplyForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = $("#quickReplyInput");
  const contents = input.value.split(/\r?\n/).map((content) => content.trim()).filter(Boolean);
  if (!contents.length) return;
  try {
    $("#messageLibraryStatus").textContent = "保存中…";
    const result = await api("/api/quick-replies/bulk", { method: "POST", body: { contents } });
    input.value = "";
    await loadQuickReplies();
    $("#messageLibraryStatus").textContent = `已保存 ${result.created.length} 条${result.skipped_count ? `，跳过重复 ${result.skipped_count} 条` : ""}`;
    input.focus();
  } catch (error) {
    $("#messageLibraryStatus").textContent = `批量保存失败：${error.message}`;
  }
});

$("#quickReplyList").addEventListener("click", async (event) => {
  const selectButton = event.target.closest("[data-select-quick-reply]");
  const deleteButton = event.target.closest("[data-delete-quick-reply]");
  if (selectButton) {
    const targetId = messageLibraryTargetId;
    if (targetId == null) return;
    const result = await enqueueMutation(() => api(`/api/messages/${targetId}`, {
      method: "PATCH",
      body: { msg_type: "text", content: selectButton.textContent.trim(), base_revision: currentRevision },
    }));
    if (result) {
      const dialogue = await api(`/api/dialogues/${currentId}`);
      currentRevision = dialogue.revision;
      renderMessages(dialogue.messages);
      refreshPreview();
      closeMessageLibrary();
    }
  } else if (deleteButton) {
    if (!confirm("删除这条快捷消息？已使用的聊天消息不会受影响。")) return;
    try {
      await api(`/api/quick-replies/${deleteButton.dataset.deleteQuickReply}`, { method: "DELETE" });
      await loadQuickReplies();
    } catch (error) {
      $("#messageLibraryStatus").textContent = `删除失败：${error.message}`;
    }
  }
});

$("#stickerUpload").addEventListener("change", async (event) => {
  const files = Array.from(event.target.files);
  event.target.value = "";
  if (!files.length) return;
  let uploadedCount = 0;
  const failures = [];
  for (const [index, file] of files.entries()) {
    $("#messageLibraryStatus").textContent = `正在上传 ${index + 1} / ${files.length}…`;
    try {
      await uploadAsset(file, "sticker");
      uploadedCount += 1;
    } catch (error) {
      failures.push(`${file.name}：${error.message}`);
    }
  }
  await loadStickers();
  $("#messageLibraryStatus").textContent = failures.length
    ? `成功 ${uploadedCount} 张，失败 ${failures.length} 张：${failures.join("；")}`
    : `已上传 ${uploadedCount} 张图片表情包`;
});

$("#stickerGrid").addEventListener("click", async (event) => {
  const selectButton = event.target.closest("[data-select-sticker]");
  const deleteButton = event.target.closest("[data-delete-sticker]");
  if (selectButton) {
    const targetId = messageLibraryTargetId;
    if (targetId == null) return;
    const result = await enqueueMutation(() => api(`/api/messages/${targetId}`, {
      method: "PATCH",
      body: { msg_type: "image", content: selectButton.dataset.url, base_revision: currentRevision },
    }));
    if (result) {
      const dialogue = await api(`/api/dialogues/${currentId}`);
      currentRevision = dialogue.revision;
      renderMessages(dialogue.messages);
      refreshPreview();
      closeMessageLibrary();
    }
  } else if (deleteButton) {
    if (!confirm("删除这个图片表情包？")) return;
    try {
      await api(`/api/assets/${deleteButton.dataset.deleteSticker}`, { method: "DELETE" });
      await loadStickers();
    } catch (error) {
      $("#messageLibraryStatus").textContent = `删除失败：${error.message}`;
    }
  }
});

// 追加文字、小程序或普通图片；快捷消息和表情包用于原位替换当前文字消息。
document.querySelectorAll("[data-add]").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const kind = btn.dataset.add;
    if (kind === "self-image" || kind === "customer-image") {
      pendingImageRole = kind === "customer-image" ? "customer" : "self";
      pendingImageQuoteMessageId = null;
      const input = $("#fNewMessageImage");
      input.value = "";
      input.click();
      return;
    }
    const body = kind === "card"
      ? { role: "self", msg_type: "miniprogram", content: "", card: { brand: "品牌名", title: "点击编辑卡片标题", footer: "小程序" } }
      : { role: kind, msg_type: "text", content: "点击编辑文字…" };
    await appendMessage(body);
  });
});

$("#fNewMessageImage").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  const role = pendingImageRole;
  const quoteMessageId = pendingImageQuoteMessageId;
  pendingImageRole = null;
  pendingImageQuoteMessageId = null;
  if (!file || !role) return;
  const asset = await uploadAsset(file, "message_image");
  await appendMessage({
    role,
    msg_type: "image",
    content: asset.url,
    ...(quoteMessageId ? { quote_message_id: quoteMessageId } : {}),
  });
});

// 人工确认 / 重新打开。
$("#btnReview").addEventListener("click", async () => {
  const action = currentReviewStatus === "approved" ? "reopen" : "approve";
  const result = await enqueueMutation(() => api(`/api/dialogues/${currentId}/${action}`, {
    method: "POST",
    body: { base_revision: currentRevision },
  }));
  if (result) {
    currentReviewStatus = result.review_status;
    updateReviewUi();
    loadDialogues();
    refreshPreview();
  }
});

// ── 导出 ─────────────────────────────────────────────────────────────

$("#btnExport").addEventListener("click", async () => {
  await mutationQueue;
  if (currentReviewStatus !== "approved") {
    $("#exportStatus").textContent = "请先确认当前版本";
    return;
  }
  $("#exportStatus").textContent = "导出中…";
  $("#exportResult").innerHTML = "";
  try {
    const rec = await api(`/api/dialogues/${currentId}/export`, {
      method: "POST",
      body: { scale: parseInt($("#fScale").value, 10) },
    });
    // 轮询导出状态（1 秒间隔）
    const poll = setInterval(async () => {
      const r = await api(`/api/exports/${rec.id}`);
      if (r.status === "done") {
        clearInterval(poll);
        $("#exportStatus").textContent = "完成";
        renderExportResult(r);
      } else if (r.status === "failed") {
        clearInterval(poll);
        $("#exportStatus").textContent = `失败：${r.error || "未知错误"}`;
      }
    }, 1000);
  } catch (err) {
    $("#exportStatus").textContent = `失败：${err.message}`;
  }
});

$("#exportPreviewClose").addEventListener("click", closeExportPreview);
$("#exportPreviewPrev").addEventListener("click", () => openExportPreview(exportPreviewIndex - 1));
$("#exportPreviewNext").addEventListener("click", () => openExportPreview(exportPreviewIndex + 1));
$("#exportLightbox").addEventListener("click", (event) => {
  if (event.target === event.currentTarget) closeExportPreview();
});
document.addEventListener("keydown", (event) => {
  if ($("#exportLightbox").classList.contains("hidden")) return;
  if (event.key === "Escape") closeExportPreview();
  if (event.key === "ArrowLeft") openExportPreview(exportPreviewIndex - 1);
  if (event.key === "ArrowRight") openExportPreview(exportPreviewIndex + 1);
});

// ── AI 生成 ──────────────────────────────────────────────────────────

/**
 * 清空 AI 生成弹窗中的可编辑字段，并恢复条数 / 跨度默认值。
 *
 * @returns {void}
 */
function resetGenerateForm() {
  $("#gDirection").value = "";
  $("#gCustomerName").value = "";
  $("#gSelfName").value = "";
  $("#gUiType").value = "wechat";
  $("#gCount").value = "12";
  $("#gSpan").value = "60";
  $("#gStatus").textContent = "";
  setGenerateLoading(false);
}

/**
 * 切换 AI 生成弹窗的 loading 态：遮罩、禁用表单与按钮。
 *
 * @param {boolean} loading - 是否进入生成中状态。
 * @returns {void}
 */
function setGenerateLoading(loading) {
  $("#gLoading").classList.toggle("hidden", !loading);
  $("#modalGenerate").querySelectorAll("textarea, input, select, button").forEach((el) => {
    el.disabled = loading;
  });
  if (!loading) {
    $("#gSubmit").textContent = "开始生成";
    return;
  }
  $("#gSubmit").textContent = "生成中…";
  $("#gStatus").textContent = "已提交，生成中…";
}

$("#btnNewGenerate").addEventListener("click", () => {
  setGenerateLoading(false);
  $("#modalGenerate").classList.remove("hidden");
});
$("#gCancel").addEventListener("click", () => {
  if ($("#gSubmit").disabled) return;
  $("#modalGenerate").classList.add("hidden");
});

$("#gSubmit").addEventListener("click", async () => {
  const direction = $("#gDirection").value.trim();
  const customerName = $("#gCustomerName").value.trim();
  const selfName = $("#gSelfName").value.trim();
  if (direction.length < 5) { $("#gStatus").textContent = "请填写至少 5 个字的对话方向"; return; }
  if (!customerName) { $("#gStatus").textContent = "请填写客户名称"; return; }
  if (!selfName) { $("#gStatus").textContent = "请填写我方名称"; return; }
  setGenerateLoading(true);
  try {
    const { dialogue_id } = await api("/api/generate", {
      method: "POST",
      body: {
        direction,
        customer_name: customerName,
        self_name: selfName,
        ui_type: $("#gUiType").value,
        message_count: parseInt($("#gCount").value, 10),
        time_span_minutes: parseInt($("#gSpan").value, 10),
      },
    });
    loadDialogues();
    // 轮询生成状态（1 秒间隔）
    const poll = setInterval(async () => {
      try {
        const s = await api(`/api/generate/${dialogue_id}/status`);
        if (s.status === "done") {
          clearInterval(poll);
          resetGenerateForm();
          $("#modalGenerate").classList.add("hidden");
          console.log("[AI生成] 知识库结果", {
            rag_hit: s.rag_hit,
            rag_note: s.rag_note,
            dialogue_id,
          });
          if (s.rag_hit === false) {
            alert(`提示：${s.rag_note || "未命中知识库语料，已按方向直接生成"}`);
          }
          openDialogue(dialogue_id);
        } else if (s.status === "failed") {
          clearInterval(poll);
          setGenerateLoading(false);
          $("#gStatus").textContent = `生成失败：${s.error || "未知错误"}`;
          loadDialogues();
        }
      } catch (err) {
        clearInterval(poll);
        setGenerateLoading(false);
        $("#gStatus").textContent = `查询失败：${err.message}`;
      }
    }, 1000);
  } catch (err) {
    setGenerateLoading(false);
    $("#gStatus").textContent = `提交失败：${err.message}`;
  }
});

// 手工新建空对话
$("#btnNewBlank").addEventListener("click", async () => {
  const d = await api("/api/dialogues", { method: "POST", body: { title: "未命名对话" } });
  await loadDialogues();
  openDialogue(d.id);
});

// ── 知识库 ───────────────────────────────────────────────────────────

/**
 * 将文档状态转成侧边栏徽章文案与样式。
 *
 * @param {object} doc - 知识库文档。
 * @returns {{text: string, className: string}}
 */
function corpusStatusBadge(doc) {
  const stageText = {
    validate: "校验中",
    parse: "解析中",
    clean: "清洗中",
    chunk: "切片中",
    persist: "保存中",
    embed: "向量化",
    index: "索引中",
    publish: "发布中",
  }[doc.stage];
  if (doc.status === "ready") return { text: "可检索", className: "ready" };
  if (doc.status === "failed") return { text: "失败", className: "failed" };
  if (["uploaded", "processing", "reindexing", "deleting"].includes(doc.status)) {
    return {
      text: stageText || (doc.status === "uploaded" ? "等待" : "处理中"),
      className: "pending",
    };
  }
  return { text: doc.status || "未知", className: "" };
}

/**
 * 文档状态的完整说明文案（含进度）。
 *
 * @param {object} doc - 知识库文档。
 * @returns {string}
 */
function corpusStatusText(doc) {
  const stageText = {
    validate: "校验中",
    parse: "解析中",
    clean: "清洗中",
    chunk: "切片中",
    persist: "保存切片中",
    embed: "向量化中",
    index: "建立索引中",
    publish: "发布索引中",
  }[doc.stage];
  const statusText = {
    uploaded: "等待处理",
    processing: stageText || "处理中",
    reindexing: stageText || "重新索引中",
    ready: "可检索",
    failed: `失败：${doc.error || "处理失败"}`,
    deleting: "删除中",
  }[doc.status] || doc.status;
  const progress = ["uploaded", "processing", "reindexing", "deleting"].includes(doc.status)
    ? ` · ${doc.progress}%`
    : "";
  return `${statusText}${progress}`;
}

/**
 * 切换主区空状态 / 详情面板显示。
 *
 * @param {boolean} hasSelection - 是否已选中文档。
 * @returns {void}
 */
function setCorpusSelectionVisible(hasSelection) {
  $("#corpusEmpty").classList.toggle("hidden", hasSelection);
  $("#corpusDetail").classList.toggle("hidden", !hasSelection);
}

/**
 * 拉取并渲染左侧知识库列表；处理中文档会自动刷新。
 *
 * @returns {Promise<void>}
 */
async function loadCorpus() {
  const docs = await api("/api/corpus");
  const ul = $("#corpusList");
  ul.innerHTML = "";
  $("#corpusListMeta").textContent = docs.length
    ? `共 ${docs.length} 份语料`
    : "还没有语料";

  if (currentCorpusId && !docs.some((doc) => doc.id === currentCorpusId)) {
    currentCorpusId = null;
    setCorpusSelectionVisible(false);
  }

  for (const doc of docs) {
    const li = document.createElement("li");
    li.className = doc.id === currentCorpusId ? "active" : "";
    li.dataset.id = doc.id;
    const badge = corpusStatusBadge(doc);
    const sub = `${doc.fmt.toUpperCase()} · ${doc.chunk_count} 切片`;
    li.innerHTML = `
      <div class="corpus-item-main">
        <span class="name">${escapeHtml(doc.filename)}</span>
        <span class="corpus-item-sub">${escapeHtml(sub)}</span>
      </div>
      <span class="badge ${badge.className}">${escapeHtml(badge.text)}</span>
      <span class="del" title="删除">✕</span>`;
    const open = () => selectCorpusDocument(doc.id);
    li.querySelector(".corpus-item-main").onclick = open;
    li.querySelector(".badge").onclick = open;
    li.querySelector(".del").onclick = async (e) => {
      e.stopPropagation();
      if (!confirm(`删除语料「${doc.filename}」及其向量？`)) return;
      await api(`/api/corpus/${doc.id}`, { method: "DELETE" });
      if (currentCorpusId === doc.id) {
        currentCorpusId = null;
        setCorpusSelectionVisible(false);
      }
      loadCorpus();
    };
    ul.appendChild(li);
  }

  if (currentCorpusId) {
    await showCorpusDetail(currentCorpusId, docs.find((doc) => doc.id === currentCorpusId));
  } else {
    setCorpusSelectionVisible(false);
  }

  if (docs.some((d) => ["uploaded", "processing", "reindexing", "deleting"].includes(d.status))) {
    setTimeout(loadCorpus, 2000);
  }
}

/**
 * 选中左侧语料并展示详情。
 *
 * @param {string} documentId - 知识库文档 UUID。
 * @returns {Promise<void>}
 */
async function selectCorpusDocument(documentId) {
  currentCorpusId = documentId;
  document.querySelectorAll("#corpusList li").forEach((li) => {
    li.classList.toggle("active", li.dataset.id === documentId);
  });
  await showCorpusDetail(documentId);
}

/**
 * 展示文档清洗统计、操作按钮和前 50 个切片。
 *
 * @param {string} documentId - 知识库文档 UUID。
 * @param {object} [listDoc] - 列表中的文档摘要，可减少一次状态文案计算。
 * @returns {Promise<void>}
 */
async function showCorpusDetail(documentId, listDoc) {
  const [detail, chunks] = await Promise.all([
    api(`/api/corpus/${documentId}`),
    api(`/api/corpus/${documentId}/chunks?limit=50`),
  ]);
  const statusSource = listDoc || detail;
  $("#corpusDetailTitle").textContent = detail.filename;
  $("#corpusDetailStatus").textContent = corpusStatusText(statusSource);
  $("#corpusDetailStatus").className = `muted status-${statusSource.status}`;

  const actions = $("#corpusDetailActions");
  actions.innerHTML = "";
  if (detail.status === "ready") {
    const reindex = document.createElement("button");
    reindex.className = "btn sm";
    reindex.type = "button";
    reindex.textContent = "重建索引";
    reindex.onclick = async () => {
      await api(`/api/corpus/${detail.id}/reindex`, { method: "POST" });
      loadCorpus();
    };
    actions.appendChild(reindex);
  }
  if (detail.status === "failed") {
    const retry = document.createElement("button");
    retry.className = "btn sm";
    retry.type = "button";
    retry.textContent = "重试";
    retry.onclick = async () => {
      await api(`/api/corpus/${detail.id}/retry`, { method: "POST" });
      loadCorpus();
    };
    actions.appendChild(retry);
  }
  if (["ready", "failed"].includes(detail.status)) {
    const remove = document.createElement("button");
    remove.className = "btn sm danger";
    remove.type = "button";
    remove.textContent = "删除";
    remove.onclick = async () => {
      if (!confirm(`删除语料「${detail.filename}」及其向量？`)) return;
      await api(`/api/corpus/${detail.id}`, { method: "DELETE" });
      currentCorpusId = null;
      setCorpusSelectionVisible(false);
      loadCorpus();
    };
    actions.appendChild(remove);
  }

  const report = detail.cleaning_report;
  $("#corpusDetailSummary").innerHTML = report
    ? `输入 ${report.input_units} 条 · 有效 ${report.output_units} 条 ·
       过滤 ${report.filtered_count} 条 · 切片 ${report.chunk_count} 个 ·
       索引版本 ${escapeHtml(detail.index_version || "-")}`
    : (detail.status === "ready" ? "暂无清洗报告" : "处理完成后可查看切片与清洗统计");
  $("#corpusChunks").innerHTML = chunks.map((chunk) => `
    <article class="corpus-chunk">
      <div class="corpus-chunk-meta">#${chunk.chunk_no} · ${escapeHtml(chunk.corpus_type)} · ${chunk.token_count} tokens</div>
      <pre>${escapeHtml(chunk.content)}</pre>
    </article>
  `).join("") || '<div class="muted" style="padding:18px 0">暂无已发布切片</div>';
  setCorpusSelectionVisible(true);
}

$("#btnUploadCorpus").addEventListener("click", async () => {
  const input = $("#fCorpus");
  if (!input.files[0]) {
    $("#corpusStatus").textContent = "请先选择文件";
    input.click();
    return;
  }
  $("#corpusStatus").textContent = "上传中…";
  try {
    const fd = new FormData();
    fd.append("file", input.files[0]);
    const created = await api("/api/corpus", { method: "POST", body: fd });
    $("#corpusStatus").textContent = "已提交索引";
    input.value = "";
    currentCorpusId = created.id;
    await loadCorpus();
  } catch (err) {
    $("#corpusStatus").textContent = `失败：${err.message}`;
  }
});

$("#fCorpus").addEventListener("change", () => {
  const file = $("#fCorpus").files[0];
  $("#corpusStatus").textContent = file ? `已选择：${file.name}` : "";
});
// ── 初始化 ───────────────────────────────────────────────────────────

/**
 * 页面初始化：加载机型预设与对话列表。
 *
 * @returns {Promise<void>}
 */
async function init() {
  await ensureUserIdentity();
  devices = await api("/api/devices");
  const sel = $("#fDevice");
  sel.innerHTML = devices.map((d) => `<option value="${d.id}">${escapeHtml(d.name)}</option>`).join("");
  await loadDialogues();
}

/**
 * 恢复或首次建立当前浏览器的用户标识。
 *
 * @returns {Promise<void>}
 */
async function ensureUserIdentity() {
  const modal = $("#modalUserIdentity");
  const input = $("#userIdentityInput");
  const errorBox = $("#userIdentityError");

  const establish = async (rawValue) => {
    currentUserId = rawValue.trim();
    const session = await api("/api/user-session", {
      method: "POST",
      body: { user_id: currentUserId },
    });
    currentUserId = session.user_id;
    localStorage.setItem(USER_STORAGE_KEY, currentUserId);
    $("#currentUserLabel").textContent = currentUserId;
    $("#currentUserLabel").title = currentUserId;
    modal.classList.add("hidden");
  };

  const saved = (localStorage.getItem(USER_STORAGE_KEY) || "").trim();
  if (saved) {
    try {
      await establish(saved);
      return;
    } catch (_) {
      currentUserId = "";
      localStorage.removeItem(USER_STORAGE_KEY);
    }
  }

  modal.classList.remove("hidden");
  input.focus();
  await new Promise((resolve) => {
    $("#userIdentityForm").addEventListener("submit", async (event) => {
      event.preventDefault();
      const submit = event.currentTarget.querySelector("button[type='submit']");
      errorBox.textContent = "";
      submit.disabled = true;
      try {
        await establish(input.value);
        resolve();
      } catch (error) {
        currentUserId = "";
        errorBox.textContent = error.message;
        input.focus();
      } finally {
        submit.disabled = false;
      }
    });
  });
}

init().catch((error) => {
  $("#userIdentityError").textContent = `初始化失败：${error.message}`;
  $("#modalUserIdentity").classList.remove("hidden");
});
