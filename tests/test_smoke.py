#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Smoke tests — stdlib only.  Run: python tests/test_smoke.py"""

import datetime as dt
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "scripts"))

import handoff as h  # noqa: E402


class SummaryTest(unittest.TestCase):
    def test_picks_substance_over_filler(self):
        msg = "好的，我来看看。\n\n## 结论\n把保留窗口从 15 天改成 30 天，并同步了六份 AGENTS.md。"
        out = h.make_summary(msg)
        self.assertIn("保留窗口", out)
        self.assertNotIn("好的", out)

    def test_drops_code_fences_and_tables(self):
        msg = "```python\nprint('noise')\n```\n| a | b |\n|---|---|\n| 1 | 2 |\n真正的一句话结论在这里。"
        out = h.make_summary(msg)
        self.assertIn("真正的一句话结论", out)
        self.assertNotIn("print", out)
        self.assertNotIn("|", out)

    def test_ignores_interrupt_placeholders(self):
        for s in ("Interrupted by user", "[Request interrupted by user]",
                  "Model returned no valid response"):
            self.assertEqual(h.make_summary(s), "", s)

    def test_truncates(self):
        out = h.make_summary("这是一句非常长的话。" * 50, limit=40)
        self.assertLessEqual(len(out), 41)


class DocumentTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="handoff-test-")
        self.proj = os.path.join(self.root, "proj")
        os.makedirs(self.proj)
        h.do_init(self.proj)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_init_creates_doc_and_state_ignore(self):
        self.assertTrue(os.path.isfile(os.path.join(self.proj, "交接.md")))
        self.assertTrue(os.path.isfile(os.path.join(self.proj, ".handoff", ".gitignore")))
        self.assertFalse(h.do_init(self.proj))          # never overwrite

    def test_append_is_idempotent_per_session(self):
        self.assertTrue(h.do_append(self.proj, "第一条结论", "abcd1234"))
        self.assertFalse(h.do_append(self.proj, "第一条结论", "abcd1234"))
        self.assertTrue(h.do_append(self.proj, "第二条结论", "abcd1234"))

    def test_find_doc_walks_up(self):
        deep = os.path.join(self.proj, "a", "b", "c")
        os.makedirs(deep)
        project, doc = h.find_doc(deep)
        self.assertEqual(os.path.abspath(project), os.path.abspath(self.proj))
        self.assertTrue(doc.endswith("交接.md"))

    def test_prune_archives_instead_of_deleting(self):
        doc = os.path.join(self.proj, "交接.md")
        old = (dt.date.today() - dt.timedelta(days=40)).isoformat()
        with open(doc, "a", encoding="utf-8") as f:
            f.write(f"- {old} 10:00 ｜ deadbeef ｜ 很久以前的一条\n")

        dropped, _ = h.do_prune(self.proj, days=30, hard=False)
        self.assertEqual(dropped, 1)

        with open(doc, encoding="utf-8") as f:
            self.assertNotIn("很久以前的一条", f.read())

        month = old[:7]
        archived = os.path.join(self.proj, "交接归档", f"交接-{month}.md")
        self.assertTrue(os.path.isfile(archived))
        with open(archived, encoding="utf-8") as f:
            self.assertIn("很久以前的一条", f.read())

        # a fresh entry survives the same window
        self.assertTrue(h.do_append(self.proj, "今天的一条", "abcd1234"))
        with open(doc, encoding="utf-8") as f:
            self.assertIn("今天的一条", f.read())

    def test_header_rewritten_on_each_write(self):
        h.do_append(self.proj, "触发一次重写", "")
        text = open(os.path.join(self.proj, "交接.md"), encoding="utf-8").read()
        self.assertEqual(text.count("- 滚动窗口："), 1)
        self.assertEqual(text.count("- 最后更新："), 1)


class HookPayloadTest(unittest.TestCase):
    def test_summary_from_transcript(self):
        import json
        root = tempfile.mkdtemp(prefix="handoff-jsonl-")
        try:
            p = os.path.join(root, "t.jsonl")
            with open(p, "w", encoding="utf-8") as f:
                f.write(json.dumps({"type": "user", "message": {"role": "user", "content": "hi"}}) + "\n")
                f.write(json.dumps({"type": "assistant", "message": {
                    "role": "assistant",
                    "content": [{"type": "text", "text": "从 transcript 里取到的结论"}]}}) + "\n")
            self.assertIn("transcript", h.summary_from_transcript(p))
        finally:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
