import argparse
import json
import re
import sys
from datetime import date, datetime
from getpass import getpass
from pathlib import Path

from .content_tracking import REPORT_KIND
from .errors import GeoError, ProviderError
from .local_web import serve_config, start_config
from .reporting import CONTENT_TEMPLATE, REPORT_TYPES, report_template, workspace_path, write_report
from .service import QueryService
from .state import Settings, write_json


SOURCES = ("winndoo", "feishu", "both")
DETAILS = ("tasks", "answers", "sources", "all")


def main(argv=None) -> int:
    if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    command_line = parser()
    args = command_line.parse_args(argv)
    if args.command == "report" and args.type != REPORT_KIND:
        if args.start is None or args.end is None:
            command_line.error("发布分析和效果分析模板需要同时提供 --from 和 --to。")
    try:
        settings = Settings(args.workspace)
        return run(args, settings)
    except GeoError as exc:
        error = {"ok": False, "code": exc.code, "message": str(exc)}
        if isinstance(exc, ProviderError):
            error.update(http_status=exc.http_status, provider_code=exc.provider_code)
        print(json.dumps(error, ensure_ascii=False))
        return 2


def run(args, settings: Settings) -> int:
    if args.command == "_serve-config":
        serve_config(settings, args.invitation, args.port)
        return 0
    if args.command == "config":
        output(start_config(settings, open_browser=not args.no_open))
        return 0

    service = QueryService(settings)
    if args.command == "config-feishu":
        if sys.stdin is None or not sys.stdin.isatty():
            raise GeoError("terminal_required", "请在 Windows 终端中运行 config-feishu 并输入飞书连接信息。")
        current = service.status()["feishu"]
        saved_hint = "（回车使用已保存值）" if current["configured"] else ""
        default_hint = saved_hint or "（回车使用默认值）"
        url = input(f"GEO 发布表链接{default_hint} ").strip()
        app_id = getpass(f"飞书 App ID{default_hint} ")
        app_secret = getpass(f"飞书 App Secret{saved_hint} ")
        service.save_feishu({"url": url, "app_id": app_id, "app_secret": app_secret})
        output({"status": "feishu_connected"})
        return 0
    if args.command == "save-feishu-default":
        service.save_current_feishu_as_default()
        output({"status": "feishu_defaults_saved"})
        return 0

    status = service.status()
    if not status["ready"] and (args.command != "status" or args.open):
        data = start_config(settings)
        output({**data, "status": "configuration_required"})
        return 0
    if args.command == "status":
        output({
            "workspace": status["workspace"],
            "ready": status["ready"],
            "winndoo_configured": status["winndoo"]["configured"],
            "feishu_configured": status["feishu"]["configured"],
            "project_mappings": len(status["projects"]),
        })
        return 0
    if args.command == "projects":
        favorite_ids = {project["id"] for project in status["favorites"]}
        if not args.favorites:
            projects = service.projects()
        elif favorite_ids:
            projects = [project for project in service.projects() if project["id"] in favorite_ids]
        else:
            projects = []
        output({"projects": projects})
        return 0

    template = None
    if args.command == "report":
        if args.type == REPORT_KIND:
            return content_tracking_report(args, settings, service)
        template = report_template(settings.workspace, args.type, args.template)
        source = args.source or REPORT_TYPES[args.type]["source"]
        detail = args.detail or REPORT_TYPES[args.type]["detail"]
    else:
        source = args.source or "winndoo"
        detail = args.detail or "tasks"
    data = service.query(
        args.project, args.start, args.end, source, detail, args.platform, args.prompt
    )
    if template is not None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        name = safe_filename(data["project"]["name"]) or "geo-project"
        path = args.output or (Path("outputs") / f"{name}-{args.type}-{stamp}.html")
        path = validated_output(settings, path, ".html")
        write_report(template, path, args.type, data)
        output({"status": "report_created", "path": str(path), **query_summary(data)})
    elif args.output:
        path = validated_output(settings, args.output, ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, data)
        output({"status": "query_saved", "path": str(path), **query_summary(data)})
    else:
        output(data)
    return 0


def content_tracking_report(args, settings: Settings, service: QueryService) -> int:
    if args.template is not None or args.source not in (None, "both") or args.detail not in (None, "sources", "all"):
        raise GeoError("invalid_report_options", "GEO发布分析报告使用内置模板和飞书、Winndoo 信源。")
    path = validated_output(settings, args.output, ".html") if args.output else None
    data = service.content_tracking(args.project, args.start, args.end, args.platform, args.prompt)
    if path is None:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        name = safe_filename(data["project"]["name"]) or "geo-project"
        path = validated_output(settings, Path("outputs") / f"{name}-{REPORT_KIND}-{stamp}.html", ".html")
    write_report(CONTENT_TEMPLATE, path, REPORT_KIND, data)
    output({
        "status": "report_created",
        "path": str(path),
        "project": {"id": data["project"]["id"], "name": data["project"]["name"]},
        "from": data["period"]["from"],
        "to": data["period"]["to"],
        "coverage": data["coverage"],
    })
    return 0


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="geo-query", description="GEO 问数台 Windows 本机程序")
    root.add_argument("--workspace", type=Path, default=Path.cwd(), help="安装项目的工作区")
    commands = root.add_subparsers(
        dest="command", required=True,
        metavar="{status,config,config-feishu,save-feishu-default,projects,query,report}"
    )

    status = commands.add_parser("status", help="检查配置状态")
    status.add_argument("--open", action="store_true", help="缺少 Winndoo 配置时打开配置页")
    config = commands.add_parser("config", help="打开本机配置页")
    config.add_argument("--no-open", action="store_true", help="返回配置网址")
    commands.add_parser("config-feishu", help="在本机终端设置此工作区的飞书连接")
    commands.add_parser("save-feishu-default", help="将此工作区的飞书连接保存为当前 Windows 用户的默认设置")
    projects = commands.add_parser("projects", help="列出 Winndoo 账号可读取的项目")
    projects.add_argument("--favorites", action="store_true", help="只列出可访问的常用项目")

    query = commands.add_parser("query", help="查询指定项目和日期范围")
    query_arguments(query, output_type="JSON")
    report = commands.add_parser("report", help="按 HTML 模板生成报告")
    query_arguments(report, output_type="HTML", required_dates=False)
    report.add_argument("--type", required=True, choices=REPORT_TYPES, help="报告类型")
    report.add_argument("--template", type=Path, help="工作区内的 HTML 模板路径")

    server = commands.add_parser("_serve-config")
    server.add_argument("invitation")
    server.add_argument("--port", type=int, default=0)
    return root


def query_arguments(command: argparse.ArgumentParser, output_type: str, *, required_dates: bool = True) -> None:
    command.add_argument("--project", required=True, help="Winndoo 项目编号或完整项目名")
    command.add_argument("--from", dest="start", required=required_dates, type=parse_date, help="开始日期 YYYY-MM-DD")
    command.add_argument("--to", dest="end", required=required_dates, type=parse_date, help="结束日期 YYYY-MM-DD")
    command.add_argument("--source", choices=SOURCES, help="数据来源")
    command.add_argument("--detail", choices=DETAILS, help="Winndoo 数据明细")
    command.add_argument("--platform", action="append", default=[], help="Winndoo 平台，可重复指定")
    command.add_argument("--prompt", action="append", default=[], help="提问的包含条件，可重复指定")
    command.add_argument("--output", type=Path, help=f"工作区内的 {output_type} 输出路径")


def parse_date(value: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("请输入有效的 YYYY-MM-DD 日期。") from exc
    if value != parsed.isoformat():
        raise argparse.ArgumentTypeError("日期格式应为 YYYY-MM-DD。")
    return parsed


def validated_output(settings: Settings, path: Path, suffix: str) -> Path:
    result = workspace_path(settings.workspace, path)
    if result.suffix.lower() != suffix:
        raise GeoError("invalid_output", f"输出文件扩展名应为 {suffix}。")
    return result


def query_summary(data: dict) -> dict:
    sources = {}
    for name, result in data["sources"].items():
        sources[name] = {
            key: value for key, value in result.items()
            if key not in ("tasks", "records")
        }
    return {"project": data["project"], "from": data["from"], "to": data["to"], "sources": sources}


def safe_filename(value: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" .")[:70]


def output(data: dict) -> None:
    print(json.dumps({"ok": True, **data}, ensure_ascii=False, separators=(",", ":")))
