"""从已核对的源码安装到个人目录并打开工作台或可选托盘。"""
import argparse
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description="安装或更新 Memory Hub 并打开个人空间")
    parser.add_argument("--tray", action="store_true", help="启动可选桌面托盘")
    parser.add_argument("--connect", choices=["codex","claude"], help="接入指定助手的个人配置")
    parser.add_argument("--project", type=Path, help="授权接收当前空间有效记忆的项目目录")
    args = parser.parse_args()
    if bool(args.connect) != bool(args.project):
        parser.error("请同时选择助手和项目目录")
    if args.project and not args.project.is_dir():
        parser.error("项目目录不存在")
    root = Path(__file__).resolve().parent
    program = Path.home() / ".local" / "opt" / "memory-hub" / "memory-hub.pyz"
    commands = [[root / "build.py", "install"], [program, "init"]]
    if args.connect:
        commands.append([program, "connect", args.connect, args.project.resolve()])
    if args.tray or not args.connect:
        commands.append([program, "tray"] if args.tray else [program, "workbench", "--open"])
    for cmd in commands:
        result = subprocess.run([sys.executable, "-I", "-B", *cmd])
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
