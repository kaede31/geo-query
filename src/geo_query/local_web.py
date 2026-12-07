import json
import re
import secrets
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

import requests
from filelock import FileLock, Timeout
from flask import Flask, abort, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException
from werkzeug.serving import WSGIRequestHandler, make_server

from .errors import GeoError
from .service import QueryService
from .state import Settings, write_json

if sys.platform == "win32":
    from win32com.client import GetObject

WEB_DIRECTORY = Path(__file__).with_name("web")


class QuietRequestHandler(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        return


def start_config(settings: Settings, open_browser: bool = True) -> dict:
    settings.directory.mkdir(parents=True, exist_ok=True)
    session_file = settings.directory / "configuration.json"
    launch_lock = FileLock(str(settings.directory / "configuration.lock"), timeout=14)
    try:
        with launch_lock:
            session = read_session(session_file)
            if not active_session(settings, session):
                invitation = secrets.token_urlsafe(24)
                command = [
                    sys.executable, "-I", "-m", "geo_query", "--workspace", str(settings.workspace),
                    "_serve-config", invitation,
                ]
                launch_config_service(settings, command)
                deadline = time.monotonic() + 12
                while time.monotonic() < deadline:
                    session = read_session(session_file)
                    if session.get("invitation") == invitation and active_session(settings, session):
                        break
                    time.sleep(0.12)
                else:
                    raise GeoError("config_launch_failed", "本机配置页启动超时。")
    except Timeout as exc:
        raise GeoError("config_busy", "配置页正在启动，请稍后重试。") from exc

    url = session["url"]
    if open_browser:
        webbrowser.open(url)
    return {"status": "configuration_open", "url": url, "workspace": str(settings.workspace)}


def launch_config_service(settings: Settings, command: list[str]) -> None:
    if sys.platform == "win32":
        wmi = GetObject("winmgmts:root/cimv2")
        process = wmi.Get("Win32_Process")
        startup = wmi.Get("Win32_ProcessStartup").SpawnInstance_()
        startup.Properties_.Item("CreateFlags").Value = subprocess.DETACHED_PROCESS
        arguments = process.Methods_.Item("Create").InParameters.SpawnInstance_()
        arguments.Properties_.Item("CommandLine").Value = subprocess.list2cmdline(command)
        arguments.Properties_.Item("CurrentDirectory").Value = str(settings.workspace)
        arguments.Properties_.Item("ProcessStartupInformation").Value = startup
        result = process.ExecMethod_("Create", arguments).Properties_.Item("ReturnValue").Value
        if result != 0:
            raise GeoError("config_launch_failed", f"本机配置页启动失败（Windows 错误 {result}）。")
        return

    label = f"io.github.kaede31.geo-query.config.{settings.workspace_key}"
    launchctl = "/bin/launchctl"
    existing = subprocess.run(
        [launchctl, "list", label], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    if existing.returncode == 0:
        subprocess.run([launchctl, "remove", label], check=True)
    subprocess.run([launchctl, "submit", "-l", label, "--", *command], check=True)


def read_session(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except FileNotFoundError:
        return {}


def active_session(settings: Settings, session: dict) -> bool:
    url = session.get("url", "")
    if session.get("persistent") is not True or session.get("executable") != sys.executable or not re.fullmatch(
        r"http://127\.0\.0\.1:\d{1,5}/[A-Za-z0-9_-]+/", url
    ):
        return False
    with requests.Session() as connection:
        connection.trust_env = False
        try:
            response = connection.get(f"{url}health", timeout=0.6, allow_redirects=False)
        except requests.RequestException:
            return False
    return response.ok and response.text == settings.workspace_key


def serve_config(settings: Settings, invitation: str, port: int = 0) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{32}", invitation):
        raise GeoError("invalid_invitation", "请使用问数台命令打开配置页。")
    service = QueryService(settings)
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024
    root = f"/{invitation}"
    origin = ""

    @app.before_request
    def check_request():
        if request.host != urlsplit(origin).netloc:
            abort(403)
        if request.method == "POST":
            if request.headers.get("Origin") != origin or not request.is_json:
                abort(403)

    @app.after_request
    def response_headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        return response

    @app.errorhandler(GeoError)
    def handle_geo_error(exc):
        return jsonify(ok=False, code=exc.code, message=str(exc)), 400

    @app.errorhandler(HTTPException)
    def handle_http_error(exc):
        return jsonify(ok=False, code="invalid_request", message="配置页无法处理这个请求。"), exc.code

    @app.get(f"{root}/")
    def index():
        return send_from_directory(WEB_DIRECTORY, "index.html")

    @app.get(f"{root}/<asset>")
    def static_asset(asset):
        if asset not in ("app.js", "style.css"):
            abort(404)
        return send_from_directory(WEB_DIRECTORY, asset)

    @app.get(f"{root}/health")
    def health():
        return settings.workspace_key

    @app.get(f"{root}/api/settings")
    def current_settings():
        return jsonify(ok=True, data=service.status())

    @app.post(f"{root}/api/winndoo")
    def save_winndoo():
        return jsonify(ok=True, data=service.save_winndoo(request_object()))

    @app.post(f"{root}/api/feishu")
    def save_feishu():
        return jsonify(ok=True, data=service.save_feishu(request_object()))

    @app.get(f"{root}/api/projects")
    def projects():
        return jsonify(ok=True, data=service.projects())

    @app.get(f"{root}/api/feishu-projects")
    def feishu_projects():
        return jsonify(ok=True, data=service.feishu_project_catalog())

    @app.post(f"{root}/api/feishu-projects")
    def refresh_feishu_projects():
        return jsonify(ok=True, data=service.refresh_feishu_project_catalog())

    @app.post(f"{root}/api/favorites")
    def add_favorites():
        return jsonify(ok=True, data=service.add_favorites(request_object()))

    @app.post(f"{root}/api/favorites/remove")
    def remove_favorite():
        return jsonify(ok=True, data=service.remove_favorite(request_object()))

    @app.post(f"{root}/api/favorites/mapping")
    def save_project_mapping():
        return jsonify(ok=True, data=service.save_project_mapping(request_object()))

    server = make_server("127.0.0.1", port, app, threaded=True, request_handler=QuietRequestHandler)
    origin = f"http://127.0.0.1:{server.server_port}"
    session_file = settings.directory / "configuration.json"
    write_json(
        session_file,
        {
            "invitation": invitation, "url": f"{origin}{root}/",
            "executable": sys.executable, "persistent": True,
        },
    )

    try:
        server.serve_forever()
    finally:
        if read_session(session_file).get("invitation") == invitation:
            session_file.unlink(missing_ok=True)


def request_object() -> dict:
    values = request.get_json()
    if not isinstance(values, dict):
        raise GeoError("invalid_request", "配置数据应当是 JSON 对象。")
    return values
