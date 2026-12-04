# handoff —— 给 AI 编码助手用的「收尾自动记账」钩子

[English](README.md) · **简体中文**

每次开新对话，AI 对你的项目一无所知。`CLAUDE.md` / `AGENTS.md` 本来能救，但它们靠人手维护 —— 没人坚持得下来。于是项目的状态随会话一起死掉，换台机器、换个账号、换个客户端，一切都要重新讲一遍。

`handoff` 用一个机械规则替代「靠模型自己记得」：

> **每次 AI 说完话，往项目根目录的一个 markdown 文件里追加一行。**

不消耗 token、不调模型、不需要同步服务。文件就在项目文件夹里，所以任何客户端、任何账号、任何打开这个文件夹的机器，看到的都是同一份状态。

```markdown
## 滚动日志

- 2026-12-04 09:48 ｜ abcd1234 ｜ 把保留窗口从 15 天改成 30 天，并同步了六份 AGENTS.md。
- 2026-12-04 14:02 ｜ abcd1234 ｜ 定位到 Code 31 是显卡节点损坏，pnputil 删除重扫后恢复。
- 2026-12-05 10:31 ｜ ef901234 ｜ 报价定三档：诊断 800 / 修复 2500 / 全程 4000。
```

文件上半部分归你：当前状态、待办、关键决策。脚本永远不碰。只有下半部分的滚动日志是机器维护的。

![AI 说完一轮，文档里多一行](assets/demo.gif)

## 它到底解决了什么

```
AI 说完一轮
      │
      ▼
Stop 钩子  ──stdin──▶  handoff.py hook
      │                    │
      │                    ├─ 从 cwd 向上找最近的 交接.md
      │                    ├─ 把最后一条回答压成一行
      │                    ├─ 追加上去（同一会话重复则跳过）
      │                    └─ 超期条目移入 交接归档/YYYY-MM.md
      ▼
永远 exit 0。钩子不能弄坏 AI 的这一轮。
```

三件事是关键：

1. **零成本、确定性。** 回路里没有大模型，所以它不会忘、不会编、不花钱。
2. **只归档，不删除。** 超过窗口的条目**移动**到按月分的归档文件。主文件保持可读，历史一条不丢。真删要显式加 `--hard`。
3. **一个项目一个文件，放在项目里。** 不在应用数据库，不绑云账号。谁打开这个文件夹，谁就拿到同一份状态。

## 兼容性

几家的钩子载荷形状一致，所以一份脚本通吃：

| 客户端 | 钩子事件 | `last_assistant_message` |
|---|---|---|
| Claude Code | `Stop` / `SubagentStop` / `PreCompact` | 有（官方字段） |
| CodeBuddy | `Stop` | 有 |
| WorkBuddy | `Stop` | 有 |

`PreCompact` 比看上去重要：它在上下文**被压缩之前**触发，而压缩之后不会再有一次
`Stop` —— 也就是说，一轮对话如果是被压缩结束的，只挂 `Stop` 就会整段丢掉。
这样写进去的条目带 `（压缩前·auto）` 标记。不认识这个事件的老客户端，
用 `install.py --events Stop` 只装 `Stop`。

如果某个客户端没传 `last_assistant_message`，脚本会退回解析 `transcript_path`（JSONL）的尾部，老版本也能用。

只要求 Python 3.9+（在 3.9–3.13 上测过），无第三方依赖。

## 30 秒上手

```bash
git clone https://github.com/SeanYan9/handoff-md.git
cd handoff-md

# 1. 注册钩子（自动探测已安装的客户端，并先备份 settings.json）
python scripts/install.py --dry-run      # 先看一眼要改什么
python scripts/install.py                # 再真写

# 2. 给项目建交接文档
python scripts/handoff.py init --cwd /你的/项目/路径

# 3. 重启客户端，然后自检
python scripts/handoff.py doctor --cwd /你的/项目/路径
```

不想装钩子，也可以手动记账：

```bash
python scripts/handoff.py note    --cwd . --text "决定放弃 15 天窗口"
python scripts/handoff.py status  --cwd .
python scripts/handoff.py prune   --cwd .            # 归档（默认）
python scripts/handoff.py prune   --cwd . --hard     # 真删
```

卸载钩子（会先备份 settings.json，只删自己的条目）：

```bash
python scripts/install.py --uninstall
```

## 配置

**开箱即用，不改配置也能跑** —— 默认值内置在脚本里。要改才需要建配置文件：

```bash
cp config.example.json config.json
```

查找顺序：`$HANDOFF_CONFIG` → `handoff.py` 同目录的 `config.json` → `~/.handoff/config.json`。
三处都没有就走内置默认值，所以直接 clone 下来零配置可用。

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

非中文仓库只需改一行：

```json
{ "doc_names": ["HANDOFF.md"] }
```

## 为什么这样设计

**为什么不直接写进 `CLAUDE.md`？** 因为那是两种寿命不同的东西。`CLAUDE.md` 是**指令**（很少变，每轮都读）；交接日志是**状态**（每轮都变，进会话时读一次）。混在一起两边都坏：一个无限膨胀直到被截断，一个被噪声淹没。

**为什么摘要用启发式而不是调模型？** 调模型意味着每轮一次往返、一段你已经等着的延迟，而且它可能悄悄产出一段废话。取最后一条回答的前两行确实很笨，但它是**可预测地笨** —— 抓错了，用 `note` 补一句就行。

**为什么归档而不删除？** 「为了控制体积而删除」正是让一份记忆退化成「只写不读」的原因。归档让主文件稳定在 5–10 KB，同时历史仍然可 grep。

**为什么 `.handoff/` 进 gitignore，而文档本身不进？** 状态目录里只有去重哈希，纯本机噪声。文档本身往往值得提交 —— 它会变成这个项目的决策日志，能在 PR 里 review。

展开版（三个失败模式是怎么逼出这套设计的）：[docs/why-not-claude-md.md](docs/why-not-claude-md.md)。

## 已知局限（别期待它做不到的事）

- **摘要可能抓错行。** 启发式的通病。用 `note` 手动纠。
- **每轮都会改一次文件。** 如果你在意 git 工作区干净，把文档加进 `.git/info/exclude`（仅本地，不提交）。
- **它记的是「发生了什么」，不是「该怎么做」。** 它不替代 `CLAUDE.md` / `AGENTS.md`，是补位。
- **没有语义检索。** 想要「回忆我们上次聊 X 说了啥」，那是另一类记忆工具的事。这里刻意是一个可 grep、可 diff 的平铺日志。
- **单机。** 文件跟着项目文件夹走；不同步文件夹就没有同步。这是不依赖账号的代价。

## 与 handoff-agent 的关系

[handoff-agent](https://github.com/SeanYan9/handoff-agent) 是同一问题的第一版实现（2026-08，JS hooks，面向 Reasonix 宿主）：靠 `PreCompact` 在上下文到 80% 时触发，**由模型自己判断该写什么**。它的问题不是思路错，而是最后一个环节不闭合 —— 判断和记录都压在模型身上，模型忘了就没了，而且只在 Reasonix 里能跑。

这个仓库是同一套想法的重构：把"记录"从模型手里拿走，交给钩子机械执行；把"只在 Reasonix 能跑"改成"三家通用"。老仓库保留原样作为历史参考。

## 测试

```bash
python tests/test_smoke.py
```

## 更新日志

见 [CHANGELOG.md](CHANGELOG.md)。当前版本 `0.2.0`。

## 许可证

MIT，见 [LICENSE](LICENSE)。

---

如果这东西帮你省下了一次「重新讲一遍项目」，点个 star 能让下一个遇到同样问题的人找到它。
