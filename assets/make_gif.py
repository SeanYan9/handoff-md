#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Render assets/demo.gif — the 10-second demo that carries this repo.

This is a *rendered* animation, not a screen recording: every string drawn
here is copied from a real run (the summary line is the one in 交接.md, the
hook banner is what `handoff.py hook` prints). Rendering keeps the file small,
keeps the text editable, and makes it reproducible on any machine.

To replace it with a real recording, see assets/README.md.

    python assets/make_gif.py            # writes assets/demo.gif
"""

import os

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "demo.gif")

W, H = 760, 300
BG = (13, 17, 23)
BAR = (22, 27, 34)
FG = (201, 209, 217)
DIM = (110, 118, 129)
GREEN = (63, 185, 80)
BLUE = (88, 166, 255)
YELLOW = (229, 192, 123)
PANEL = (22, 46, 28)

F_MONO = "C:/Windows/Fonts/consola.ttf"
F_CJK = "C:/Windows/Fonts/msyh.ttc"

ASK = "保留窗口改成 30 天，顺手同步一下 AGENTS.md"
SUMMARY = "把保留窗口从 15 天改成 30 天，并同步了六份 AGENTS.md。"
EDITED = "config.json · AGENTS.md ×6"
ENTRY = "- 2026-12-04 09:48 ｜ abcd1234 ｜ " + SUMMARY
URL = "github.com/SeanYan9/handoff-md"


def _f(path, size):
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


MONO, MONO_S = _f(F_MONO, 16), _f(F_MONO, 13)
CJK, CJK_S = _f(F_CJK, 17), _f(F_CJK, 14)
CJK_SS = _f(F_CJK, 15)


def has_cjk(s):
    return any("\u4e00" <= ch <= "\u9fff" for ch in s)


def pick(s, small=False, tiny=False):
    if has_cjk(s):
        return CJK_SS if tiny else (CJK_S if small else CJK)
    return MONO_S if (small or tiny) else MONO


def text(d, xy, s, fill, small=False, tiny=False):
    d.text(xy, s, font=pick(s, small, tiny), fill=fill)


def wrap(s, max_w, f):
    """Greedy wrap that does not split an ASCII word across lines."""
    out, cur = [], ""
    for ch in s:
        if d_width(cur + ch, f) <= max_w:
            cur += ch
            continue
        cut = len(cur)
        if ch.isascii() and ch != " ":
            while cut > 0 and cur[cut - 1].isascii() and cur[cut - 1] != " ":
                cut -= 1
        if cut <= 0:
            cut = len(cur)
        out.append(cur[:cut])
        cur = cur[cut:] + ch
    if cur:
        out.append(cur)
    return out


_MEASURE = ImageDraw.Draw(Image.new("RGB", (10, 10)))


def d_width(s, f):
    return _MEASURE.textlength(s, font=f)


def chrome(d, title):
    d.rectangle([0, 0, W, 30], fill=BAR)
    for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        d.ellipse([14 + i * 18, 11, 24 + i * 18, 21], fill=c)
    tw = d_width(title, pick(title, small=True))
    d.text(((W - tw) / 2, 8), title, font=pick(title, small=True), fill=DIM)


def frame(scene, typed, reveal, cursor_on, hl):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    if scene == 1:
        chrome(d, "claude-code  ·  my-project")

        text(d, (26, 50), ">", BLUE)
        text(d, (44, 48), ASK, DIM)
        y = 86
        text(d, (26, y), "●", GREEN)
        for i, ln in enumerate(wrap(typed, W - 90, CJK)):
            text(d, (48, y + i * 30), ln, FG)
        if cursor_on and typed:
            lines = wrap(typed, W - 90, CJK)
            last = lines[-1]
            w = d_width(last, CJK)
            top = y + (len(lines) - 1) * 30
            d.rectangle([49 + w, top + 2, 57 + w, top + 22], fill=GREEN)

        if reveal:
            text(d, (44, 132), "edited · " + EDITED, DIM, "small")
            text(d, (26, 186), "$", BLUE, "small")
            text(d, (42, 186), "cat 交接.md", DIM, "small")
            d.line([26, H - 54, W - 26, H - 54], fill=(33, 38, 45))
            text(d, (26, H - 38), "●", GREEN, "small")
            text(d, (42, H - 36), "Stop hook fired", FG, "small")
            text(d, (172, H - 36), "· 0 tokens · no model call · exit 0", DIM, "small")

    else:
        chrome(d, "交接.md")
        text(d, (26, 48), "## 当前状态", YELLOW)
        text(d, (26, 74), "v0.1 已发布 → " + URL, FG, "small")
        text(d, (26, 108), "## 滚动日志", YELLOW)

        lines = wrap(ENTRY, W - 76, CJK_SS)
        y = 138
        if hl:
            d.rectangle([16, y - 6, W - 16, y + 26 * len(lines)], fill=PANEL)
            d.rectangle([16, y - 6, 19, y + 26 * len(lines)], fill=GREEN)
        for ln in lines:
            text(d, (32, y), ln, GREEN, tiny=True)
            y += 26

        if cursor_on and reveal:
            d.rectangle([32, y + 4, 36, y + 24], fill=GREEN)

        d.line([26, H - 54, W - 26, H - 54], fill=(33, 38, 45))
        text(d, (26, H - 38), "appended by the hook, not by the model", DIM, "small")
        tw = d_width(URL, MONO_S)
        d.text((W - 26 - tw, H - 38), URL, font=MONO_S, fill=BLUE)

    return img


def build():
    frames, delays = [], []

    # phase 1 — the model finishes a turn, text types out
    n1 = 26
    for i in range(n1):
        k = int(len(SUMMARY) * (i + 1) / n1)
        frames.append(frame(1, SUMMARY[:k], False, i % 6 < 3, False))
        delays.append(75)

    # phase 2 — hold, hook banner appears
    for i in range(10):
        frames.append(frame(1, SUMMARY, True, i % 4 < 2, False))
        delays.append(110)

    # phase 3 — switch to the doc
    for _ in range(3):
        frames.append(Image.new("RGB", (W, H), BG))
        delays.append(60)

    # phase 4 — the new line lands
    for i in range(12):
        frames.append(frame(2, "", True, i % 6 < 4, True))
        delays.append(110)

    # phase 5 — settle, cursor keeps blinking
    for i in range(22):
        frames.append(frame(2, "", True, i % 5 < 3, True))
        delays.append(130)

    frames[0].save(
        OUT,
        save_all=True,
        append_images=frames[1:],
        duration=delays,
        loop=0,
        optimize=True,
        disposal=2,
    )
    print(f"{OUT}  {len(frames)} frames  {os.path.getsize(OUT) / 1024:.0f} KB")


if __name__ == "__main__":
    build()
