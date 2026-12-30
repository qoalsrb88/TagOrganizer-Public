// NovelAI 미리보기 패널(확장 iframe). 입력창 글은 콘텐츠 스크립트(nai/content.js)가 포트로 보내고, 정렬은 여기서 한다.
// 페이지는 이 iframe 안을 볼 수 없다. 패널을 닫으면 프레임째 사라져 팩이 차지한 메모리도 돌아간다.

import { ArrangementEditor, el, field, openDialog, textArea, textInput } from "../editor/editor.js";
import { glyph } from "../editor/glyphs.js";
import { Model, formatGuessRule, gazeToggle, parseGuessRules, poseToggle, splitItems, viewToggle } from "../editor/model.js";
import { QuickStage, stageCovers } from "../editor/stage.js";
import { attachWeightShortcut } from "../editor/weight_input.js";
import { arrangementFromLayout, compileGuessRules, evaluateGuessPattern, normalizeKey, organize, palette, suggestSimilar, warningText } from "../engine/core.js";
import { isLoneJamo, searchGlossary } from "../engine/glossary.js";
import { LOCAL_DICT_KEY, formatLocalDictCsv, formatLocalDictJson, listPresets, loadBasePack, loadBoxSettings, loadGlossary, loadImported, loadLocalDict, loadMasters, loadMasterOverrides, loadSettings, putImported, saveBoxSetting, saveLocalDict, saveMasters } from "../engine/store.js";
import { boxGroup, boxSettings, fieldText, masterDrift, masterOverrides, masterWouldOverwrite, optionsFor, sameLines, sourceText, tidyMasters } from "../engine/text.js";

const HOSTNAME = "novelai.net";
const DRAFT_KEY = "nai_draft";
const EDITING_KEY = "nai_editing";
const SPLIT_KEY = "nai_editor_split";
const STAGE_KEY = "nai_stage";
const IMPORTED_PREFIX = "imported:";
const UNDO_LIMIT = 100;
const EDITOR_SIDE_FROM = 620;   // 이 폭부터 청크와 미리보기를 좌우로 놓는다
const EDITOR_PREVIEW_DELAY = 60;
const NOTICE_MS = 6000;
const MASTER_SAVE_DELAY = 250;
const PORT_NAME = "nai-panel";
const DIALECT_NAMES = { nai: "NAI", comfyui: "ComfyUI", anima: "Anima" };
const OVERRIDES = ["framing"];
const APPLIED = "적용했습니다. 되돌리기는 입력창에서 Ctrl+Z 입니다.";
const GENERATE_SETTLE_MS = 300;       // 넣은 글을 NovelAI 가 자기 상태에 반영할 시간
const GENERATE_LOCK_MIN_MS = 1500;    // 누른 뒤 NovelAI 버튼이 바뀌기를 기다리는 최소 시간(연타로 두 번 생성되지 않게)
const GENERATE_LOCK_MAX_MS = 60000;   // NovelAI 버튼이 돌아오지 않아도 이만큼 지나면 다시 누를 수 있다
const FALLBACK_COLOR = "#7a7c99";

const $ = (id) => document.getElementById(id);

let basePack = null;
let localDict = { custom_tags: [], guess: [], no_head: [] };
let pack = null;
let glossaryPack = null;
let quick = { framing: [], view: [], gaze: [], pose: [] };
let chipPalette = { quick, gaze_conflicts: {}, pose_conflicts: {}, view_conflicts: {}, view_lift: [], gaze_grid: [], pose_groups: [] };
let settings = null;
let stored = {};
let presets = [];
let boxes = [];
let activeId = null;
let result = null;              // 지금 보이는 정렬 결과 {box, output, unchanged}
const overrides = {};           // 묶음별 크롭·시점·시선·포즈. 원본이 켜진 묶음만 저장한다(버튼 정렬에는 쓰지 않는다)
let stage = null;               // 크롭 틀·방향·높이 그림(QuickStage). 켜면 그림이 맡는 칩을 숨긴다
let stageOn = false;
let staged = { framing: new Set(), view: new Set() };   // 그림이 맡는 태그
let masters = {};               // 입력창 id 별 {on, text, lastApplied}
let masterSaveTimer = 0;
let mastersDirty = false;
let dirtyMasters = new Set();   // 저장할 입력창 id. 아직 저장하지 않은 글은 다른 탭의 변경이 와도 지킨다
let confirmedImport = null;
let pendingImport = null;       // 머리글의 → 원본을 눌렀는데 입력창 목록이나 팩이 아직 오지 않았다
let pendingApply = null;        // 응답이 올 때까지 대상과 결과를 보관한다
let view = "chips";             // 보이는 탭: chips·text·master. 배열 편집 중에는 청크 화면이 chips·text 자리에 든다
let naiGenerate = null;         // NovelAI 의 Generate 버튼 {ready, label, cost}. 못 찾으면 null
let generateRun = false;        // 적용부터 누르기까지 진행 중
let pendingGenerate = null;
let generateLock = null;        // 누른 뒤 NovelAI 버튼이 돌아올 때까지 {at, label}

// 배열 편집: 편집 중인 배열은 입력창 묶음과 상관없이 하나다. 입력창을 옮겨 다니며 같은 배열로 미리 보고 적용한다.
let editor = null;
let editing = false;
let draft = null;               // {source: 프리셋 id, layout, arr: 배열 JSON 글("" 은 레이아웃 그대로), saved: 저장된 글}
let undoStack = [];
let redoStack = [];
let saveButton = null;
let undoButton = null;
let redoButton = null;

function setState(message, warn = false) {
  $("state").textContent = message;
  $("state").classList.toggle("warn", warn);
}

let noticeTimer = 0;
function setNotice(message, warn = false) {
  clearTimeout(noticeTimer);
  $("notice").textContent = message;
  $("notice").classList.toggle("warn", warn);
  if (message) noticeTimer = setTimeout(() => setNotice(""), NOTICE_MS);
}

function flushMasters() {
  clearTimeout(masterSaveTimer);
  if (!mastersDirty) return;
  mastersDirty = false;
  const changed = Object.fromEntries([...dirtyMasters].map((id) => [id, masters[id]]));
  dirtyMasters = new Set();
  saveMasters(changed, overrides).catch((e) => {
    mastersDirty = true;
    for (const id of Object.keys(changed)) dirtyMasters.add(id);
    setNotice(`원본을 저장하지 못했습니다: ${e.message}`, true);
  });
}

function storeMasters(id = null, delay = 0) {
  if (id) dirtyMasters.add(id);
  mastersDirty = true;
  clearTimeout(masterSaveTimer);
  if (delay) masterSaveTimer = setTimeout(flushMasters, delay);
  else flushMasters();
}

const masterFor = (box) => box && boxGroup(box.kind) !== "uc" ? masters[box.id] : undefined;
const inputText = (box) => sourceText(box?.text ?? "", masterFor(box));

function renderMaster(box, output = "") {
  const master = masterFor(box);
  $("master").hidden = !box || boxGroup(box.kind) === "uc";
  $("master_on").checked = Boolean(master?.on);
  renderTabs(box);
  const text = master?.text ?? "";
  // 값을 그대로 두면 입력 중 커서와 선택이 유지된다.
  if ($("master_text").value !== text) $("master_text").value = text;
  $("master_warning").hidden = !masterDrift(box?.text ?? "", master, output);
  if (confirmedImport && (confirmedImport.id !== box?.id || confirmedImport.text !== box.text || confirmedImport.previous !== text)) {
    confirmedImport = null;
  }
}

function renderTabs(box) {
  const hasMaster = Boolean(masterFor(box)?.on);
  const hasGlossary = Boolean(glossaryPack);
  if (view === "master" && !hasMaster) view = "chips";
  if (view === "glossary" && !hasGlossary) view = "chips";
  const showEditor = editing && view !== "master" && view !== "glossary";
  $("editor").hidden = !showEditor;
  $("preview").hidden = showEditor;
  $("views").hidden = editing && !hasMaster && !hasGlossary;
  $("show_chips").textContent = editing ? "배열" : "색 미리보기";
  $("show_text").hidden = editing;
  $("show_master").hidden = !hasMaster;
  $("show_glossary").hidden = !hasGlossary;
  $("show_chips").setAttribute("aria-pressed", String(showEditor || view === "chips"));
  $("show_text").setAttribute("aria-pressed", String(!editing && view === "text"));
  $("show_master").setAttribute("aria-pressed", String(view === "master"));
  $("show_glossary").setAttribute("aria-pressed", String(view === "glossary"));
  $("chips").hidden = view !== "chips";
  $("text").hidden = view !== "text";
  $("master_body").hidden = view !== "master";
  $("glossary_body").hidden = view !== "glossary";
}

function fillGlossaryCategories() {
  const sel = $("glossary_cat");
  const opts = [new Option("전체 분류", "")];
  for (const c of pack?.taxonomy?.categories || []) {
    const label = c.label ?? c.id;
    opts.push(new Option(label, c.id));
    for (const s of c.subs || []) {
      opts.push(new Option(`  ${label} → ${s.label ?? s.id}`, `${c.id}/${s.id}`));
    }
  }
  sel.replaceChildren(...opts);
}

function appendTagToMaster(tag) {
  const box = activeBox();
  const master = masterFor(box);
  if (!master?.on) return;
  const cur = (master.text ?? "").trim();
  const next = cur ? (cur.endsWith(",") ? `${cur} ${tag}` : `${cur}, ${tag}`) : tag;
  masters[box.id] = { ...master, text: next };
  confirmedImport = null;
  storeMasters(box.id);
  render();
  setNotice(`원본에 넣었습니다: ${tag}`);
}

function renderGlossary() {
  if (!glossaryPack) return;
  const query = $("glossary_q").value;
  const category = $("glossary_cat").value;
  const excludeInference = $("glossary_no_inf").checked;
  const hits = searchGlossary(query, pack, glossaryPack, {
    category,
    maxRating: settings?.max_rating || "e",
    excludeInference,
    limit: 50,
  });
  const total = Object.keys(glossaryPack.entries || {}).length;
  $("glossary_meta").textContent = query.trim() || category
    ? `${hits.length}건 표시 (최대 50건 · 전체 사전 ${total.toLocaleString()}개)`
    : `사용량 상위 ${hits.length}건 (전체 사전 ${total.toLocaleString()}개 — 검색어를 입력하거나 분류를 고르세요)`;
  const canInsert = Boolean(masterFor(activeBox())?.on);
  const cards = hits.map((h) => {
    const item = document.createElement("div");
    item.className = "glossary-item";
    item.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(h.display);
        setNotice(`복사했습니다: ${h.display}`);
      } catch (e) {
        setNotice(`복사하지 못했습니다: ${e.message}`, true);
      }
    });
    const head = document.createElement("div");
    head.className = "glossary-head";
    if (h.ko) head.append(span("glossary-title", h.ko));
    head.append(span("glossary-tag", h.display));
    if (h.count) head.append(span("glossary-count", h.count.toLocaleString()));
    if (h.category_label) head.append(span("glossary-badge", h.category_label));
    if (h.inference) head.append(span("glossary-badge warn", "추측"));
    item.append(head);
    if (h.desc) item.append(span("glossary-desc", h.desc));
    const foot = document.createElement("div");
    foot.className = "glossary-foot";
    foot.append(span("glossary-kw", h.kw.length ? `키워드: ${h.kw.join(", ")}` : ""));
    const actions = document.createElement("div");
    actions.className = "glossary-actions";
    const copyBtn = document.createElement("button");
    copyBtn.type = "button";
    copyBtn.textContent = "복사";
    copyBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      try {
        await navigator.clipboard.writeText(h.display);
        setNotice(`복사했습니다: ${h.display}`);
      } catch (err) {
        setNotice(`복사하지 못했습니다: ${err.message}`, true);
      }
    });
    actions.append(copyBtn);
    if (canInsert) {
      const insertBtn = document.createElement("button");
      insertBtn.type = "button";
      insertBtn.textContent = "원본에 넣기";
      insertBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        appendTagToMaster(h.display);
      });
      actions.append(insertBtn);
    }
    foot.append(actions);
    item.append(foot);
    return item;
  });
  $("glossary_list").replaceChildren(...cards);
}

// 입력창 글을 원본으로. 보관한 원본과 다르면 한 번 더 눌러야 바꾼다(풀버전 원본을 실수로 덮지 않게).
function importMaster(box) {
  if (!box || boxGroup(box.kind) === "uc") return;
  if (!box.text.trim()) {
    setNotice(`${box.label} 입력창이 비어 있어 가져오지 않았습니다.`, true);
    return;
  }
  const master = masterFor(box) || { on: false, text: "", lastApplied: "" };
  const kept = master.text?.trim() && !sameLines(box.text, master.text);
  if (kept && !(confirmedImport?.id === box.id && confirmedImport.text === box.text
    && confirmedImport.previous === master.text && confirmedImport.until > performance.now())) {
    confirmedImport = { id: box.id, text: box.text, previous: master.text, until: performance.now() + NOTICE_MS };
    setNotice("보관한 원본과 다릅니다. 원본을 바꾸려면 한 번 더 누르세요.", true);
    return;
  }
  masters[box.id] = { ...master, on: true, group: boxGroup(box.kind), lines: true, text: fieldText(box.text) };
  confirmedImport = null;
  storeMasters(box.id);
  view = "master";
  render();
  setNotice("입력창 글을 원본으로 가져왔습니다.");
}

function flushImport() {
  const box = boxes.find((b) => b.id === pendingImport);
  if (!pack || !box) return;
  pendingImport = null;
  importMaster(box);
}

// 입력창의 글꼴·줄 높이·여백을 원본 칸에 그대로 쓴다(NovelAI 테마를 따라가도록 값을 받아서).
function applyFieldLook(look) {
  const { padding, background, ...text } = look ?? {};
  const area = $("master_text");
  Object.assign(area.style, text);
  if (padding) area.style.padding = padding;
  if (background) area.style.background = background;
}

function renderBoxButtons() {
  const buttons = boxes.map((box) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = box.label;
    button.setAttribute("aria-pressed", String(box.id === activeId));
    button.addEventListener("click", () => port.postMessage({ type: "select", id: box.id }));
    return button;
  });
  $("boxes").replaceChildren(...buttons);
}

// 켠 원본이 없는 묶음의 칩은 패널을 닫으면 잊는다
function persistOverrides() {
  if (Object.keys(masterOverrides(masters, overrides)).length) storeMasters();
}

function quickButton(className, tag, pressed, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = className;
  button.dataset.tag = tag;
  button.setAttribute("aria-pressed", String(pressed));
  button.addEventListener("click", () => {
    onClick();
    persistOverrides();
  });
  return button;
}

// 그림에서 바꾼 값. 칩과 같은 자리(지금 입력창 묶음의 덮어쓰기)에 쓴다
function setOverride(name, value) {
  const box = activeBox();
  if (!box) return;
  const group = boxGroup(box.kind);
  overrides[group] = { ...overrides[group], [name]: value };
  render();
  persistOverrides();
}

function setStage(on) {
  stageOn = on;
  chrome.storage.local.set({ [STAGE_KEY]: on }).catch(() => {});
  render();
}

// 퀵 칩. 태그 칩에는 그림을 붙이고(group 의 그림이 있으면), 자동 칩은 tag 가 비어 있다.
const quickChip = (label, pressed, onClick, group = "", tag = "") => {
  const chip = quickButton(tag ? "chip" : "chip auto", tag, pressed, onClick);
  const icon = tag && glyph(group, tag, { size: group === "pose" ? 18 : 16 });
  if (icon) chip.append(icon);
  chip.append(label);
  return chip;
};

const span = (className, text = "") => {
  const node = document.createElement("span");
  node.className = className;
  node.textContent = text;
  return node;
};

// 시선 격자: 열은 방향, 행은 looking(눈이 보임)·facing(눈을 감거나 가림). 자동 칩은 격자 왼쪽 위 모서리에 둔다.
// 칸에는 그림만 있으니 고른 태그 이름을 격자 옆에 글로 보인다. 격자에 없는 퀵 태그는 뒤에 보통 칩으로 둔다.
// 막힌 태그 칸은 비워 자리만 지킨다.
function gazeLayout(tags, selected, chipFor, shown, press, autoChip) {
  const grid = chipPalette.gaze_grid ?? [];
  const placed = new Set(grid.flatMap((col) => [col.looking, col.facing]).filter(Boolean));
  const rest = tags.filter((tag) => !placed.has(tag) && shown(tag)).map(chipFor);
  if (!grid.length) return [autoChip, ...rest];
  const table = document.createElement("div");
  table.className = "gaze-grid";
  table.style.setProperty("--cols", String(grid.length));
  const corner = span("corner");
  corner.append(autoChip);
  table.append(corner, ...grid.map((col) => span("col-head", col.label)));
  for (const [row, title] of [["looking", "looking: 눈이 보일 때"], ["facing", "facing: 눈을 감거나 가렸을 때"]]) {
    const head = span("row-head", row);
    head.title = title;
    table.append(head);
    for (const col of grid) {
      const tag = col[row];
      if (!tag || !tags.includes(tag) || !shown(tag)) {
        table.append(span("empty"));
        continue;
      }
      const cell = quickButton("cell", tag, selected.includes(tag), () => press(tag));
      cell.title = `${tag} (${col.label})`;
      cell.setAttribute("aria-label", tag);
      cell.append(glyph("gaze", tag, { size: 18 }) ?? tag);
      table.append(cell);
    }
  }
  return [table, span("picked", selected.filter(shown).join(", ")), ...rest];
}

// 포즈 묶음: 자세별로 칩을 모은다. 묶음 이름표는 첫 칩과 붙여 줄 끝에 혼자 남지 않게 한다.
// 묶음 안이 모두 막히면 묶음째 숨기고, 묶음에 없는 퀵 태그는 뒤에 둔다.
function poseLayout(tags, chipFor, shown) {
  const groups = chipPalette.pose_groups ?? [];
  const placed = new Set(groups.flatMap((g) => g.tags));
  const out = [];
  for (const g of groups) {
    const [first, ...chips] = g.tags.filter((tag) => tags.includes(tag) && shown(tag)).map(chipFor);
    if (!first) continue;
    const box = span("chip-group");
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", g.label);
    const head = span("group-head");
    const label = span("group-label", g.label);
    label.title = g.label;
    head.append(label, first);
    box.append(head, ...chips);
    out.push(box);
  }
  return [...out, ...tags.filter((tag) => !placed.has(tag) && shown(tag)).map(chipFor)];
}

// 시선·포즈는 여러 개를 고른다. 지금 크롭·시점이 막는 태그는 숨기되 선택은 두어, 크롭·시점을 되돌리면 다시 든다.
function renderBlockable(name, toggle, group, blocked) {
  const selected = splitItems(overrides[group]?.[name]);
  const set = (tags) => {
    overrides[group] = { ...overrides[group], [name]: tags.join(", ") };
    render();
  };
  const shown = (tag) => !blocked.includes(tag);
  const press = (tag) => set(toggle(chipPalette, selected, tag));
  const chipFor = (tag) => quickChip(tag, selected.includes(tag), () => press(tag), name, tag);
  // 고른 것이 모두 막히면 프롬프트 그대로이므로 자동으로 보인다
  const autoChip = quickChip("자동", !selected.some(shown), () => set([]));
  $(name).replaceChildren(...(name === "gaze" ? gazeLayout(quick[name], selected, chipFor, shown, press, autoChip)
    : [autoChip, ...poseLayout(quick[name], chipFor, shown)]));
  $(name).parentElement.hidden = !quick[name].length;
}

// 시점도 여러 개를 고른다. 부딪치는 칩을 켜면 앞의 칩이 꺼지고, lift 칩(multiple views)을 켜면 함께 고를 수 있다.
function renderView(group, lifted) {
  const selected = splitItems(overrides[group]?.view);
  const set = (tags) => {
    overrides[group] = { ...overrides[group], view: tags.join(", ") };
    render();
  };
  const toggle = (tag) => {
    const next = viewToggle(chipPalette, selected, tag, lifted);
    const dropped = selected.filter((t) => t !== tag && !next.includes(t));
    if (dropped.length) setNotice(`${dropped.join(", ")}: ${tag} 와 함께 쓸 수 없어 껐습니다. ${chipPalette.view_lift.join(", ")} 를 켜면 함께 고를 수 있습니다.`);
    set(next);
  };
  // 그림을 켜면 다이얼이 맡는 시점(방향·높이)은 칩에서 뺀다
  const chips = quick.view.filter((tag) => !(stageOn && staged.view.has(tag)))
    .map((tag) => quickChip(tag, selected.includes(tag), () => toggle(tag), "view", tag));
  $("view").replaceChildren(quickChip("자동", !selected.length, () => set([])), ...chips);
}

// present: 프롬프트에 원래 든 태그(넣은 태그 제외). 그림이 점선으로 보이는 '지금 값'이다
function renderOverrides(box, gazeBlocked = [], lifted = false, poseBlocked = [], present = new Set()) {
  const group = boxGroup(box.kind);
  $("overrides").hidden = group === "uc";
  $("stage_toggle").hidden = !stage || group === "uc";
  $("stage_toggle").setAttribute("aria-pressed", String(stageOn));
  $("stage").hidden = !stage || !stageOn;
  if (stage && stageOn) {
    const picked = (name) => splitItems(overrides[group]?.[name]);
    stage.update({ framing: overrides[group]?.framing || "", view: picked("view"), pose: picked("pose"), gaze: picked("gaze"), present, lifted });
  }
  renderBlockable("gaze", gazeToggle, group, gazeBlocked);
  renderBlockable("pose", poseToggle, group, poseBlocked);
  renderView(group, lifted);
  for (const name of OVERRIDES) {
    const current = overrides[group]?.[name] || "";
    // 그림을 켜면 틀이 맡는 크롭 칩은 숨기고(자동은 그림에 있다), 남는 칩이 없으면 줄째 숨긴다
    const tags = quick[name].filter((tag) => !(stageOn && staged[name]?.has(tag)));
    $(name).parentElement.hidden = stageOn && Boolean(stage) && !tags.length;
    const chips = [["", "자동"], ...tags.map((tag) => [tag, tag])].map(([value, label]) =>
      quickChip(label, value === current, () => {
        overrides[group] = { ...overrides[group], [name]: value };
        render();
      }, name, value));
    $(name).replaceChildren(...chips);
  }
}

function tokenChip(token, chunk) {
  const chip = document.createElement("span");
  chip.className = "token";
  chip.style.setProperty("--c", chunk.color || FALLBACK_COLOR);
  chip.textContent = token.out;
  const notes = [chunk.label];
  if (token.removed) {
    chip.classList.add("removed");
    notes.push(`뺌: ${token.removed}`);
  }
  if (token.flagged) {
    chip.classList.add("flagged");
    notes.push(`알림: ${token.flagged}`);
  }
  if (token.guess) {
    chip.classList.add("guess");
    notes.push(`추정: ${token.guess}`);
  }
  if (token.injected) {
    chip.classList.add("injected");
    notes.push("덮어쓰기로 넣음");
  }
  if (token.warning) {
    chip.classList.add("warned");
    notes.push(warningText(token.warning));
  }
  if (token.kind === "unknown") {
    chip.classList.add("unknown");
    if (!token.guess && pack) {
      const sugg = suggestSimilar(token.text, pack, 2);
      if (sugg.length) notes.push(`혹시: ${sugg.map((s) => s.key).join(", ")}`);
    }
    notes.push("클릭/우클릭: 내 사전 등록·추정 교정");
    const open = (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      openQuickTokenDialog(token);
    };
    chip.addEventListener("click", open);
    chip.addEventListener("contextmenu", open);
  }
  chip.title = notes.join("\n");
  return chip;
}

// ─── 로컬 커스텀 사전(즉석 등록·추정 규칙·내보내기) ────────────────────

function rebuildOverlayPack() {
  if (!basePack) return;
  if (localDict.custom_tags.length || localDict.guess.length || localDict.no_head.length) {
    pack = basePack.withOverlay(localDict.custom_tags, localDict.guess, localDict.no_head);
  } else {
    pack = basePack;
  }
  const n = localDict.custom_tags.length + localDict.guess.length + localDict.no_head.length;
  $("dict_btn").textContent = n ? `내 사전 (${n})` : "내 사전";
}

function categoryOptions() {
  const out = [];
  for (const cat of pack?.taxonomy?.categories ?? []) {
    const label = cat.label || cat.id;
    out.push([cat.id, `${cat.id} — ${label}`]);
    for (const sub of cat.subs ?? []) {
      out.push([`${cat.id}/${sub.id}`, `${cat.id}/${sub.id} — ${label}/${sub.label || sub.id}`]);
    }
  }
  return out;
}

function categorySelect(initial = "", includeBlock = false) {
  const sel = document.createElement("select");
  if (includeBlock) sel.add(new Option("! — 추정 차단 (unknown 유지)", "!"));
  for (const [val, label] of categoryOptions()) sel.add(new Option(label, val));
  if (initial) sel.value = initial;
  return sel;
}

function downloadText(filename, content, mime) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function guessMetaFor(token) {
  if (!token?.guess || !pack) return { regions: [], identity: false, rating: token?.rating || "" };
  const why = String(token.guess);
  if (why.startsWith("pattern:")) {
    const pat = why.slice("pattern:".length);
    let arrGuess = [];
    try {
      const opts = currentOptions(activeBox());
      if (opts?.arrangement) {
        const arr = typeof opts.arrangement === "string" ? JSON.parse(opts.arrangement) : opts.arrangement;
        arrGuess = Array.isArray(arr?.guess) ? arr.guess : [];
      }
    } catch { /* ignore */ }
    const all = [...arrGuess, ...(pack.guess?.rules || pack.guess?.patterns || [])];
    const hit = all.find((r) => String(r.pattern || "").trim() === pat);
    if (hit) {
      return {
        regions: Array.isArray(hit.regions) ? hit.regions : [],
        identity: Boolean(hit.identity),
        rating: hit.rating || token.rating || "",
      };
    }
  } else if (why.startsWith("head:") || why.startsWith("phrase:") || why.startsWith("species:")) {
    const refKey = why.slice(why.indexOf(":") + 1);
    const info = pack.get(refKey);
    if (info) return { regions: [...(info.regions || [])], identity: Boolean(info.identity), rating: info.rating || token.rating || "" };
  } else if (why.startsWith("animal:")) {
    return { regions: [], identity: true, rating: token.rating || "" };
  }
  return { regions: [], identity: false, rating: token.rating || "" };
}

function openQuickTokenDialog(token) {
  if (!pack || !basePack) return;
  const raw = String(token.text || "").trim();
  const norm = normalizeKey(raw, pack.kaomoji);
  const words = norm.split(" ").filter(Boolean);
  const defaultPat = words.length >= 2 ? `* ${words.at(-1)}` : norm;
  const initPrim = token.guess && token.primary && token.primary !== "unknown" ? token.primary : "style/art_style";
  const meta = guessMetaFor(token);
  const sugg = !token.guess ? suggestSimilar(raw, pack, 3) : [];
  let mode = "tag";

  openDialog(
    `내 사전 — ${raw}`,
    (panel) => {
      if (sugg.length) {
        const hint = el("div", "bmk-to-note", `오타 참고 — 혹시: ${sugg.map((s) => `${s.key} (${s.primary})`).join(", ")}`);
        panel.append(hint);
      }
      const tabs = el("div", "bmk-dict-tabs");
      const btnTag = el("button", "bmk-to-btn", "커스텀 태그 등록");
      const btnRule = el("button", "bmk-to-btn", "전역 추정 규칙");
      const btnBlock = el("button", "bmk-to-btn", "추정 차단 (!)");
      for (const b of [btnTag, btnRule, btnBlock]) b.type = "button";
      tabs.append(btnTag, btnRule, btnBlock);
      panel.append(tabs);

      const tagBox = el("div");
      const nameIn = field(tagBox, "태그 이름", textInput(norm));
      const catSel = field(tagBox, "분류 (primary)", categorySelect(initPrim, false));
      const secIn = field(tagBox, "보조 분류 (선택, | 구분)", textInput("", "예: style/art_style"));
      const regIn = field(tagBox, "부위 (선택, 공백·| 구분)", textInput(meta.regions.join(" "), "예: head, eyes"));
      const idLabel = el("label", "check");
      const idBox = document.createElement("input");
      idBox.type = "checkbox";
      idBox.checked = meta.identity;
      idLabel.append(idBox, " 고유 외형 (identity — 캐릭터 교체 시 제외)");
      tagBox.append(idLabel);
      const noteIn = field(tagBox, "메모 (선택)", textInput("", "예: 섬세한 하이라이트"));

      const ruleBox = el("div");
      const patIn = field(ruleBox, "패턴 (* 와일드카드, re: 정규식)", textInput(defaultPat));
      const ruleCat = field(ruleBox, "분류 (차단은 '!')", categorySelect(initPrim, true));
      const ruleReg = field(ruleBox, "부위 (선택, 공백 구분)", textInput(meta.regions.join(" "), "예: head"));
      const ruleIdLabel = el("label", "check");
      const ruleIdBox = document.createElement("input");
      ruleIdBox.type = "checkbox";
      ruleIdBox.checked = meta.identity;
      ruleIdLabel.append(ruleIdBox, " 고유 외형 (identity)");
      ruleBox.append(ruleIdLabel);
      const testBtn = el("button", "bmk-to-btn", "패턴 영향도 시험");
      testBtn.type = "button";
      const testOut = el("div", "bmk-to-note");
      testBtn.addEventListener("click", () => {
        try {
          const ev = evaluateGuessPattern(patIn.value, ruleCat.value, basePack, 4);
          if (ev.block) testOut.textContent = `차단 패턴: 기존 태그 ${ev.hits}개 매칭`;
          else if (!ev.hits) testOut.textContent = "기존 팩 충돌 없음 (신규 표현)";
          else {
            const pct = Math.round((ev.exact / ev.hits) * 100);
            const cf = ev.conflicts.slice(0, 2).map((c) => `${c.key}(${c.primary})`).join(", ");
            testOut.textContent = `기존 ${ev.hits}개 중 정확 ${pct}%${cf ? ` · 충돌: ${cf}` : ""}`;
          }
        } catch (e) {
          testOut.textContent = `오류: ${e.message}`;
        }
      });
      ruleBox.append(testBtn, testOut);

      const blockBox = el("div");
      const blockPat = field(blockBox, "추정 차단할 토큰/패턴 (unknown 으로 유지)", textInput(norm));

      const setMode = (next) => {
        mode = next;
        btnTag.setAttribute("aria-pressed", String(next === "tag"));
        btnRule.setAttribute("aria-pressed", String(next === "rule"));
        btnBlock.setAttribute("aria-pressed", String(next === "block"));
        tagBox.hidden = next !== "tag";
        ruleBox.hidden = next !== "rule";
        blockBox.hidden = next !== "block";
      };
      btnTag.addEventListener("click", () => setMode("tag"));
      btnRule.addEventListener("click", () => setMode("rule"));
      btnBlock.addEventListener("click", () => setMode("block"));
      setMode("tag");
      panel.append(tagBox, ruleBox, blockBox);

      return () => ({
        mode,
        name: nameIn.value.trim(),
        primary: catSel.value,
        secondary: secIn.value.split(/[|,]/).map((s) => s.trim()).filter(Boolean),
        regions: regIn.value.split(/[\s|,]+/).map((s) => s.trim()).filter(Boolean),
        identity: idBox.checked,
        rating: meta.rating,
        note: noteIn.value.trim(),
        pattern: patIn.value.trim(),
        rulePrimary: ruleCat.value,
        ruleRegions: ruleReg.value.split(/[\s|,]+/).map((s) => s.trim()).filter(Boolean),
        ruleIdentity: ruleIdBox.checked,
        blockPattern: blockPat.value.trim(),
      });
    },
    async (v) => {
      const next = {
        custom_tags: [...localDict.custom_tags],
        guess: [...localDict.guess],
        no_head: [...localDict.no_head],
      };
      if (v.mode === "tag") {
        const key = normalizeKey(v.name, pack.kaomoji);
        if (!key) return "태그 이름을 적으세요.";
        next.custom_tags = next.custom_tags.filter((t) => normalizeKey(t.name, pack.kaomoji) !== key);
        const item = { name: key, primary: v.primary, secondary: v.secondary, note: v.note };
        if (v.regions.length) item.regions = v.regions;
        if (v.identity) item.identity = true;
        if (v.rating) item.rating = v.rating;
        next.custom_tags.push(item);
      } else if (v.mode === "rule") {
        const rule = { pattern: v.pattern, primary: v.rulePrimary };
        if (v.rulePrimary !== "!") {
          if (v.ruleRegions.length) rule.regions = v.ruleRegions;
          if (v.ruleIdentity) rule.identity = true;
          if (v.rating) rule.rating = v.rating;
        }
        compileGuessRules([rule], basePack);
        const pk = normalizeKey(v.pattern);
        next.guess = next.guess.filter((r) => normalizeKey(r.pattern) !== pk);
        next.guess.unshift(rule);
      } else {
        compileGuessRules([{ pattern: v.blockPattern, primary: "!" }], basePack);
        const pk = normalizeKey(v.blockPattern);
        next.guess = next.guess.filter((r) => normalizeKey(r.pattern) !== pk);
        next.guess.unshift({ pattern: v.blockPattern, primary: "!" });
      }
      localDict = await saveLocalDict(next);
      rebuildOverlayPack();
      render();
      if (editing && editor) editor.refresh();
      setNotice("내 사전에 반영했습니다(재빌드 없이 즉시 적용).");
      return null;
    },
    "저장",
  );
}

function openLocalDictDialog() {
  if (!basePack) return;
  let workingTags = localDict.custom_tags.map((t) => ({ ...t }));
  openDialog(
    "내 사전 (로컬 커스텀 태그·전역 추정 규칙)",
    (panel) => {
      const list = el("div", "bmk-dict-list");
      const drawList = () => {
        if (!workingTags.length) {
          list.replaceChildren(el("div", "bmk-to-note", "등록된 로컬 커스텀 태그가 없습니다. 미리보기의 빨강/기울임 칩을 눌러 추가하세요."));
          return;
        }
        const nodes = workingTags.map((t, idx) => {
          const row = el("div", "bmk-dict-row");
          row.append(el("span", "name", t.name), el("span", "cat", t.primary));
          if (basePack.isKnown(normalizeKey(t.name, basePack.kaomoji))) {
            row.append(el("span", "badge", "정본 편입됨"));
          }
          row.append(el("span", "spacer"));
          const del = el("button", "bmk-to-btn", "삭제");
          del.type = "button";
          del.addEventListener("click", () => {
            workingTags.splice(idx, 1);
            drawList();
          });
          row.append(del);
          return row;
        });
        list.replaceChildren(...nodes);
      };
      drawList();
      panel.append(el("div", "bmk-to-note", "로컬 커스텀 태그 (팩 재빌드 전까지 즉시 오버레이 적용)"), list);

      const rulesArea = field(panel, "전역 개인 추정 규칙 (한 줄에 `패턴 => 분류` 또는 `패턴 => !`)",
        textArea(localDict.guess.map(formatGuessRule).join("\n"), "* costume design => clothes\n* relief => !", 5));
      const noHeadIn = field(panel, "제외 끝말 (no_head, 쉼표 구분)",
        textInput(localDict.no_head.join(", "), "예: curtain, gold"));

      const actions = el("div", "bmk-dict-actions");
      const pruneBtn = el("button", "bmk-to-btn", "정본 편입 항목 정리");
      const expJson = el("button", "bmk-to-btn", "JSON 내보내기");
      const expCsv = el("button", "bmk-to-btn", "CSV 내보내기");
      const copyJson = el("button", "bmk-to-btn", "JSON 복사");
      for (const b of [pruneBtn, expJson, expCsv, copyJson]) b.type = "button";
      const currentSnap = () => ({
        custom_tags: workingTags,
        guess: parseGuessRules(rulesArea.value),
        no_head: noHeadIn.value.split(",").map((x) => x.trim()).filter(Boolean),
      });
      pruneBtn.addEventListener("click", () => {
        const before = workingTags.length;
        workingTags = workingTags.filter((t) => !basePack.isKnown(normalizeKey(t.name, basePack.kaomoji)));
        drawList();
        setNotice(`정본 팩에 이미 있는 ${before - workingTags.length}개를 목록에서 비웠습니다.`);
      });
      expJson.addEventListener("click", () => {
        try {
          downloadText("tagorg-local-dict.json", formatLocalDictJson(currentSnap()), "application/json");
          setNotice("JSON 내보내기 완료 — GUI(파일→가져오기) 또는 `tagorg.py extra import`로 병합하세요.");
        } catch (e) { setNotice(e.message, true); }
      });
      expCsv.addEventListener("click", () => {
        downloadText("tagorg-user-tags.csv", formatLocalDictCsv({ custom_tags: workingTags }), "text/csv;charset=utf-8");
        setNotice("CSV 내보내기 완료.");
      });
      copyJson.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(formatLocalDictJson(currentSnap()));
          setNotice("JSON 을 클립보드에 복사했습니다.");
        } catch (e) { setNotice(e.message, true); }
      });
      actions.append(pruneBtn, expJson, expCsv, copyJson);
      panel.append(actions);

      return () => ({
        custom_tags: workingTags,
        rulesText: rulesArea.value,
        noHeadText: noHeadIn.value,
      });
    },
    async (v) => {
      const rules = parseGuessRules(v.rulesText);
      compileGuessRules(rules, basePack);
      const no_head = v.noHeadText.split(",").map((x) => x.trim()).filter(Boolean);
      localDict = await saveLocalDict({ custom_tags: v.custom_tags, guess: rules, no_head });
      rebuildOverlayPack();
      render();
      if (editing && editor) editor.refresh();
      setNotice("내 사전을 저장했습니다.");
      return null;
    },
    "저장",
  );
}

function renderChips(report) {
  const parts = [];
  report.arranged.forEach((section, index) => {
    if (index) parts.push(Object.assign(document.createElement("div"), { className: "break", textContent: "BREAK" }));
    for (const row of section.rows) {
      const line = document.createElement("div");
      line.className = "line";
      for (const chunk of row) line.append(...chunk.tokens.map((i) => tokenChip(report.tokens[i], chunk)));
      parts.push(line);
    }
  });
  $("chips").replaceChildren(...parts);
}

function stateLine(report, ms) {
  const c = report.counts;
  const { dialect } = report;
  const parts = [`처리 ${ms.toFixed(1)}ms`, `토큰 ${c.total}`, `뺌 ${c.removed}`];
  if (c.flagged) parts.push(`알림 ${c.flagged}`);
  if (c.unclassified) parts.push(`미분류 ${c.unclassified}`);
  parts.push(`DB에 없음 ${c.unknown}`);
  if (c.guessed) parts.push(`추정 ${c.guessed}`);
  parts.push(`문법 ${dialect.auto ? `자동(${DIALECT_NAMES[dialect.input] || dialect.input}) → ` : ""}${DIALECT_NAMES[dialect.output] || dialect.output}`);
  if (c.warnings) parts.push(`문법 경고 ${c.warnings}`);
  return parts.join(" · ");
}

function clearResult(message, warn = false) {
  result = null;
  $("chips").replaceChildren();
  $("text").value = "";
  $("apply").disabled = true;
  $("apply").textContent = "적용";
  $("copy").disabled = true;
  setState(message, warn);
  renderGenerate();
}

const activeBox = () => boxes.find((b) => b.id === activeId);

// 지금 입력창에 쓸 옵션. 편집 중이면 저장한 프리셋 대신 편집 중인 배열을 쓴다.
function currentOptions(box) {
  const effective = boxSettings(settings, stored, box?.kind);
  const merged = { ...effective, ...overrides[boxGroup(box?.kind)] };
  if (editing && draft) {
    return draft.arr ? optionsFor(merged, JSON.parse(draft.arr), null, HOSTNAME) : optionsFor(merged, null, draft.layout, HOSTNAME);
  }
  const preset = presetOf(effective.preset) || presets[0];
  return optionsFor(merged, preset.arrangement, preset.layout, HOSTNAME);
}

function render() {
  renderBoxButtons();
  if (!pack) return;
  $("state").hidden = editing;
  const box = activeBox();
  renderMaster(box);
  if (!box) {
    $("overrides").hidden = true;
    clearResult("보이는 입력창이 없습니다");
    return;
  }
  renderOverrides(box);
  const group = boxGroup(box.kind);
  const effective = boxSettings(settings, stored, box.kind);
  $("preset").value = editing && draft ? draft.source : effective.preset;
  if ($("preset").selectedIndex < 0) $("preset").selectedIndex = 0;
  $("rules").value = effective.rules;
  $("guess").checked = effective.guess;
  const source = inputText(box);
  if (!source.trim()) {
    $("state").hidden = false;
    clearResult(masterFor(box)?.on ? "원본 프롬프트가 비어 있습니다" : `${box.label} 입력창이 비어 있습니다`);
    return;
  }
  let sorted;
  const started = performance.now();
  try {
    sorted = organize(source, pack, currentOptions(box));
  } catch (e) {
    $("state").hidden = false;
    clearResult(e.message, true);
    return;
  }
  const ms = performance.now() - started;
  const unchanged = sameLines(box.text, sorted.text);
  result = { box, output: sorted.text, unchanged };
  renderMaster(box, sorted.text);
  const present = new Set(sorted.report.tokens.filter((t) => t.kind === "tag" && t.key && !t.injected).map((t) => t.key));
  renderOverrides(box, sorted.report.gaze_blocked, sorted.report.view_lifted, sorted.report.pose_blocked, present);
  renderChips(sorted.report);
  $("text").value = sorted.text;
  setState(stateLine(sorted.report, ms));
  $("copy").disabled = !sorted.text;
  $("apply").disabled = Boolean(pendingApply) || generateRun || unchanged || !sorted.text.trim();
  $("apply").textContent = unchanged ? "정렬됨" : "적용";
  renderGenerate();
  if (!sorted.text.trim()) setNotice(`모두 빠집니다 (${sorted.report.counts.removed}개). 적용할 수 없습니다.`, true);
}

// ─── 적용 후 생성 ────────────────────────────────────────────────

// 생성에 들어갈 입력창: 원본을 켠 다른 보이는 입력창과 지금 입력창(마지막에 넣어 대상이 그대로 남게 한다).
// Anlas 를 쓰는 동작이라, 원본이 비었거나 직접 고친 글을 덮게 되면 넘어가지 않고 이유를 돌려준다.
function generatePlan() {
  const items = [];
  let problem = "";
  const edited = (box) => `${box.label} 입력창을 직접 고쳤습니다. 그 입력창을 고른 뒤 원본으로 가져오거나 적용하고 나서 생성하세요.`;
  for (const box of boxes) {
    const master = masterFor(box);
    if (box.id === result.box.id || !master?.on) continue;
    // 원본이 비어도 칩의 태그는 결과에 들어가므로 원본 글을 먼저 본다(지금 입력창의 빈 원본 안내와 같은 기준)
    const source = inputText(box);
    const text = source.trim() ? organize(source, pack, currentOptions(box)).text : "";
    if (!text.trim()) problem ||= `${box.label} 원본이 비어 있어 생성하지 않았습니다.`;
    else if (masterWouldOverwrite(box.text, master, text)) problem ||= edited(box);
    items.push({ box, output: text, apply: !sameLines(box.text, text) });
  }
  if (masterDrift(result.box.text, masterFor(result.box), result.output)) problem ||= edited(result.box);
  items.push({ box: result.box, output: result.output, apply: !result.unchanged });
  return { items, problem };
}

function generateLocked() {
  if (!generateLock) return false;
  const age = performance.now() - generateLock.at;
  const back = naiGenerate?.ready && naiGenerate.label === generateLock.label;
  if (age < GENERATE_LOCK_MAX_MS && (age < GENERATE_LOCK_MIN_MS || !back)) return true;
  generateLock = null;
  return false;
}

function renderGenerate() {
  const button = $("generate");
  button.hidden = !naiGenerate;
  $("apply").classList.toggle("primary", !naiGenerate);
  if (!naiGenerate) return;
  const busy = generateRun || generateLocked();
  let plan = null;
  if (result?.output.trim() && !busy) {
    try {
      plan = generatePlan();
    } catch (e) {
      console.warn("[TagOrganize] 생성 계획을 만들지 못했습니다:", e);
    }
  }
  const applying = plan?.items.some((item) => item.apply);
  const label = busy ? "생성 중…" : applying ? "적용 후 생성" : "생성";
  button.textContent = naiGenerate.cost && !busy ? `${label} · ${naiGenerate.cost}` : label;
  button.title = `${applying ? "입력창에 결과를 넣고 " : ""}NovelAI 의 Generate 를 한 번 누릅니다${naiGenerate.cost ? ` (${naiGenerate.cost} Anlas)` : ""}`;
  button.disabled = busy || Boolean(pendingApply) || !naiGenerate.ready || !plan;
}

const postApply = (box, output) => new Promise((resolve) => {
  pendingApply = { id: box.id, output, resolve };
  port.postMessage({ type: "apply", id: box.id, expected: box.text, text: output });
});

// expected: 누르는 순간 입력창마다 있어야 할 글. 콘텐츠 스크립트가 누르기 직전에 대조한다.
const postGenerate = (expected) => new Promise((resolve) => {
  pendingGenerate = resolve;
  port.postMessage({ type: "generate", expected });
});

async function applyAndGenerate() {
  if (!result?.output.trim() || !naiGenerate?.ready || pendingApply || generateRun || generateLocked()) return;
  let plan;
  try {
    plan = generatePlan();
  } catch (e) {
    setNotice(e.message, true);
    return;
  }
  if (plan.problem) {
    setNotice(plan.problem, true);
    return;
  }
  const writes = plan.items.filter((item) => item.apply);
  const target = activeId;
  generateRun = true;
  render();
  try {
    for (const { box, output } of writes) {
      const applied = await postApply(box, output);
      if (!applied.ok) {
        setNotice(applied.reason, true);
        return;
      }
    }
    if (writes.at(-1) && writes.at(-1).box.id !== target) port.postMessage({ type: "select", id: target });   // 넣은 입력창으로 대상이 옮겨 갔다
    if (writes.length) await new Promise((resolve) => setTimeout(resolve, GENERATE_SETTLE_MS));
    const clicked = await postGenerate(plan.items.map(({ box, output }) => ({ id: box.id, text: output })));
    if (clicked.ok) {
      generateLock = { at: performance.now(), label: clicked.label };
      setTimeout(render, GENERATE_LOCK_MIN_MS + 50);
      setTimeout(render, GENERATE_LOCK_MAX_MS + 50);
      setNotice(writes.length ? "입력창에 넣고 생성을 눌렀습니다." : "생성을 눌렀습니다.");
    } else setNotice(clicked.reason, true);
  } finally {
    generateRun = false;
    render();
  }
}

function fillPresets() {
  $("preset").replaceChildren(...presets.map((p) => new Option(p.label, p.id)));
}

function changeBoxSetting(patch) {
  const box = boxes.find((b) => b.id === activeId);
  if (!box) return;
  const group = boxGroup(box.kind);
  stored = { ...stored, [group]: { ...stored[group], ...patch } };
  saveBoxSetting(group, patch);
  render();
}

function showView(name) {
  view = name;
  renderTabs(activeBox());
  if (editing && name !== "master" && name !== "glossary") editor.refresh();
  if (name === "master") $("master_text").focus();
  if (name === "glossary") {
    renderGlossary();
    $("glossary_q").focus();
  }
}

// ─── 배열 편집 ───────────────────────────────────────────────────

const draftDirty = () => Boolean(draft) && draft.arr !== draft.saved;
const presetOf = (id) => presets.find((p) => p.id === id);

function draftState() {
  if (!draft) return "";
  const name = presetOf(draft.source)?.label ?? "배열";
  if (!draftDirty()) return name;
  return draft.source.startsWith(IMPORTED_PREFIX) ? `${name} · 수정됨` : `${name} · 수정됨 — 저장하면 내 배열로`;
}

function storeDraft() {
  if (draftDirty()) chrome.storage.local.set({ [DRAFT_KEY]: draft });
  else chrome.storage.local.remove(DRAFT_KEY);
}

function openDraft(id) {
  const preset = presetOf(id) || presets[0];
  const arr = preset.arrangement ? JSON.stringify(new Model(preset.arrangement).toJSON()) : "";
  draft = { source: preset.id, layout: preset.layout || null, arr, saved: arr };
  undoStack = [];
  redoStack = [];
  storeDraft();
}

function afterDraftChange({ refresh = false } = {}) {
  storeDraft();
  if (refresh) editor.refresh();
  else editor.renderBar();
  updateEditButtons();
  render();
}

function updateEditButtons() {
  if (!saveButton) return;
  saveButton.disabled = !draftDirty();
  undoButton.disabled = !undoStack.length;
  redoButton.disabled = !redoStack.length;
}

function stepDraft(from, to) {
  if (!from.length) return;
  to.push(draft.arr);
  draft.arr = from.pop();
  afterDraftChange({ refresh: true });
}

// 프리셋에 쓴다. id 가 없으면 새로 만든다. 저장한 배열을 지금 입력창 묶음의 프리셋으로 삼는다.
async function writePreset(id, label) {
  const model = new Model(editor.model.toJSON());
  model.label = label;
  const data = model.toJSON();
  const item = { id: id || String(Date.now()), label, data };
  await putImported(item);
  presets = await listPresets();
  fillPresets();
  const arr = JSON.stringify(data);
  draft = { source: `${IMPORTED_PREFIX}${item.id}`, layout: null, arr, saved: arr };
  storeDraft();
  const box = activeBox();
  if (box) changeBoxSetting({ preset: draft.source });
  afterDraftChange({ refresh: true });
  setNotice(`저장했습니다: ${label}`);
}

function saveDraftAs() {
  let confirmed = null;
  openDialog(
    "배열 저장",
    (panel) => {
      const name = field(panel, "배열 이름", textInput(editor.model.label || "내 배열"));
      return () => name.value.trim();
    },
    async (label) => {
      if (!label) return "이름을 적으세요.";
      const same = (await loadImported()).find((item) => item.label === label);
      if (same && `${IMPORTED_PREFIX}${same.id}` !== draft.source && confirmed !== label) {
        confirmed = label;
        return `"${label}" 이(가) 이미 있습니다. 덮어쓰려면 저장을 한 번 더 누르세요.`;
      }
      await writePreset(same?.id, label);
      return null;
    },
    "저장",
  );
}

function saveDraft() {
  if (!draft.source.startsWith(IMPORTED_PREFIX)) {
    saveDraftAs();       // 레이아웃과 공유·내 배열(팩에 든 것)은 고치지 않고 새 배열로 저장한다
    return;
  }
  writePreset(draft.source.slice(IMPORTED_PREFIX.length), presetOf(draft.source)?.label || editor.model.label || "내 배열")
    .catch((e) => setNotice(e.message, true));
}

// 저장하지 않은 변경을 버릴지 묻고 바꾼다.
function replaceDraft(id, then) {
  const go = () => {
    openDraft(id);
    then?.();
    afterDraftChange({ refresh: true });
  };
  if (!draftDirty()) {
    go();
    return;
  }
  render();    // 답할 때까지 목록은 지금 배열을 가리킨다
  openDialog(
    "저장하지 않은 변경",
    (panel) => {
      panel.append(el("div", "", `${draftState()}\n이 변경을 버리고 다른 배열을 열까요?`));
      return () => null;
    },
    async () => {
      go();
      return null;
    },
    "버리고 열기",
  );
}

function editorHost() {
  return {
    sideFrom: EDITOR_SIDE_FROM,
    previewDelay: EDITOR_PREVIEW_DELAY,
    split: 0,
    arrValue: () => draft?.arr ?? "",
    layoutId: () => draft?.layout,
    setArrValue(value) {
      if (!draft || value === draft.arr) return;
      undoStack.push(draft.arr);
      if (undoStack.length > UNDO_LIMIT) undoStack.shift();
      redoStack = [];
      draft.arr = value;
      afterDraftChange();
    },
    values() {
      const effective = boxSettings(settings, stored, activeBox()?.kind);
      return { rules: effective.rules, guess: effective.guess, ...overrides[boxGroup(activeBox()?.kind)] };
    },
    inputText: () => inputText(activeBox()),
    loadPalette: async () => ({
      palette: palette(pack),
      layouts: Object.fromEntries(Object.keys(pack.layouts).map((id) => [id, arrangementFromLayout(pack, id)])),
    }),
    async preview({ text, arrangement }) {
      const box = activeBox();
      const options = currentOptions(box);
      if (arrangement) {
        options.arrangement = arrangement;
        delete options.layout;
      }
      const result = organize(text, pack, options);
      const { report } = result;
      return { text: result.text, removed: result.removed_text, arrangement: report.arrangement, counts: report.counts,
        arranged: report.arranged, tokens: report.tokens, dialect: report.dialect,
        warnings: report.warnings.map((w) => ({ ...w, text: warningText(w.reason) })) };
    },
    async validate(json) {
      try {
        organize("", pack, { arrangement: json });
        return null;
      } catch (e) {
        return e.message;
      }
    },
    renderState(box) {
      box.textContent = draftState();
      box.title = draftState();
    },
    previewNote: () => (activeBox() ? "" : "보이는 입력창이 없습니다"),
    saveSplit: (value) => chrome.storage.local.set({ [SPLIT_KEY]: value }),
    guessDefaults: () => pack.guess?.rules ?? pack.guess?.patterns ?? [],
    suggestSimilar: (text) => (pack ? suggestSimilar(text, pack, 2) : []),
    evaluateGuess: (pattern, primary) => evaluateGuessPattern(pattern, primary, basePack || pack, 4),
    guessMeta: (token) => guessMetaFor(token),
    onQuickCustom: (token) => openQuickTokenDialog(token),
  };
}

function actionButton(label, title, onClick) {
  const button = el("button", "bmk-to-btn", label);
  button.type = "button";
  button.title = title;
  button.addEventListener("click", onClick);
  return button;
}

function ensureEditor(split) {
  if (editor) return;
  const host = editorHost();
  host.split = split;
  editor = new ArrangementEditor(host);
  saveButton = actionButton("저장", "프리셋에 저장합니다(레이아웃·공유 배열은 새 이름으로)", saveDraft);
  undoButton = actionButton("되돌리기", "되돌리기(Ctrl+Z)", () => stepDraft(undoStack, redoStack));
  redoButton = actionButton("다시 실행", "다시 실행(Ctrl+Y)", () => stepDraft(redoStack, undoStack));
  const saveAs = actionButton("다른 이름으로…", "새 이름으로 저장합니다", saveDraftAs);
  editor.root.querySelector(".bmk-to-bar").prepend(saveButton, saveAs, undoButton, redoButton);
  $("editor").append(editor.root);
}

async function setEditing(on) {
  editing = on;
  chrome.storage.local.set({ [EDITING_KEY]: on });
  $("edit_toggle").setAttribute("aria-pressed", String(on));
  if (on) {
    if (!draftDirty()) openDraft(boxSettings(settings, stored, activeBox()?.kind).preset);
    const { [SPLIT_KEY]: split } = await chrome.storage.local.get(SPLIT_KEY);
    ensureEditor(split);
    if (view === "master") view = "chips";
  }
  renderTabs(activeBox());
  port.postMessage({ type: "fit", editing: on });
  if (on) editor.refresh();
  updateEditButtons();
  render();
}

const tab = await chrome.tabs.getCurrent();
const port = chrome.tabs.connect(tab.id, { name: PORT_NAME, frameId: 0 });

port.onMessage.addListener((message) => {
  if (message.type === "boxes") {
    boxes = message.boxes;
    activeId = message.active;
    naiGenerate = message.generate ?? null;
    applyFieldLook(message.look);
    render();
    flushImport();
  } else if (message.type === "import") {
    pendingImport = message.id;
    flushImport();
  } else if (message.type === "fonts") {
    // 글꼴은 확장 쪽 문서에 따로 올려야 쓸 수 있다. 쓰는 글자 범위의 파일만 브라우저가 읽는다.
    for (const { family, weight, range, src } of message.faces) {
      document.fonts.add(new FontFace(family, `url("${src}")`, { weight, unicodeRange: range }));
    }
  } else if (message.type === "applied") {
    const done = pendingApply;
    // 원본을 켜지 않은 입력창의 글은 저장하지 않는다
    if (message.ok && done && masters[done.id]?.on) {
      masters[done.id] = { ...masters[done.id], lastApplied: done.output };
      storeMasters(done.id);
    }
    pendingApply = null;
    done?.resolve(message);
    render();
  } else if (message.type === "generated") {
    const done = pendingGenerate;
    pendingGenerate = null;
    done?.(message);
  }
});

$("preset").addEventListener("change", () => {
  const id = $("preset").value;
  if (editing) replaceDraft(id, () => changeBoxSetting({ preset: id }));
  else changeBoxSetting({ preset: id });
});
$("edit_toggle").addEventListener("click", () => setEditing(!editing));
$("dict_btn").addEventListener("click", openLocalDictDialog);
$("stage_toggle").addEventListener("click", () => setStage(!stageOn));
$("rules").addEventListener("change", () => changeBoxSetting({ rules: $("rules").value }));
$("guess").addEventListener("change", () => changeBoxSetting({ guess: $("guess").checked }));
$("master_on").addEventListener("change", () => {
  const box = activeBox();
  if (!box || boxGroup(box.kind) === "uc") return;
  const master = masterFor(box) || { on: false, text: "", lastApplied: "" };
  const on = $("master_on").checked;
  masters[box.id] = { ...master, on, group: boxGroup(box.kind), lines: true, text: on && !master.text.trim() ? fieldText(box.text) : master.text };
  confirmedImport = null;
  storeMasters(box.id);
  if (on && !masters[box.id].text.trim()) view = "master";     // 붙여 넣을 자리를 바로 보여 준다
  render();
  if (view === "master") $("master_text").focus();
});
$("master_text").addEventListener("input", () => {
  const box = activeBox();
  const master = masterFor(box);
  if (!master?.on) return;
  masters[box.id] = { ...master, text: $("master_text").value };
  confirmedImport = null;
  storeMasters(box.id, MASTER_SAVE_DELAY);
  render();
});
$("master_text").addEventListener("change", flushMasters);
attachWeightShortcut($("master_text"), () => {
  const out = settings?.output || "auto";
  const mode = out === "comfyui" || out === "anima" ? "webui" : out === "nai" ? "novelai" : "auto";
  return { mode, fallbackMode: "novelai", keepDefaultWeight: Boolean(settings?.keep_default_weight) };
});
$("master_import").addEventListener("click", () => importMaster(activeBox()));
addEventListener("pagehide", flushMasters);
document.addEventListener("visibilitychange", () => {
  if (document.hidden) flushMasters();
});
$("show_chips").addEventListener("click", () => showView("chips"));
$("show_text").addEventListener("click", () => showView("text"));
$("show_master").addEventListener("click", () => showView("master"));
$("show_glossary").addEventListener("click", () => showView("glossary"));
let glossaryTimer = 0;
$("glossary_q").addEventListener("input", () => {
  if (isLoneJamo($("glossary_q").value)) return;
  clearTimeout(glossaryTimer);
  glossaryTimer = setTimeout(renderGlossary, 80);
});
$("glossary_cat").addEventListener("change", renderGlossary);
$("glossary_no_inf").addEventListener("change", renderGlossary);
$("apply").addEventListener("click", async () => {
  if (!result || result.unchanged || !result.output.trim() || pendingApply || generateRun) return;
  $("apply").disabled = true;
  const applied = await postApply(result.box, result.output);
  if (applied.ok) setNotice(APPLIED);
  else setNotice(applied.reason, true);
});
$("generate").addEventListener("click", applyAndGenerate);
$("copy").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText($("text").value);
    setNotice("복사했습니다");
  } catch (e) {
    setNotice(`복사하지 못했습니다: ${e.message}`, true);
  }
});
addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    flushMasters();
    port.postMessage({ type: "close" });
    return;
  }
  // 글을 쓰는 칸의 Ctrl+Z 는 그 칸의 것이다
  if (!editing || !(event.ctrlKey || event.metaKey) || /^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName)) return;
  const key = event.key.toLowerCase();
  if (key === "z" && !event.shiftKey) stepDraft(undoStack, redoStack);
  else if (key === "y" || (key === "z" && event.shiftKey)) stepDraft(redoStack, undoStack);
  else return;
  event.preventDefault();
});

chrome.storage.onChanged.addListener(async (changes) => {
  if (changes.nai_masters) {
    // 다른 탭이 고친 원본을 받되, 이 패널에서 아직 저장하지 않은 글은 둔다
    const pending = Object.fromEntries([...dirtyMasters].map((id) => [id, masters[id]]));
    masters = { ...tidyMasters(changes.nai_masters.newValue || {}), ...pending };
  }
  if (changes[LOCAL_DICT_KEY]) {
    localDict = await loadLocalDict();
    rebuildOverlayPack();
  }
  if (!changes.settings && !changes.nai_boxes && !changes.imported_arrangements && !changes.nai_masters && !changes[LOCAL_DICT_KEY]) return;
  if (changes.settings) settings = await loadSettings();
  if (changes.nai_boxes) stored = await loadBoxSettings();
  if (changes.imported_arrangements) {
    presets = await listPresets();
    fillPresets();
  }
  render();
});

try {
  [settings, stored, presets, masters, localDict] = await Promise.all([loadSettings(), loadBoxSettings(), listPresets(), loadMasters(), loadLocalDict()]);
  Object.assign(overrides, await loadMasterOverrides(masters));
  fillPresets();
  [basePack, glossaryPack] = await Promise.all([loadBasePack(), loadGlossary()]);
  rebuildOverlayPack();
  if (glossaryPack) fillGlossaryCategories();
  chipPalette = palette(pack);
  ({ quick } = chipPalette);
  const covers = stageCovers(chipPalette);
  staged = { framing: new Set(covers.framing), view: new Set(covers.view) };
  // 옛 팩처럼 그림이 맡는 태그가 없으면 그림 단추를 두지 않는다
  if (covers.framing.length || covers.view.length) {
    stage = new QuickStage({ palette: chipPalette, onFraming: (tag) => setOverride("framing", tag),
      onView: (tags) => setOverride("view", tags.join(", ")) });
    $("stage").replaceChildren(stage.root);
  }
  const saved = await chrome.storage.local.get([DRAFT_KEY, EDITING_KEY, STAGE_KEY]);
  stageOn = Boolean(saved[STAGE_KEY]);
  draft = saved[DRAFT_KEY] || null;     // 저장하지 않고 닫은 변경을 잇는다
  render();
  if (saved[EDITING_KEY]) await setEditing(true);
  flushImport();
} catch (e) {
  console.error(e);
  clearResult(e.message, true);
}
