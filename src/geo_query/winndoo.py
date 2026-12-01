from typing import Any

from .errors import GeoError
from .http import JsonClient, require_list, require_object


class Winndoo(JsonClient):
    def __init__(self):
        super().__init__("Winndoo", "https://geo.winndoo.com")

    def success(self, payload: dict[str, Any]) -> bool:
        return payload.get("success") is True

    def login(self, email: str, password: str) -> str:
        response = self.request("POST", "/api/auth/login", json={"email": email, "password": password})
        data = require_object(response.get("data"), "Winndoo 登录")
        token = data.get("token")
        if not isinstance(token, str) or not token:
            raise GeoError("invalid_response", "Winndoo 登录成功响应缺少访问令牌。")
        return token

    def projects(self, token: str) -> list[dict]:
        projects = []
        page = 1
        while True:
            response = self.request(
                "GET", "/api/geo/project/list", token=token,
                params={"page": page, "per_page": 50, "status": -3},
            )
            data = require_object(response.get("data"), "Winndoo 项目分页")
            projects.extend(require_list(data.get("data"), "Winndoo 项目"))
            if data.get("current_page") != page or not isinstance(data.get("last_page"), int):
                raise GeoError("invalid_response", "Winndoo 项目列表的分页信息不完整。")
            if page >= data["last_page"]:
                return projects
            page += 1

    def detail(self, token: str, number_id: str) -> dict:
        response = self.request(
            "GET", "/api/geo/project/detail", token=token, params={"number_id": number_id}
        )
        return require_object(response.get("data"), "Winndoo 项目详情")

    def tasks(self, token: str, project_id: str, query_date: str) -> list[dict]:
        response = self.request(
            "GET", "/api/geo/task/list", token=token,
            params={"project_id": project_id, "date": query_date},
        )
        return require_list(response.get("data"), "Winndoo 任务")

    def answer(self, token: str, task_id: str) -> dict:
        response = self.request(
            "GET", "/api/geo/task/result", token=token, params={"task_id": task_id}
        )
        return require_object(response.get("data"), "Winndoo 回答")

    def sources(self, token: str, task_id: str) -> list[dict]:
        response = self.request(
            "GET", "/api/geo/task/searches", token=token, params={"task_id": task_id}
        )
        return require_list(response.get("data"), "Winndoo 信源")
