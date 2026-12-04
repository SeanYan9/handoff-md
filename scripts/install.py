#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
install.py — register (or remove) the handoff Stop hook.

It edits the *user-level* settings.json of each agent, never the project one,
and always writes a timestamped backup next to the original file first.

    python install.py                     # auto-detect, ask before writing
    python install.py --client claude     # one client only
    python install.py --client all --yes  # no prompt (for scripts)
    python install.py --uninstall         # remove our entries
    python install.py --dry-run           # show what would change

The registered command is:

    python "…/scripts/handoff.py" hook

It uses forward slashes and quotes so the same string works under cmd.exe,
PowerShell, Git Bash and zsh. If your `python` is not on PATH, pass
--python "C:/path/to/python.exe".
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "handoff.py").replace("\\", "/")
MARK = "handoff.py"

CLIENTS = {
    "claude": ("Claude Code", ".claude"),
    "codebuddy": ("CodeBuddy", ".codebuddy"),
    "workbuddy": ("WorkBuddy", ".workbuddy"),
}


def settings_path(key: str) -> str:
    _, folder = CLIENTS[key]
    return os.path.join(os.path.expanduser("~"), folder, "settings.json")


def load_json(path: str) -> dict:
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        raise SystemExit(f"无法解析 {path}：{e}\n先手动修好这个文件再运行。")


def save_json(path: str, data: dict) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    backup = ""
    if os.path.isfile(path):
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = f"{path}.bak-{stamp}"
        shutil.copy2(path, backup)
    # write atomically, and validate before swapping in
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    json.loads(text)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)
    return backup


def build_command(python: str) -> str:
    # Quote the interpreter too: on Windows it very often lives under
    # "C:/Program Files/...", and an unquoted space breaks the hook silently.
    return f'"{python}" "{SCRIPT}" hook'


def has_ours(data: dict) -> bool:
    for grp in data.get("hooks", {}).get("Stop", []) or []:
        for h in grp.get("hooks", []) or []:
            if MARK in (h.get("command") or ""):
                return True
    return False


def add_hook(data: dict, command: str) -> dict:
    hooks = data.setdefault("hooks", {})
    stop = hooks.setdefault("Stop", [])
    if not isinstance(stop, list):
        raise SystemExit("hooks.Stop 格式异常（不是数组），请手动检查后重试。")
    stop.append({
        "matcher": "",
        "hooks": [{"type": "command", "command": command, "timeout": 10}],
    })
    return data


def remove_hook(data: dict) -> tuple[dict, int]:
    hooks = data.get("hooks", {})
    stop = hooks.get("Stop", [])
    if not isinstance(stop, list):
        return data, 0
    kept, removed = [], 0
    for grp in stop:
        cmds = [h for h in grp.get("hooks", []) or [] if MARK in (h.get("command") or "")]
        if cmds:
            removed += len(cmds)
            rest = [h for h in grp.get("hooks", []) or [] if MARK not in (h.get("command") or "")]
            if rest:
                grp["hooks"] = rest
                kept.append(grp)
        else:
            kept.append(grp)
    hooks["Stop"] = kept
    return data, removed


def main() -> int:
    ap = argparse.ArgumentParser(description="Register the handoff Stop hook")
    ap.add_argument("--client", default="auto", choices=["auto", "all", *CLIENTS])
    ap.add_argument("--python", default="", help="interpreter used in the hook command")
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true", help="do not prompt")
    a = ap.parse_args()

    # Prefer the interpreter that is running this script: it is guaranteed to
    # exist, whereas a bare "python" may not be on PATH (a very common Windows
    # failure mode — the hook then fails silently forever).
    python = a.python or sys.executable.replace("\\", "/")
    command = build_command(python)

    if a.client == "all":
        targets = list(CLIENTS)
    elif a.client == "auto":
        targets = [k for k in CLIENTS if os.path.isdir(os.path.join(os.path.expanduser("~"), CLIENTS[k][1]))]
        if not targets:
            raise SystemExit("没有检测到 Claude Code / CodeBuddy / WorkBuddy 的用户配置目录，"
                             "用 --client 指定，或手动把命令加进 settings.json。")
    else:
        targets = [a.client]

    print(f"command : {command}")
    print(f"targets : {', '.join(CLIENTS[t][0] for t in targets)}\n")

    for key in targets:
        label, _ = CLIENTS[key]
        path = settings_path(key)
        data = load_json(path)
        exists = os.path.isfile(path)

        if a.uninstall:
            data, removed = remove_hook(data)
            if not removed:
                print(f"[{label}] 没有找到 handoff 条目，跳过")
                continue
            if a.dry_run:
                print(f"[{label}] dry-run：将移除 {removed} 条")
                continue
            backup = save_json(path, data)
            print(f"[{label}] 已移除 {removed} 条；备份 → {backup or '（原文件不存在）'}")
            continue

        if has_ours(data):
            print(f"[{label}] 已注册，跳过（如需更换解释器先 --uninstall）")
            continue

        if a.dry_run:
            print(f"[{label}] dry-run：将写入 {path}")
            continue

        if not a.yes and not exists:
            # creating a settings file from scratch is a bigger step — ask.
            ans = input(f"[{label}] {path} 不存在，新建并写入钩子？[y/N] ").strip().lower()
            if ans not in ("y", "yes"):
                print(f"[{label}] 跳过")
                continue

        data = add_hook(data, command)
        backup = save_json(path, data)
        print(f"[{label}] 已注册 → {path}")
        if backup:
            print(f"          备份：{backup}")
            print(f"          回滚：copy \"{backup}\" \"{path}\"")

    print("\n完成。重启客户端后生效；用 `python scripts/handoff.py doctor --cwd <项目>` 自检。")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(1)
