from collections import defaultdict
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import partial
from unicodedata import category, normalize
from urllib.parse import urlsplit

from rapidfuzz.distance.Levenshtein import normalized_similarity
from tldextract import TLDExtract

from .errors import GeoError
from .feishu import CHINA_TIME, article_link, publication_timestamp
from .winndoo import Winndoo


REPORT_KIND = "content-tracking-report"
DEFAULT_DAYS = 30
INITIAL_DAYS = 7
MAX_DAYS = 90
RULE_VERSION = "root-domain-title-levenshtein-v2-t80"
TITLE_THRESHOLD = 0.8
FETCH_WORKERS = 8
REGISTERED_DOMAIN = TLDExtract(
    cache_dir=None, suffix_list_urls=(), include_psl_private_domains=False
)


@dataclass
class MonitoringDay:
    platform: str
    day: date
    tasks: list[dict]
    complete: bool


@dataclass
class MonitoringWindow:
    start: date
    end: date
    coverage_start: date
    platforms: list[dict]
    days: list[MonitoringDay]


def monitoring_dates(start: date, end: date) -> Iterator[date]:
    for offset in range((end - start).days + 1):
        yield start + timedelta(days=offset)


def collect_monitoring(
    token: str,
    platforms: list[dict],
    created_on: date | None,
    start: date | None,
    end: date | None,
    matches_prompt: Callable[[dict], bool],
) -> MonitoringWindow:
    today = datetime.now(CHINA_TIME).date()
    with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as executor:
        def fetch(first: date, last: date) -> list[MonitoringDay]:
            read_platform = partial(read_monitoring_days, token, first, last, matches_prompt)
            return [day for group in executor.map(read_platform, platforms) for day in group]

        if start is not None and end is not None:
            coverage_start = start
            days = fetch(start, end)
        else:
            if created_on is None:
                raise GeoError("invalid_response", "Winndoo 项目缺少可读取的创建日期。")
            end = today
            search_end = today
            days = []
            while platforms and search_end >= created_on:
                search_start = max(created_on, search_end - timedelta(days=DEFAULT_DAYS - 1))
                batch = fetch(search_start, search_end)
                last_observed = max((item.day for item in batch if item.tasks), default=None)
                if last_observed is not None:
                    end = last_observed
                    days = batch
                    break
                search_end = search_start - timedelta(days=1)
            coverage_start = end - timedelta(days=DEFAULT_DAYS - 1)
            start = end - timedelta(days=INITIAL_DAYS - 1)
            if days:
                first_fetched = min(item.day for item in days)
                days.extend(fetch(max(created_on, coverage_start), first_fetched - timedelta(days=1)))
            days = [item for item in days if coverage_start <= item.day <= end]

    return MonitoringWindow(start, end, coverage_start, platforms, days)


def collect_citations(token: str, monitoring: MonitoringWindow) -> list[tuple[str, date, dict, list[dict]]]:
    tasks = [(item.platform, item.day, task) for item in monitoring.days for task in item.tasks]
    worker_count = min(len(tasks), FETCH_WORKERS)
    if not worker_count:
        return []
    batches = [tasks[index::worker_count] for index in range(worker_count)]
    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        return [
            item
            for batch in executor.map(partial(read_citations, token), batches)
            for item in batch
        ]


def read_monitoring_days(
    token: str, start: date, end: date, matches_prompt: Callable[[dict], bool], platform: dict
) -> list[MonitoringDay]:
    key = str(platform["project_id"])
    days = []
    with Winndoo() as api:
        for day in monitoring_dates(start, end):
            rows = [
                task
                for task in api.tasks(token, key, day.isoformat())
                if task.get("model") == platform["model_key"] and matches_prompt(task)
            ]
            latest_hour = max(
                (int(task["hours"]) for task in rows if task.get("status") == 2),
                default=None,
            )
            latest_round = [task for task in rows if int(task["hours"]) == latest_hour]
            completed = {
                str(task["task_id"]): task for task in latest_round if task.get("status") == 2
            }
            round_prompts = {task.get("prompt_name") for task in latest_round}
            expected_prompts = {task.get("prompt_name") for task in rows}
            complete = bool(latest_round) and (
                all(task.get("status") == 2 for task in latest_round)
                and round_prompts == expected_prompts
            )
            days.append(MonitoringDay(key, day, list(completed.values()), complete))
    return days


def read_citations(token: str, batch: list[tuple[str, date, dict]]) -> list[tuple[str, date, dict, list[dict]]]:
    with Winndoo() as api:
        return [
            (key, day, task, api.sources(token, str(task["task_id"])))
            for key, day, task in batch
        ]


def tracking_report(
    project: dict, publications: dict, monitoring: MonitoringWindow,
    citations: list[tuple[str, date, dict, list[dict]]],
) -> dict:
    assets = publication_assets(publications["records"])
    observed = match_citations(project["id"], assets, citations)
    complete_days = defaultdict(list)
    for item in monitoring.days:
        if item.complete:
            complete_days[item.platform].append(item.day.isoformat())
    coverage_count = (monitoring.end - monitoring.coverage_start).days + 1
    platforms = []
    for platform in monitoring.platforms:
        key = str(platform["project_id"])
        dates = sorted(complete_days[key])
        platforms.append({
            "key": key,
            "name": platform["model_name"],
            "adoption_observable": key in observed,
            "collection_complete": len(dates) == coverage_count,
            "complete_dates": dates,
        })
    unknown_dates = sum(asset["published_on"] is None for asset in assets)
    notes = []
    if unknown_dates:
        notes.append(f"{unknown_dates} 篇内容的发布日期待核验，已保留在明细中。")
    if not citations:
        notes.append("查询范围内暂无已完成的监测任务，引用状态待核验。")
    monitoring_complete = bool(platforms) and all(platform["collection_complete"] for platform in platforms)
    return {
        "schema_version": "1.0",
        "rule_version": RULE_VERSION,
        "project": {
            **project,
            "organization": publications["project"],
            "timezone": CHINA_TIME.key,
            "demo": False,
        },
        "period": {"from": monitoring.start.isoformat(), "to": monitoring.end.isoformat()},
        "coverage": {"from": monitoring.coverage_start.isoformat(), "to": monitoring.end.isoformat()},
        "quality": {
            "has_publications": True,
            "publication_complete": True,
            "matching_complete": True,
            "notes": notes,
        },
        "sources": [
            {
                "key": "feishu",
                "name": "飞书发布表",
                "url": publications["url"],
                "status": "complete" if assets else "no_records",
                "snapshot_at": publications["snapshot_at"],
            },
            {
                "key": "winndoo",
                "name": "Winndoo 监测记录",
                "status": "complete" if monitoring_complete else "partial" if citations else "no_records",
                "snapshot_at": datetime.now(CHINA_TIME).isoformat(timespec="seconds"),
            },
        ],
        "platforms": platforms,
        "media_registry": media_registry(assets),
        "assets": assets,
    }


def publication_assets(records: list[dict]) -> list[dict]:
    records_by_url = defaultdict(list)
    for record in records:
        records_by_url[record["link"]].append(record)
    assets = []
    for url, rows in records_by_url.items():
        dates = {row["published_at"] for row in rows if row["published_at"]}
        dates_known = len(dates) == 1
        published_on = next(iter(dates)) if dates_known else None
        times = {row["published_time"] for row in rows if row["published_time"]}
        titles = sorted({row.get("title", "") for row in rows} - {""})
        issues = [] if dates_known else ["publication_date_pending"]
        if len(dates) > 1:
            issues.append("发布清单中的日期不一致")
        if not titles:
            issues.append("标题待核验")
        elif len({normalize_title(title) for title in titles}) > 1:
            issues.append("duplicate_title")
        media_names = {row.get("media", "") for row in rows} - {""}
        assets.append({
            "id": min(row["id"] for row in rows),
            "url": url,
            "title": titles[0] if titles else "",
            "published_on": published_on,
            "published_at": next(iter(times)) if dates_known and len(times) == 1 else None,
            "media_name": next(iter(media_names)) if len(media_names) == 1 else "",
            "issues": issues,
            "records": [
                {"source_key": "feishu", "record_id": row["id"], "alias": row["original_alias"]}
                for row in rows
            ],
            "hits": [],
        })
    return assets


def normalize_title(title: str) -> str:
    text = normalize("NFKC", title).lower()
    return "".join(char for char in text if not char.isspace() and category(char)[0] not in "PZC")


def hostname(url: str) -> str:
    return (urlsplit(url).hostname or "").rstrip(".").encode("idna").decode("ascii").lower()


def match_citations(
    project_id: str, assets: list[dict], citations: list[tuple[str, date, dict, list[dict]]]
) -> set[str]:
    candidates = defaultdict(list)
    for asset in assets:
        title = normalize_title(asset["title"])
        domain = REGISTERED_DOMAIN(hostname(asset["url"])).top_domain_under_public_suffix
        if asset["published_on"] and title and domain and "duplicate_title" not in asset["issues"]:
            published_time = publication_timestamp(asset["published_at"])
            candidates[domain].append((asset, title, published_time))

    observed = set()
    for key, day, task, sources in citations:
        task_date = day.isoformat()
        answered_at = publication_timestamp(task.get("answered_at"))
        task_key = f'{project_id}:{key}:{task_date}:{task["hours"]}:{task["task_id"]}'
        for source in sources:
            adoption = source.get("is_adopted")
            adopted = bool(adoption) if type(adoption) in (int, bool) and adoption in (0, 1) else None
            if adopted is not None:
                observed.add(key)
            url = article_link(source.get("url"))
            title = source.get("title")
            if not url or not isinstance(title, str):
                continue
            normalized = normalize_title(title)
            if not normalized:
                continue
            domain = REGISTERED_DOMAIN(hostname(url)).top_domain_under_public_suffix
            matches = []
            for asset, published_title, published_time in candidates.get(domain, ()):
                if asset["published_on"] > task_date:
                    continue
                same_day = asset["published_on"] == task_date
                if same_day and answered_at and published_time and answered_at < published_time:
                    continue
                score = normalized_similarity(normalized, published_title, score_cutoff=TITLE_THRESHOLD)
                if score >= TITLE_THRESHOLD:
                    matches.append((asset, score, same_day and not (answered_at and published_time)))
            for asset, score, order_pending in matches:
                source_hit = {
                    "task_id": task_key,
                    "platform": key,
                    "date": task_date,
                    "prompt": task.get("prompt_name") or "",
                    "is_adopted": adopted,
                    "source_url": url,
                    "source_title": title,
                    "similarity": score,
                    "ambiguous": len(matches) > 1,
                    "same_day_order_pending": order_pending,
                }
                asset["hits"].append(source_hit)
    return observed


def media_registry(assets: list[dict]) -> list[dict]:
    by_host = defaultdict(list)
    for asset in assets:
        by_host[hostname(asset["url"])].append(asset)
    by_medium = defaultdict(list)
    for host, members in by_host.items():
        names = {asset["media_name"] for asset in members} - {""}
        name = next(iter(names)) if len(names) == 1 else host
        domain = REGISTERED_DOMAIN(host).top_domain_under_public_suffix
        by_medium[domain or host, name].append(host)
    registry = []
    for (_, name), group in by_medium.items():
        hosts = sorted(group, key=lambda host: (host.count("."), host))
        registry.append({
            "key": hosts[0],
            "name": name,
            "hosts": hosts,
        })
    return sorted(registry, key=lambda medium: medium["key"])
