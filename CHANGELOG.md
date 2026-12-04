# Changelog

本文件格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，
版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [Unreleased]

## [0.2.0] - 2026-12-04

### Added

- **`PreCompact` 触发点。** 上下文压缩前先记一条——这一拍之后通常不会再有 `Stop`
  （压缩后对话继续，但被截掉的结论已经没了），只挂 `Stop` 会整段丢。条目带
  `（压缩前·auto|manual）` 标记，便于事后区分。
- **`SubagentStop` 支持。** 子任务结束也算一个可记录的节点。
- `install.py --events Stop` 可只装 `Stop`，兼容不认识 `PreCompact` 的客户端。
  `--uninstall` 现在按事件逐个清理，不再假定只有一组。
- `tests/test_smoke.py` 新增 7 条测试：并发写、`PreCompact` 去重、
  transcript 回退、未知事件忽略等，共 16 条。

### Fixed

- **并发写会静默丢条目。** 两个窗口（或一个窗口两条线程）同时收尾时，后写的
  那次替换会把先写的那行吞掉，全程没有任何报错。三个独立成因：
  1. 临时文件名只用 pid 命名——同一进程的两条线程 pid 相同，互相覆盖暂存文件，
     实测 12 条里丢了 6 条；
  2. 陈旧判断用 `(mtime_ns, size)`——Windows 的 mtime 延迟约 16 ms 才落盘，
     同一刻的两次写指纹完全相同，本该失败的检查通过了；
  3. 检查与 `os.replace` 之间有窗口，没有互斥。

  现在：临时文件名加 uuid 后缀；指纹改为内容 SHA-1；外层加 `O_CREAT|O_EXCL`
  锁文件（POSIX 与 Windows 都原子，超时 1.5 s 自动放行、10 s 判为陈旧锁可抢占）。
  锁拿不到时退化为无锁写，靠内容指纹兜底——钩子卡住 agent 的轮次，比丢一行更糟。
- `state.json` 读取未关文件句柄（ResourceWarning）。

### Changed

- **Python 下限 3.11 → 3.9。** 代码本身没有 3.11 特性，钉高版本只会挡住人。
  CI 覆盖 3.9–3.13。
- `install.py` 写入的钩子命令默认使用 `sys.executable`，不再写裸 `python`。
  Windows 上 `python` 常不在 PATH，装完静默失效，用户只会觉得"怎么不生效"。
- CI 把 3.9 的任务显式钉在 `ubuntu-22.04`：`ubuntu-latest` 已是 26.04，
  setup-python 没有 26.04 的 3.9 构建，job 会在 "Set up Python" 之前失败。

## [0.1.0] - 2026-12-04

首次发布。

### Added

- `Stop` 钩子：agent 说完话，向项目根目录的 `交接.md` 追加一行摘要。
- `handoff.py` 子命令：`init` / `hook` / `note` / `status` / `prune` / `doctor`。
- 归档而非删除：超窗口条目移入 `交接归档/YYYY-MM.md`，主文件保持在 5–10 KB。
- `install.py`：自动识别 Claude Code / CodeBuddy / WorkBuddy，写前备份 `settings.json`。
- 纯标准库，零依赖；三平台 CI。
