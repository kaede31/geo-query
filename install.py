# /// script
# requires-python = "==3.12.*"
# dependencies = ["filelock>=3.16,<4"]
# ///

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from urllib.request import Request, urlopen

from filelock import FileLock


REPOSITORY = "kaede31/geo-query"
GITHUB_API = f"https://api.github.com/repos/{REPOSITORY}"
GITHUB_HEADERS = {
    "User-Agent": "GEOQuery-installer",
    "Accept": "application/vnd.github+json",
    "Cache-Control": "no-cache",
}
SKILLS = ("geo-query", "geo-query-config", "geo-query-report")
SKILL_MARKER = ".geo-query-installed"
CLIENT_SKILLS = {"Codex": ".agents/skills", "WorkBuddy": ".workbuddy/skills"}


def workspace_path(workspace: Path, relative: str) -> Path:
    part = Path(relative)
    target = workspace / part
    if part.is_absolute() or ".." in part.parts or not target.resolve().is_relative_to(workspace):
        raise ValueError(f"安装路径 {relative} 必须位于工作区内。")
    if target.resolve() != target:
        raise ValueError(f"安装路径 {relative} 不能包含符号链接或目录联接。")
    return target


def write_file(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(content)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def github_revision() -> str:
    request = Request(f"{GITHUB_API}/commits/main", headers=GITHUB_HEADERS)
    with urlopen(request, timeout=30) as response:
        revision = json.load(response)["sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("无法确定 GitHub 源码的提交编号。")
    return revision


def install_source(source: Path, revision: str) -> None:
    if not source.is_dir():
        source.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="source-", dir=source.parent) as directory:
            staging = Path(directory).resolve(strict=True)
            if staging.parent != source.parent.resolve(strict=True):
                raise ValueError("源码暂存目录不在安装目录内。")
            archive = staging / "source.tar.gz"
            request = Request(
                f"https://codeload.github.com/{REPOSITORY}/tar.gz/{revision}",
                headers={"User-Agent": GITHUB_HEADERS["User-Agent"]},
            )
            with urlopen(request, timeout=60) as response, archive.open("wb") as file:
                shutil.copyfileobj(response, file)
            with tarfile.open(archive, "r:gz") as bundle:
                bundle.extractall(staging, filter="data")
            unpacked = staging / f"geo-query-{revision}"
            if not (unpacked / "pyproject.toml").is_file():
                raise ValueError("下载的源码与 GitHub 提交不符。")
            unpacked.rename(source)

    environment = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(source / ".venv")}
    environment.pop("VIRTUAL_ENV", None)
    subprocess.run(
        ["uv", "sync", "--locked", "--no-dev", "--python", "3.12", "--project", str(source)],
        env=environment,
        check=True,
    )


def skill_roots(workspace: Path, manifest: Path, selected: str) -> list[Path]:
    paths = [selected]
    if manifest.is_file():
        previous = json.loads(manifest.read_text(encoding="utf-8"))
        paths.extend(previous.get("skill_paths", []))
    roots = list(dict.fromkeys(workspace_path(workspace, path) for path in paths))
    for root in roots:
        for name in SKILLS:
            skill = workspace_path(workspace, (root / name).relative_to(workspace).as_posix())
            marker = workspace_path(workspace, (skill / SKILL_MARKER).relative_to(workspace).as_posix())
            if skill.exists() and not marker.is_file():
                raise ValueError(f"{skill} 已有用户管理的 Skill。")
    return roots


def install(workspace: Path, selected_skills: str) -> dict:
    local = workspace_path(workspace, ".geo-query")
    manifest = workspace_path(workspace, ".geo-query/install.json")
    launcher = workspace_path(workspace, ".geo-query/run.py")
    lock = workspace_path(workspace, ".geo-query/install.lock")
    local.mkdir(parents=True, exist_ok=True)

    with FileLock(lock, timeout=30):
        revision = github_revision()
        source = workspace_path(workspace, f".geo-query/sources/{revision}")
        workspace_path(workspace, f".geo-query/sources/{revision}/.venv")
        roots = skill_roots(workspace, manifest, selected_skills)
        install_source(source, revision)
        write_file(launcher, (source / "scripts" / "run.py").read_bytes())
        for root in roots:
            for name in SKILLS:
                bundled = source / "skills" / name
                if not (bundled / "SKILL.md").is_file():
                    raise ValueError(f"源码缺少 {name} Skill。")
                destination = root / name
                marker = workspace_path(workspace, (destination / SKILL_MARKER).relative_to(workspace).as_posix())
                write_file(marker, b"")
                for bundled_file in bundled.rglob("*"):
                    if bundled_file.is_file():
                        installed = destination / bundled_file.relative_to(bundled)
                        target = workspace_path(workspace, installed.relative_to(workspace).as_posix())
                        write_file(target, bundled_file.read_bytes())
        data = {
            "revision": revision,
            "source": source.relative_to(local).as_posix(),
            "skill_paths": [root.relative_to(workspace).as_posix() for root in roots],
        }
        write_file(manifest, json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"))

    return {"status": "installed", "workspace": str(workspace), "revision": revision}


def main() -> None:
    parser = argparse.ArgumentParser(description="从 GitHub 源码安装 GEO 问数台")
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    parser.add_argument("--client", choices=("Codex", "WorkBuddy", "Doubao"), default="Codex")
    parser.add_argument("--project-skill-path")
    args = parser.parse_args()
    if sys.platform not in ("win32", "darwin"):
        parser.error("GEO 问数台支持 Windows 和 macOS。")
    workspace = args.workspace.resolve(strict=True)
    if not workspace.is_dir():
        parser.error("请选择工作区目录。")
    selected_skills = args.project_skill_path or CLIENT_SKILLS.get(args.client)
    if not selected_skills:
        parser.error("请通过 --project-skill-path 指定客户端的工作区 Skill 目录。")
    print(json.dumps(install(workspace, selected_skills), ensure_ascii=True))


if __name__ == "__main__":
    main()
