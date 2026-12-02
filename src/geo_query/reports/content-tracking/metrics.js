(function () {
  "use strict";

  const rule = "root-domain-title-levenshtein-v2-t80";
  const sourceStates = [
    "not_connected", "mapping_required", "reading", "unchanged", "complete", "partial", "failed", "no_records",
  ];
  const dayLength = 86400000;
  const dateOK = value => typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) &&
    Number.isFinite(Date.parse(value)) && new Date(value).toISOString().slice(0, 10) === value;
  const dayCount = (from, to) => (Date.parse(to) - Date.parse(from)) / dayLength + 1;
  const ratio = (numerator, denominator) => denominator ? 100 * numerator / denominator : null;
  const isText = value => typeof value === "string";

  function httpURL(value) {
    if (!isText(value) || !/^https?:\/\//i.test(value)) return false;
    const url = URL.canParse(value) ? new URL(value) : null;
    return !!url && !url.username && !url.password;
  }

  function check(condition, message) {
    if (!condition) throw new Error(message);
  }

  function rowKeys(rows, label) {
    check(Array.isArray(rows), label + "需使用列表。");
    const keys = rows.map(row => row?.key);
    check(keys.every(key => isText(key) && key) && new Set(keys).size === keys.length,
      label + "标识须非空且唯一。");
    return new Set(keys);
  }

  function validPeriod(from, to, coverage) {
    return dateOK(from) && dateOK(to) && from <= to && dayCount(from, to) <= 90 &&
      from >= coverage.from && to <= coverage.to;
  }

  function validate(data) {
    check(data?.schema_version === "1.0" && data.rule_version === rule, "数据版本或引用匹配口径与模板不符。");
    check(isText(data.project?.name) && data.project.name.trim() && isText(data.project.timezone) &&
      typeof data.project.demo === "boolean" && isText(data.generated_at), "项目名称、时区或生成时间缺失。");
    check(dateOK(data.coverage?.from) && dateOK(data.coverage?.to) &&
      validPeriod(data.period?.from, data.period?.to, data.coverage), "监测周期须在数据覆盖范围内，最多 90 天。");
    const quality = data.quality;
    check(["has_publications", "publication_complete", "matching_complete"].every(key => typeof quality?.[key] === "boolean") &&
      Array.isArray(quality.notes) && quality.notes.every(isText), "数据质量字段有误。");

    const sources = rowKeys(data.sources, "发布来源");
    for (const source of data.sources) {
      check(isText(source.name) && sourceStates.includes(source.status) &&
        (source.snapshot_at == null || isText(source.snapshot_at)), "发布来源名称、状态或读取时间有误。");
    }
    const platforms = rowKeys(data.platforms, "监测平台");
    for (const platform of data.platforms) {
      check(isText(platform.name) && typeof platform.adoption_observable === "boolean" &&
        typeof platform.collection_complete === "boolean", "监测平台名称、采纳或完整性状态有误。");
      if (platform.complete_dates !== undefined) {
        check(Array.isArray(platform.complete_dates) && platform.complete_dates.every(day =>
          dateOK(day) && day >= data.coverage.from && day <= data.coverage.to), "平台监测日期有误。");
      }
    }
    rowKeys(data.media_registry, "媒体");
    const hosts = new Set();
    for (const media of data.media_registry) {
      check(isText(media.name) && Array.isArray(media.hosts), "媒体字段有误。");
      for (const host of media.hosts) {
        check(isText(host) && host && host === host.toLowerCase() && !hosts.has(host), "媒体域名须为唯一小写主机名。");
        hosts.add(host);
      }
    }

    check(Array.isArray(data.assets) && (quality.has_publications || !data.assets.length), "发布资产字段有误。");
    const ids = new Set();
    const urls = new Set();
    const tasks = new Map();
    for (const asset of data.assets) {
      check(isText(asset?.id) && asset.id && !ids.has(asset.id), "发布资产编号须非空且唯一。");
      check(httpURL(asset.url) && !urls.has(asset.url), "发布链接无效或重复。");
      ids.add(asset.id);
      urls.add(asset.url);
      check(isText(asset.title) && (asset.published_on === null || dateOK(asset.published_on)), "发布标题或日期字段有误。");
      check(Array.isArray(asset.issues) && asset.issues.every(isText), "发布资产的核验备注有误。");
      check(Array.isArray(asset.records) && asset.records.length &&
        asset.records.every(record => sources.has(record?.source_key)), "发布资产缺少有效的登记信息。");
      check(Array.isArray(asset.hits), "引用明细须使用列表。");
      for (const hit of asset.hits) {
        check(isText(hit?.task_id) && hit.task_id && platforms.has(hit.platform) && isText(hit.prompt),
          "引用明细缺少有效的任务、平台或问题。");
        check(dateOK(hit.date) && asset.published_on && hit.date >= asset.published_on &&
          hit.date >= data.coverage.from && hit.date <= data.coverage.to, "引用或发布日期超出统计范围。");
        check(httpURL(hit.source_url) && isText(hit.source_title) && typeof hit.ambiguous === "boolean" &&
          [null, true, false].includes(hit.is_adopted) && Number.isFinite(hit.similarity) &&
          hit.similarity >= 0.8 && hit.similarity <= 1, "引用来源、匹配或采纳字段有误。");
        const identity = JSON.stringify([hit.platform, hit.date, hit.prompt.trim()]);
        check(!tasks.has(hit.task_id) || tasks.get(hit.task_id) === identity, "同一任务的平台、日期和问题须保持一致。");
        tasks.set(hit.task_id, identity);
      }
    }
  }

  function prepare(data) {
    validate(data);
    const {has_publications, publication_complete, matching_complete, notes} = data.quality;
    const readFeishu = data.type === "content-tracking-report" && has_publications && data.quality.invalid_records > 0
      ? data.sources.find(source => source.key === "feishu" && source.status === "partial" &&
        source.snapshot_at && !source.using_previous)
      : undefined;
    return {
      ...data,
      quality: {
        has_publications, publication_complete: publication_complete || Boolean(readFeishu), matching_complete, notes,
      },
      sources: data.sources.map(source => source === readFeishu
        ? {...source, status: data.assets.length ? "complete" : "no_records"}
        : source),
      media_registry: data.media_registry.map(({key, name, hosts}) => ({key, name, hosts})),
      assets: data.assets.map(({id, url, title, published_on, published_at, media_name, issues, records, hits}) => ({
        id, url, title, published_on, published_at, media_name,
        issues: issues.filter(issue => issue !== "链接核验状态不一致"),
        records, hits,
      })),
    };
  }

  function summarize(assets, platform = "") {
    const totals = {
      published: 0, detected: 0, pending: 0,
      firstSeen: null, lastSeen: null,
    };
    const questions = new Set();
    const tasks = new Set();
    const usedPlatforms = new Set();
    for (const asset of assets) {
      if (asset.published_on) totals.published++;
      const hits = platform ? asset.hits.filter(hit => hit.platform === platform) : asset.hits;
      if (asset.issues.length || hits.some(hit => hit.ambiguous || hit.same_day_order_pending)) totals.pending++;
      if (!hits.length) continue;
      totals.detected++;
      for (const hit of hits) {
        const prompt = hit.prompt.trim();
        if (prompt) questions.add(prompt);
        tasks.add(hit.task_id);
        usedPlatforms.add(hit.platform);
        if (!totals.firstSeen || hit.date < totals.firstSeen) totals.firstSeen = hit.date;
        if (!totals.lastSeen || hit.date > totals.lastSeen) totals.lastSeen = hit.date;
      }
    }
    return {
      ...totals,
      questions: [...questions],
      answers: tasks.size,
      platforms: [...usedPlatforms],
      recallRate: ratio(totals.detected, totals.published),
    };
  }

  function collectionComplete(platforms, from, to) {
    return platforms.length > 0 && platforms.every(platform => {
      if (!Array.isArray(platform.complete_dates)) return platform.collection_complete;
      const days = new Set(platform.complete_dates.filter(day => day >= from && day <= to));
      return days.size === dayCount(from, to);
    });
  }

  function build(data, filters = {}) {
    const from = filters.from ?? data.period.from;
    const to = filters.to ?? data.period.to;
    check(validPeriod(from, to, data.coverage), "请选择数据覆盖范围内的监测周期，最多 90 天。");
    const mediaByHost = new Map();
    for (const medium of data.media_registry) {
      for (const host of medium.hosts) mediaByHost.set(host, medium);
    }
    const grouped = new Map();
    const assets = [];
    for (const asset of data.assets) {
      if (asset.published_on && asset.published_on > to) continue;
      const domain = new URL(asset.url).hostname.toLowerCase().replace(/\.$/, "");
      const medium = mediaByHost.get(domain) ?? {key: domain, name: asset.media_name || domain};
      const scoped = {...asset, medium, hits: asset.hits.filter(hit => hit.date >= from && hit.date <= to)};
      assets.push(scoped);
      if (!grouped.has(medium.key)) grouped.set(medium.key, []);
      grouped.get(medium.key).push(scoped);
    }
    const media = [...grouped.values()].map(rows => ({...rows[0].medium, ...summarize(rows)}))
      .sort((a, b) => b.detected - a.detected || a.key.localeCompare(b.key, "en"));
    const selected = assets.filter(asset => !filters.media || asset.medium.key === filters.media);
    const monitoringComplete = collectionComplete(data.platforms, from, to);
    const rows = selected.map(asset => {
      const totals = summarize([asset]);
      const state = totals.detected ? "detected" : "undetected";
      return {...asset, ...totals, state};
    }).filter(asset =>
      (!filters.detection || asset.state === filters.detection) &&
      (!filters.search || [asset.title, asset.url, asset.medium.name].join(" ").toLowerCase().includes(filters.search)),
    ).sort((a, b) => (b.published_on || "").localeCompare(a.published_on || "") ||
      (b.published_at || "").localeCompare(a.published_at || "") || a.id.localeCompare(b.id));
    return {
      from, to, rows, media, monitoringComplete,
      summary: summarize(selected),
      platforms: data.platforms.map(platform => ({...platform, ...summarize(selected, platform.key)})),
    };
  }

  const metrics = {validate, prepare, build, httpURL};
  if (typeof module === "object" && module.exports) module.exports = metrics;
  else window.ContentReport = metrics;
})();
