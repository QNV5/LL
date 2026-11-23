import './relationship-canvas.js';
import {
  btn,
  displayName,
  editAllowed,
  empty,
  esc,
  field,
  formObject,
  heading,
  labels,
  modal,
  notify,
  options,
  projectAPI,
  refresh,
  register,
  seg,
  select,
  state,
} from "./app.js";

const defaultTypes = {
  friend: "朋友",
  relative: "亲属",
  enemy: "敌对",
  romantic_partner: "恋人",
  ally: "同伴",
  rival: "竞争",
  mentor_of: "指导",
  protects: "守护",
  crush_on: "暗恋",
  commands: "指挥",
  employs: "雇佣",
  trusts: "信任",
};
const types = () => ({...defaultTypes, ...state.project?.custom_options?.relation_type});
const times = {
  current: "当前",
  past: "过去",
  future: "未来",
  unknown: "未定",
};
const statuses = {
  pending: "待审核",
  accepted: "已确认",
  rejected: "已拒绝",
  superseded: "已失效",
};
const jobStatuses = {
  queued: "排队中",
  running: "分析中",
  succeeded: "已完成",
  failed: "分析失败",
  no_candidates: "没有候选角色",
  superseded: "资料已更新",
};
const fields = {
  personality: "性格与动机",
  background: "背景经历",
  plot: "涉及剧情摘要",
  arc: "角色弧光",
  occupation: "职业 / 身份",
  abilities: "能力与限制",
  content: "正文",
  summary: "摘要",
};
function name(id) {
  return displayName(state.chars.find((c) => c.id === id));
}
function names() {
  return Object.fromEntries(state.chars.map((c) => [c.id, displayName(c)]));
}
const pairLabel = (r) =>
  `${name(r.source_id)} ${r.symmetric ? "↔" : "→"} ${name(r.target_id)}`;
function evidence(r) {
  if (!r.evidence?.quote) return "";
  const ev = r.evidence,
    story = ev.kind === "stories";
  const title = story
    ? state.stories.find((s) => s.id === ev.entity_id)?.name
    : name(ev.entity_id);
  return `<blockquote>${esc(ev.quote)}<footer>${btn((title || "证据来源") + " · " + (fields[ev.field] || ev.field) + " · 版本 " + ev.revision, story ? "story" : "char", ev.entity_id, "link-btn")}</footer></blockquote>`;
}
function relationRows(rows) {
  if (!rows.length)
    return empty(
      "尚无已确认关系",
      "可以手动新增关系，也可以在「分析与审核」中确认建议。",
    );
  return `<div class="row-list">${rows.map((r) => `<article class="panel"><div class="bar"><h3>${esc(pairLabel(r))}</h3><span class="chip">${esc(types()[r.type])}</span></div><p>${esc(times[r.temporal_status])} · 强度 ${esc(r.strength)} / 5 · ${r.origin === "manual" ? "手动维护" : "审核确认"}</p><p class="prose">${esc(r.description)}</p>${evidence(r)}<div class="actions">${btn("查看" + name(r.source_id), "char", r.source_id)}${btn("查看" + name(r.target_id), "char", r.target_id)}${editAllowed() ? btn("编辑", "edit-relation", r.id) + btn("删除关系", "remove-relation", r.id, "danger") : ""}</div></article>`).join("")}</div>`;
}
function confirmedRelations(rows, total) {
  const heading = `<h2>已确认关系 <small>${rows.length} 条</small></h2>`;
  if (!rows.length) return heading + (total
    ? '<p>没有符合当前筛选条件的关系。</p>' : relationRows(rows));
  const pairs = new Map();
  for (const relation of rows) {
    const key = JSON.stringify([relation.source_id, relation.target_id].sort());
    if (!pairs.has(key)) pairs.set(key, []);
    pairs.get(key).push(relation);
  }
  const typeNames = types();
  const panels = Array.from(pairs.values(), relations => {
    const first = relations[0];
    const entries = relations.map(r => {
      const quote = evidence(r);
      return `<li><div class="confirmed-line"><strong>${esc(r.type_label || typeNames[r.type])}</strong>
        <span>${esc(pairLabel(r))}</span><small>${esc(times[r.temporal_status])} · 强度 ${esc(r.strength)}/5 · ${r.origin === 'manual' ? '手动维护' : '审核确认'}</small></div>
        ${r.description ? `<p class="prose">${esc(r.description)}</p>` : ''}
        ${quote ? `<details><summary>查看证据</summary>${quote}</details>` : ''}
        ${editAllowed() ? `<div class="actions">${btn('编辑', 'edit-relation', r.id)}${btn('删除关系', 'remove-relation', r.id, 'danger')}</div>` : ''}</li>`;
    });
    return `<article class="panel"><header><h3>${btn(name(first.source_id), 'char', first.source_id, 'link-btn')} 与 ${btn(name(first.target_id), 'char', first.target_id, 'link-btn')}</h3><small>${relations.length} 条关系</small></header><ul>${entries.join('')}</ul></article>`;
  });
  return heading + `<div class="confirmed-relations">${panels.join('')}</div>`;
}
function graph(nodes, edges) {
  const data = {nodes: nodes.map(n => ({...n, project_id: state.project.id, name: name(n.id)})), edges};
  return `<relationship-canvas data-graph="${esc(JSON.stringify(data))}"></relationship-canvas>`;
}
export async function relationPage() {
  const { nodes, edges } = await projectAPI("/graph"),
    focus = state.graphFocus;
  const rows = edges.filter(
    (r) =>
      (!focus || [r.source_id, r.target_id].includes(focus)) &&
      (!state.graphType || r.type === state.graphType) &&
      (!state.graphTime || r.temporal_status === state.graphTime),
  );
  const related = new Set([
    focus,
    ...rows.flatMap((r) => [r.source_id, r.target_id]),
  ]);
  let visible =
    focus || state.graphType || state.graphTime
      ? nodes.filter((n) => related.has(n.id))
      : nodes;
  const many = visible.length > 24;
  if (many)
    visible = [...visible]
      .sort((a, b) => Number(b.id === focus) - Number(a.id === focus))
      .slice(0, 24);
  return (
    heading(
      "关系图谱",
      editAllowed() && state.chars.length >= 2
        ? btn("＋ 新增关系", "edit-relation", "", "primary")
        : "",
    ) +
    `<div class="toolbar"><label>聚焦角色 <select data-onchange="graphFocus">${options({ "": "全部角色", ...names() }, focus)}</select></label><label>关系类型 <select data-onchange="graphType">${options({ "": "全部类型", ...types() }, state.graphType)}</select></label><label>时间状态 <select data-onchange="graphTime">${options({ "": "全部状态", ...times }, state.graphTime)}</select></label></div>` +
    graph(visible, rows) +
    (many
      ? '<p class="muted">图中显示前 24 个角色，可选择角色查看其直接联系。下方列出所有符合条件的关系。</p>'
      : "") +
    confirmedRelations(rows, edges.length)
  );
}
export async function characterRelations(c) {
  const rows = await projectAPI("/relationships?character_id=" + seg(c.id));
  const groups = [
    ["双向关系", rows.filter((r) => r.symmetric)],
    ["出向关系", rows.filter((r) => !r.symmetric && r.source_id === c.id)],
    ["入向关系", rows.filter((r) => !r.symmetric && r.target_id === c.id)],
  ];
  const newButton =
      editAllowed() && state.chars.length >= 2
        ? btn("新增关系", "edit-relation")
        : "",
    analyzeButton =
      editAllowed() && state.project.ai_mode !== "off"
        ? btn("重新分析", "reanalyze", c.id)
        : "";
  return (
    `<div class="bar"><h2>已确认关系</h2><div class="actions">${analyzeButton}${newButton}</div></div>` +
    (rows.length
      ? groups
          .filter(([, records]) => records.length)
          .map(
            ([label, records]) => `<h3>${label}</h3>` + relationRows(records).replace('class="row-list"', 'class="row-list" data-person-list'),
          )
          .join("")
      : relationRows(rows))
  );
}
function editFields(r) {
  return (
    select("type", "关系类型", types(), r.type || "friend") +
    select(
      "temporal_status",
      "时间状态",
      times,
      r.temporal_status || "current",
    ) +
    field(
      "strength",
      "强度（1–5）",
      r.strength || 3,
      "number",
      'required min="1" max="5" step="1"',
    ) +
    field(
      "description",
      "关系描述",
      r.description,
      "textarea",
      'maxlength="4000"',
    )
  );
}
function endpointFields(source, target) {
  const characters = names();
  return select("source_id", "发起角色", characters, source) +
    select("target_id", "目标角色", characters, target) +
    '<button type="button" data-act="swap-endpoints">交换两端角色</button>';
}
function correctedResult(r) {
  const final = r.confirmed_fields;
  if (!final || Object.keys(final).every((k) => final[k] === r[k])) return "";
  const symmetric = ["friend", "relative", "enemy", "romantic_partner", "ally", "rival"].includes(final.type);
  return `<section><strong>审核时修正为</strong><p>${esc(pairLabel({...final, symmetric}))} · ${esc(types()[final.type])} · ${esc(times[final.temporal_status])} · 强度 ${esc(final.strength)} / 5</p><p class="prose">${esc(final.description)}</p></section>`;
}
export async function relationEditor(id) {
  const r = id
    ? (await projectAPI("/relationships")).find((x) => x.id === id)
    : {};
  if (!r) throw new Error("关系不存在，请刷新");
  const source =
      r.source_id ||
      (state.area === "characters" ? state.id : "") ||
      state.chars[0]?.id,
    target = r.target_id || state.chars.find((c) => c.id !== source)?.id;
  modal(
    id ? "编辑关系" : "新增关系",
    endpointFields(source, target) + editFields(r),
    async (f) => {
      const data = { ...formObject(f), strength: Number(f.get("strength")) };
      if (id) data.revision = r.revision;
      if (data.source_id === data.target_id)
        throw new Error("请选取两个不同的角色");
      await projectAPI(
        "/relationships" + (id ? "/" + seg(id) : ""),
        id ? "PATCH" : "POST",
        data,
      );
      notify("关系已保存");
      await refresh();
    },
  );
}
export async function reanalyze(id) {
  await projectAPI("/characters/" + seg(id) + "/analysis", "POST", {});
  notify("分析任务已排队，请在「分析与审核」查看进度");
  await refresh();
}
export async function suggestionReview() {
  const [rows, allJobs] = await Promise.all([
    projectAPI("/suggestions"),
    projectAPI("/analysis-jobs"),
  ]);
  const member = state.reviewMember;
  const jobs = allJobs.filter(j => !member || j.character_id === member || state.stories.some(s => s.id === j.story_id && s.character_ids.includes(member)));
  const filtered = rows.filter(
    (r) => (!member || r.source_id === member || r.target_id === member) && (!state.suggestStatus || r.status === state.suggestStatus),
  );
  const list = filtered.length
    ? `<div class="row-list">${filtered.map((r) => `<article class="panel"><div class="bar"><h3>${esc(pairLabel(r))}</h3><span class="chip">${esc(statuses[r.status])}</span></div><p>${esc(types()[r.type])} · ${esc(times[r.temporal_status])} · 强度 ${esc(r.strength)} / 5 · ${esc(labels.ai[r.provider] || r.provider)}</p><p class="prose">${esc(r.description)}</p>${evidence(r)}${correctedResult(r)}${r.status === "pending" && editAllowed() ? `<div class="actions">${btn("审核并确认", "accept-suggestion", r.id, "primary")}${btn("拒绝建议", "reject-suggestion", r.id)}</div>` : ""}</article>`).join("")}</div>`
    : empty(
        "没有符合条件的建议",
        "可从角色档案或剧情详情发起分析。",
      );
  return (
    heading("分析与审核", btn("刷新进度", "reload")) +
    `<div class="toolbar"><label>涉及角色 <select data-onchange="reviewMember">${options({"":"全部角色", ...names()}, member)}</select></label><label>建议状态 <select data-onchange="suggestStatus">${options({ "": "全部状态", ...statuses }, state.suggestStatus)}</select></label><small>项目模式 · ${esc(labels.ai[state.project.ai_mode])}</small></div>` +
    list +
    "<h2>最近分析任务</h2>" +
    `<div class="row-list">${jobs.map((j) => `<article class="row panel"><div><strong>${esc(j.story_id ? '剧情 · ' + j.story_name : j.character_name)}</strong><p>${esc(jobStatuses[j.status] || j.status)} · ${esc(labels.ai[j.mode])} · ${esc(j.result_count)} 条建议</p><small>${esc(j.updated_at)}</small>${j.error ? `<p class="form-error">${esc(j.error)}</p>` : ""}</div>${editAllowed() && state.project.ai_mode !== "off" && !["running", "queued"].includes(j.status) ? btn("重新分析", j.story_id ? "analyze-story" : "reanalyze", j.story_id || j.character_id) : ""}</article>`).join("") || '<p class="muted">暂无分析任务。</p>'}</div>`
  );
}
export function bindRelationActions() {
  register("swap-endpoints", () => {
    const form = document.querySelector("#editor-form");
    const source = form.elements.namedItem("source_id");
    const target = form.elements.namedItem("target_id");
    [source.value, target.value] = [target.value, source.value];
  });
  register("relation-detail", async (id) => {
    const r = (await projectAPI("/relationships")).find((x) => x.id === id);
    if (!r) throw new Error("未找到关系");
    modal(
      pairLabel(r),
      `<h3>${esc(types()[r.type])}</h3><p>${esc(times[r.temporal_status])} · 强度 ${esc(r.strength)} / 5</p><p class="prose">${esc(r.description)}</p><blockquote>${esc(r.quote || "暂无原文证据")}</blockquote>`,
    );
  });
  register("remove-relation", async (id) => {
    const r = (await projectAPI("/relationships")).find((x) => x.id === id);
    if (!r) throw new Error("未找到关系");
    modal(
      "删除关系",
      `<p>确认删除「${esc(pairLabel(r))}」的${esc(types()[r.type])}关系？此操作无法从回收站恢复。</p>`,
      async () => {
        await projectAPI("/relationships/" + seg(id), "DELETE", {
          revision: r.revision,
        });
        notify("关系已删除");
        await refresh();
      },
      "删除",
    );
  });
  register("reject-suggestion", async (id) => {
    modal(
      "拒绝建议",
      "<p>拒绝后，此建议将保留在审核历史中。</p>",
      async () => {
        await projectAPI("/suggestions/" + seg(id) + "/reject", "POST", {});
        notify("建议已拒绝");
        await refresh();
      },
      "拒绝建议",
    );
  });
  register("accept-suggestion", async (id) => {
    const r = (await projectAPI("/suggestions?status=pending")).find(
      (x) => x.id === id,
    );
    if (!r) throw new Error("建议已变化，请刷新");
    modal(
      "审核并确认",
      `<p>原建议：${esc(pairLabel(r))} · ${esc(types()[r.type])}</p><blockquote>${esc(r.evidence?.quote)}</blockquote>` +
        endpointFields(r.source_id, r.target_id) + editFields(r),
      async (f) => {
        if (f.get("source_id") === f.get("target_id")) throw new Error("请选择两个不同的角色");
        await projectAPI("/suggestions/" + seg(id) + "/accept", "POST", {
          edits: { ...formObject(f), strength: Number(f.get("strength")) },
        });
        notify("建议已确认并加入图谱");
        await refresh();
      },
      "确认关系",
    );
  });
}
