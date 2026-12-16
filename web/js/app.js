import './rich-text.js';
import {branches,chapterDirectory,wireDirectory,bindChapters} from './chapters.js';
import {libraryPage, bindOrganizer, favorite, filterTools, customDetails, customFields, customValues, templateSelect, wireTemplates} from './organizer.js';
import {reviewsPage,bindReviews} from './reviews.js';
import {protectForm, finishDraft, submitEntity} from './drafts.js';
import { renderMarkdown } from './markdown.js';
import { worldviewPage, wireWorldview, leaveWorldview } from './worldview.js';
import { bindSkill, skillPanel } from './project-skill.js';
import { agentPage, bindAgent, wireAgent } from './agent.js';
import { bindModelPicker, modelPickerFields } from './ai-model-picker.js';
import { showCanvasFrame } from './canvas-frame.js';
import {timelinePage, bindTimeline} from './timeline.js';
import { bindIllustrations } from './illustrations.js';
import { wireCharacterFilters } from './character-filter.js';
import { textDiff } from "./text-diff.js";
import {
  bindRelationActions,
  relationPage,
  relationEditor,
  suggestionReview,
  characterRelations,
  reanalyze,
} from "./relations-ui.js";

const $ = (selector) => document.querySelector(selector);
export const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (ch) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        ch
      ],
  );
export const seg = encodeURIComponent;
export const state = {
  projects: [],
  project: null,
  chars: [],
  stories: [],
  assets: [],
  area: "characters",
  id: "",
  tab: "profile",
  page: 1,
  query: "",
  role: "",
  faction: "",
  tag: "",
  storyStatus: "",
  storyKind: "",
  storyMember: "",
  trashKind: "",
  mediaKind: "",
  graphFocus: "",
  graphType: "",
  graphTime: "",
  suggestStatus: "pending",
  token: 0,
};
export const labels = {
  get roles() { return {
    undetermined: "未定",
    protagonist: "主要角色",
    supporting: "配角",
    antagonist: "反派",
    ...state.project?.custom_options?.role_kind,
  }; },
  get status() { return { unknown: "未定", active: "活跃", exited: "已退场", ...state.project?.custom_options?.story_status }; },
  media: {
    portrait: "立绘",
    expression: "表情包",
    cg: "CG",
    voice: "语音",
    animation: "动画",
    reference: "参考素材",
  },
  story: { event: "事件", chapter: "章节", note: "笔记" },
  ai: { offline: "本地规则分析", openai: "AI 接口分析", off: "关闭分析" },
};
const navs = {
  characters: ["◉", "角色"],
  stories: ["≡", "剧情"],
  worldview: ["◎", "世界观"],
  library: ["◇","设定与模板"],
  assets: ["▧", "媒体库"],
  canvas: ["▱", "画布"],
  timeline: ["◷", "世界时间线"],
  relations: ["⌘", "图谱"],
  suggestions: ["✧", "分析"],
  reviews: ["✓", "作品校对"],
  agent: ["✦", "对话"],
  search: ["⌕", "检索"],
  trash: ["▢", "回收站"],
  settings: ["⚙", "设置"],
};
const profileFields = {
  name: "姓名",
  disambiguation: "消歧说明",
  aliases: "别名",
  gender: "性别",
  age: "年龄",
  birthday: "生日",
  species: "种族 / 物种",
  occupation: "职业 / 身份",
  faction: "阵营",
  role_kind: "角色定位",
  story_status: "剧情状态",
  tags: "标签",
};
const descriptions = {
  appearance: "外貌特征",
  personality: "性格与动机",
  abilities: "能力与限制",
  background: "背景经历",
  arc: "角色弧光",
  plot: "涉及剧情摘要",
  notes: "私密备注",
};
const richCharacterFields = new Set(["abilities", "background", "arc"]);
const actions = new Map();
export function register(name, fn) {
  actions.set(name, fn);
}
export function btn(text, action, id = "", cls = "") {
  return `<button type="button" class="${esc(cls)}" data-act="${esc(action)}" data-id="${esc(id)}">${esc(text)}</button>`;
}
export function empty(title, help = "", action = "") {
  return `<div class="empty"><span class="empty-icon" aria-hidden="true">▤</span><h2>${esc(title)}</h2>${help ? `<p>${esc(help)}</p>` : ""}${action}</div>`;
}
export function heading(title, action = "") {
  return `<div class="page-head"><div><p class="overline">${esc(state.project?.name || "我的工作区")}</p><h1>${esc(title)}</h1></div><div class="actions">${action}</div></div>`;
}
export function options(items, current = "") {
  return Object.entries(items)
    .map(
      ([v, n]) =>
        `<option value="${esc(v)}" ${String(current) === v ? "selected" : ""}>${esc(n)}</option>`,
    )
    .join("");
}
export const editAllowed = () => state.project && !state.project.archived;
export function field(key, title, val = "", kind = "text", extra = "") {
  const name = `name="${esc(key)}"`;
  if (kind === "richtext") {
    return `<div class="rich-field"><span>${esc(title)}</span><ll-rich-editor><textarea ${name} aria-label="${esc(title)}">${esc(val)}</textarea></ll-rich-editor></div>`;
  }
  const markup =
    kind === "textarea"
      ? `<textarea ${name} ${extra}>${esc(val)}</textarea>`
      : `<input ${name} type="${kind}" value="${esc(val)}" ${extra}>`;
  return `<label class="field">${esc(title)}${markup}</label>`;
}
export function select(key, title, items, current = "") {
  return `<label class="field">${esc(title)}<select name="${esc(key)}">${options(items, current)}</select></label>`;
}
export const displayName = (c) =>
  c ? [c.name, c.disambiguation].filter(Boolean).join(" · ") : "已删除角色";
export function pathFor(suffix = "") {
  return `/projects/${seg(state.project.id)}${suffix}`;
}
export async function api(path, method = "GET", body, signal) {
  const init = { method, signal };
  if (body !== undefined) {
    if (body instanceof File) {
      init.body = body;
      init.headers = { "Content-Type": "application/octet-stream" };
    } else {
      init.headers = { "Content-Type": "application/json" };
      init.body = JSON.stringify(body);
    }
  }
  const res = await fetch("/api" + path, init);
  const data = await res.json();
  if (!res.ok) {
    const error = new Error(data.message || data.error || `请求失败 (${res.status})`);
    error.status = res.status;
    error.details = data.details;
    throw error;
  }
  return data;
}
export const projectAPI = (suffix, method, body) =>
  api(pathFor(suffix), method, body);
let toastTimer;
export function notify(message) {
  $("#notice").textContent = message;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ($("#notice").textContent = ""), 4500);
}
export function modal(title, html, onSave = null, submit = "保存") {
  const d = $("#editor");
  $("#editor-title").textContent = title;
  $("#editor-fields").innerHTML = html;
  $("#form-error").textContent = "";
  $("#submit-dialog").textContent = submit;
  $("#submit-dialog").hidden = !onSave;
  $("#cancel-dialog").textContent = onSave ? "取消" : "关闭";
  $("#submit-dialog").disabled = false;
  $("#editor-form").onsubmit = async (e) => {
    e.preventDefault();
    if (!onSave) return;
    const b = $("#submit-dialog");
    if (b.disabled) return;
    const data = new FormData(e.target);
    b.disabled = true;
    $("#editor-fields").inert = true;
    try {
      if (await onSave(data) === false) return;
      finishDraft(true);
      d.close();
    } catch (err) {
      $("#form-error").textContent = err.message;
    } finally {
      b.disabled = false;
      $("#editor-fields").inert = false;
    }
  };
  wireCharacterFilters($("#editor-fields"));
  if (!d.open) d.showModal();
  $("#editor-fields").scrollTop = 0;
}
const dialogClose = () => { if (!$("#submit-dialog").disabled && finishDraft()) $("#editor").close(); };
$("#editor").oncancel = e => { e.preventDefault(); dialogClose(); };
$("#close-dialog").onclick = dialogClose;
$("#cancel-dialog").onclick = dialogClose;
export const formObject = (f) => Object.fromEntries(f.entries());
export function go(area, id = "", tab = "profile") {
  const next =
    "#" + [state.project?.id || "", area, id, tab].map(seg).join("/");
  if (location.hash === next) refresh();
  else location.hash = next;
}
function saveSelectedProject(id) {
  try {
    localStorage.setItem("archive-selected-project", id || "");
  } catch {}
}
function selectedProject() {
  try {
    return localStorage.getItem("archive-selected-project");
  } catch {
    return "";
  }
}
function route() {
  let [pid, area, id, tab] = [];
  try {
    [pid, area, id, tab] = location.hash
      .slice(1)
      .split("/")
      .map(decodeURIComponent);
  } catch {}
  const prev = state.project?.id;
  state.project =
    state.projects.find((p) => p.id === pid) ||
    state.projects.find((p) => p.id === selectedProject()) ||
    state.projects[0] ||
    null;
  if (area!=='search') {
    state.semanticRequested=false;
    state.semanticResults=null;
    state.searchMode='';
  }
  state.area = Object.hasOwn(navs, area) ? area : "characters";
  state.id = id || "";
  state.tab = tab || "profile";
  if (prev !== state.project?.id) {
    Object.assign(state, {
      query: "",
      page: 1,
      role: "",
      storyStatus: "",
      storyKind: "",
      storyMember: "",
      trashKind: "",
      tag: "",
      faction: "",
      searchScope:"", searchMode:"", semanticResults:null, timelineBranch:"", graphFocus: "", graphStory:"", showPending:false, branch:"", libraryKind:"",
      graphType: "",
      graphTime: "",
      mediaKind: "",
      mediaMember: "",
      reviewMember: "", reviewStory:"", reviewAll:false,
    });
  }
  if (state.project) saveSelectedProject(state.project.id);
}
function sidebar() {
  const s = $("#side");
  const groups = [
    ["创作资料", ["characters", "stories", "worldview", "library", "timeline", "assets", "canvas"]],
    ["分析与检索", ["agent", "relations", "suggestions", "reviews", "search"]],
    ["项目管理", ["settings", "trash"]],
  ];
  const navigation = groups.map(([label, keys]) => {
    const buttons = keys.map(key => {
      const [icon, title] = navs[key];
      const current = state.area === key;
      return `<button class="nav-btn ${current ? "active" : ""}" data-act="nav" data-id="${key}" ${current ? 'aria-current="page"' : ""} ${!state.project && key !== "trash" && key !== "settings" ? "disabled" : ""}><span class="nav-icon" aria-hidden="true">${icon}</span>${title}</button>`;
    });
    return `<section class="nav-section"><h2>${label}</h2>${buttons.join("")}</section>`;
  }).join("");
  s.innerHTML = `<div class="current-project"><span class="eyebrow">当前项目</span><strong>${esc(state.project?.name || "尚无项目")}</strong></div><button type="button" class="nav-toggle" aria-controls="workspace-nav" aria-expanded="false">导航 ▾</button><nav id="workspace-nav" aria-label="项目功能">${navigation}</nav>`;
  const toggle = s.querySelector(".nav-toggle");
  toggle.onclick = () => toggle.setAttribute("aria-expanded", String(toggle.getAttribute("aria-expanded") !== "true"));

}
register("nav", (area) => {
  state.query = "";
  state.page = 1;
  go(area);
});
register("char", (id) => go("characters", id));
register("story", (id) => go("stories", id));
register("char-tab", (tab) => go("characters", state.id, tab));
register("reload", () => refresh());
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-act]");
  if (!b || b.disabled) return;
  try {
    await actions.get(b.dataset.act)?.(b.dataset.id, b);
  } catch (err) {
    notify(err.message);
  }
});
function leaveWorkspaceView() {
  leaveWorldview();
  document.querySelector('form.agent-panel')?.dispatchEvent(new Event('agent-leave'));
}
window.addEventListener("pagehide", leaveWorkspaceView);
window.addEventListener("hashchange", () => refresh());
export async function refresh() {
  leaveWorkspaceView();
  const request = ++state.token;
  const m = $("#archive-view");
  const programSettings = location.hash === "#/program-settings" || location.hash === "#/settings";
  m.closest(".shell").classList.toggle("program-settings-shell", programSettings);
  try {
    if (programSettings) {
      state.project = null;
      showCanvasFrame(m, $("#canvas-workspace"), "project");
      const content = await programSettingsPage();
      if (request !== state.token) return;
      m.innerHTML = content;
      return;
    }
    const projects = await api("/projects");
    if (request !== state.token) return;
    state.projects = projects;
    route();
    sidebar();
    const p = state.project;
    const canvasOwner = state.area === "canvas" ? p?.id : undefined;
    showCanvasFrame(m, $("#canvas-workspace"), "project", canvasOwner);
    if (!p && state.area !== "trash" && state.area !== "settings") {
      m.innerHTML =
        heading("我的工作区") +
        empty(
          "初始化项目",
          "先为作品建立项目，再添加角色或第一篇剧情。已有档案资料包也可以直接导入。",
          btn("新建项目", "new-project", "", "primary") +
            ' <a class="button" href="/exchange.html">导入资料包</a>',
        );
      return;
    }
    if (canvasOwner) return;
    let rows = [[], [], [], {records:[],places:{}}];
    if (p && !["agent", "worldview"].includes(state.area))
      rows = await Promise.all(
        ["/characters", "/stories", "/assets", "/organizer"].map((x) => projectAPI(x)),
      );
    if (request !== state.token) return;
    [state.chars, state.stories, state.assets, state.library] = rows;
    const content = await views[state.area]();
    if (request !== state.token) return;
    m.innerHTML =
      (p?.archived
        ? '<p class="readonly">本项目已归档，仅供浏览。可在项目设置中取消归档。</p>'
        : "") + content;
    wireView();
  } catch (err) {
    if (request === state.token)
      $("#archive-view").innerHTML = empty(
        "无法读取工作区",
        err.message,
        btn("重新加载", "reload"),
      );
  }
}
function pageList(items, render) {
  const pages = Math.max(1, Math.ceil(items.length / 30));
  state.page = Math.min(Math.max(1, state.page), pages);
  return (
    render(items.slice((state.page - 1) * 30, state.page * 30)) +
    (pages > 1
      ? `<div class="pagination">${btn("上一页", "page", Math.max(1, state.page - 1))}<span>${state.page} / ${pages}</span>${btn("下一页", "page", Math.min(pages, state.page + 1))}</div>`
      : "")
  );
}
register("page", (n) => {
  state.page = Number(n);
  refresh();
});
function searchBar(hint, extras = "") {
  const canSave=editAllowed() && ['characters','stories','assets'].includes(state.area);
  return `<form class="toolbar filter-bar" id="filters" data-area="${state.area}"><label class="filter-field filter-query"><span>关键词</span><input type="search" name="query" aria-label="关键词" placeholder="${esc(hint)}" value="${esc(state.query)}"></label>${extras}<div class="actions filter-buttons"><button type="submit" class="primary">筛选</button>${canSave?btn('保存当前筛选','save-filter'):''}</div></form>`;
}
function wireView() {
  if (state.area === "worldview") wireWorldview();
  wireAgent();
  wireDirectory();
  if (state.area==='suggestions' && state.batch?.project===state.project?.id) {
    const bar=document.querySelector('#archive-view progress');
    if (bar && bar.value<bar.max) setTimeout(()=>{ if(bar.isConnected && !$('#editor').open) refresh(); },4000);
  }
  wireCharacterFilters($("#main"));
  const f = $("#filters");
  if (f)
    f.onsubmit = (e) => {
      e.preventDefault();
      const data = formObject(new FormData(f));
      if (state.area==='search') {
        if (data.searchMode==='semantic' && data.query.trim() && !confirm('将检索词和所选项目的公开角色、剧情原文、素材标题及描述分批发送至文本模型，可能产生多次费用。继续？')) return;
        state.semanticResults=null;
        state.semanticRequested=data.searchMode==='semantic' && Boolean(data.query.trim());
      }
      Object.assign(state, data, { page: 1 });
      refresh();
    };
  document.querySelectorAll("[data-onchange]").forEach((el) => {
    el.onchange = () => {
      if (el.form?.id === "filters") Object.assign(state, formObject(new FormData(el.form)));
      state[el.dataset.onchange] = el.value;
      state.page = 1;
      refresh();
    };
  });

}
function filterOptions(k, title, items) {
  return `<label class="filter-field"><span>${esc(title)}</span><select name="${esc(k)}" aria-label="${esc(title)}" data-onchange="${esc(k)}">${options({ "": ["全部", title].join(""), ...items }, state[k])}</select></label>`;
}
const chips = (vals) =>
  `<div class="chips">${vals
    .filter(Boolean)
    .map((v) => `<span class="chip">${esc(v)}</span>`)
    .join("")}</div>`;
const memberNames = (ids) =>
  (ids || [])
    .map((id) => displayName(state.chars.find((c) => c.id === id)))
    .join("、");
function portrait(c) {
  return state.assets.find(
    (a) => a.id === c.cover_asset_id && a.mime.startsWith("image/"),
  );
}
function safeMediaURL(a) {
  return `/api/projects/${seg(state.project.id)}/assets/${seg(a.id)}/content`;
}
register('character-layout', () => {
  Object.assign(state,formObject(new FormData($('#filters'))));
  state.characterRows=!state.characterRows;
  refresh();
});
function characterList() {
  const search = state.query.trim().toLocaleLowerCase();
  const matches = state.chars.filter(
    (c) =>
      (!state.role || state.role === c.role_kind) &&
      (!state.storyStatus || state.storyStatus === c.story_status) &&
      (!state.tag || c.tags.includes(state.tag)) &&
      (!state.faction || state.faction === c.faction) &&
      (!search ||
        [
          c.name,
          c.disambiguation,
          c.occupation,
          c.faction,
          ...c.aliases,
          ...c.tags,
          ...Object.keys(descriptions)
            .filter((k) => k !== "notes")
            .map((k) => c[k]),
        ].some((v) =>
          String(v || "")
            .toLocaleLowerCase()
            .includes(search),
        )),
  );
  state.matches = matches;
  const facets = (values) =>
    Object.fromEntries(
      [...new Set(values.filter(Boolean))].sort().map((v) => [v, v]),
    );
  return (
    heading(
      "角色",
      btn(state.characterRows?'网格视图':'列表视图','character-layout') +
      (editAllowed() ? btn('批量标签','tag-batch')+btn("＋ 新增角色", "edit-char", "", "primary") : ""),
    ) +
    (editAllowed() && !state.chars.length && !state.stories.length && !state.assets.length
      ? `<section class="panel"><h2>项目入门</h2><p>从角色人设或第一篇剧情开始，两者可以分别建立。需要自定义分类、配置 AI 或备份时，打开项目设置。</p><div class="actions">${btn("创建第一个角色", "edit-char")}${btn("写第一篇剧情", "edit-story")}${btn("打开项目设置", "nav", "settings")}</div></section>`
      : "") +
    searchBar(
      "查找姓名、别名或设定",
      filterOptions("role", "定位", labels.roles) +
        filterOptions("storyStatus", "剧情状态", labels.status) +
        filterOptions(
          "tag",
          "标签",
          facets(state.chars.flatMap((c) => c.tags)),
        ) +
        filterOptions(
          "faction",
          "阵营",
          facets(state.chars.map((c) => c.faction)),
        ),
    ) +
    filterTools() + `<div class="character-results"><span>共 ${state.chars.length} 位角色</span><span>当前匹配 ${matches.length} 位</span></div>` +
    (matches.length
      ? pageList(
          matches,
          (items) => state.characterRows ? '<div class="row-list">'+items.map(c=>'<article class="row panel character-list-row">'+btn(displayName(c),'char',c.id,'title-btn')+'<span>'+esc([c.occupation,c.faction,...c.tags].filter(Boolean).join(' · '))+'</span>'+favorite('characters',c.id)+'</article>').join('')+'</div>' :
            `<div class="grid character-grid">${items
              .map((c) => {
                const a = portrait(c);
                return `<article class="tile character-card"><div class="cover">${a ? `<img loading="lazy" src="${safeMediaURL(a)}" alt="">` : `<span class="character-name-cover" title="${esc(c.name)}">${esc(c.name)}</span>`}</div><div class="tile-body">${btn(displayName(c), "char", c.id, "title-btn")}<p class="muted">${esc([c.occupation, c.faction].filter(Boolean).join(" · ") || labels.roles[c.role_kind])}</p>${chips(c.tags.slice(0, 4))}</div></article>`;
              })
              .join("")}</div>`,
        )
      : empty(
          state.chars.length ? "没有匹配的角色" : "还没有角色",
          state.chars.length
            ? "调整搜索词或筛选条件。"
            : "先建立角色，再补充设定、媒体和角色关系。",
        ))
  );
}
function detailBlocks(record, defs) {
  return Object.entries(defs)
    .map(
      ([key, title]) =>
        `<article class="panel"><h3>${esc(title)}</h3><div class="chat-markdown rich-reading">${renderMarkdown(record[key] || "尚未填写")}</div></article>`,
    )
    .join("");
}
async function characterPage() {
  if (!state.id) return characterList();
  const c = await projectAPI("/characters/" + seg(state.id));
  const tabs = {
    profile: "档案",
    timeline: "个人时间线",
    stories: "涉及剧情",
    assets: "媒体",
    relations: "角色关系",
    history: "文本版本",
  };
  const bar =
    heading(
      displayName(c),
      btn("返回角色列表", "nav", "characters") + favorite("characters",c.id) + btn("带入对话", "agent-character", c.id) +
        (editAllowed()
          ? btn("编辑角色", "edit-char", c.id, "primary") + btn("AI 角色插画", "illustrate-char", c.id) +
            btn("移至回收站", "delete-char", c.id, "danger")
          : ""),
    ) +
    `<div class="tabs character-tabs" aria-label="角色内容">${Object.entries(tabs)
      .map(([key, v]) =>
        btn(v, "char-tab", key, key === state.tab ? "selected" : ""),
      )
      .join("")}</div>`;
  if (state.tab === "timeline") return bar + await timelinePage(c.id);
  if (state.tab === "history")
    return bar + (await historyList("characters", c));
  if (state.tab === "stories")
    return (
      bar +
      `<div class="bar"><h2>关联剧情</h2>${editAllowed() ? btn("新增关联剧情", "edit-story") : ""}</div>` +
      storyRows(
        state.stories.filter(
          (s) => c.story_ids?.includes(s.id) || s.character_ids?.includes(c.id),
        ),
      )
    );
  if (state.tab === "assets")
    return (
      bar +
      `<div class="bar"><h2>角色媒体</h2>${editAllowed() ? btn("上传媒体", "upload", c.id) : ""}</div>` +
      mediaGrid(state.assets.filter((a) => a.character_ids.includes(c.id)))
    );
  if (state.tab === "relations") return bar + (await characterRelations(c));
  const cover = portrait(c);
  const basic = customDetails(c) + Object.entries(profileFields)
    .filter(([key]) => !['name','aliases','tags','role_kind','story_status'].includes(key))
    .map(([key,title]) => `<div><dt>${esc(title)}</dt><dd>${esc(c[key] || '—')}</dd></div>`).join('');
  return bar + `<div class="character-profile-layout">
    <div class="character-profile-side">
      <section class="panel character-identity">
        <div class="character-identity-cover">${cover ? `<img src="${safeMediaURL(cover)}" alt="${esc(displayName(c))}的封面">` : `<span>${esc(c.name)}</span>`}</div>
        <div class="character-identity-body"><h2>${esc(displayName(c))}</h2>
          ${c.aliases?.length ? `<p class="muted">别名 · ${esc(c.aliases.join('、'))}</p>` : ''}
          <div class="character-badges"><span>${esc(labels.roles[c.role_kind] || '未定')}</span><span>${esc(labels.status[c.story_status] || '未定')}</span></div>
          ${c.tags.length ? chips(c.tags) : ''}
        </div>
      </section>
      <section class="panel character-basics"><h2>基础信息</h2><dl>${basic}</dl></section>
    </div>
    <div class="character-profile-content">
      <section class="panel character-wardrobe"><div class="bar"><h2>衣服库</h2><small>${c.wardrobe?.length || 0} 套服装</small></div>${c.wardrobe?.length ? `<ul>${c.wardrobe.map(outfit => `<li>${esc(outfit)}</li>`).join('')}</ul>` : '<p class="muted">尚未添加服装，可在编辑角色中补充。</p>'}</section>
      <div class="character-narratives">${detailBlocks(c, descriptions)}</div>
    </div>
  </div>`;
}
async function editCharacter(id) {
  const projectId = state.project.id;
  const c = id ? await projectAPI("/characters/" + seg(id)) : {};
  const core = Object.entries(profileFields).map(([k, v]) =>
    k === "role_kind"
      ? select(k, v, labels.roles, c[k])
      : k === "story_status"
        ? select(k, v, labels.status, c[k])
        : field(
            k,
            v + (["aliases", "tags"].includes(k) ? "（逗号分隔）" : ""),
            Array.isArray(c[k]) ? c[k].join("，") : c[k],
            "text",
            k === "name" ? 'required maxlength="120"' : "",
          ),
  );
  modal(
    id ? "编辑角色" : "新增角色",
    (id?"":templateSelect()) + `<div class="form-grid">${core.join("")}${customFields(c)}</div>` +
      select("cover_asset_id", "角色封面", {"": "使用名字封面", ...Object.fromEntries(state.assets.filter(a => a.mime.startsWith("image/")).map(a => [a.id, a.title || a.name]))}, c.cover_asset_id || "") +
      '<p class="muted">可选择当前项目媒体库中的任意图片。不选择图片时显示角色名字，卡片尺寸保持不变。</p>' +
      field("wardrobe", "衣服库（每行一套，可写名称、颜色和款式，每套最多 120 字）", (c.wardrobe || []).join("\n"), "textarea") +
      `<div class="character-writing">${Object.entries(descriptions)
        .map(([key, title]) => field(key, title, c[key], richCharacterFields.has(key) ? "richtext" : "textarea"))
        .join("")}</div>`,
    async (f) => {
      const data = formObject(f);
      delete data.template;
      for (const k of Object.keys(data)) if (k.startsWith('custom.')) delete data[k];
      data.custom_fields=customValues(f);
      data.wardrobe = data.wardrobe.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
      for (const k of ["aliases", "tags"])
        data[k] = data[k]
          .split(/[,，、\n]/)
          .map((x) => x.trim())
          .filter(Boolean);
      const norm = text=>text.trim().normalize('NFKC').toLocaleLowerCase();
      const keys = new Set([data.name,...data.aliases].map(norm));
      const conflicts = (await projectAPI('/characters')).filter(other=>other.id!==id &&
        [other.name,...other.aliases].some(n=>keys.has(norm(n))));
      if (conflicts.length && !confirm('姓名或别名与以下角色重复，请核对消歧说明。\n'+
        conflicts.map(c=>displayName(c)+' · '+c.aliases.join('、')).join('\n')+'\n仍保留同名角色？')) throw Error('请修改姓名、别名或消歧说明');
      const saved = await submitEntity("/characters" + (id ? "/" + seg(id) : ""),id,data,historyFields);
      notify("角色已保存");
      go("characters", saved.id);
    },
  );
  protectForm(projectId,'characters',id,c);
  wireTemplates();
}
register("edit-char", editCharacter);

function storyRows(rows) {
  if (!rows.length) return empty("没有剧情条目");
  return `<div class="row-list">${rows.map((s) => `<article class="row panel"><div>${btn(s.name, "story", s.id, "title-btn")}<div class="chat-markdown rich-reading">${renderMarkdown(s.summary)}</div><small>${esc(memberNames(s.character_ids))}</small>${state.area==='characters' && s.participation?.[state.id]?'<p>参与方式 · '+esc(s.participation[state.id])+'</p>':''}</div><span class="chip">${esc(labels.story[s.kind])}</span></article>`).join("")}</div>`;
}

async function storyPage() {
  if (!state.id) {
    const matches = state.stories.filter((s) =>
      (!state.branch || state.branch===(s.branch||'main')) &&
      (!state.storyKind || s.kind === state.storyKind) &&
      (!state.storyMember || s.character_ids.includes(state.storyMember)) &&
      [s.name, s.summary, s.content]
        .join(" ")
        .toLowerCase()
        .includes(state.query.trim().toLowerCase()),
    );
    return (
      heading(
        "剧情",
        btn('全书导出','book-export')+(editAllowed() ? btn("＋ 新增剧情", "edit-story", "", "primary") : ""),
      ) +
      searchBar("搜索剧情标题、摘要或正文",
        filterOptions("branch","世界线",branches()) + filterOptions("storyKind", "剧情类型", labels.story) +
        filterOptions("storyMember", "涉及角色", Object.fromEntries(state.chars.map(c => [c.id, displayName(c)])))
      ) +
      filterTools() + chapterDirectory() + pageList(matches, storyRows)
    );
  }
  const s = await projectAPI("/stories/" + seg(state.id));
  const places = await projectAPI("/stories/" + seg(s.id) + "/locations");
  const placeSection = `<section class="panel"><h2>文中地点</h2>${places.locations === null
    ? (editAllowed() ? '<p>将本版剧情正文和已保存的世界观发送至已配置的 AI 接口，识别地点并提取原文引句。</p>' + btn('分析文中地点', 'analyze-locations', s.id) : '<p>本版尚无地点分析。</p>')
    : places.locations.length ? `<ul>${places.locations.map(place => `<li><strong>${esc(place.name)}</strong><blockquote>${esc(place.quote)}</blockquote></li>`).join('')}</ul>` : '<p>本版正文未识别出地点。</p>'}</section>`;
  const due=state.library.records.filter(r=>r.kind==='clue' && !r.data.complete && r.data.expected===s.id);
  const controls =
    btn("返回剧情列表", "nav", "stories") + favorite("stories",s.id) + btn("带入对话", "agent-story", s.id) +
    (editAllowed()
      ? btn("编辑剧情", "edit-story", s.id, "primary") + btn("AI 剧情插画", "illustrate-story", s.id) +
        (state.project.ai_mode !== "off" ? btn("根据本篇分析关系", "analyze-story", s.id) : "") +
        btn("移至回收站", "delete-story", s.id, "danger")
      : "");
  return (
    heading(s.name, controls) +
    (due.length?'<section class="panel">本章待回收伏笔 · '+esc(due.map(r=>r.name).join('、'))+btn('查看伏笔','manage-clues')+'</section>':'') +
    `<div class="story-detail-cards"><section class="panel"><h3>${esc(labels.story[s.kind])}</h3><div class="chat-markdown rich-reading story-summary">${renderMarkdown(s.summary)}</div><div class="chat-markdown rich-reading story-content">${renderMarkdown(s.content)}</div><h3>涉及角色</h3><div class="actions" data-person-list>${(s.character_ids || []).map((id) => '<div class="story-person">'+btn(displayName(state.chars.find((c) => c.id === id)), "char", id)+(s.participation?.[id]?'<span>'+esc(s.participation[id])+'</span>':'')+'</div>').join("") || "暂无"}</div></section>${placeSection}<section class="panel"><div class="bar"><h2>场景媒体</h2>${editAllowed()?btn("上传场景素材","upload"):""}</div>${mediaGrid(state.assets.filter(a=>a.story_ids?.includes(s.id)))}</section><section aria-label="文本版本"><h2>文本版本</h2>${await historyList("stories", s)}</section></div>`
  );
}

export async function editStory(id, draft = null) {
  const project = state.project;
  const s = id
    ? await projectAPI("/stories/" + seg(id))
    : {
        character_ids:
          state.area === "characters" && state.id ? [state.id] : [],
      };
  // The agent workspace does not hydrate the full story/character lists.
  const choices = draft ? await projectAPI('/agent') : {stories:state.stories,characters:state.chars};
  if (project !== state.project || !editAllowed()) return;
  if (draft) {
    if (id && s.revision !== draft.revision) throw new Error('目标已更新，请重新生成，或另存为新剧情');
    s.content = draft.content;
    s.character_ids = [...new Set([...s.character_ids, ...draft.cast])];
    if (!id) Object.assign(s, { kind: 'chapter', sort_order: draft.order });
  }
  const forks=Object.fromEntries(choices.stories.filter(r=>r.id!==id).map(r=>[r.id,r.name]));
  if (s.fork_id && !Object.hasOwn(forks,s.fork_id)) forks[s.fork_id]='原分叉章节暂不可用（保留关联）';
  modal(
    draft ? (id ? '审核草稿并更新剧情' : '保存为新剧情') : (id ? "编辑剧情" : "新增剧情"),
    '<div class="form-grid story-fields">'+field("name", "标题", s.name, "text", "required") +
      select("kind", "类型", labels.story, s.kind || "event") +
      field('volume','卷名',s.volume) +
      field(
        "sort_order",
        "排列序号",
        s.sort_order || 0,
        "number",
        'required step="1"',
      ) +
      field('branch','世界线（留空为主线）',s.branch)+
      select('fork_id','分叉章节',{'':'无',...forks},s.fork_id)+'</div>'+
      field("summary", "摘要", s.summary, "textarea", 'rows="3"') +
      field("content", "正文", s.content, "richtext") +
      `<div class="summary-tools"><button type="button" id="generate-summary">用 AI 总结剧情</button>
        <small>将当前正文和已保存的世界观发送至已配置的 AI 接口。</small>
        <div class="prose" id="summary-preview" aria-live="polite"></div>
        <button type="button" id="apply-summary" hidden>采用此摘要</button></div>` +
      "<h3>涉及角色</h3>" +
      linkFields('character',choices.characters,s.character_ids,s.participation,true),
    async (f) => {
      if (project.id !== state.project?.id) throw new Error('项目已切换，请重新打开剧情');
      const data = {
        ...formObject(f),
        sort_order: Number(f.get("sort_order")),
        character_ids: f.getAll("character_ids"),
        participation: Object.fromEntries(f.getAll('character_ids').map(key=>[key,f.get('caption.'+key)])),
      };
      for (const k of Object.keys(data)) if (k.startsWith('caption.')) delete data[k];
      const saved = await submitEntity("/stories" + (id ? "/" + seg(id) : ""),id,data,historyFields);
      notify("剧情已保存");
      go("stories", saved.id);
    },
  );
  protectForm(project.id,'stories',id,s,Boolean(draft));
  const generate = $("#generate-summary"), apply = $("#apply-summary"), preview = $("#summary-preview");
  const {content, summary} = generate.form.elements;
  const contentEditor = content.closest('ll-rich-editor');
  let generation = 0;
  content.addEventListener("input", () => {
    generation++;
    generate.disabled = false;
    apply.hidden = true;
    preview.textContent = "";
  });
  generate.onclick = async () => {
    apply.hidden = true;
    if (!content.value.trim()) {
      preview.textContent = "请先填写剧情正文";
      contentEditor.focus();
      return;
    }
    const current = ++generation;
    generate.disabled = true;
    preview.textContent = "正在生成摘要…";
    try {
      const data = await projectAPI("/stories/summary", "POST", {content: content.value});
      if (current !== generation) return;
      preview.textContent = data.summary;
      apply.hidden = false;
    } catch (err) {
      if (current === generation) preview.textContent = err.message;
    } finally {
      if (current === generation) generate.disabled = false;
    }
  };
  apply.onclick = () => {
    summary.value = preview.textContent;
    summary.dispatchEvent(new Event('input',{bubbles:true}));
    preview.textContent = "已填入摘要，可编辑后保存。";
    apply.hidden = true;
    summary.focus();
  };
}
register('manage-clues',()=>{state.libraryKind='clue';go('library');});
register("edit-story", id => editStory(id));
register("analyze-locations", async (id, button) => {
  const story = state.stories.find(item => item.id === id);
  button.disabled = true;
  button.textContent = "正在分析地点…";
  try {
    await projectAPI("/stories/" + seg(id) + "/locations", "POST", {revision:story.revision});
    if (button.isConnected) await refresh();
  } finally {
    button.disabled = false;
    button.textContent = "分析文中地点";
  }
});
register("analyze-story", async (id) => {
  await projectAPI("/stories/" + seg(id) + "/analyze", "POST", {});
  state.suggestStatus = "pending";
  notify("剧情分析任务已提交，可在这里查看进度和审核建议");
  go("suggestions");
});

const historyFields = {
  cover_asset_id: "角色封面",custom_fields:"自定义字段",participation:"参与说明",volume:"卷名",branch:"世界线",fork_id:"分叉章节",
  wardrobe: "衣服库",
  ...profileFields,
  ...descriptions,
  kind: "类型",
  summary: "摘要",
  content: "正文",
  sort_order: "排列序号",
  character_ids: "涉及角色",
  story_ids: "关联剧情",
};
function historyValue(k, v) {
  if (k === "cover_asset_id") return state.assets.find(a => a.id === v)?.title || (v ? "图片已移除" : "使用名字封面");
  if (k === "character_ids") return memberNames(v);
  if (k === "story_ids")
    return (v || [])
      .map((id) => state.stories.find((s) => s.id === id)?.name || id)
      .join("、");
  if (Array.isArray(v)) return v.join("、");
  if (v && typeof v==="object") return JSON.stringify(v);
  return (
    {
      kind: labels.story,
      role_kind: labels.roles,
      story_status: labels.status,
    }[k]?.[v] || String(v ?? "")
  );
}
async function historyList(kind, record) {
  const versions = await projectAPI(`/${kind}/${seg(record.id)}/revisions`);
  return `<div class="row-list">${versions.map((v) => `<article class="row panel"><div><strong>版本 ${esc(v.revision)}</strong> <small>${esc(v.created_at)}</small></div><div class="actions">${btn("查看差异", "history", v.revision)}${editAllowed() && v.revision !== record.revision ? btn("还原此版", "restore-version", v.revision) : ""}</div></article>`).join("")}</div>`;
}
register("history", async (n) => {
  const kind = state.area,
    base = `/${kind}/${seg(state.id)}`;
  if (kind === "stories") {
    const projectId = state.project.id, storyId = state.id;
    const revisions = await projectAPI(base + "/revisions");
    if (state.project?.id === projectId && state.area === kind && state.id === storyId)
      showStoryComparison(revisions, Number(n), base);
    return;
  }
  const [current, revisions] = await Promise.all([
    projectAPI(base),
    projectAPI(base + "/revisions"),
  ]);
  const old = revisions.find((v) => String(v.revision) === n)?.snapshot;
  if (!old) throw new Error("版本不存在");
  const entries = Object.entries(historyFields).filter(([k]) =>
    Object.hasOwn(old, k),
  );
  const diff = entries.filter(
    ([k]) => JSON.stringify(current[k]) !== JSON.stringify(old[k]),
  );
  modal(
    "版本 " + n + " 与当前内容",
    diff.length
      ? diff
          .map(
            ([k, title]) =>
              `<section class="panel"><h3>${esc(title)}</h3><small>历史内容</small><p class="prose">${esc(historyValue(k, old[k]) || "空")}</p><small>当前内容</small><p class="prose">${esc(historyValue(k, current[k]) || "空")}</p></section>`,
          )
          .join("")
      : "<p>此版与当前内容一致。</p>",
  );
});
function showStoryComparison(revisions, selected, base) {
  if (!revisions.length) throw new Error("暂无剧情版本");
  const byId = new Map(revisions.map((item) => [item.revision, item.snapshot]));
  const latest = revisions[0].revision;
  const initialFrom = selected === latest ? revisions[1]?.revision || latest : selected;
  const versionNames = Object.fromEntries(revisions.map(({revision}) => [revision, `版本 ${revision}`]));
  const summaryAllowed = Boolean(state.project.diff_ai_enabled);
  modal("剧情版本对比", '<div class="form-grid">' +
    select("diff-from", "起始版本", versionNames, initialFrom) +
    select("diff-to", "目标版本", versionNames, latest) +
    '</div><div id="diff-result"></div>');
  const form = document.querySelector("#editor-form");
  const from = form.elements.namedItem("diff-from"), to = form.elements.namedItem("diff-to");
  const output = form.querySelector("#diff-result");
  function render() {
    const left = byId.get(Number(from.value)), right = byId.get(Number(to.value));
    const fields = [["name", "标题"], ["kind", "类型"], ["summary", "摘要"], ["content", "正文"], ["sort_order", "排列序号"]];
    const sections = [];
    for (const [key, title] of fields) {
      const before = historyValue(key, left[key]), after = historyValue(key, right[key]);
      if (before === after) continue;
      const {parts, approximate} = textDiff(before, after);
      const inline = parts.map(({type,text}) => {
        const tag = {add: "ins", remove: "del"}[type];
        return tag ? `<${tag}>${esc(text)}</${tag}>` : esc(text);
      }).join("");
      sections.push(`<section class="panel story-diff"><h3>${title}</h3>${approximate ? '<p class="muted">改写范围较大，此字段按连续片段标出差异。</p>' : ''}<div class="prose">${inline}</div></section>`);
    }
    if (!sections.length) {
      output.innerHTML = '<p role="status">两个版本的剧情文本一致。</p>';
      return;
    }
    output.innerHTML = `<p class="story-diff">版本 ${esc(from.value)} → 版本 ${esc(to.value)}　<del>删除</del>　<ins>新增</ins></p>${sections.join("")}`;
    if (!summaryAllowed) return;
    output.insertAdjacentHTML("beforeend", '<section class="panel"><button type="button" class="diff-summary">生成 AI 差异总结</button><p class="prose" aria-live="polite"></p></section>');
    const button = output.querySelector(".diff-summary"), result = button.nextElementSibling;
    button.onclick = async () => {
      button.disabled = true;
      result.textContent = "正在生成总结…";
      try {
        const data = await projectAPI(base + "/diff-summary", "POST", {from_revision:Number(from.value), to_revision:Number(to.value)});
        result.textContent = data.summary;
      } catch (error) {
        result.textContent = error.message;
      } finally {
        button.disabled = false;
      }
    };
  }
  from.onchange = to.onchange = render;
  render();
}
register("restore-version", async (n) => {
  const base = `/${state.area}/${seg(state.id)}`;
  const current = await projectAPI(base);
  modal(
    "还原历史版本",
    `<p>将版本 ${esc(n)} 的文本内容保存为新版本。${state.area === 'characters' ? '保留当前有效封面，无封面时显示姓名。' : ''}</p>`,
    async () => {
      const choice = $('#editor [name=fork_action]');
      try {
        await projectAPI(base + "/revisions/" + seg(n) + "/restore", "POST", {
          revision: current.revision, fork_action: choice?.value,
        });
      } catch (err) {
        if (!err.details?.trashed_fork || choice) throw err;
        $('#editor-fields').insertAdjacentHTML('beforeend', '<p class="readonly">分叉来源「'+esc(err.details.trashed_fork)+'」已移入回收站。</p>'+
          select('fork_action','还原方式',{'':'请选择','restore':'同时恢复来源章节，保留分叉关联','skip':'仅还原可用内容，清除本版分叉关联'}));
        $('#editor [name=fork_action]').required=true;
        $('#submit-dialog').textContent='确认还原';
        return false;
      }
      notify("版本已还原");
      await refresh();
    },
    "还原",
  );
});

function mediaPreview(a, large = false) {
  const ready=a.preview?.status==='ready', original=safeMediaURL(a);
  const url = ready && a.mime.startsWith('image/') && !large?original.replace(/content$/,'poster'):
    ready && !a.mime.startsWith('image/')?original.replace(/content$/,'compatible'):original,
    name = esc(a.title || a.name);
  let control = "<span>文件</span>";
  if (a.mime.startsWith("image/"))
    control = `<img loading="lazy" src="${url}" alt="${name}">`;
  if (a.mime.startsWith("audio/"))
    control = `<audio controls preload="none" src="${url}" aria-label="${name}"></audio>`;
  if (a.mime.startsWith("video/"))
    control = `<video ${ready?'poster="'+original.replace(/content$/,'poster')+'"':''} controls playsinline preload="metadata" src="${url}" aria-label="${name}"></video>`;
  return `<div class="media-preview ${large ? "large" : ""}">${control}</div>`;
}
function linkFields(kind,items,selected=[],details={},participation=false) {
  return '<div class="checks link-fields">'+items.map(row=>{
    const value=details?.[row.id];
    return `<div><label><input type="checkbox" name="${kind}_ids" value="${esc(row.id)}" ${selected.includes(row.id)?'checked':''}> ${esc(displayName(row))}</label>
      <div class="actions">${field('caption.'+row.id,participation?'参与方式':'说明',participation?value:value?.caption)}
      ${participation?'':field('sort.'+row.id,'顺序',value?.sort_order || 0,'number')}</div></div>`;
  }).join('')+'</div>';
}
function linkInfo(f,kind) {
  return Object.fromEntries(f.getAll(kind+'_ids').map(id=>[id,{caption:f.get('caption.'+id),sort_order:Number(f.get('sort.'+id))}]));
}
function mediaGrid(rows) {
  const detail=a=>state.area==='characters'?a.character_links?.[state.id]:state.area==='stories'?a.story_links?.[state.id]:null;
  rows=[...rows].sort((a,b)=>(detail(a)?.sort_order||0)-(detail(b)?.sort_order||0));
  return rows.length
    ? `<div class="grid">${rows.map((a) => `<article class="tile">${mediaPreview(a)}<div class="tile-body">${btn(a.title || a.name, "asset", a.id, "title-btn")}<p>${esc(labels.media[a.category])} · ${esc(memberNames(a.character_ids) || "项目共享")}</p>${detail(a)?.caption?'<p>'+esc(detail(a).caption)+'</p>':''}${a.outfit ? `<p>服装 · ${esc(a.outfit)}</p>` : ""}</div></article>`).join("")}</div>`
    : empty("没有媒体素材");
}
function mediaPage() {
  const header = heading(
    "媒体库",
    editAllowed() ? btn("＋ 上传媒体", "upload", "", "primary") : "",
  );
  if (!state.id) {
    const rows = state.assets.filter(
      (a) =>
        (!state.mediaKind || state.mediaKind === a.category) &&
        (!state.mediaMember || a.character_ids.includes(state.mediaMember)) &&
        [a.title, a.name, a.description,...a.tags,a.source,a.copyright,memberNames(a.character_ids)]
          .join(" ")
          .toLowerCase()
          .includes(state.query.toLowerCase()),
    );
    return (
      header +
      searchBar(
        "搜索素材名称或关联角色",
        filterOptions("mediaKind", "类别", labels.media) + filterOptions("mediaMember", "关联角色", Object.fromEntries(state.chars.map(c => [c.id, displayName(c)]))),
      ) +
      filterTools() + pageList(rows, mediaGrid)
    );
  }
  const a = state.assets.find((a) => a.id === state.id);
  if (!a) return header + empty("素材不存在");
  return (
    heading(
      a.title || a.name,
      btn("返回媒体库", "nav", "assets") +
        (editAllowed()
          ? btn("编辑素材", "edit-asset", a.id, "primary") +
            btn("移至回收站", "delete-asset", a.id, "danger")
          : ""),
    ) +
    `<div class="media-detail"><div class="media-detail-stage">${mediaPreview(a, true)}</div><section class="panel media-detail-info"><h2>素材信息</h2><p>${esc({ready:"预览已生成",failed:"预览失败",pending:"等待生成预览"}[a.preview?.status])} · ${esc(a.preview?.info)}</p>${editAllowed()?btn(a.preview?.status==="failed"?"重试预览":"生成预览","generate-preview",a.id):""}<p class="prose">${esc(a.description)}</p>${chips(a.tags)}<dl><dt>来源</dt><dd>${esc(a.source)}</dd><dt>版权</dt><dd>${esc(a.copyright)}</dd><dt>文件名</dt><dd>${esc(a.name)}</dd><dt>类别</dt><dd>${esc(labels.media[a.category])}</dd><dt>大小</dt><dd>${esc((a.size / 1024).toFixed(1))} KB</dd>${a.outfit ? `<dt>服装</dt><dd>${esc(a.outfit)}</dd>` : ""}</dl><section class="media-associations"><h3>关联角色</h3><div class="actions" data-person-list>${a.character_ids.map(id => btn(displayName(state.chars.find(c => c.id === id)), "char", id)).join("") || "项目共享"}</div></section><section class="media-associations"><h3>关联剧情</h3><div class="actions">${(a.story_ids || []).map(id => btn(state.stories.find(s => s.id === id)?.name || "剧情", "story", id)).join("") || "暂无"}</div></section><div class="media-download"><a class="button" download="${esc(a.name)}" href="${safeMediaURL(a)}">下载原文件</a></div></section></div>`
  );
}
register("asset", (id) => go("assets", id));
register('generate-preview',async(id,b)=>{
  b.disabled=true;
  b.textContent='处理中…';
  try { await projectAPI('/assets/'+seg(id)+'/preview','POST',{});await refresh(); }
  finally { b.disabled=false; b.textContent='重试预览'; }
});
register("upload", (id) => {
  modal(
    "上传媒体",
    '<label class="field">选择文件<input required type="file" name="file" accept="image/*,audio/*,video/*"></label>' +
      field("title", "素材标题（留空沿用文件名）") +
      select("category", "素材类别", labels.media) +
      select(
        "character_id",
        "关联角色",
        {
          "": "项目共享",
          ...Object.fromEntries(state.chars.map((c) => [c.id, displayName(c)])),
        },
        id,
      ) + select('story_id', '关联剧情', {'':'无', ...Object.fromEntries(state.stories.map(s=>[s.id,s.name]))}, state.area==='stories'?state.id:''),
    async (f) => {
      const file = f.get("file");
      const params = new URLSearchParams({
        name: file.name,
        title: f.get("title") || file.name,
        category: f.get("category"),
      });
      if (f.get("story_id")) params.set("story_id",f.get("story_id"));
      if (f.get("character_id"))
        params.set("character_id", f.get("character_id"));
      const a = await projectAPI("/assets?" + params, "POST", file);
      const project=state.project.id;
      projectAPI('/assets/'+seg(a.id)+'/preview','POST',{}).then(()=>{
        if (state.project?.id===project && state.area==='assets' && state.id===a.id && !$('#editor').open) refresh();
      }).catch(err=>notify(err.message));
      notify("上传完成");
      go("assets", a.id);
    },
    "上传",
  );
});
register("edit-asset", (id) => {
  const a = state.assets.find((a) => a.id === id);
  modal(
    "编辑素材",
    field("title", "标题", a.title, "text", "required") +
      select("category", "类别", labels.media, a.category) +
      "<h3>关联角色</h3>" +
      linkFields('character',state.chars,a.character_ids,a.character_links) + '<h3>关联剧情</h3>' + linkFields('story',state.stories,a.story_ids,a.story_links) +
      field('description','描述',a.description,'textarea') + field('tags','标签（逗号分隔）',a.tags.join('，')) + field('source','来源',a.source) + field('copyright','版权备注',a.copyright),
    async (f) => {
      await projectAPI("/assets/" + seg(id), "PATCH", {
        title: f.get("title"),description:f.get('description'),tags:f.get('tags').split(/[,，、]/),source:f.get('source'),copyright:f.get('copyright'),
        character_links:linkInfo(f,'character'),story_links:linkInfo(f,'story'),
        category: f.get("category"),
        story_ids: f.getAll("story_ids"),
        character_ids: f.getAll("character_ids"),
      });
      notify("素材已更新");
      await refresh();
    },
  );
});

const entityLabels = {
  relationships: "关系", timeline: "时间线事件",
  projects: "项目",
  characters: "角色",
  stories: "剧情",
  assets: "素材",
};
for (const [action, kind] of [
  ["delete-char", "characters"],
  ["delete-story", "stories"],
  ["delete-asset", "assets"],
])
  register(action, async (id) => {
    const base = `/${kind}/${seg(id)}`;
    const item =
      kind === "assets"
        ? state.assets.find((a) => a.id === id)
        : await projectAPI(base);
    const impact = kind === 'assets' ? await projectAPI(base + '/impact') : null;
    const affected = impact ? Object.entries({characters:'关联角色', stories:'关联剧情', covers:'使用该封面的角色', projects:'项目封面'})
      .map(([key,label]) => '<p>' + label + ' · ' + ((impact[key] || []).map(r => esc(r.name) + (r.deleted_at ? '（回收站）' : '')).join('、') || '无') + '</p>').join('') +
      '<p>恢复素材后会恢复原关联，封面需重新选择。</p>' : '';
    modal(
      "移至回收站",
      `<p>将「${esc(item.title || item.name)}」移至项目回收站？可以稍后恢复。</p>${affected}`,
      async () => {
        await projectAPI(
          base,
          "DELETE",
          item.revision ? { revision: item.revision } : { impact },
        );
        notify("已移至回收站");
        go(kind);
      },
      "移至回收站",
    );
  });
async function trashPage() {
  const [entities, projects] = await Promise.all([
    state.project ? projectAPI("/trash") : [],
    api("/projects/trash"),
  ]);
  const query = state.query.trim().toLowerCase();
  const section = (title, items, type) => {
    const matches = items.filter(item =>
      (!state.trashKind || state.trashKind === (type || item.type)) &&
      (item.title || item.name).toLowerCase().includes(query)
    );
    const rows = matches.map(item => {
      const kind = type || item.type;
      const restore = kind === "projects" || editAllowed()
        ? btn("恢复", "restore-item", kind + "/" + item.id) : "";
      return `<article class="row panel"><div><strong>${esc(item.title || item.name)}</strong><p>${esc(entityLabels[kind])} · ${esc(item.deleted_at)}</p></div>${restore}</article>`;
    });
    const emptyText = items.length ? "没有符合条件的记录。" : "回收站为空。";
    return `<section class="trash-section"><h2>${title}（${matches.length}）</h2>` + (rows.length
      ? `<div class="row-list">${rows.join("")}</div>` : `<p class="muted">${emptyText}</p>`) + "</section>";
  };
  const showEntities = state.project && state.trashKind !== "projects";
  const showProjects = !state.trashKind || state.trashKind === "projects";
  return heading("回收站") + searchBar("搜索已删除的资料或项目", state.project
    ? filterOptions("trashKind", "资料类型", entityLabels) : "") +
    (showEntities ? section("当前项目资料", entities) : "") +
    (showProjects ? section("已删除项目", projects, "projects") : "");
}
register("restore-item", async (key) => {
  const [kind, id] = key.split("/");
  if (kind === "projects")
    await api("/projects/" + seg(id) + "/restore", "POST", {});
  else {
    const route=pathFor('/'+kind+'/'+seg(id)+'/restore');
    try { await api(route,'POST',{}); }
    catch (err) {
      const matches=err.details?.duplicates;
      if (kind!=='timeline' || !matches?.length) throw err;
      const revisions=Object.fromEntries(matches.map(r=>[r.id,r.revision]));
      const cards=matches.map(r=>{
        const story=state.stories.find(s=>s.id===r.story_id)?.name;
        return '<article class="panel"><h3>'+esc(r.title)+'</h3><p>'+esc([r.branch||'主线',r.moment||'时间未定','顺序 '+r.sort_order,story,memberNames(r.character_ids)].filter(Boolean).join(' · '))+'</p><p class="prose">'+esc(r.description)+'</p></article>';
      }).join('');
      modal('已有相同事件','<p>以下事件与待恢复的记录完全一致。取消会保留回收站中的记录。</p>'+cards,async ()=>{
        await api(route,'POST',{keep_duplicates:revisions,revision:err.details.revision});
        notify('已恢复并保留同名事件');
        await refresh();
      },'仍然恢复并保留两条');
      return;
    }
  }
  notify("已恢复");
  await refresh();
});

async function searchPage() {
  const args={q:state.query,limit:31,offset:(state.page-1)*30,scope:state.searchScope || state.project.id};
  let rows=[],warning='';
  if (state.query && state.searchMode==='semantic') {
    const token=state.token;
    try {
      if (!state.semanticResults && !state.semanticRequested) throw Error('请点击筛选，确认语义检索范围。');
      if (!state.semanticResults) {
        state.semanticRequested=false;
        $('#archive-view').innerHTML=heading('语义检索')+'<p role="status">正在分批比对公开原文…</p>';
        const hits=await projectAPI('/semantic','POST',args);
        if (state.token!==token) return '';
        state.semanticResults=hits;
      }
      rows=state.semanticResults.slice(args.offset,args.offset+31);
    } catch(error){warning=error.message;}
  } else if (state.query) rows=await projectAPI('/search?'+new URLSearchParams(args));
  const hitNames = {
    ...historyFields,
    semantic:"语义匹配", description:"描述",source:"来源",copyright:"版权备注",
    title: "素材标题",
    category: "素材类别",
  };
  const pager =
    state.page > 1 || rows.length > 30
      ? `<div class="pagination">${state.page > 1 ? btn("上一页", "page", state.page - 1) : ""}<span>第 ${state.page} 页</span>${rows.length > 30 ? btn("下一页", "page", state.page + 1) : ""}</div>`
      : "";
  return (
    heading("检索") +
    searchBar("在角色、剧情与媒体中搜索", select('searchScope','项目范围',{'':'本项目',all:'全部项目',...Object.fromEntries(state.projects.map(p=>[p.id,p.name]))},state.searchScope) +
      select('searchMode','匹配方式',{'':'原文匹配',semantic:'AI 语义检索'},state.searchMode)) +
    '<p class="muted">AI 语义检索按含义匹配所选项目的公开原文，需要调用文本模型。私密备注和回收站不参与。</p>'+
    (warning?'<p class="form-error">'+esc(warning)+'</p>':'')+
    (state.query
      ? (rows.length
          ? `<div class="row-list">${rows
              .slice(0, 30)
              .map(
                (r) =>
                  `<article class="panel row"><div><a class="title-btn" href="#${seg(r.project_id)}/${seg(r.type)}/${seg(r.id)}/profile">${esc(r.name)}</a><p>${esc(r.snippet)}</p><small>${esc(r.project_name)} · ${r.score?'相关度 '+esc(r.score)+'/5 · ':''}</small><small>命中${esc(hitNames[r.field] || r.field)}</small></div><span class="chip">${esc(entityLabels[r.type])}</span></article>`,
              )
              .join("")}</div>`
          : empty("没有匹配结果", "试试其他关键词。")) + pager
      : "")
  );
}
async function projectForm(isNew) {
  const p = isNew ? {} : state.project,
    status = await api("/status");
  const modes = { ...labels.ai };
  if (!status.openai_configured && p.ai_mode !== "openai") delete modes.openai;
  modal(
    isNew ? "新建项目" : "编辑项目",
    field("name", "项目名称", p.name, "text", 'required maxlength="120"') +
      field("type", "项目类型", p.type || "其他") +
      (isNew?'':select('cover_asset_id','项目封面',{'':'跟随首张角色封面',...Object.fromEntries(state.assets.filter(a=>a.mime.startsWith('image/')).map(a=>[a.id,a.title]))},p.cover_asset_id)) +
      field('daily_tokens','每日 Token 额度（0 为不限）',p.daily_tokens || 0,'number','min="0" required') +
      field("description", "项目简介", p.description, "textarea") +
      select("ai_mode", "角色与剧情的关系分析", modes, p.ai_mode || "offline") +
      '<p class="muted">选择 AI 接口分析后，本项目参与分析的角色资料、剧情原文和世界观将发送至配置的服务。' +
      (!status.openai_configured ? "在程序设置中配置 AI 接口后即可选择此模式。" : "") +
      "</p>",
    async (f) => {
      const saved = await api(
        "/projects" + (isNew ? "" : "/" + seg(p.id)),
        isNew ? "POST" : "PATCH",
        {...formObject(f),daily_tokens:Number(f.get('daily_tokens'))},
      );
      saveSelectedProject(saved.id);
      notify("项目已保存");
      if (isNew) location.hash = "#" + seg(saved.id) + "/characters";
      else await refresh();
    },
  );
}
register("new-project", () => projectForm(true));
register("edit-project", () => projectForm(false));
register("archive-project", () => {
  const p = state.project;
  modal(
    p.archived ? "取消归档" : "归档项目",
    `<p>${p.archived ? "恢复编辑" : "归档并切换为只读"}「${esc(p.name)}」？</p>`,
    async () => {
      await projectAPI(p.archived ? "/unarchive" : "/archive", "POST", {});
      await refresh();
    },
    "确定",
  );
});
register("delete-project", () => {
  const p = state.project;
  modal(
    "删除项目",
    `<p>将「${esc(p.name)}」及其资料移至项目回收站？</p>`,
    async () => {
      await api("/projects/" + seg(p.id), "DELETE", {});
      notify("项目已移至回收站");
      location.hash = "#/trash";
    },
    "移至回收站",
  );
});
register("ai-settings", async () => {
  const config = await api("/ai-settings");
  if (!config.context_window) return notify('请重启莲怜档案以加载新版对话设置');
  modal("配置 AI 接口",
    '<p>本机所有项目的对话、文本分析与提示词润色共用此接口。请填写所选协议的服务基础地址。</p>' +
    select("format", "接口格式", {responses:"OpenAI Responses",chat:"Chat Completions 兼容（含本地服务）"}, config.format || "responses") +
    field("base_url", "接口地址", config.base_url, "url", 'required') +
    field("model", "模型名称", config.model, "text", 'required') +
    modelPickerFields +
    select("reasoning_effort", "思考等级", {auto:"跟随服务默认",none:"关闭",minimal:"极低",low:"低",medium:"中",high:"高",xhigh:"极高"}, config.reasoning_effort || "auto") +
    '<p class="muted">可用等级取决于所选模型。接口不支持时可切回服务默认。</p>' +
    field("context_window", "对话上下文窗口（tokens）", config.context_window, "number", 'required min="2048" max="2097152" step="1"') +
    field("compress_at", "自动远程压缩阈值（%）", config.compress_at, "number", 'required min="50" max="95" step="1"') +
    '<p class="muted">按模型支持的窗口填写。估算输入达到阈值时，系统会额外调用当前文本模型，总结较早的对话，可能产生费用。页面仍显示最近 30 轮原文。</p>' +
    field("api_key", config.configured ? "API 密钥（留空保留当前密钥）" : "API 密钥", "", "password", 'autocomplete="new-password"') +
    (config.key_source === "local" ? '<label><input type="checkbox" name="clear_key">清除本机保存的密钥</label>' : '') +
    '<p class="muted">密钥由本机服务保存。启用分析后，所选服务会收到参与分析的角色资料与剧情原文。</p>',
    async (f) => {
      const data = formObject(f);
      data.context_window = Number(f.get('context_window'));
      data.compress_at = Number(f.get('compress_at'));
      if (!data.api_key) delete data.api_key;
      if (data.clear_key) data.clear_key = true;
      await api("/ai-settings", "PATCH", data);
      $("#editor-fields input[type=password]").value = "";
      notify("接口配置已保存");
      await refresh();
    });
  bindModelPicker(api, "/ai-settings");
});
register("toggle-diff-ai", async (_id, button) => {
  button.disabled = true;
  try {
    const enabled = !state.project.diff_ai_enabled;
    await projectAPI("", "PATCH", {diff_ai_enabled: enabled});
    await refresh();
    notify(enabled ? "本项目已开启 AI 差异总结" : "本项目已关闭 AI 差异总结");
  } finally {
    button.disabled = false;
  }
});
const optionTitles = { relation_type: '关系类型', role_kind: '角色定位', story_status: '剧情状态' };
register('add-project-option', category => {
  modal(`添加${optionTitles[category]}`, field('name', '名称', '', 'text', 'required maxlength="60"')+(category==='relation_type'?select('direction','方向',{directed:'有向',symmetric:'对称'}):''), async form => {
    await projectAPI('/options', 'POST', {category, name: form.get('name'),symmetric:form.get('direction')==='symmetric'});
    await refresh();
  }, '添加');
});
function optionPanel(customOptions) {
  const rows = Object.entries(optionTitles).map(([category, title]) => {
    const names = Object.values(customOptions[category] || {});
    return `<div class="option-category"><div><h3>${title}</h3>${names.length ? chips(names) : '<small>尚无自定义选项</small>'}</div>` +
      (editAllowed() ? btn(`添加${title}`, 'add-project-option', category) : '') + '</div>';
  });
  return `<section class="panel"><h2>项目自定义选项</h2>${rows.join('')}</section>`;
}
async function backupPanel() {
  let config;
  try { config = await api('/backups'); }
  catch (error) {
    if (error.status !== 404) throw error;
    return '<section class="panel"><h2>整库备份</h2><p>请重启莲怜档案后台以使用备份功能。</p></section>';
  }
  const last = config.last;
  return `<section class="panel"><h2>整库备份</h2><p class="muted">包含所有项目、版本历史、私密备注及原始媒体。备份包未加密。</p>
    <dl class="settings-details">
      <dt>当前数据库</dt><dd>${esc(config.current)}</dd>
      <dt>定时备份</dt><dd>${config.enabled ? '每天 ' + esc(config.time) + '（服务器本地时间）' : '已关闭'}</dd>
      <dt>保留份数</dt><dd>${config.retain_count ? '最近 '+config.retain_count+' 份' : '全部保留'}</dd>
      <dt>保存目录</dt><dd>${esc(config.directory)}</dd>
      <dt>自动上传</dt><dd>${esc(config.remote || '已关闭')}</dd>
      ${last ? `<dt>最近一次</dt><dd>${esc(last.at)} · ${esc(last.message)}${last.file ? `<span>${esc(last.file)}</span>` : ''}</dd>` : ''}
    </dl><div class="actions">${btn('立即备份', 'backup-run')}${btn('备份设置', 'backup-config')}${btn('恢复到独立副本','restore-copy')}${config.current!==config.original ? btn('下次启动回到原库','reset-copy') : ''}</div></section>`;
}
register('reset-copy',async () => {
  if (!confirm('下次启动改用原数据库？当前副本将保留。')) return;
  await api('/backups/switch','POST',{copy:''});
  notify('重新启动程序后将使用原数据库');
});
register('restore-copy', () => {
  modal('恢复到独立副本','<p>选择整库 ZIP。先检查数据库、原件哈希和引用，不会覆盖当前库。仅使用自己信任的备份。</p>' +
    field('backup','选择备份','','file','accept=".zip" required'),async f => {
    const report = await api('/backups/restore','POST',f.get('backup'));
    const message = '校验通过。' + report.projects + ' 个项目，' + report.files + ' 份原件，' + report.canvases + ' 个画布。\n副本位于 ' +
      report.path + '\n下次启动切换到此副本？取消将继续使用当前库。副本的模型和备份设置需单独配置。';
    if (confirm(message)) {
      await api('/backups/switch','POST',{copy:report.copy});
      notify('重新启动程序后将使用已校验的副本');
    } else notify('已保留副本，当前数据库未改变');
  },'创建并检查副本');
});
register('backup-config', async () => {
  const config = await api('/backups');
  modal('整库备份设置', field('directory', '本地或已挂载的备份目录（绝对路径）', config.directory, 'text', 'required') +
    `<label><input type="checkbox" name="enabled" ${config.enabled ? 'checked' : ''}> 启用每日备份</label>` +
    field('retain_count','本库定时备份保留份数（0 为全部）',config.retain_count,'number','required min="0" max="10000"') +
    '<small>仅清理当前目录中本库新生成的定时包，保护手动、旧版和远程备份。新包校验通过后才清理。</small>' +
    field('time', '执行时间（服务器本地时间）', config.time, 'time', 'required') +
    field('remote', '自动上传到 WebDAV / HTTPS PUT 目录（留空关闭）', config.remote, 'url') +
    '<p>保存后，手动和定时备份都会将整库副本上传到此地址。上传失败时保留本地文件。</p>', async form => {
      await api('/backups', 'PATCH', {...formObject(form), retain_count:Number(form.get('retain_count')),enabled: form.has('enabled')});
      await refresh();
    });
});
register('backup-run', async (_id, button) => {
  button.disabled = true;
  button.textContent = '正在备份…';
  try {
    const result = await api('/backups/run', 'POST', {});
    notify(result.message);
    await refresh();
  } finally {
    button.disabled = false;
    button.textContent = '立即备份';
  }
});
async function aiSettingsPanel() {
  const [text, image] = await Promise.all([api('/ai-settings'), api('/image-settings').catch(error => {
    if (error.status === 404) return null;
    throw error;
  })]);
  const model = config => config.configured ? `已配置 · ${esc(config.model)}` : '尚未配置';
  const context = text.context_window ? `对话上下文 ${text.context_window.toLocaleString()} tokens · ${text.compress_at}% 远程压缩` : '请重启莲怜档案以加载新版对话设置';
  return `<section class="panel"><h2>AI 接口</h2><p class="muted">文本和生图接口供本机项目共用。</p>
    <div class="settings-row"><div><h3>对话、文本分析与提示词润色</h3><p class="muted">${model(text)} · ${context}</p></div>${btn('配置文本接口', 'ai-settings')}</div>
    <div class="settings-row"><div><h3>AI 生图</h3><p class="muted">${image ? model(image) : '当前后台缺少生图接口，请关闭旧的莲怜档案进程并重新启动。'}</p></div>
      ${image ? btn('配置生图接口', 'image-settings') : ''}</div></section>`;
}

const themeLabel = name => ({default: '基础样式', 'cathedral-glass': '暮光回廊', apple: 'Apple', 'liquid-glass': '液态玻璃'})[name] || name;
async function appearancePanel() {
  const config = await api('/theme').catch(() => null);
  if (!config) return '<section class="panel"><h2>外观</h2><p>暂时无法读取主题，请刷新后重试。</p></section>';
  return `<section class="panel"><h2>外观</h2>
    <p class="muted">更改主题会重新加载当前页面，但不需要重启服务。</p>
    ${config.allow_theme_changes === false ? '<p class="muted">外观修改已锁定。如需解锁，请将 config.json 中的 allow_theme_changes 设为 true。</p>' : ''}
    <form id="theme-form" aria-describedby="theme-error">
      <fieldset class="theme-controls" ${config.allow_theme_changes === false ? 'disabled' : ''}
        data-capabilities="${esc(JSON.stringify(config.theme_details || {}))}">
        ${select('theme', '界面主题', Object.fromEntries(config.themes.map(name => [name, config.theme_details?.[name]?.label || themeLabel(name)])), config.theme)}
        <div class="theme-background-controls" ${config.theme_details?.[config.theme]?.allow_custom_background ? '' : 'hidden'}>
          <label class="field">自定义背景图片<input type="file" name="background" accept="image/png,image/jpeg,image/webp,image/gif" aria-describedby="background-help"></label>
          <p class="muted" id="background-help">PNG、JPEG、WebP、GIF，最大 4 MiB。${config.has_background ? '已保存自定义背景，切换到支持的主题时继续使用。' : '未选择图片时使用主题自带背景。'}</p>
          <img class="theme-background-preview" alt="待应用的背景图片预览" hidden>
        </div>
        ${config.has_background ? '<label class="theme-background-reset"><input type="checkbox" name="clear_background">移除已保存的背景图片</label>' : ''}
        <p class="muted theme-background-unavailable" ${config.theme_details?.[config.theme]?.allow_custom_background ? 'hidden' : ''}>此主题未开放背景修改，使用主题自带背景。</p>
        <button class="primary" type="submit">应用主题</button>
      </fieldset>
    </form><p class="form-error theme-error" id="theme-error" role="alert" hidden></p></section>`;
}
document.addEventListener('submit', async event => {
  const form = event.target;
  if (form.id !== 'theme-form') return;
  event.preventDefault();
  const {theme} = form.elements;
  const button = form.querySelector('button[type="submit"]');
  const controls = form.querySelector('fieldset');
  if (controls.disabled) return;
  const error = $('#theme-error');
  error.hidden = true;
  const name = theme.value;
  const file = form.elements.background.files[0];
  const allowed = JSON.parse(controls.dataset.capabilities)[name]?.allow_custom_background;
  const clear = form.elements.clear_background?.checked;
  controls.disabled = true;
  button.textContent = '正在应用…';
  try {
    const body = {theme: name};
    if (clear) body.background = null;
    else if (allowed && file) body.background = await readThemeBackground(file);
    await api('/theme', 'PATCH', body);
    location.reload();
  } catch (err) {
    error.textContent = err.message;
    error.hidden = false;
    controls.disabled = false;
    button.textContent = '应用主题';
  }
});

const readThemeBackground = file => new Promise((resolve, reject) => {
  if (file.size > 4 * 1024 * 1024) return reject(new Error('背景图片不能超过 4 MiB'));
  if (!['image/png', 'image/jpeg', 'image/webp', 'image/gif'].includes(file.type)) return reject(new Error('请选择 PNG、JPEG、WebP 或 GIF 图片'));
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result);
  reader.onerror = () => reject(new Error('无法读取背景图片，请重新选择'));
  reader.readAsDataURL(file);
});

document.addEventListener('change', async event => {
  const form = event.target.closest('#theme-form');
  if (!form) return;
  const controls = form.querySelector('fieldset');
  const allowed = JSON.parse(controls.dataset.capabilities)[form.elements.theme.value]?.allow_custom_background;
  form.querySelector('.theme-background-controls').hidden = !allowed;
  form.querySelector('.theme-background-unavailable').hidden = !!allowed;
  if (event.target.name !== 'background') return;
  const preview = form.querySelector('.theme-background-preview');
  const file = event.target.files[0];
  const error = $('#theme-error');
  preview.hidden = true;
  error.hidden = true;
  if (!file) return;
  try {
    const image = await readThemeBackground(file);
    if (form.elements.background.files[0] !== file) return;
    preview.src = image;
    preview.hidden = false;
    if (form.elements.clear_background) form.elements.clear_background.checked = false;
  } catch (err) {
    error.textContent = err.message;
    error.hidden = false;
    event.target.value = '';
  }
});

const projectAcknowledgments = `<section class="panel" aria-labelledby="project-acknowledgments-title">
  <h2 id="project-acknowledgments-title">项目鸣谢</h2>
  <h3>开源鸣谢</h3>
  <ul class="chips acknowledgment-links">
    <li><a class="chip" href="https://github.com/basketikun/infinite-canvas" target="_blank" rel="noopener noreferrer">Infinite Canvas</a></li>
    <li><a class="chip" href="https://www.python.org/" target="_blank" rel="noopener noreferrer">Python</a></li>
    <li><a class="chip" href="https://sqlite.org/" target="_blank" rel="noopener noreferrer">SQLite</a></li>
    <li><a class="chip" href="https://github.com/markdown-it/markdown-it" target="_blank" rel="noopener noreferrer">markdown-it</a></li>
    <li><a class="chip" href="https://react.dev/" target="_blank" rel="noopener noreferrer">React</a></li>
    <li><a class="chip" href="https://vite.dev/" target="_blank" rel="noopener noreferrer">Vite</a></li>
    <li><a class="chip" href="https://tailwindcss.com/" target="_blank" rel="noopener noreferrer">Tailwind CSS</a></li>
    <li><a class="chip" href="https://github.com/shadcn-ui/ui" target="_blank" rel="noopener noreferrer">shadcn/ui</a></li>
    <li><a class="chip" href="https://github.com/codemirror/dev" target="_blank" rel="noopener noreferrer">CodeMirror</a></li>
    <li><a class="chip" href="https://marked.js.org/" target="_blank" rel="noopener noreferrer">Marked</a></li>
    <li><a class="chip" href="https://github.com/pmndrs/zustand" target="_blank" rel="noopener noreferrer">Zustand</a></li>
    <li><a class="chip" href="https://ai-sdk.dev/" target="_blank" rel="noopener noreferrer">AI SDK</a></li>
    <li><a class="chip" href="https://lucide.dev/" target="_blank" rel="noopener noreferrer">Lucide</a></li>
    <li><a class="chip" href="https://github.com/lobehub/lobe-icons" target="_blank" rel="noopener noreferrer">Lobe Icons</a></li>
  </ul>
  <h3>打赏鸣谢</h3>
  <p class="muted">感谢每一位愿意支持莲怜档案的朋友。</p>
</section>`;

async function programSettingsPage() {
  const [status, appearance, backup, aiPanel] = await Promise.all([
    api("/status"), appearancePanel(), backupPanel(), aiSettingsPanel(),
  ]);
  const releases = `<section class="panel"><h2>版本与更新</h2><p class="muted">${status.version ? `当前版本 v${esc(status.version)}` : "当前后台未提供版本号"}</p><a class="button" href="/changelog.html">查看更新日志</a></section>`;
  return `<div class="page-head"><h1>程序设置</h1></div>
    <div class="settings-modules">
      <div class="settings-group">${appearance}${aiPanel}</div>
      <div class="settings-group">${backup}${releases}${projectAcknowledgments}</div>
    </div>`;
}

async function settingsPage() {
  const p = state.project;
  if (!p) return heading("设置") + empty("尚无项目", "请选择或创建项目后再修改设置。");
  const customOptions = await api(`/projects/${seg(p.id)}/options`).catch(error => {
    if (error.status === 404 && error.message === '接口不存在') return null;
    throw error;
  });
  const optionsPanel = customOptions ? optionPanel(customOptions) :
    '<section class="panel"><h2>项目自定义选项</h2><p>要添加关系类型、角色定位或剧情状态，请先关闭莲怜档案服务窗口，再双击「启动档案库.cmd」并刷新此页。</p></section>';
  return heading("设置") + `<div class="settings-modules">
    <div class="settings-group">
      <section class="panel"><h2>项目概览</h2>
        <dl class="settings-details"><dt>项目名称</dt><dd>${esc(p.name)}</dd><dt>项目类型</dt><dd>${esc(p.type)}</dd>
          <dt>项目状态</dt><dd>${p.archived ? "已归档" : "可编辑"}</dd></dl>
        ${p.description ? `<p class="prose">${esc(p.description)}</p>` : ''}
        <div class="actions">${editAllowed() ? btn("编辑项目", "edit-project", "", "primary") : ''}${btn(editAllowed() ? '编辑世界观' : '查看世界观', 'nav', 'worldview')}</div></section>
      <section class="panel"><h2>项目 AI 功能</h2>
        <dl class="settings-details"><dt>关系分析</dt><dd>${esc(labels.ai[p.ai_mode])}</dd>
          <dt>剧情差异总结</dt><dd>${p.diff_ai_enabled ? '已开启' : '已关闭'}</dd></dl>
        <div class="actions">${btn('对外提供 MCP', 'agent-mcp')}${btn('外部 MCP 服务', 'external-mcp')}</div>
        ${editAllowed() ? `<div class="actions">${btn('选择项目分析模式', 'edit-project')}${btn(p.diff_ai_enabled ? '关闭 AI 差异总结' : '开启 AI 差异总结', 'toggle-diff-ai')}</div>` : ''}</section>
      ${skillPanel(p)}
    </div>
    <div class="settings-group">
      ${optionsPanel}
      <section class="panel"><h2>项目管理</h2><div class="actions"><a class="button" href="/exchange.html">资料包导入导出</a>${btn(p.archived ? "取消归档" : "归档项目", "archive-project")}</div>
        <div class="settings-row settings-delete"><div><h3>删除项目</h3><p class="muted">将项目及其资料移至项目回收站。</p></div>${btn("删除项目", "delete-project", "", "danger")}</div></section>
    </div></div>`;
}
const views = {
  characters: characterPage,
  timeline: timelinePage,
  stories: storyPage,
  worldview: worldviewPage,
  library: libraryPage,
  assets: mediaPage,
  relations: relationPage,
  suggestions: suggestionReview,
  reviews: reviewsPage,
  agent: agentPage,
  search: searchPage,
  trash: trashPage,
  settings: settingsPage,
};
register("edit-relation", relationEditor);
register("reanalyze", reanalyze);
bindAgent();
bindReviews();
bindChapters();
bindOrganizer();
bindSkill();
bindRelationActions();
bindIllustrations();
bindTimeline();
$("#project-add").onclick = () =>
  projectForm(true).catch((error) => notify(error.message));
if (!location.hash || location.hash === '#') location.replace('/projects.html');
else refresh();
