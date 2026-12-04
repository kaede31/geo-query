"use strict";

const element = (id) => document.getElementById(id);
const winndooForm = element("winndoo-form");
const feishuForm = element("feishu-form");
const favoritesTable = element("favorites-table");
const favoritesList = element("favorites-list");
const publicationMenu = element("publication-menu");
const publicationSearch = element("publication-search");
const publicationOptions = element("publication-options");
const publicationClear = element("publication-clear");
const pickerDialog = element("project-picker");
const pickerForm = element("picker-form");
const pickerControls = element("picker-controls");
const pickerSearch = element("picker-search");
const pickerOptions = element("picker-options");
const pickerConfirm = element("picker-confirm");
const pickerCancel = element("picker-cancel");
let settings;
let activePublication;
let projectPickerRequest = 0;
let savingProjects = false;
let feishuCatalogRefresh;

async function api(path, values) {
  const options = values === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(values),
  };
  const response = await fetch("./api/" + path, options);
  const body = await response.json();
  if (!response.ok || !body.ok) {
    throw new Error(body.message || "操作失败，请重试。");
  }
  return body.data;
}

function message(id, messageText, error = false) {
  const target = element(id);
  target.textContent = messageText;
  target.dataset.error = String(error);
  target.hidden = !messageText;
}

async function operate(button, messageId, action) {
  const originalText = button.textContent;
  button.disabled = true;
  button.textContent = "正在处理";
  message(messageId, "");
  try {
    await action();
  } catch (error) {
    message(messageId, error.message || "操作失败，请重试。", true);
  } finally {
    button.textContent = originalText;
    button.disabled = false;
  }
}

function setBadge(id, label, connected) {
  const badge = element(id);
  badge.textContent = label;
  badge.dataset.ready = String(connected);
}

function showSettings(next, fill = false) {
  settings = next;
  element("workspace").textContent = next.workspace;
  setBadge("winndoo-status", next.winndoo.configured ? "已连接" : "待连接", next.winndoo.configured);
  element("favorite-add").disabled = !next.winndoo.configured;
  showFavorites(next.favorites, next.winndoo.configured);

  if (fill) {
    winndooForm.elements.email.value = next.winndoo.email;
  }
  winndooForm.elements.password.required = !next.winndoo.configured;
  winndooForm.elements.password.placeholder = next.winndoo.configured ? "留空使用已保存的密码" : "";

  const feishuConfigured = next.feishu.configured;
  const feishuHint = feishuConfigured ? "已保存，留空沿用" : "已预设，留空使用默认值";
  setBadge("feishu-status", feishuConfigured ? "已连接" : "待连接", feishuConfigured);
  feishuForm.elements.url.placeholder = feishuHint;
  feishuForm.elements.app_id.placeholder = feishuHint;
  feishuForm.elements.app_secret.required = !feishuConfigured;
  feishuForm.elements.app_secret.placeholder = feishuConfigured ? "已保存，留空沿用" : "";
}

function values(form) {
  return Object.fromEntries(new FormData(form));
}

winndooForm.addEventListener("submit", (event) => {
  event.preventDefault();
  operate(element("winndoo-save"), "winndoo-message", async () => {
    const result = await api("winndoo", values(winndooForm));
    winndooForm.elements.password.value = "";
    showSettings(result.settings);
    message("winndoo-message", "已保存，可以查询 " + result.projects.length + " 个项目。");
  });
});

winndooForm.elements.email.addEventListener("input", () => {
  winndooForm.elements.password.required =
    winndooForm.elements.email.value.trim() !== (settings?.winndoo.email || "");
});

feishuForm.addEventListener("submit", (event) => {
  event.preventDefault();
  operate(element("feishu-save"), "feishu-message", async () => {
    const updated = await api("feishu", values(feishuForm));
    feishuForm.reset();
    showSettings(updated);
    message("feishu-message", "已保存飞书连接。");
  });
});

function showFavorites(projects, connected) {
  closePublicationMenu();
  const empty = element("favorites-empty");
  empty.hidden = projects.length > 0;
  empty.textContent = connected ? "还没有添加常用项目。" : "连接 Winndoo 后即可添加常用项目。";
  favoritesTable.hidden = projects.length === 0;
  favoritesList.replaceChildren(...projects.map(favoriteRow));
}

function favoriteRow(project) {
  const row = element("favorite-template").content.firstElementChild.cloneNode(true);
  const name = row.querySelector(".project-name");
  name.textContent = project.name;
  name.title = project.name;
  const number = row.querySelector(".project-number");
  number.textContent = project.id;
  number.title = project.id;

  const mapping = row.querySelector(".favorite-mapping");
  const label = project.feishu_name || "选择项目";
  mapping.id = "favorite-mapping-" + project.id;
  mapping.querySelector(".favorite-mapping-label").textContent = label;
  mapping.dataset.linked = String(Boolean(project.feishu_name));
  mapping.title = label;
  mapping.setAttribute("aria-label", label + "，" + project.name + "的发布源");
  mapping.addEventListener("click", () => openPublicationMenu(project, mapping));

  const remove = row.querySelector(".favorite-remove");
  remove.setAttribute("aria-label", "移出 " + project.name);
  remove.addEventListener("click", async () => {
    if (activePublication?.saving) return;
    favoritesList.inert = true;
    try {
      await operate(remove, "favorites-message", async () => {
        showSettings(await api("favorites/remove", { project_id: project.id }));
        message("favorites-message", "已移出常用项目。");
        element("favorite-add").focus();
      });
    } finally {
      favoritesList.inert = false;
    }
  });
  return row;
}

function refreshFeishuCatalog() {
  feishuCatalogRefresh ??= api("feishu-projects", {}).finally(() => {
    feishuCatalogRefresh = undefined;
  });
  return feishuCatalogRefresh;
}

function closePublicationMenu(restoreFocus = false) {
  const state = activePublication;
  if (!state) return;
  activePublication = undefined;
  state.trigger.setAttribute("aria-expanded", "false");
  publicationMenu.hidden = true;
  document.body.append(publicationMenu);
  if (restoreFocus) state.trigger.focus();
}

async function openPublicationMenu(project, trigger) {
  if (activePublication?.saving) return;
  const sameTrigger = activePublication?.trigger === trigger;
  closePublicationMenu(sameTrigger);
  if (sameTrigger) return;

  const state = { project, trigger, scope: null, saving: false };
  activePublication = state;
  trigger.parentElement.append(publicationMenu);
  const bounds = trigger.getBoundingClientRect();
  const below = window.innerHeight - bounds.bottom;
  publicationMenu.dataset.above = String(below < 250 && bounds.top > below);
  trigger.setAttribute("aria-expanded", "true");
  publicationSearch.value = "";
  publicationOptions.replaceChildren();
  publicationOptions.hidden = true;
  publicationOptions.inert = true;
  element("publication-empty").hidden = true;
  publicationClear.hidden = !project.feishu_name;
  publicationClear.disabled = true;
  message("publication-message", "正在读取发布表项目…");
  publicationMenu.hidden = false;
  publicationSearch.focus();

  try {
    let catalog = await api("feishu-projects");
    if (catalog.names === null) catalog = await refreshFeishuCatalog();
    if (activePublication !== state) return;
    showPublicationOptions(state, catalog);

    if (catalog.needs_refresh) {
      message("publication-message", "正在更新发布表项目…");
      const latest = await refreshFeishuCatalog();
      if (activePublication !== state || state.saving) return;
      if (latest.scope !== state.scope) {
        state.scope = null;
        publicationOptions.inert = true;
        publicationClear.disabled = true;
        message("publication-message", "飞书连接已更新，请重新打开项目选择框。", true);
        return;
      }
      showPublicationOptions(state, latest);
    }
  } catch (error) {
    if (activePublication === state && !state.saving) message("publication-message", error.message, true);
  }
}

function showPublicationOptions(state, catalog) {
  const focusedOption = publicationOptions.contains(document.activeElement);
  state.scope = catalog.scope;
  publicationOptions.replaceChildren(...catalog.names.map((name) => {
    const row = document.createElement("li");
    row.dataset.search = normalizeSearch(name);
    const choice = document.createElement("button");
    choice.type = "button";
    choice.className = "publication-choice";
    choice.textContent = name;
    if (name === state.project.feishu_name) choice.setAttribute("aria-current", "true");
    choice.addEventListener("click", () => savePublicationMatch(state, name));
    row.append(choice);
    return row;
  }));
  publicationOptions.inert = false;
  publicationClear.disabled = false;
  message("publication-message", "");
  filterPublicationOptions();
  if (focusedOption) publicationSearch.focus();
}

function filterPublicationOptions() {
  if (!activePublication?.scope) return;
  const matched = filterOptions(publicationOptions, publicationSearch.value);
  const empty = element("publication-empty");
  empty.hidden = matched > 0;
  empty.textContent = publicationSearch.value.trim() ? "没有匹配的项目。" : "发布表暂无可选项目。";
}

async function savePublicationMatch(state, name) {
  if (!state || activePublication !== state || state.saving || !state.scope) return;
  if (name === state.project.feishu_name) {
    closePublicationMenu(true);
    return;
  }
  state.saving = true;
  publicationSearch.readOnly = true;
  publicationOptions.inert = true;
  publicationClear.disabled = true;
  message("publication-message", "正在保存匹配…");

  try {
    const updated = await api("favorites/mapping", {
      project_id: state.project.id,
      feishu_name: name,
      catalog_scope: state.scope,
    });
    showSettings(updated);
    message("favorites-message", name ? "已保存项目匹配。" : "已取消项目匹配。");
    element(state.trigger.id)?.focus();
  } catch (error) {
    if (activePublication === state) message("publication-message", error.message, true);
  } finally {
    state.saving = false;
    publicationSearch.readOnly = false;
    if (activePublication === state) {
      publicationOptions.inert = false;
      publicationClear.disabled = false;
    }
  }
}

function dismissPublicationMenu(event) {
  if (activePublication && !activePublication.saving &&
      !activePublication.trigger.parentElement.contains(event.target)) {
    closePublicationMenu();
  }
}

document.addEventListener("pointerdown", dismissPublicationMenu);
document.addEventListener("focusin", dismissPublicationMenu);
publicationSearch.addEventListener("input", filterPublicationOptions);
publicationClear.addEventListener("click", () => savePublicationMatch(activePublication, ""));
publicationMenu.addEventListener("keydown", (event) => {
  if (event.isComposing || activePublication?.saving) return;
  if (event.key === "Escape") {
    event.preventDefault();
    closePublicationMenu(true);
    return;
  }
  if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
  const choices = [...publicationOptions.querySelectorAll("li:not([hidden]) button")];
  if (!choices.length || publicationOptions.inert) return;
  event.preventDefault();
  const focused = choices.indexOf(document.activeElement);
  const next = event.key === "ArrowDown" ? focused + 1 : (focused < 0 ? choices.length - 1 : focused - 1);
  (choices[next] || publicationSearch).focus();
});

async function openProjectPicker() {
  if (activePublication?.saving) return;
  closePublicationMenu();
  const request = ++projectPickerRequest;
  pickerSearch.value = "";
  pickerOptions.replaceChildren();
  pickerOptions.hidden = true;
  element("picker-empty").hidden = true;
  pickerControls.disabled = true;
  pickerCancel.disabled = false;
  updatePickerSelection();
  message("picker-message", "正在读取 Winndoo 项目…");
  pickerDialog.showModal();

  try {
    const projects = await api("projects");
    if (request !== projectPickerRequest || !pickerDialog.open) return;
    const joined = new Set(settings.favorites.map((project) => project.id));
    pickerOptions.replaceChildren(...projects.map((project) => pickerOption(project, joined.has(project.id))));
    pickerControls.disabled = false;
    message("picker-message", "");
    filterPickerOptions();
    updatePickerSelection();
    pickerSearch.focus();
  } catch (error) {
    if (request === projectPickerRequest && pickerDialog.open) message("picker-message", error.message, true);
  }
}

element("favorite-add").addEventListener("click", openProjectPicker);

function pickerOption(project, joined) {
  const row = element("picker-option-template").content.firstElementChild.cloneNode(true);
  row.dataset.search = normalizeSearch(project.name + " " + project.id);
  const input = row.querySelector("input");
  input.value = project.id;
  input.disabled = joined;
  input.checked = joined;
  row.querySelector(".project-name").textContent = project.name;
  row.querySelector(".project-number").textContent = "项目编号 " + project.id;
  row.querySelector(".option-status").hidden = !joined;
  return row;
}

function normalizeSearch(text) {
  return text.normalize("NFKC").toLowerCase().trim();
}

function filterOptions(list, value) {
  const query = normalizeSearch(value);
  const terms = query ? query.split(/\s+/u) : [];
  let matched = 0;
  for (const row of list.children) {
    row.hidden = !terms.every((term) => row.dataset.search.includes(term));
    if (!row.hidden) matched += 1;
  }
  list.scrollTop = 0;
  list.hidden = matched === 0;
  return matched;
}

function filterPickerOptions() {
  const matched = filterOptions(pickerOptions, pickerSearch.value);
  const empty = element("picker-empty");
  empty.hidden = matched > 0;
  empty.textContent = pickerSearch.value.trim() ? "没有匹配的项目。" : "当前账号没有可用的 Winndoo 项目。";
}

function updatePickerSelection() {
  const selected = new FormData(pickerForm).getAll("choice");
  element("picker-count").textContent = "已选 " + selected.length + " 个";
  pickerConfirm.disabled = pickerControls.disabled || !selected.length;
}

pickerSearch.addEventListener("input", filterPickerOptions);
pickerSearch.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.isComposing) event.preventDefault();
});
pickerOptions.addEventListener("change", updatePickerSelection);
pickerCancel.addEventListener("click", () => pickerDialog.close());
pickerDialog.addEventListener("cancel", (event) => {
  if (savingProjects) event.preventDefault();
});

pickerForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (pickerConfirm.disabled) return;
  const selected = new FormData(pickerForm).getAll("choice");
  savingProjects = true;
  pickerControls.disabled = true;
  pickerCancel.disabled = true;
  try {
    await operate(pickerConfirm, "picker-message", async () => {
      const updated = await api("favorites", { project_ids: selected });
      pickerDialog.close();
      showSettings(updated);
      message("favorites-message", "已加入常用项目。");
      element("favorite-add").focus();
    });
  } finally {
    savingProjects = false;
    pickerControls.disabled = false;
    pickerCancel.disabled = false;
    updatePickerSelection();
  }
});

api("settings")
  .then((data) => {
    showSettings(data, true);
    element("feishu-save").disabled = false;
    if (data.feishu.configured) {
      api("feishu-projects").then((catalog) => {
        if (catalog.needs_refresh) return refreshFeishuCatalog();
      }).catch((error) => console.warn("飞书项目名单更新失败。", error.message));
    }
  })
  .catch((error) => message("global-message", error.message, true));
