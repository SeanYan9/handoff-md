# handoff — a Stop-hook session log for AI coding agents

**English** · [简体中文](README.zh-CN.md)

Every new chat with an AI coding agent starts blind. `CLAUDE.md` / `AGENTS.md` only work if a human keeps them updated by hand — nobody does. So the state of a project dies with the session, and switching machines, accounts, or clients means re-explaining everything from scratch.

`handoff` fixes that with one mechanical rule instead of model discipline:

> **When the agent finishes talking, append one line to a markdown file in the project root.**

No tokens. No model call. No sync service. The file lives in the project folder, so it is shared by every client, every account and every machine that opens that folder.

```markdown
## 滚动日志

- 2026-12-04 09:48 ｜ abcd1234 ｜ 把保留窗口从 15 天改成 30 天，并同步了六份 AGENTS.md。
- 2026-12-04 14:02 ｜ abcd1234 ｜ 定位到 Code 31 是显卡节点损坏，pnputil 删除重扫后恢复。
- 2026-12-05 10:31 ｜ ef901234 ｜ 报价定三档：诊断 800 / 修复 2500 / 全程 4000。
```

The top of the file is yours — current state, TODO, decisions. The script never touches it. Only the rolling log at the bottom is machine-maintained.

![the agent finishes a turn, one line appears in the doc](assets/demo.gif)

---

## How it works

```
agent finishes a turn
        │
        ▼
Stop hook  ──stdin──▶  handoff.py hook
        │                    │
        │                    ├─ find nearest 交接.md walking up from cwd
        │                    ├─ compress last_assistant_message → one line
        │                    ├─ append it (dedup per session)
        │                    └─ prune entries older than N days → 交接归档/YYYY-MM.md
        ▼
exit 0, always. A hook must never break the agent's turn.
```

Three properties do the real work:

1. **Zero-cost and deterministic.** No LLM in the loop, so it cannot forget, hallucinate, or cost money.
2. **Archive, not delete.** Entries past the window are *moved* to a monthly archive file. The main doc stays small; history is never lost. `--hard` if you really want deletion.
3. **One file per project, in the project.** Not in an app database, not in a cloud account. Any client that opens the folder sees the same state.

## Compatibility

Same payload shape across clients, so one script serves all of them:

| Client | Hook event | `last_assistant_message` |
|---|---|---|
| Claude Code | `Stop` / `SubagentStop` / `PreCompact` | yes (official field) |
| CodeBuddy | `Stop` | yes |
| WorkBuddy | `Stop` | yes |

`PreCompact` matters more than it looks: it fires *before* the context is
compressed, and no `Stop` follows that compression — so a turn that ends by
compaction would otherwise be lost. Entries written this way are tagged
`（压缩前·auto）`. Old clients that do not know the event can be installed with
`install.py --events Stop`.

If a client omits `last_assistant_message`, the script falls back to parsing the tail of `transcript_path` (JSONL), so older versions still work.

Requires Python 3.9+ (tested on 3.9–3.13). No dependencies.

## Quick start

```bash
git clone https://github.com/SeanYan9/handoff-md.git
cd handoff-md

# 1. register the hook (auto-detects installed clients, backs up settings.json)
python scripts/install.py --dry-run      # look first
python scripts/install.py                # then write

# 2. create the doc in a project
python scripts/handoff.py init --cwd /path/to/your/project

# 3. restart the client, then check
python scripts/handoff.py doctor --cwd /path/to/your/project
```

Manual use, if you'd rather not install a hook:

```bash
python scripts/handoff.py note    --cwd . --text "decided to drop the 15-day window"
python scripts/handoff.py status  --cwd .
python scripts/handoff.py prune   --cwd .            # archive (default)
python scripts/handoff.py prune   --cwd . --hard     # actually delete
```

Uninstall (restores nothing but removes our entries; a backup is written first):

```bash
python scripts/install.py --uninstall
```

## Configuration

Defaults live in the script — you only need a config file if you want to change
something. Copy the example and edit it:

```bash
cp config.example.json config.json
```

Placement, in order of precedence: `$HANDOFF_CONFIG` → `config.json` next to
`handoff.py` → `~/.handoff/config.json`. If none exists, the built-in defaults
apply, so a plain checkout works with zero setup.

```json
{
  "days": 30,
  "doc_names": ["交接.md", "HANDOFF.md"],
  "archive_dir": "交接归档",
  "state_dir": ".handoff",
  "max_depth": 6,
  "size_guard_kb": 96,
  "summary_limit": 120
}
```

`doc_names` is the only thing you need to change for a non-Chinese repo:

```json
{ "doc_names": ["HANDOFF.md"] }
```

## Design notes

**Why not just write to `CLAUDE.md`?** Because it mixes two different lifetimes. `CLAUDE.md` is *instructions* (changes rarely, read every turn); the handoff log is *state* (changes every turn, read once per session). Merging them makes both worse: one grows unbounded and gets truncated, the other gets noisy.

**Why a heuristic summary instead of an LLM call?** A summarizer costs a model round-trip on every turn, adds latency to a moment you're already waiting on, and can silently produce garbage. Taking the first two substantive lines of the final message is dumb, but it is *predictably* dumb — and you can correct it with `note`.

**Why archive instead of deleting?** The instinct to cap size by deletion is what turns a memory into a write-only log you stop trusting. Archiving keeps the main file at a readable 5–10 KB while the history stays greppable.

**Why is the doc not in `.gitignore` while `.handoff/` is?** The state directory holds only dedup hashes — machine-local noise. The doc itself is often worth committing: it becomes the project's decision log, reviewable in PRs.

Longer version, with the three failure modes that shaped the design:
[docs/why-not-claude-md.md](docs/why-not-claude-md.md) (中文).

## Known limitations

- **The summary can pick the wrong line.** It is a heuristic. `note` exists for that.
- **It runs on every turn.** If you work in a repo where every dirty file is painful, add the doc to `.git/info/exclude` (local, not committed).
- **It records *what happened*, not *how to do it*.** It does not replace `CLAUDE.md` / `AGENTS.md`; it complements them.
- **No semantic search.** If you want "recall what we said about X", pair it with a real memory tool. This is deliberately a flat log you can grep and diff.
- **One machine.** The file rides along with the project folder; if you don't sync the folder, you don't get sync. That's the trade for not depending on an account.

## Relation to `handoff-agent`

[handoff-agent](https://github.com/SeanYan9/handoff-agent) is the first take on the same problem (Aug 2026, JS hooks, Reasonix host): it fires on `PreCompact` at ~80% context and **lets the model decide what to write**. The idea wasn't wrong — the last link wasn't closed. Judgement and recording both lived in the model, so a forgetful turn lost the state, and it only ran under Reasonix.

This repo is the same idea, restructured: recording is taken out of the model's hands and given to the hook, and "only works under Reasonix" becomes "works under all three". The old repo stays as-is for reference.

## Tests

```bash
python tests/test_smoke.py
```

## Changelog

See [CHANGELOG.md](CHANGELOG.md). Current: `0.2.0`.

## License

MIT. See [LICENSE](LICENSE).

---

If this saved you one round of re-explaining your project, a star helps the next person find it.
