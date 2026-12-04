# assets

## demo.gif

7 秒，760×300，448 KB，无限循环。展示一件事：agent 说完一句 → 文档里多一行。

**它是渲染出来的，不是录屏。** 每一行字都取自真实运行（摘要那行就是本仓库 `交接.md` 里的条目，`Stop hook fired · 0 tokens` 那行是 `handoff.py hook` 的实打印），但画面由 `make_gif.py` 用 Pillow 逐帧画出来。三个理由：

- 体积可控：同长度的录屏 GIF 一般 2–4 MB，README 首屏会卡
- 文字可改：改 `make_gif.py` 顶部的 `SUMMARY` / `ENTRY` 就能重出，不用重录
- 可复现：任何人 `python assets/make_gif.py` 都能得到一样的结果

```bash
python assets/make_gif.py     # 需要 Pillow（仅此脚本需要，主程序仍是纯 stdlib）
```

依赖两个 Windows 字体（`consola.ttf` / `msyh.ttc`）。在 macOS / Linux 上改 `F_MONO` / `F_CJK` 为本地路径即可，例如 `/System/Library/Fonts/Menlo.ttc` 和 `/System/Library/Fonts/PingFang.ttc`。

## 换成真录屏

真录屏的说服力高于渲染图，值得换。录制要求：

| 项 | 值 | 原因 |
|---|---|---|
| 时长 | ≤ 10 秒 | 超过就没人看完 |
| 宽度 | 760–900 px | GitHub README 正文宽约 880 px |
| 体积 | ≤ 800 KB | 再大移动端加载明显 |
| 循环 | 无限 | 静态截图无法表达"多了一行" |
| 内容 | 只拍一次「说完 → 多一行」 | 不要拍安装过程，那是 README 正文的事 |

录制步骤（Windows，ScreenToGif）：

1. `python scripts/handoff.py init --cwd C:/tmp/demo`，把 `C:/tmp/demo` 用编辑器打开
2. 打开 ScreenToGif → 录像机 → 区域选终端 + 编辑器两块，约 760×300
3. 在终端里触发一次 `handoff.py hook`（喂一条假 payload），或直接在 agent 里说一句话
4. 切到编辑器，停 2 秒让新增那行被看见
5. 停止 → 编辑器里删掉多余帧 → 另存为 GIF，帧率 10–12 fps
6. 覆盖 `assets/demo.gif`，同时删掉 `make_gif.py`，避免两份实现并存

macOS 用 Kap 或 LICEcap，Linux 用 Peek，要求同上。

## 插入位置

`README.md` 与 `README.zh-CN.md` 都在第一段之后、`## How it works` 之前：

```markdown
![demo](assets/demo.gif)
```
