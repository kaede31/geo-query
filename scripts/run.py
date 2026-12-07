# /// script
# requires-python = "==3.12.*"
# dependencies = []
# ///

import json
import subprocess
import sys
from pathlib import Path


def main() -> int:
    local = Path(__file__).resolve().parent
    workspace = local.parent
    if not Path.cwd().resolve().is_relative_to(workspace):
        raise SystemExit("请在安装 GEO 问数台的工作区内运行命令。")
    if any(arg == "--workspace" or arg.startswith("--workspace=") for arg in sys.argv[1:]):
        raise SystemExit("问数台启动命令使用本次安装的工作区。")

    manifest = json.loads((local / "install.json").read_text(encoding="utf-8"))
    source = (local / manifest["source"]).resolve(strict=True)
    if not source.is_relative_to(local / "sources") or source.name != manifest["revision"]:
        raise SystemExit("安装记录中的源码位置有误，请重新安装 GEO 问数台。")
    interpreter = "Scripts/python.exe" if sys.platform == "win32" else "bin/python"
    executable = source / ".venv" / interpreter
    if not executable.is_file():
        raise SystemExit("缺少安装时准备的 Python 环境，请重新安装 GEO 问数台。")
    return subprocess.run(
        [str(executable), "-I", "-m", "geo_query", "--workspace", str(workspace), *sys.argv[1:]],
        cwd=workspace,
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
