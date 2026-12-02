import os
import tempfile
from datetime import datetime
from pathlib import Path

from jinja2 import FileSystemLoader, StrictUndefined, TemplateError, select_autoescape
from jinja2.sandbox import SandboxedEnvironment

from .content_tracking import REPORT_KIND
from .errors import GeoError


REPORT_TYPES = {
    "publication": {"name": "发布分析", "source": "feishu", "detail": "tasks"},
    "effect": {"name": "效果分析", "source": "winndoo", "detail": "all"},
    REPORT_KIND: {"name": "GEO发布分析报告", "source": "both", "detail": "sources"},
}
CONTENT_TEMPLATE = Path(__file__).with_name("reports") / "content-tracking" / "report.html"


def workspace_path(workspace: Path, relative: Path) -> Path:
    candidate = (workspace / relative).resolve()
    if not candidate.is_relative_to(workspace):
        raise GeoError("outside_workspace", "请使用当前工作区内的文件路径。")
    return candidate


def report_template(workspace: Path, kind: str, name: Path | None) -> Path:
    path = workspace_path(workspace, name or (Path("templates") / f"{kind}.html"))
    if path.suffix.lower() != ".html" or not path.is_file():
        raise GeoError(
            "template_required", f"请将{REPORT_TYPES[kind]['name']} HTML 模板放到 {path}。"
        )
    return path


def write_report(template: Path, output: Path, kind: str, data: dict) -> None:
    renderer = SandboxedEnvironment(
        loader=FileSystemLoader(template.parent),
        undefined=StrictUndefined,
        autoescape=select_autoescape(("html", "xml")),
    )
    report = {
        **data,
        "type": kind,
        "title": REPORT_TYPES[kind]["name"],
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    try:
        html = renderer.get_template(template.name).render(report=report)
    except TemplateError as exc:
        raise GeoError("invalid_template", f"无法生成报告。请检查模板字段或语法。{exc}") from exc

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=output.parent, delete=False
        ) as file:
            temporary = Path(file.name)
            file.write(html)
        os.replace(temporary, output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
