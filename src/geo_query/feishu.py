import re
from collections.abc import Iterator
from datetime import date, datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from .errors import GeoError
from .http import JsonClient, require_list, require_object


DEFAULT_PUBLICATION_URL = (
    "https://my.feishu.cn/wiki/NT6wwdXhWii6RGkEbtScVXcQnqd"
    "?table=tblSFyjM89uvzVNv&view=vewpRbTEL5"
)
DEFAULT_PUBLICATION_APP_ID = "cli_ab87807241fa9bb5"
FIELD_ROLES = {
    "project": ("项目名称", "项目", "项目名"),
    "link": ("链接", "发布链接", "文章链接"),
    "published_at": ("发布时间", "发布日期"),
    "title": ("标题", "文章标题"),
    "media": ("实际媒体名", "媒体", "发布平台"),
    "keyword": ("关键词",),
    "status": ("状态", "发布状态"),
}
REQUIRED_FIELDS = ("project", "link", "published_at")
CHINA_TIME = ZoneInfo("Asia/Shanghai")


class Feishu(JsonClient):
    def __init__(self):
        super().__init__("飞书", "https://open.feishu.cn/open-apis")

    def success(self, payload: dict[str, Any]) -> bool:
        return payload.get("code") == 0

    def login(self, app_id: str, app_secret: str) -> str:
        response = self.request(
            "POST", "/auth/v3/tenant_access_token/internal",
            json={"app_id": app_id, "app_secret": app_secret},
        )
        token = response.get("tenant_access_token")
        if not isinstance(token, str) or not token:
            raise GeoError("invalid_response", "飞书认证响应缺少访问令牌。")
        return token

    def table_target(self, token: str, url: str) -> tuple[str, str]:
        kind, resource, table = parse_link(url)
        if kind == "base":
            return resource, table
        response = self.request(
            "GET", "/wiki/v2/spaces/get_node", token=token, params={"token": resource}
        )
        node = require_object(require_object(response.get("data"), "飞书知识库").get("node"), "飞书节点")
        if node.get("obj_type") != "bitable":
            raise GeoError("invalid_link", "此飞书知识库链接未指向多维表格。")
        return resource_id(node.get("obj_token")), table

    def tables(self, token: str, base: str) -> list[dict]:
        path = f"/bitable/v1/apps/{resource_id(base)}/tables"
        return [
            {"id": item["table_id"], "name": item["name"]}
            for item in self.pages(token, "GET", path, page_size=100)
        ]

    def fields(self, token: str, base: str, table: str) -> list[dict]:
        path = f"/bitable/v1/apps/{resource_id(base)}/tables/{resource_id(table)}/fields"
        return [
            {"id": item["field_id"], "name": item["field_name"], "type": item["type"]}
            for item in self.pages(token, "GET", path, page_size=100)
        ]

    def records(self, token: str, base: str, table: str, names: list[str]) -> Iterator[dict]:
        path = f"/bitable/v1/apps/{resource_id(base)}/tables/{resource_id(table)}/records/search"
        return self.pages(token, "POST", path, page_size=500, body={"field_names": names})

    def pages(
        self, token: str, method: str, path: str, *, page_size: int, body: dict | None = None
    ) -> Iterator[dict]:
        params: dict[str, int | str] = {"page_size": page_size}
        seen = set()
        while True:
            response = self.request(method, path, token=token, params=params, json=body)
            data = require_object(response.get("data"), "飞书分页")
            has_more = data.get("has_more")
            items = data.get("items")
            if items is None and has_more is False and data.get("total") in (None, 0):
                return
            yield from require_list(items, "飞书记录")
            if has_more is False:
                return
            cursor = data.get("page_token")
            if has_more is not True or not cursor or cursor in seen:
                raise GeoError("invalid_response", "飞书分页信息不完整，无法确认已读取全部记录。")
            seen.add(cursor)
            params["page_token"] = cursor


def parse_link(url: str) -> tuple[str, str, str]:
    try:
        parts = urlsplit(url.strip())
    except ValueError as exc:
        raise GeoError("invalid_link", "飞书链接格式有误。") from exc
    host = (parts.hostname or "").lower()
    trusted_host = host == "feishu.cn" or host.endswith(".feishu.cn")
    segments = parts.path.strip("/").split("/")
    if parts.scheme != "https" or not trusted_host or len(segments) != 2:
        raise GeoError("invalid_link", "请输入飞书多维表格的 HTTPS 链接。")
    kind, resource = segments
    if kind not in ("base", "wiki"):
        raise GeoError("invalid_link", "请打开目标多维表格后复制地址栏链接。")
    if parts.username is not None or parts.password is not None:
        raise GeoError("invalid_link", "飞书链接格式有误。")
    table = parse_qs(parts.query).get("table", [""])[0]
    return kind, resource_id(resource), resource_id(table) if table else ""


def resource_id(value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value):
        raise GeoError("invalid_resource", "飞书表格或数据表编号有误。")
    return value


def publication_fields(metadata: list[dict], preferred: dict[str, str]) -> dict[str, str]:
    names = {field["name"] for field in metadata}
    selected = {
        role: name
        for role, name in preferred.items()
        if role in FIELD_ROLES and name in names
    }
    unmatched_names = names.difference(selected.values())
    for role, aliases in FIELD_ROLES.items():
        if role in selected:
            continue
        name = next((alias for alias in aliases if alias in unmatched_names), "")
        if name:
            selected[role] = name
            unmatched_names.remove(name)
    missing = [FIELD_ROLES[role][0] for role in REQUIRED_FIELDS if role not in selected]
    if missing:
        raise GeoError("invalid_fields", f"发布表缺少「{'、'.join(missing)}」字段。请检查表头。")
    return selected


def text_value(value: Any) -> str:
    return field_text(value).strip()


def field_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return field_text(value.get("text") or value.get("name"))
    if isinstance(value, list):
        return "".join(field_text(item) for item in value)
    return ""


def article_link(value: Any) -> str:
    if isinstance(value, dict):
        value = value.get("link") or value.get("text")
    if isinstance(value, list):
        links = [article_link(item) for item in value]
        return next((link for link in links if link), "")
    url = text_value(value)
    if not url.lower().startswith(("http://", "https://")):
        return ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    return url if parts.hostname and parts.username is None and not any(char.isspace() for char in url) else ""


def published_date(value: Any) -> date | None:
    result = publication_timestamp(value)
    return result.date() if result is not None else None


def publication_timestamp(value: Any) -> datetime | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(value / 1000, CHINA_TIME)
        except (OSError, OverflowError, ValueError):
            return None
    text = text_value(value)
    if not text:
        return None
    try:
        result = datetime.fromisoformat(text)
    except ValueError:
        for pattern in ("%Y/%m/%d", "%Y/%m/%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y年%m月%d日"):
            try:
                return datetime.strptime(text, pattern).replace(tzinfo=CHINA_TIME)
            except ValueError:
                continue
        return None
    return result.astimezone(CHINA_TIME) if result.tzinfo else result.replace(tzinfo=CHINA_TIME)
