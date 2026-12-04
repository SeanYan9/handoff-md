#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
handoff.py — a Stop-hook session handoff log for AI coding agents.

Problem it solves
-----------------
Every new chat with an AI coding agent starts blind. CLAUDE.md / AGENTS.md
only work if a human keeps them updated by hand; nobody does. So the state
of a project dies with the session, and switching machines, accounts, or
clients means re-explaining everything.

What this does
--------------
On every "the agent stopped talking" event, it appends ONE line to a single
markdown file in the project root:

    - 2026-12-04 09:44 ｜ 968acff0 ｜ switched retention window from 15 to 30 days

The top of that file is human-maintained (current state / TODO / decisions)
and is never touched by the script. The bottom is the rolling log. Entries
older than N days are MOVED into 交接归档/ (monthly archive), never deleted.

Because the file lives in the project folder, it is shared by every client,
every account, and every machine that opens that folder — no session
migration, no sync service, no tokens spent on "remember this".

Compatibility
-------------
Works with any agent that exposes a Stop / agent-end hook with this payload
(the shape is shared by Claude Code, CodeBuddy and WorkBuddy):

    {"session_id": "...", "cwd": "...", "hook_event_name": "Stop",
     "last_assistant_message": "...", "stop_hook_active": false, ...}

`PreCompact` is handled too. That event fires before the client compresses the
conversation, usually on the densest turn of the session, and never reaches
Stop — so without it the most valuable entries are the ones you lose. It has
no `last_assistant_message`, so the summary is read from `transcript_path`.

If `last_assistant_message` is missing, it falls back to parsing the tail of
`transcript_path` (JSONL).

Subcommands
-----------
  hook                     read hook payload from stdin, append + prune
  note   --cwd P --text T  append one line manually
  prune  --cwd P           archive entries past the window (--hard to delete)
  status --cwd P           size, entry count, date range, archives
  init   --cwd P           create the doc + .handoff/ for a new project
  doctor --cwd P           check config, hook registration, doc health

Zero dependencies. Python 3.9+. Windows / macOS / Linux.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import random
import re
import sys
import time
import uuid

VERSION = "0.2.0"

# Hooks we understand. Stop fires when a turn ends; PreCompact fires before
# the client compresses the context — that turn is usually the densest one and
# never reaches Stop, so skipping it loses the best entries.
EVENTS = ("Stop", "SubagentStop", "PreCompact")

# --------------------------------------------------------------------------
# defaults (all overridable via config.json)
# --------------------------------------------------------------------------
DEFAULT_CONFIG = {
    # how many days of rolling log stay in the main file
    "days": 30,
    # candidate filenames, first match wins; add "HANDOFF.md" for English repos
    "doc_names": ["交接.md", "HANDOFF.md", "handoff.md"],
    # archive folder name (sits next to the doc)
    "archive_dir": "交接归档",
    # directory holding per-project state (dedup hashes); safe to gitignore
    "state_dir": ".handoff",
    # how many parent levels to walk up looking for the doc
    "max_depth": 6,
    # if the doc exceeds this size, shrink the window automatically
    "size_guard_kb": 96,
    # max characters of a generated summary line
    "summary_limit": 120,
}

MARK = "## 滚动日志"
# Accepts both the full-width separator (｜) and plain ASCII pipe.
ENTRY_RE = re.compile(
    r"^- (\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})\s*[｜|]\s*([0-9a-zA-Z]{0,8})\s*[｜|]\s*(.*)$"
)
MD_HEAD_RE = re.compile(r"^\s{0,3}#{1,6}\s")

# Openers that carry no information: if the first picked line is one of these,
# skip it and keep looking. Lowercased, matched as prefix.
FILLER_PREFIXES = (
    "sure", "okay", "ok,", "ok.", "done", "here's", "here is", "i've", "i have",
    "great", "good", "all set", "let me", "now let", "finished", "completed",
    "好的", "好，", "好。", "行", "可以", "已完", "完成", "已经", "我先", "让我",
    "下面是", "以下是", "这是",
)
# Substrings that mean "the turn was interrupted", not a real conclusion.
INTERRUPT_MARKERS = (
    "interrupted by user", "request interrupted", "[request interrupted",
    "operation aborted", "user interrupted", "[request aborted",
    "model returned no valid response",
)


# --------------------------------------------------------------------------
# config
# --------------------------------------------------------------------------
def _config_paths() -> list[str]:
    here = os.path.dirname(os.path.abspath(__file__))
    paths = [os.path.join(here, "config.json")]
    home = os.path.expanduser("~")
    paths.append(os.path.join(home, ".handoff", "config.json"))
    env = os.environ.get("HANDOFF_CONFIG")
    if env:
        paths.insert(0, env)
    return paths


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    for p in _config_paths():
        try:
            with open(p, encoding="utf-8") as f:
                cfg.update(json.load(f))
            break
        except Exception:
            continue
    return cfg


CFG = load_config()
DAYS = int(CFG["days"])
DOC_NAMES = list(CFG["doc_names"])
ARCHIVE_DIR = CFG["archive_dir"]
STATE_DIR = CFG["state_dir"]
MAX_DEPTH = int(CFG["max_depth"])
SIZE_GUARD = int(CFG["size_guard_kb"]) * 1024
SUMMARY_LIMIT = int(CFG["summary_limit"])


# --------------------------------------------------------------------------
# small io helpers
# --------------------------------------------------------------------------
def read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()


def write_text(path: str, text: str) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def _fingerprint(path: str):
    """Content hash, not stat(). Windows bumps mtime lazily (~16 ms), so two
    writes in the same tick share (mtime_ns, size) and a stat-based check
    cannot tell them apart — the exact case we need it to catch."""
    try:
        with open(path, "rb") as f:
            return hashlib.sha1(f.read()).hexdigest()
    except OSError:
        return None


class _DocLock:
    """Cross-process lock built on O_CREAT|O_EXCL, which is atomic on POSIX
    and on Windows. Not a byte-range lock: no portable one exists across
    cmd.exe / bash / separate processes.

    Never blocks longer than `timeout`. A hook that stalls the agent's turn is
    worse than a lost line, so on timeout it gives up and lets the caller
    proceed unlocked — the content fingerprint in update_doc is still there as
    a second line of defence.
    """

    def __init__(self, doc: str, timeout: float = 1.5, stale: float = 10.0):
        self.path = doc + ".lock"
        self.timeout = timeout
        self.stale = stale
        self.held = False

    def __enter__(self):
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                try:
                    os.write(fd, f"{os.getpid()} {time.time():.3f}".encode())
                finally:
                    os.close(fd)
                self.held = True
                return self
            except FileExistsError:
                try:
                    if time.time() - os.stat(self.path).st_mtime > self.stale:
                        os.unlink(self.path)   # holder died without releasing
                        continue
                except OSError:
                    pass
                if time.monotonic() >= deadline:
                    return self            # unlocked fallback, not fatal
                time.sleep(0.01 + random.random() * 0.02)

    def __exit__(self, *exc):
        if self.held:
            try:
                os.unlink(self.path)
            except OSError:
                pass
        return False


def update_doc(doc: str, transform, retries: int = 6):
    """Read-modify-write, serialised by a lock file and verified by content.

    Two clients (or two windows of the same client, or two threads) can end a
    turn at the same moment. Both read the doc, both write, and the later
    write silently drops the earlier line — a real loss with no error anywhere.

    Two bugs worth remembering, both found by
    `test_parallel_writers_keep_every_line`:

    1. The scratch file was named after the pid alone. Two *threads* share a
       pid, so they overwrote each other's temp file and one side's lines
       vanished entirely.
    2. The staleness check used (mtime_ns, size). Windows updates mtime
       lazily, so two writes in the same tick produce an identical
       fingerprint and the check passes when it must not.

    `transform(text)` returns the new document text, or None to mean
    "nothing to do" (duplicate / empty). Returns True if a write happened.
    """
    with _DocLock(doc):
        for attempt in range(retries):
            before = _fingerprint(doc)
            if before is None:
                return False
            new = transform(read_text(doc))
            if new is None:
                return False
            tmp = f"{doc}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
            try:
                with open(tmp, "w", encoding="utf-8", newline="\n") as f:
                    f.write(new)
                if _fingerprint(doc) == before:
                    os.replace(tmp, doc)
                    return True
            finally:
                if os.path.exists(tmp):
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass
            time.sleep(0.015 * (attempt + 1))
    return False


def today() -> dt.date:
    return dt.date.today()


def find_doc(start: str) -> tuple[str | None, str | None]:
    """Walk up from `start` and return (project_dir, doc_path)."""
    p = os.path.abspath(start)
    for _ in range(MAX_DEPTH + 1):
        for name in DOC_NAMES:
            cand = os.path.join(p, name)
            if os.path.isfile(cand):
                return p, cand
        parent = os.path.dirname(p)
        if parent == p:
            break
        p = parent
    return None, None


def state_path(project: str) -> str:
    d = os.path.join(project, STATE_DIR)
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "state.json")


# --------------------------------------------------------------------------
# summary extraction
# --------------------------------------------------------------------------
def _clean_line(s: str) -> str:
    s = MD_HEAD_RE.sub("", s)
    s = re.sub(r"^[>\-\*\+\s\u2022]+", "", s)
    s = re.sub(r"^\d+[\.\)]\s*", "", s)
    s = s.replace("**", "").replace("`", "").replace("__", "")
    return s.strip()


def make_summary(msg: str, limit: int = SUMMARY_LIMIT) -> str:
    """Compress the final assistant message into one readable line.

    Heuristic, deliberately dumb and fast: take the first two lines that carry
    substance, drop code fences / tables / fillers, join, truncate.
    """
    if not msg:
        return ""
    t = msg.strip()
    low = t.lower()[:120]
    if any(k in low for k in INTERRUPT_MARKERS):
        return ""
    t = re.sub(r"```[\s\S]*?```", " ", t)          # drop code blocks

    picks: list[str] = []
    for raw in t.splitlines():
        s = raw.strip()
        if not s or s.startswith("|"):             # blank / table row
            continue
        if set(s) <= set("-|: "):                  # table separator
            continue
        s = _clean_line(s)
        if len(s) < 4:
            continue
        if not picks and s.lower().startswith(FILLER_PREFIXES):
            continue                               # "Sure!" / "好的，我来…"
        picks.append(s)
        if len(picks) >= 2:
            break

    out = re.sub(r"\s+", " ", " ".join(picks)).strip()
    if len(out) > limit:
        out = out[:limit].rstrip("，。、；：,.;: ") + "…"
    return out


def summary_from_transcript(path: str) -> str:
    """Fallback for clients that don't send last_assistant_message."""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            lines = f.readlines()[-40:]
    except Exception:
        return ""
    for line in reversed(lines):
        try:
            rec = json.loads(line)
        except Exception:
            continue
        msg = rec.get("message") or {}
        if rec.get("type") == "assistant" or msg.get("role") == "assistant":
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                return content
            if isinstance(content, list):
                txt = " ".join(
                    c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"
                ).strip()
                if txt:
                    return txt
    return ""


# --------------------------------------------------------------------------
# document surgery
# --------------------------------------------------------------------------
def split_doc(text: str) -> tuple[str, list[str]]:
    idx = text.find(MARK)
    if idx < 0:
        return text.rstrip("\n") + "\n\n", []
    head = text[:idx]
    body = text[idx:].split("\n")[1:]
    while body and not body[-1].strip():
        body.pop()
    return head, body


def join_doc(head: str, body: list[str], days: int) -> str:
    head = re.sub(r"^- (最后更新|Last updated)：?.*$", "", head, flags=re.M)
    head = re.sub(r"^- (滚动窗口|Window)：?.*$", "", head, flags=re.M)
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    extra = (
        f"- 最后更新：{stamp}\n"
        f"- 滚动窗口：{days} 天（超期自动移入 `{ARCHIVE_DIR}/`）\n"
    )
    lines = head.rstrip("\n").split("\n")
    cut = 0
    for i, ln in enumerate(lines):
        if ln.startswith("- "):
            cut = i + 1
    lines = lines[:cut] + extra.rstrip("\n").split("\n") + lines[cut:]
    head = "\n".join(lines).rstrip("\n") + "\n\n"
    out = head + MARK + "\n\n" + "\n".join(body).rstrip("\n") + "\n"
    return re.sub(r"\n{3,}", "\n\n", out)


def archive_entries(project: str, entries: list[tuple[str, str]]) -> int:
    if not entries:
        return 0
    by_month: dict[str, list[str]] = {}
    for date_str, raw in entries:
        by_month.setdefault(date_str[:7], []).append(raw)
    adir = os.path.join(project, ARCHIVE_DIR)
    os.makedirs(adir, exist_ok=True)
    for month, rows in by_month.items():
        path = os.path.join(adir, f"交接-{month}.md")
        fresh = not os.path.exists(path)
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            if fresh:
                f.write(f"# 交接归档 · {month}\n\n> 由主文档滚动窗口自动转存，只增不改。\n\n")
            f.write("\n".join(rows) + "\n")
    return len(entries)


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------
def _doc_path(project: str) -> str | None:
    for name in DOC_NAMES:
        cand = os.path.join(project, name)
        if os.path.isfile(cand):
            return cand
    return None


def _split_expired(body: list[str], cutoff: dt.date):
    keep, drop = [], []
    for ln in body:
        m = ENTRY_RE.match(ln.strip())
        if m:
            try:
                d = dt.date.fromisoformat(m.group(1))
            except ValueError:
                keep.append(ln)
                continue
            if d < cutoff:
                drop.append((m.group(1), ln))
                continue
        keep.append(ln)
    return keep, drop


def do_prune(project: str, days: int, hard: bool = False, dry: bool = False):
    doc = _doc_path(project)
    if not doc:
        return 0, 0
    cutoff = today() - dt.timedelta(days=days)

    if dry:
        _, body = split_doc(read_text(doc))
        keep, drop = _split_expired(body, cutoff)
        return len(drop), len(keep)

    captured = {"drop": [], "keep": 0}

    def transform(text: str):
        head, body = split_doc(text)
        keep, drop = _split_expired(body, cutoff)
        captured["keep"] = len(keep)
        if not drop:
            return None            # nothing to move — don't touch the file
        captured["drop"] = drop
        return join_doc(head, keep, days)

    if not update_doc(doc, transform):
        _, body = split_doc(read_text(doc))
        return 0, len(body)
    drop = captured["drop"]
    if drop and not hard:
        archive_entries(project, drop)
    return len(drop), captured["keep"]


def do_append(project: str, summary: str, session: str = "", days: int | None = None,
              hard: bool = False, tag: str = "") -> bool:
    days = days or DAYS
    if not summary:
        return False
    doc = _doc_path(project)
    if not doc:
        return False

    sess = (session or "")[:8]
    text = (tag + summary).strip()
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    line = f"- {stamp} ｜ {sess} ｜ {text}"

    def transform(old: str):
        head, body = split_doc(old)
        for prev in reversed(body):
            pm = ENTRY_RE.match(prev.strip())
            if pm:
                if pm.group(3) == sess and pm.group(4).strip() == text.strip():
                    return None
                break
        body.append(line)
        return join_doc(head, body, days)

    if not update_doc(doc, transform):
        return False

    eff = days
    for _ in range(2):
        if os.path.getsize(doc) <= SIZE_GUARD:
            break
        eff = max(3, eff // 2)
        do_prune(project, eff, hard=hard)
    do_prune(project, eff, hard=hard)
    return True


def do_init(project: str, days: int = DAYS) -> bool:
    os.makedirs(project, exist_ok=True)
    existing = [n for n in DOC_NAMES if os.path.isfile(os.path.join(project, n))]
    if existing:
        return False
    name = DOC_NAMES[0]
    path = os.path.join(project, name)
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    text = TEMPLATE.format(
        name=os.path.basename(project.rstrip("\\/")) or project,
        path=project, days=days, stamp=stamp, archive=ARCHIVE_DIR,
    )
    write_text(path, text + MARK + "\n\n")
    # keep machine state out of version control, but leave the doc tracked
    gi = os.path.join(project, STATE_DIR, ".gitignore")
    os.makedirs(os.path.dirname(gi), exist_ok=True)
    if not os.path.exists(gi):
        write_text(gi, "*\n")
    return True


def do_status(project: str, days: int = DAYS) -> int:
    doc = None
    for name in DOC_NAMES:
        cand = os.path.join(project, name)
        if os.path.isfile(cand):
            doc = cand
            break
    if not doc:
        print(f"未找到交接文档（候选：{', '.join(DOC_NAMES)}）")
        return 1
    _, body = split_doc(read_text(doc))
    entries = [m for m in (ENTRY_RE.match(l.strip()) for l in body) if m]
    print(f"项目     : {project}")
    print(f"文件     : {doc}")
    print(f"总大小   : {os.path.getsize(doc)/1024:.1f} KB")
    print(f"日志条数 : {len(entries)}")
    print(f"滚动窗口 : {days} 天")
    if entries:
        print(f"最早/最新: {entries[0].group(1)} {entries[0].group(2)}  →  "
              f"{entries[-1].group(1)} {entries[-1].group(2)}")
    adir = os.path.join(project, ARCHIVE_DIR)
    if os.path.isdir(adir):
        n = len([f for f in os.listdir(adir) if f.endswith(".md")])
        print(f"归档文件 : {n} 个（{adir}）")
    return 0


def do_doctor(project: str) -> int:
    print("== handoff doctor ==")
    print(f"version     : {VERSION}")
    print(f"python      : {sys.version.split()[0]}  ({sys.executable})")
    print(f"config      : days={DAYS}, doc={DOC_NAMES[0]}, state_dir={STATE_DIR}")

    doc = _doc_path(project)
    print(f"document    : {doc or '未找到 → 运行 init'}")
    if doc:
        print(f"size        : {os.path.getsize(doc)/1024:.1f} KB (guard {SIZE_GUARD//1024} KB)")

    home = os.path.expanduser("~")
    targets = {
        "Claude Code": os.path.join(home, ".claude", "settings.json"),
        "CodeBuddy": os.path.join(home, ".codebuddy", "settings.json"),
        "WorkBuddy": os.path.join(home, ".workbuddy", "settings.json"),
    }
    for label, sp in targets.items():
        if not os.path.isfile(sp):
            print(f"hook {label:<11}: 未安装（无 settings.json）")
            continue
        try:
            data = json.load(open(sp, encoding="utf-8"))
            hooks = data.get("hooks", {}) or {}
            hit = []
            for ev in ("Stop", "PreCompact"):
                cmds = [
                    h.get("command", "")
                    for grp in (hooks.get(ev) or [])
                    for h in (grp.get("hooks") or [])
                ]
                if any("handoff.py" in c for c in cmds):
                    hit.append(ev)
            state = ("已注册 " + "/".join(hit)) if hit else "未注册"
            print(f"hook {label:<11}: {state}")
        except Exception as e:
            print(f"hook {label:<11}: 读取失败（{e}）")
    return 0


def handle_payload(payload: dict) -> bool:
    """Turn one hook payload into at most one new log line. Returns True if written."""
    event = payload.get("hook_event_name")
    if event not in EVENTS:
        return False

    cwd = payload.get("cwd") or os.getcwd()
    msg = payload.get("last_assistant_message") or ""
    if not msg and payload.get("transcript_path"):
        # PreCompact never carries last_assistant_message: the turn is not over.
        msg = summary_from_transcript(payload["transcript_path"])
    if not msg:
        return False

    project, _ = find_doc(cwd)
    if not project:
        return False

    summary = make_summary(msg)
    if len(summary) < 4:
        return False

    tag = ""
    if event == "PreCompact":
        tag = f"（压缩前·{payload.get('trigger') or 'auto'}）"
    summary = tag + summary

    sid = (payload.get("session_id") or "").replace("-", "")
    sp = state_path(project)
    try:
        with open(sp, encoding="utf-8") as f:
            st = json.load(f)
    except Exception:
        st = {}
    digest = hashlib.md5(summary.encode("utf-8")).hexdigest()
    if st.get(sid) == digest:
        return False

    if not do_append(project, summary, sid):
        return False

    st[sid] = digest
    if len(st) > 80:
        st = dict(list(st.items())[-80:])
    try:
        with open(sp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
    except Exception:
        pass
    return True


def hook_main() -> int:
    raw = sys.stdin.buffer.read().decode("utf-8", "ignore")
    try:
        payload = json.loads(raw)
    except Exception:
        return 0
    handle_payload(payload)
    return 0


TEMPLATE = """# 交接文档 · {name}

> **用途**：跨对话 / 跨账号 / 跨客户端的唯一入口。换机器、换账号、开新会话，先读这一页。
> **机制**：每次回答结束由 Stop 钩子自动追加一行到「滚动日志」；超过 {days} 天的条目自动移入 `{archive}/`。
> **人工维护区**：「当前状态 / 待办 / 关键决策」不自动删除，逐步覆盖更新 —— 不要往上堆。

- 项目：`{path}`
- 最后更新：{stamp}
- 滚动窗口：{days} 天（超期自动移入 `{archive}/`）

## 当前状态

（待补）

## 待办 / 下一步

（待补）

## 关键决策与坑

（待补）

"""


def main() -> int:
    try:
        sys.stdout.reconfigure(errors="replace")   # Windows 控制台兜底
    except Exception:
        pass

    ap = argparse.ArgumentParser(prog="handoff", description="Stop-hook session handoff log")
    ap.add_argument("--version", action="version", version=f"handoff {VERSION}")
    sub = ap.add_subparsers(dest="cmd")
    for name in ("hook", "note", "prune", "status", "init", "doctor"):
        p = sub.add_parser(name)
        p.add_argument("--cwd", default=os.getcwd())
        p.add_argument("--days", type=int, default=None)
        p.add_argument("--text", default="")
        p.add_argument("--session", default="")
        p.add_argument("--hard", action="store_true")
        p.add_argument("--dry-run", action="store_true")

    a = ap.parse_args()
    if a.days is None:
        a.days = DAYS

    if a.cmd == "hook":
        return hook_main()

    # `init` always targets the given directory itself. Walking upwards here
    # would silently refuse to create a nested doc whenever a parent folder
    # already has one (monorepos, sub-packages) — and report it as "exists".
    if a.cmd == "init":
        project = os.path.abspath(a.cwd)
    else:
        project, _ = find_doc(a.cwd)
    if not project:
        print(f"未找到交接文档（在 {a.cwd} 向上 {MAX_DEPTH} 层内查找）。先运行：handoff.py init --cwd .")
        return 1

    if a.cmd == "init":
        print("已创建" if do_init(project, a.days) else "已存在，未覆盖")
        return 0
    if a.cmd == "note":
        text = make_summary(a.text, 160) or a.text.strip()
        print("已写入" if do_append(project, text, a.session, a.days, a.hard) else "跳过（重复或为空）")
        return 0
    if a.cmd == "prune":
        dropped, kept = do_prune(project, a.days, a.hard, a.dry_run)
        tail = "（硬删除）" if a.hard else "（已归档）"
        print(f"清理 {dropped} 条，保留 {kept} 行{tail}" + ("［dry-run］" if a.dry_run else ""))
        return 0
    if a.cmd == "status":
        return do_status(project, a.days)
    if a.cmd == "doctor":
        return do_doctor(project)

    ap.print_help()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception:
        # A hook must never break the agent's turn.
        sys.exit(0)
