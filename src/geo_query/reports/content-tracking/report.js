(function () {
  "use strict";

  const $ = id => document.getElementById(id);
  const entities = {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"};
  const html = value => String(value ?? "").replace(/[&<>"']/g, char => entities[char]);
  const number = new Intl.NumberFormat("zh-CN", {maximumFractionDigits: 2});
  const fmt = value => value == null ? "—" : number.format(value);
  const percent = value => value == null ? "—" : fmt(value) + "%";
  const shown = value => data.quality.has_publications ? value : null;
  const statusLabels = {
    complete: "已同步", unchanged: "无变化", partial: "待复核", failed: "读取失败",
    mapping_required: "待确认项目", no_records: "无记录", not_connected: "待接入", reading: "读取中",
  };
  const issueLabels = {publication_date_pending: "发布日期待核验", duplicate_title: "发布标题不一致"};
  const adoptionLabels = {"true": "已采纳", "false": "未采纳", "null": "未知"};
  const filterIds = ["media-filter", "detection", "search"];
  const reportName = "GEO发布分析报告";
  let data, view, filters = {}, lastFocus;

  function link(url, text, className = "") {
    const content = html(text);
    if (!ContentReport.httpURL(url)) return content;
    return `<a class="${className}" href="${html(url)}" target="_blank" rel="noopener noreferrer">${content}</a>`;
  }

  const badge = (text, style = "") => `<span class="status ${style}">${html(text)}</span>`;
  const emptyRow = (columns, message) => `<tr><td colspan="${columns}" class="empty">${message}</td></tr>`;
  const periodStart = (end, days) => new Date(Date.parse(end) - (days - 1) * 86400000).toISOString().slice(0, 10);

  function tags(keys) {
    const list = data.platforms.flatMap((platform, index) => keys.includes(platform.key)
      ? [`<span class="tag c${index % 5}">${html(platform.name)}</span>`]
      : []);
    return `<div class="tags">${list.join("")}</div>`;
  }

  function showError(message) {
    $("error").textContent = message;
    $("error").hidden = !message;
  }

  function renderHeader() {
    const project = data.project;
    document.title = project.name + " · " + reportName;
    $("project-name").textContent = project.name;
    $("project-organization").textContent = project.organization || "";
    $("project-organization").hidden = !project.organization;
    $("project-description").textContent = project.description || "";
    $("project-description").hidden = !project.description;
    $("demo-badge").hidden = !project.demo;
    $("generated-at").textContent = "报告生成时间 " + data.generated_at.replace("T", " ");
    $("period-label").textContent = view.from + " 至 " + view.to;
    $("coverage-note").textContent = `监测查询范围 ${data.coverage.from} 至 ${data.coverage.to} · ${project.timezone}`;
    $("footer-name").textContent = project.name + " · " + reportName;
    for (const key of ["from", "to"]) {
      $(key).value = view[key];
      $(key).min = data.coverage.from;
      $(key).max = data.coverage.to;
    }
    for (const button of document.querySelectorAll("[data-days]")) {
      const from = periodStart(data.coverage.to, Number(button.dataset.days));
      button.disabled = from < data.coverage.from;
      button.title = button.disabled ? "当前报告的数据覆盖范围短于此周期" : "";
      button.setAttribute("aria-pressed", String(view.from === from && view.to === data.coverage.to));
    }
  }

  function renderQuality() {
    const quality = data.quality;
    const notices = [...quality.notes];
    if (!quality.has_publications) notices.push("发布表尚未接入，发布和引用数量暂无法计算。");
    if (!view.monitoringComplete) notices.push("部分平台或日期的监测数据不完整。报告呈现已记录的引用结果。");
    if (!quality.matching_complete) notices.push("引用匹配尚待完成。");
    if (view.summary.pending) notices.push(`${view.summary.pending} 篇内容有待核验字段或匹配证据，详见逐篇明细。`);
    $("notices").innerHTML = notices.map(note => `<div class="notice">${html(note)}</div>`).join("");
    $("sources").innerHTML = data.sources.map(source => `<span>
      ${link(source.url, source.name)}
      ${badge(statusLabels[source.status], ["complete", "unchanged", "no_records"].includes(source.status) ? "ready" : "pending")}
      <small>${html(source.snapshot_at ? "读取于 " + source.snapshot_at.replace("T", " ") : "")}
      ${source.using_previous ? " · 沿用上次有效数据" : ""}</small>
    </span>`).join("");
  }

  function stage(title, value, details = "") {
    return `<div class="stage"><h3>${title}</h3><div class="value"><strong>${fmt(shown(value))}</strong><span>篇</span></div>${details}</div>`;
  }

  function renderOverview() {
    const summary = view.summary;
    const separator = '<span class="arrow" aria-hidden="true">→</span>';
    $("summary").innerHTML = [
      stage("发布资产", summary.published),
      stage("引用资产", summary.detected, `<p><strong>${percent(shown(summary.recallRate))}</strong> 引用率</p>`),
    ].join(separator);
  }

  function renderMedia() {
    $("media-count").textContent = view.media.length + " 个媒体";
    $("media-body").innerHTML = view.media.map((media, index) => `<tr>
      <td>${index + 1}</td><td>${html(media.key)}</td><td>${html(media.name)}</td>
      <td>${fmt(media.published)}</td><td>${fmt(media.detected)}</td><td>${percent(media.recallRate)}</td>
      <td>${media.platforms.length ? tags(media.platforms) : "—"}</td>
      <td>${html(media.firstSeen || "—")}</td><td>${html(media.lastSeen || "—")}</td>
    </tr>`).join("") || emptyRow(9, "截至所选结束日暂无媒体记录。");
  }

  function renderPlatforms() {
    $("platform-body").innerHTML = view.platforms.map(platform => `<tr>
      <td><strong>${html(platform.name)}</strong></td><td>${fmt(shown(platform.published))}</td>
      <td>${fmt(shown(platform.detected))}</td><td>${percent(shown(platform.recallRate))}</td>
    </tr>`).join("") || emptyRow(4, "暂无监测平台。");
  }

  function renderLedger() {
    $("media-filter").innerHTML = '<option value="">全部媒体</option>' + view.media.map(media =>
      `<option value="${html(media.key)}">${html(media.name)}</option>`,
    ).join("");
    $("media-filter").value = filters.media || "";
    $("ledger-count").textContent = view.rows.length + " 篇";
    $("ledger-body").innerHTML = view.rows.map(asset => {
      const queryTags = asset.questions.map(question => `<span class="tag">${html(question)}</span>`).join("");
      const detail = `<button type="button" class="query-button" data-asset="${html(asset.id)}"
        aria-haspopup="dialog" aria-label="查看引用问题和来源">${queryTags || "查看引用来源"}</button>`;
      const issues = asset.issues.map(issue => html(issueLabels[issue] ?? issue));
      if (asset.hits.some(hit => hit.ambiguous)) issues.push("同一来源匹配多篇内容");
      if (asset.hits.some(hit => hit.same_day_order_pending)) issues.push("同日先后待核验");
      return `<tr data-asset-row="${html(asset.id)}">
        <td>${link(asset.url, asset.title || "标题待核验", "title")}
          <small>${html(asset.medium.name)}</small>
          ${issues.length ? `<small>${issues.join(" · ")}</small>` : ""}
        </td>
        <td>${html(asset.published_at || asset.published_on || "日期待核验")}</td>
        <td>${asset.detected ? fmt(asset.questions.length) + " / " + fmt(asset.answers) : "—"}</td>
        <td>${asset.detected ? detail : "—"}</td><td>${asset.detected ? tags(asset.platforms) : "—"}</td>
        <td>${html(asset.firstSeen || "—")}</td><td>${html(asset.lastSeen || "—")}</td>
      </tr>`;
    }).join("") || emptyRow(7, "当前周期或筛选范围内暂无发布记录。");
  }

  function apply(nextFilters) {
    let next = ContentReport.build(data, nextFilters);
    if (nextFilters.media && !next.media.some(media => media.key === nextFilters.media)) {
      nextFilters = {...nextFilters, media: ""};
      next = ContentReport.build(data, nextFilters);
    }
    filters = nextFilters;
    view = next;
    renderHeader();
    renderQuality();
    renderOverview();
    renderMedia();
    renderPlatforms();
    renderLedger();
    showError("");
  }

  function load(next) {
    data = ContentReport.prepare(next);
    $("ledger-form").reset();
    apply({});
  }

  function openDialog(title, content, trigger) {
    lastFocus = trigger;
    $("detail-heading").textContent = title;
    $("detail-body").innerHTML = content;
    $("detail-dialog").showModal();
  }

  document.addEventListener("click", event => {
    const button = event.target.closest("button");
    if (!button) return;
    if (button.dataset.help) {
      openDialog("指标口径", `<p>${html(button.dataset.help)}</p>`, button);
    }
    if (button.dataset.asset && view) {
      const asset = view.rows.find(row => row.id === button.dataset.asset);
      const questions = asset.questions.map(question => `<p>${html(question)}</p>`).join("");
      const evidence = asset.hits.map(hit => `<article class="evidence">
        <p>${html(data.platforms.find(platform => platform.key === hit.platform).name)} · ${html(hit.date)} · 任务 ${html(hit.task_id)}</p>
        <p>${html(hit.prompt)}</p>
        <p>${link(hit.source_url, hit.source_title)}</p>
        <p class="muted">标题相似度 ${percent(hit.similarity * 100)} · 采纳 ${adoptionLabels[String(hit.is_adopted)]}
          ${hit.ambiguous ? " · 多篇内容匹配" : ""}${hit.same_day_order_pending ? " · 同日先后待核验" : ""}</p>
      </article>`).join("");
      openDialog("引用问题详情", `<h3>${html(asset.title)}</h3>
        <p class="muted">${fmt(asset.questions.length)} 个问题 · ${fmt(asset.answers)} 个回答</p>
        <div class="query-list">${questions}</div><h3>引用来源</h3>${evidence}`, button);
    }
    if (button.dataset.days && data) {
      const to = data.coverage.to;
      apply({...filters, from: periodStart(to, Number(button.dataset.days)), to});
    }
  });

  $("close-dialog").addEventListener("click", () => $("detail-dialog").close());
  $("detail-dialog").addEventListener("close", () => lastFocus?.focus());
  $("period-form").addEventListener("submit", event => {
    event.preventDefault();
    try {
      apply({...filters, from: $("from").value, to: $("to").value});
    } catch (error) {
      showError(error.message);
    }
  });
  $("ledger-form").addEventListener("submit", event => {
    event.preventDefault();
    const [media, detection, search] = filterIds.map(id => $(id).value);
    apply({...filters, media, detection, search: search.trim().toLowerCase()});
  });
  $("clear-filters").addEventListener("click", () => {
    $("ledger-form").reset();
    apply({from: view.from, to: view.to});
  });
  $("print-report").addEventListener("click", () => window.print());
  $("download-data").addEventListener("click", () => {
    const file = new Blob([JSON.stringify(data, null, 2)], {type: "application/json"});
    const url = URL.createObjectURL(file);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "content-tracking-report-data.json";
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  $("import-button").addEventListener("click", () => $("import-data").click());
  $("import-data").addEventListener("change", async event => {
    const file = event.target.files[0];
    if (!file) return;
    try {
      load(JSON.parse(await file.text()));
    } catch (error) {
      showError("导入失败，" + error.message);
    }
    event.target.value = "";
  });

  try {
    load(window.REPORT_DATA);
  } catch (error) {
    showError(error.message);
    throw error;
  }
})();
