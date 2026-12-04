import json
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from hashlib import sha256
from typing import TypeVar

from filelock import FileLock, Timeout

from .content_tracking import MAX_DAYS, collect_citations, collect_monitoring, tracking_report
from .errors import GeoError, ProviderError
from .feishu import (
    CHINA_TIME,
    DEFAULT_PUBLICATION_APP_ID,
    DEFAULT_PUBLICATION_URL,
    REQUIRED_FIELDS,
    Feishu,
    article_link,
    field_text,
    publication_fields,
    publication_timestamp,
    published_date,
    text_value,
)
from .http import require_list, require_object
from .state import Settings, feishu_target_key, read_json, write_json
from .winndoo import Winndoo


T = TypeVar("T")
WINNDOO_TOKEN_SECONDS = 86400


class QueryService:
    def __init__(self, settings: Settings):
        self.settings = settings

    def status(self) -> dict:
        data = self.settings.read()
        winndoo = data.get("winndoo") or {}
        feishu, user_default = self._feishu_config(data)
        mappings = feishu_mappings(data, feishu)
        return {
            "workspace": str(self.settings.workspace),
            "ready": bool(winndoo),
            "winndoo": {"email": winndoo.get("email", ""), "configured": bool(winndoo)},
            "feishu": {
                "configured": bool(feishu),
                "uses_local_defaults": user_default,
            },
            "projects": mappings,
            "favorites": [
                {"id": project_id, "name": name, "feishu_name": mappings.get(project_id, "")}
                for project_id, name in data["favorites"].items()
            ],
        }

    def _feishu_config(self, data: dict, *, required: bool = False) -> tuple[dict, bool]:
        if data.get("feishu"):
            return data["feishu"], False
        defaults = self.settings.read_feishu_defaults()
        if defaults:
            return defaults, True
        if required:
            raise GeoError("feishu_required", "请在本机配置页的「飞书发布表」保存连接。")
        return {}, False

    def save_current_feishu_as_default(self) -> None:
        existing = self.settings.read().get("feishu")
        if not existing:
            if self.settings.read_feishu_defaults():
                return
            raise GeoError("feishu_required", "请先在本机配置页保存飞书连接。")
        self.settings.save_feishu_defaults(existing)

        def use_defaults(data: dict) -> None:
            if data.get("feishu") == existing:
                data["feishu"] = None

        self.settings.update(use_defaults)

    def save_winndoo(self, values: dict) -> dict:
        email = required_text(values.get("email"), "Winndoo 登录邮箱")
        old = self.settings.read().get("winndoo") or {}
        password = entered_secret(
            values.get("password"), self.settings, old,
            old.get("email") == email, "password", "Winndoo 密码"
        )
        with Winndoo() as api:
            token = api.login(email, password)
            projects = project_options(api.projects(token))
        saved = {
            "email": email,
            "password": self.settings.protect(password),
            "token": self.settings.protect(token),
            "expires_at": int(time.time()) + WINNDOO_TOKEN_SECONDS,
        }
        self.settings.update(lambda data: data.update(winndoo=saved))
        return {"projects": projects, "settings": self.status()}

    def winndoo_request(self, action: Callable[[Winndoo, str], T]) -> T:
        config = self.settings.read().get("winndoo")
        if not config:
            raise GeoError("config_required", "请在本机配置页保存 Winndoo 登录信息。")
        with Winndoo() as api:
            if config.get("token") and config.get("expires_at", 0) > time.time() + 30:
                token = self.settings.unprotect(config["token"])
            else:
                token = self._refresh_winndoo(api, config)
            try:
                return action(api, token)
            except ProviderError as exc:
                if exc.http_status != 401:
                    raise
            return action(api, self._refresh_winndoo(api, config))

    def _refresh_winndoo(self, api: Winndoo, config: dict) -> str:
        token = api.login(config["email"], self.settings.unprotect(config["password"]))
        protected = self.settings.protect(token)
        expires = int(time.time()) + WINNDOO_TOKEN_SECONDS

        def save(data: dict) -> None:
            current = data.get("winndoo") or {}
            if current.get("password") == config["password"] and current.get("email") == config["email"]:
                current.update(token=protected, expires_at=expires)

        self.settings.update(save)
        return token

    def projects(self) -> list[dict]:
        return self.winndoo_request(lambda api, token: project_options(api.projects(token)))

    def add_favorites(self, values: dict) -> dict:
        project_ids = values.get("project_ids")
        if not isinstance(project_ids, list) or not project_ids or any(
            not isinstance(project_id, str) or not project_id for project_id in project_ids
        ):
            raise GeoError("invalid_projects", "请选择要加入的 Winndoo 项目。")

        account = (self.settings.read().get("winndoo") or {}).get("email")
        available = {project["id"]: project["name"] for project in self.projects()}
        if any(project_id not in available for project_id in project_ids):
            raise GeoError("project_not_found", "有项目已无法访问，请重新打开添加窗口。")

        def save(data: dict) -> None:
            if (data.get("winndoo") or {}).get("email") != account:
                raise GeoError("settings_changed", "Winndoo 账号已变化，请重新打开添加窗口。")
            data["favorites"].update({project_id: available[project_id] for project_id in project_ids})

        self.settings.update(save)
        return self.status()

    def remove_favorite(self, values: dict) -> dict:
        project_id = required_text(values.get("project_id"), "Winndoo 项目编号")

        def remove(data: dict) -> None:
            data["favorites"].pop(project_id, None)

        self.settings.update(remove)
        return self.status()

    def save_feishu(self, values: dict) -> dict:
        previous, user_default = self._feishu_config(self.settings.read())
        connection = self._feishu_values(values, previous, user_default)
        with Feishu() as api:
            token = api.login(connection["app_id"], connection["secret"])
            base, table = resolve_target(api, token, connection["url"], previous)
            same_table = (base, table) == (previous.get("base"), previous.get("table_id"))
            preferred = previous["fields"] if same_table else {}
            fields = publication_fields(api.fields(token, base, table), preferred)
            next(api.records(token, base, table, list(fields.values())), None)

        saved = {
            "url": connection["url"],
            "app_id": self.settings.protect(connection["app_id"]),
            "app_secret": self.settings.protect(connection["secret"]),
            "base": base,
            "table_id": table,
            "fields": fields,
        }

        def save(data: dict) -> None:
            if self._feishu_config(data) != (previous, user_default):
                raise GeoError("settings_changed", "飞书连接已被修改，请重新填写并保存。")
            data["projects"] = feishu_mappings(data, saved)
            data["mapping_target"] = feishu_target_key(saved)
            data["feishu"] = saved

        self.settings.update(save)
        return self.status()

    def _feishu_values(self, values: dict, old: dict, user_default: bool) -> dict:
        entered_url = values.get("url", "")
        entered_id = values.get("app_id", "")
        entered_password = values.get("app_secret")
        if not isinstance(entered_url, str):
            raise GeoError("required_input", "请填写飞书发布表链接。")
        if not isinstance(entered_id, str):
            raise GeoError("required_input", "请填写飞书 App ID。")
        if entered_password is not None and not isinstance(entered_password, str):
            raise GeoError("required_input", "请填写飞书 App Secret。")
        url = entered_url.strip() or old.get("url", DEFAULT_PUBLICATION_URL)
        app_id = entered_id.strip()
        if app_id and isinstance(entered_password, str) and entered_password:
            secret = entered_password
        else:
            saved_id = self.settings.unprotect(old["app_id"], user_default=user_default) if old else ""
            app_id = app_id or saved_id or DEFAULT_PUBLICATION_APP_ID
            secret = entered_secret(
                entered_password, self.settings, old, saved_id == app_id, "app_secret",
                "飞书 App Secret", user_default=user_default
            )
        return {"url": url, "app_id": app_id, "secret": secret}

    def _feishu_token(self, api: Feishu, config: dict, user_default: bool) -> str:
        return api.login(
            self.settings.unprotect(config["app_id"], user_default=user_default),
            self.settings.unprotect(config["app_secret"], user_default=user_default),
        )

    def feishu_project_catalog(self) -> dict:
        config, _ = self._feishu_config(self.settings.read(), required=True)
        scope = feishu_catalog_scope(config)
        return feishu_catalog_view(scope, self._read_feishu_catalog(scope))

    def refresh_feishu_project_catalog(self) -> dict:
        path = self.settings.feishu_projects_file
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = FileLock(str(path.with_suffix(".lock")), timeout=60)
        try:
            with lock:
                connection = self._feishu_config(self.settings.read(), required=True)
                scope = feishu_catalog_scope(connection[0])
                catalog = self._read_feishu_catalog(scope)
                day = datetime.now(CHINA_TIME).date().isoformat()
                if catalog is None or catalog["day"] != day:
                    names = sorted(self._feishu_project_names(*connection))
                    if self._feishu_config(self.settings.read()) != connection:
                        raise GeoError("settings_changed", "飞书连接已更新，请重新打开项目选择框。")
                    catalog = {"scope": scope, "day": day, "names": names}
                    write_json(path, catalog)
                return feishu_catalog_view(scope, catalog)
        except Timeout as exc:
            raise GeoError("feishu_projects_busy", "飞书项目名单正在更新，请稍后再试。") from exc

    def _read_feishu_catalog(self, scope: str) -> dict | None:
        catalog = read_json(self.settings.feishu_projects_file)
        if catalog is None or catalog.get("scope") != scope:
            return None
        names = catalog.get("names")
        if not isinstance(catalog.get("day"), str) or not isinstance(names, list) or any(
            not isinstance(name, str) for name in names
        ):
            raise GeoError("invalid_feishu_catalog", "本机飞书项目名单无法读取。")
        return catalog

    def _feishu_project_names(self, config: dict, user_default: bool) -> set[str]:
        name = config["fields"]["project"]
        with Feishu() as api:
            token = self._feishu_token(api, config, user_default)
            names = {
                text_value(require_object(item.get("fields"), "飞书记录字段").get(name))
                for item in api.records(token, config["base"], config["table_id"], [name])
            }
        return names - {""}

    def save_project_mapping(self, values: dict) -> dict:
        project_id = required_text(values.get("project_id"), "Winndoo 项目编号")
        name = values.get("feishu_name")
        if not isinstance(name, str):
            raise GeoError("invalid_mapping", "请选择对应的发布表项目。")
        data = self.settings.read()
        if project_id not in data["favorites"]:
            raise GeoError("favorite_required", "请先将这个 Winndoo 项目加入常用项目。")
        start = self._feishu_config(data, required=True)
        scope = feishu_catalog_scope(start[0])
        if values.get("catalog_scope") != scope:
            raise GeoError("settings_changed", "飞书连接已更新，请重新打开项目选择框。")

        def save(data: dict) -> None:
            config, user_default = self._feishu_config(data)
            if (config, user_default) != start:
                raise GeoError("settings_changed", "飞书配置已更新，请重新打开项目选择框。")
            if project_id not in data["favorites"]:
                raise GeoError("favorite_required", "请先将这个 Winndoo 项目加入常用项目。")
            mappings = feishu_mappings(data, config).copy()
            if name:
                catalog = self._read_feishu_catalog(scope)
                if catalog is None or name not in catalog["names"]:
                    raise GeoError("invalid_mapping", "发布表项目名称已变化，请重新打开项目选择框。")
                mappings[project_id] = name
            else:
                mappings.pop(project_id, None)
            data["projects"] = mappings
            data["mapping_target"] = feishu_target_key(config)

        self.settings.update(save)
        return self.status()

    def query(
        self, project: str, start: date, end: date, source: str, detail: str,
        platforms: list[str], prompts: list[str],
    ) -> dict:
        if start > end:
            raise GeoError("invalid_dates", "开始日期需要早于或等于结束日期。")
        if source == "feishu" and (platforms or prompts):
            raise GeoError("invalid_filter", "平台和提问条件用于 Winndoo 查询。")
        if source in ("feishu", "both"):
            self._feishu_config(self.settings.read(), required=True)

        def winndoo_prepared(api: Winndoo, token: str) -> tuple[dict, dict | None]:
            selected = select_project(project_options(api.projects(token)), project)
            if source in ("feishu", "both"):
                data = self.settings.read()
                config, _ = self._feishu_config(data, required=True)
                publication_project(data, config, selected["id"])
            if source == "feishu":
                return selected, None
            result = collect_winndoo(api, token, selected["id"], start, end, detail, platforms, prompts)
            return selected, result

        selected, winndoo = self.winndoo_request(winndoo_prepared)
        result = {"project": selected, "from": start.isoformat(), "to": end.isoformat(), "sources": {}}
        if winndoo is not None:
            result["sources"]["winndoo"] = winndoo
        if source in ("feishu", "both"):
            result["sources"]["feishu"] = self._publications(selected["id"], start, end)
        return result

    def content_tracking(
        self, project: str, start: date | None, end: date | None,
        platforms: list[str], prompts: list[str],
    ) -> dict:
        if (start is None) != (end is None):
            raise GeoError("invalid_dates", "请同时提供监测开始日期和结束日期。")
        if start is not None and end is not None and not 0 <= (end - start).days < MAX_DAYS:
            raise GeoError("invalid_dates", f"监测开始日期须早于或等于结束日期，最多选择 {MAX_DAYS} 天。")
        data = self.settings.read()
        config, _ = self._feishu_config(data, required=True)

        def read_monitoring(api: Winndoo, token: str):
            selected = select_project(project_options(api.projects(token)), project)
            publication_project(data, config, selected["id"])
            details = api.detail(token, selected["id"])
            options = select_platforms(require_list(details.get("projects"), "Winndoo 项目平台"), platforms)
            monitoring = collect_monitoring(
                token, options, published_date(details.get("created_at")), start, end,
                lambda row: matches_prompt(row, prompts),
            )
            return selected, monitoring

        selected, monitoring = self.winndoo_request(read_monitoring)
        publications = self._publications(selected["id"], None, monitoring.end)
        citations = self.winndoo_request(lambda _api, token: collect_citations(token, monitoring))
        return tracking_report(selected, publications, monitoring, citations)

    def _publications(self, project_id: str, start: date | None, end: date) -> dict:
        data = self.settings.read()
        config, user_default = self._feishu_config(data, required=True)
        project = publication_project(data, config, project_id)
        fields = config["fields"]
        publications = []
        missing_dates = 0
        missing_links = 0
        with Feishu() as api:
            token = self._feishu_token(api, config, user_default)
            if start is None:
                fields = publication_fields(api.fields(token, config["base"], config["table_id"]), fields)
            for item in api.records(token, config["base"], config["table_id"], list(fields.values())):
                values = require_object(item.get("fields"), "飞书记录字段")
                alias = field_text(values.get(fields["project"]))
                if alias.strip() != project:
                    continue
                timestamp = publication_timestamp(values.get(fields["published_at"]))
                published = timestamp.date() if timestamp is not None else None
                if published is None:
                    if start is not None:
                        missing_dates += 1
                        continue
                elif published > end or (start is not None and published < start):
                    continue
                link = article_link(values.get(fields["link"]))
                if not link:
                    if start is not None:
                        missing_links += 1
                    continue
                record = {
                    "id": item["record_id"], "project": project,
                    "published_at": published.isoformat() if published is not None else None,
                    "link": link,
                }
                if start is None:
                    record["original_alias"] = alias
                    record["published_time"] = (
                        timestamp.isoformat(sep=" ", timespec="seconds")
                        if timestamp is not None and (timestamp.hour or timestamp.minute or timestamp.second)
                        else None
                    )
                for role, name in fields.items():
                    if role not in REQUIRED_FIELDS:
                        record[role] = text_value(values.get(name))
                publications.append(record)
        publications.sort(key=lambda row: row["published_at"] or "")
        result = {
            "project": project,
            "url": config["url"],
            "record_count": len(publications),
            "records": publications,
        }
        if start is None:
            result["snapshot_at"] = datetime.now(CHINA_TIME).isoformat(timespec="seconds")
        else:
            result["unreadable_date_rows"] = missing_dates
            result["missing_link_rows_in_period"] = missing_links
        return result


def collect_winndoo(
    api: Winndoo, token: str, number_id: str, start: date, end: date, detail: str,
    platforms: list[str], prompts: list[str],
) -> dict:
    project = api.detail(token, number_id)
    selected = select_platforms(require_list(project.get("projects"), "Winndoo 项目平台"), platforms)
    tasks = []
    coverage = []
    missing_answers = 0
    for platform in selected:
        for offset in range((end - start).days + 1):
            day = (start + timedelta(days=offset)).isoformat()
            records = api.tasks(token, str(platform["project_id"]), day)
            matched = [row for row in records if matches_prompt(row, prompts)]
            coverage.append({"date": day, "platform": platform["model_name"], "task_count": len(matched)})
            for record in matched:
                row = {**record, "platform": platform["model_name"], "query_date": day}
                task_id = str(record["task_id"])
                if detail in ("answers", "all"):
                    try:
                        row["result"] = api.answer(token, task_id)
                    except ProviderError as exc:
                        if exc.http_status != 404:
                            raise
                        row["result"] = None
                        missing_answers += 1
                if detail in ("sources", "all"):
                    row["sources"] = api.sources(token, task_id)
                tasks.append(row)
    return {
        "platforms": selected, "record_count": len(tasks), "detail": detail,
        "coverage": coverage, "missing_answers": missing_answers,
        "prompts": prompts, "tasks": tasks,
    }


def matches_prompt(row: dict, prompts: list[str]) -> bool:
    name = str(row.get("prompt_name") or "").casefold()
    return not prompts or any(prompt.casefold() in name for prompt in prompts)


def select_platforms(platforms: list[dict], requested: list[str]) -> list[dict]:
    if not requested:
        return platforms
    selected = []
    for name in requested:
        key = name.strip().casefold()
        matched = [
            platform for platform in platforms
            if key in {str(platform.get(field, "")).casefold() for field in ("model_key", "model_name", "project_id")}
        ]
        if not matched:
            available = "、".join(platform["model_name"] for platform in platforms)
            raise GeoError("platform_not_found", f"项目内未找到平台「{name}」。可选择的平台有 {available}。")
        for platform in matched:
            if platform not in selected:
                selected.append(platform)
    return selected


def project_options(projects: list[dict]) -> list[dict]:
    options = []
    for project in projects:
        if project.get("number_id") is None or not isinstance(project.get("brand_name"), str):
            raise GeoError("invalid_response", "Winndoo 项目记录缺少编号或名称。")
        options.append({"id": str(project["number_id"]), "name": project["brand_name"]})
    return options


def select_project(projects: list[dict], term: str) -> dict:
    term = term.strip()
    for project in projects:
        if project["id"] == term:
            return project
    matches = [p for p in projects if p["name"].casefold() == term.casefold()]
    if len(matches) == 1:
        return matches[0]
    if matches:
        ids = "、".join(p["id"] for p in matches)
        raise GeoError("ambiguous_project", f"找到多个同名项目，请使用项目编号。可选编号为 {ids}。")
    raise GeoError("project_not_found", "当前 Winndoo 账号未找到这个项目。请先查看项目列表。")


def required_text(value, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise GeoError("required_input", f"请填写{label}。")
    return value.strip()


def entered_secret(
    value, settings: Settings, saved: dict, same: bool, key: str, label: str, *, user_default: bool = False
) -> str:
    if isinstance(value, str) and value:
        return value
    if same and saved.get(key):
        return settings.unprotect(saved[key], user_default=user_default)
    raise GeoError("required_input", f"请填写{label}。")


def feishu_mappings(data: dict, config: dict) -> dict:
    if config and data.get("mapping_target") == feishu_target_key(config):
        return data["projects"]
    return {}


def feishu_catalog_scope(config: dict) -> str:
    identity = [*feishu_target_key(config), config["app_id"], config["app_secret"]]
    return sha256(json.dumps(identity).encode("utf-8")).hexdigest()


def feishu_catalog_view(scope: str, catalog: dict | None) -> dict:
    today = datetime.now(CHINA_TIME).date().isoformat()
    return {
        "scope": scope,
        "names": catalog["names"] if catalog is not None else None,
        "needs_refresh": catalog is None or catalog["day"] != today,
    }


def publication_project(data: dict, config: dict, project_id: str) -> str:
    project = feishu_mappings(data, config).get(project_id)
    if not project:
        raise GeoError("mapping_required", "请在本机配置页的「关联发布源」列选择对应的发布表项目。")
    return project


def resolve_target(api: Feishu, token: str, url: str, previous: dict) -> tuple[str, str]:
    base, table = api.table_target(token, url)
    if table:
        return base, table
    if previous.get("url") == url and previous.get("base") == base:
        return base, previous["table_id"]

    tables = api.tables(token, base)
    if not tables:
        raise GeoError("table_not_found", "当前飞书凭据未读取到可连接的数据表。")
    if len(tables) > 1:
        raise GeoError("table_required", "此链接下有多个数据表。请打开要用的数据表，复制地址栏链接。")
    return base, tables[0]["id"]
