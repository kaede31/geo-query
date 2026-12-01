from typing import Any

import requests

from .errors import GeoError, ProviderError


class JsonClient:
    def __init__(self, provider: str, base_url: str):
        self.provider = provider
        self.base_url = base_url
        self.session = requests.Session()
        self.session.headers["Accept"] = "application/json"

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.session.close()

    def request(
        self, method: str, path: str, *, token: str = "", **kwargs: Any
    ) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        try:
            response = self.session.request(
                method, f"{self.base_url}{path}", headers=headers,
                timeout=(8, 45), allow_redirects=False, **kwargs
            )
        except requests.RequestException as exc:
            raise GeoError("network_error", f"无法访问 {self.provider} 接口，请检查网络连接。") from exc

        try:
            payload = response.json()
        except requests.exceptions.JSONDecodeError as exc:
            if response.status_code >= 400:
                raise ProviderError(
                    self.provider, response.status_code, "", "接口未返回有效的 JSON。"
                ) from exc
            raise GeoError("invalid_response", f"{self.provider} 返回了无法读取的响应。") from exc

        if not isinstance(payload, dict) and response.status_code >= 400:
            raise ProviderError(self.provider, response.status_code, "", "接口未返回有效的数据对象。")
        if not isinstance(payload, dict):
            raise GeoError("invalid_response", f"{self.provider} 响应格式异常。")
        if not 200 <= response.status_code < 300 or not self.success(payload):
            message = payload.get("message") or payload.get("msg") or "请求失败。"
            raise ProviderError(
                self.provider, response.status_code,
                str(payload.get("code", "")), str(message)[:240]
            )
        return payload

    def success(self, payload: dict[str, Any]) -> bool:
        raise NotImplementedError


def require_object(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise GeoError("invalid_response", f"{label} 的响应缺少有效的数据对象。")
    return value


def require_list(value: Any, label: str) -> list:
    if not isinstance(value, list):
        raise GeoError("invalid_response", f"{label} 的响应缺少有效的数据列表。")
    return value
