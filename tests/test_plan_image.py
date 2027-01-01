# -*- coding: utf-8 -*-
"""计划树图片卡片测试。"""
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for path in (os.path.dirname(ROOT), HERE):
    if path not in sys.path:
        sys.path.insert(0, path)

from fake_astrbot import install_fake_astrbot  # noqa: E402

install_fake_astrbot()

from ABot.plan_utils.constants import PlanSettings  # noqa: E402
from ABot.plan_utils.image_render import render_plan_tree_image  # noqa: E402
from ABot.plan_utils.service import PlanService  # noqa: E402
from ABot.plan_utils.store import PlanStore  # noqa: E402

TZ = ZoneInfo("Asia/Shanghai")


class PlanImageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="abot-plan-image-")
        self.now = datetime(2027, 1, 2, 1, 40, tzinfo=TZ)
        settings = PlanSettings.from_config(
            {"plan_timezone": "Asia/Shanghai", "plan_reply_language": "zh"}
        )
        self.service = PlanService(
            PlanStore(os.path.join(self.tmp, "plans.json")),
            settings,
            now_fn=lambda: self.now,
        )
        self.ctx = {
            "owner_id": "1782436063",
            "session": "aiocqhttp:FriendMessage:1782436063",
            "is_private": True,
            "group_id": "",
            "enforce_whitelist": True,
        }
        self.service.handle(
            "plan",
            "add 晓光计划 | why=把未知当作长夜 | what=逐域知晓",
            self.ctx,
        )
        self.service.handle(
            "plan", "add 短期计划 | parent=pl_000001", self.ctx
        )
        self.service.handle(
            "task", "add pl_000002 | title=任务一 | due=2027-02-01", self.ctx
        )
        self.service.handle(
            "task", "add pl_000002 | title=360度可视化手办➕智能音箱", self.ctx
        )
        self.service.handle("task", "done tk_000003", self.ctx)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_render_plan_tree_image(self):
        try:
            from PIL import Image
        except Exception as exc:
            self.skipTest(f"Pillow unavailable: {exc}")
        out_dir = os.path.join(self.tmp, "cards")
        try:
            path = render_plan_tree_image(
                self.service, self.ctx["owner_id"], "zh", self.now, out_dir
            )
        except RuntimeError as exc:
            self.skipTest(str(exc))
        self.assertTrue(os.path.isfile(path))
        self.assertGreater(os.path.getsize(path), 1000)
        with open(path, "rb") as fp:
            self.assertEqual(fp.read(8), b"\x89PNG\r\n\x1a\n")
        with Image.open(path) as image:
            self.assertEqual(image.width, 1000)
            self.assertGreater(image.height, 300)

    def test_image_render_setting(self):
        default = PlanSettings.from_config({})
        self.assertTrue(default.image_render)
        self.assertEqual(default.tree_render_mode, "text")
        self.assertEqual(default.task_list_render_mode, "text")
        self.assertEqual(default.reminder_list_render_mode, "text")
        configured = PlanSettings.from_config(
            {
                "plan_tree_render_mode": "image",
                "task_list_render_mode": "image",
                "reminder_list_render_mode": "image",
            }
        )
        self.assertEqual(configured.tree_render_mode, "image")
        self.assertEqual(configured.task_list_render_mode, "image")
        self.assertEqual(configured.reminder_list_render_mode, "image")
        self.assertFalse(
            PlanSettings.from_config({"plan_image_render": False}).image_render
        )

    def test_abot_detects_plan_tree_and_falls_back(self):
        import asyncio

        import ABot.main as main
        from ABot.plan_utils.image_render import _load_font

        try:
            _load_font(12)
        except Exception as exc:
            self.skipTest(f"no usable font: {exc}")

        class DummyBot:
            pass

        dummy = DummyBot()
        dummy.plan_settings = self.service.settings
        dummy.plan_service = self.service
        dummy.is_running = lambda: True
        dummy.on_plan = lambda args, ctx: self.service.handle(
            "plan", args, ctx
        )
        old_bot = main.bot
        main.bot = dummy
        try:
            image_ctx = dict(self.ctx)
            image_ctx["_plan_tree_image"] = True
            path = asyncio.run(
                main.ABot._image_result_path(
                    None, "计划树（2）\n[>] pl_000001 晓光计划", image_ctx
                )
            )
            self.assertIsNotNone(path)
            self.assertTrue(os.path.isfile(path))
            self.assertIsNone(
                asyncio.run(
                    main.ABot._image_result_path(
                        None, "计划树（2）\n[>] pl_000001 晓光计划", self.ctx
                    )
                )
            )
            self.assertIsNone(
                asyncio.run(
                    main.ABot._image_result_path(None, "普通回复", self.ctx)
                )
            )
            task_ctx = dict(self.ctx)
            task_text = self.service.handle("task", "list image", task_ctx)
            self.assertTrue(task_text.startswith("任务（"))
            task_path = asyncio.run(
                main.ABot._image_result_path(None, task_text, task_ctx)
            )
            self.assertIsNotNone(task_path)
            self.assertTrue(os.path.isfile(task_path))

            self.service.handle(
                "task", "remind tk_000004 2027-02-01 09:00", self.ctx
            )
            rem_ctx = dict(self.ctx)
            rem_text = self.service.handle("plan", "reminders image", rem_ctx)
            self.assertTrue(rem_text.startswith("提醒（"))
            rem_path = asyncio.run(
                main.ABot._image_result_path(None, rem_text, rem_ctx)
            )
            self.assertIsNotNone(rem_path)
            self.assertTrue(os.path.isfile(rem_path))

            # 关键字入口经 handle_message 后必须把图片标记传回调用方 ctx
            kw_ctx = dict(self.ctx)
            kw_text = asyncio.run(main.handle_message("plan tree image", kw_ctx))
            self.assertIn("计划树", kw_text)
            self.assertTrue(kw_ctx.get("_plan_tree_image"))
            kw_path = asyncio.run(
                main.ABot._image_result_path(None, kw_text, kw_ctx)
            )
            self.assertIsNotNone(kw_path)
            self.assertTrue(os.path.isfile(kw_path))
        finally:
            main.bot = old_bot


if __name__ == "__main__":
    unittest.main(verbosity=2)
