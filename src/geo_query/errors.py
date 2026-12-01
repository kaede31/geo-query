class GeoError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class ProviderError(GeoError):
    def __init__(self, provider: str, status: int, provider_code: str, message: str):
        details = f"{provider} 返回 HTTP {status}"
        if provider_code:
            details += f"，业务编号 {provider_code}"
        super().__init__("provider_error", f"{details}。{message}")
        self.http_status = status
        self.provider_code = provider_code
