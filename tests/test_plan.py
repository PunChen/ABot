# -*- coding: utf-8 -*-
"""计划管理系统测试：解析 / 存储 / 权限 / 计划任务 / 提醒 / 导入导出 / NL 路由 / 调度器。"""
import asyncio
import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from ABot.command_utils.Command import Command
from ABot.plan_utils import commands as cmd_registry
from ABot.plan_utils.constants import PlanSettings, SCHEMA_VERSION
from ABot.plan_utils.errors import PlanError
from ABot.plan_utils.parser import parse_command, parse_time
from ABot.plan_utils.router import PlanRouter
from ABot.plan_utils.scheduler import ReminderScheduler
from ABot.plan_utils.service import PlanService
from ABot.plan_utils.store import PlanStore

TZ = ZoneInfo("Asia/Shanghai")


class FakeProvider:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    async def generate(self, system_prompt, prompt, umo=None):
        self.calls.append({"system": system_prompt, "prompt": prompt, "umo": umo})
        if not self.responses:
            return None
        return self.responses.pop(0)


class SlowProvider:
    async def generate(self, system_prompt, prompt, umo=None):
        await asyncio.sleep(1)
        return '{"actions": []}'


class FakeContext:
    def __init__(self, fail=False):
        self.sent = []
        self.fail = fail

    async def send_message(self, session, chain):
        if self.fail:
            raise RuntimeError("send failed")
        self.sent.append((session, chain))
        return True


class FalseContext:
    async def send_message(self, session, chain):
        return False


class KeywordParseTest(unittest.TestCase):
    def test_namespace_aliases(self):
        self.assertEqual(Command.match("plan add x")[0], Command.PLAN)
        self.assertEqual(Command.match("计划 添加 x")[0], Command.PLAN)
        self.assertEqual(Command.match("task list")[0], Command.TASK)
        self.assertEqual(Command.match("任务 列表")[0], Command.TASK)

    def test_subcommand_aliases(self):
        self.assertEqual(cmd_registry.resolve_subcommand("plan", "添加"), "add")
        self.assertEqual(cmd_registry.resolve_subcommand("plan", "新建"), "add")
        self.assertEqual(cmd_registry.resolve_subcommand("plan", "删除"), "del")
        self.assertEqual(cmd_registry.resolve_subcommand("plan", "取消提醒"), "unremind")
        self.assertEqual(cmd_registry.resolve_subcommand("task", "开始"), "start")
        self.assertEqual(cmd_registry.resolve_subcommand("task", "解除阻塞"), "unblock")

    def test_field_aliases(self):
        self.assertEqual(cmd_registry.normalize_field_key("截止"), "due")
        self.assertEqual(cmd_registry.normalize_field_key("优先级"), "priority")
        self.assertEqual(cmd_registry.normalize_field_key("标签"), "tags")
        self.assertEqual(cmd_registry.normalize_field_key("周期"), "repeat")

    def test_parse_plan_add(self):
        sub, args = parse_command(
            "plan", "添加 每周写周报 | 截止=2027-01-10 | 优先级=2 | 标签=work,home"
        )
        self.assertEqual(sub, "add")
        self.assertEqual(args["title"], "每周写周报")
        self.assertEqual(args["due"], "2027-01-10")
        self.assertEqual(args["priority"], 2)
        self.assertEqual(args["tags"], ["work", "home"])

    def test_parse_5w1h_fields(self):
        sub, args = parse_command(
            "plan",
            "add 学英语 | 为什么=提升工作能力 | 做什么=能流利交流 | 谁=1782436063,2222 "
            "| 何时=每天晚上 | 何地=家里 | 如何=每天背单词",
        )
        self.assertEqual(sub, "add")
        self.assertEqual(args["why"], "提升工作能力")
        self.assertEqual(args["what"], "能流利交流")
        self.assertEqual(args["who"], ["1782436063", "2222"])
        self.assertEqual(args["when"], "每天晚上")
        self.assertEqual(args["where"], "家里")
        self.assertEqual(args["how"], "每天背单词")
        sub, args = parse_command(
            "task", "add pl_000001 | 标题=第一周 | 目标=写初稿 | 过程=列大纲、写正文 | 谁=2222"
        )
        self.assertEqual(args["what"], "写初稿")
        self.assertEqual(args["how"], "列大纲、写正文")
        self.assertEqual(args["who"], ["2222"])

    def test_parse_task_add(self):
        sub, args = parse_command(
            "task", "add pl_000001 | 标题=第一周 | due=2027-01-05 | note=初稿"
        )
        self.assertEqual(sub, "add")
        self.assertEqual(args["plan_id"], "pl_000001")
        self.assertEqual(args["title"], "第一周")
        self.assertEqual(args["note"], "初稿")

    def test_parse_subplan_fields(self):
        sub, args = parse_command("plan", "add 口语 | 父计划=pl_000001")
        self.assertEqual(sub, "add")
        self.assertEqual(args["parent_plan_id"], "pl_000001")
        sub, args = parse_command("plan", "edit pl_000002 | parent=")
        self.assertEqual(sub, "edit")
        self.assertEqual(args["parent_plan_id"], "")
        self.assertEqual(parse_command("plan", "tree")[0], "tree")
        self.assertEqual(parse_command("plan", "计划树")[0], "tree")
        self.assertEqual(parse_command("plan", "tree image")[1]["mode"], "image")
        self.assertEqual(parse_command("plan", "计划树 图")[1]["mode"], "image")
        self.assertEqual(parse_command("plan", "tree 文本")[1]["mode"], "text")
        with self.assertRaises(PlanError):
            parse_command("plan", "tree video")
        self.assertEqual(parse_command("task", "list image")[1]["mode"], "image")
        parsed = parse_command("task", "list all image")[1]
        self.assertEqual(parsed["view"], "all")
        self.assertEqual(parsed["mode"], "image")
        self.assertEqual(parse_command("task", "列表 图片")[1]["mode"], "image")
        self.assertEqual(
            parse_command("plan", "reminders image")[1]["mode"], "image"
        )
        self.assertEqual(
            parse_command("task", "remind list 图片")[1]["mode"], "image"
        )
        self.assertEqual(parse_command("task", "convert tk_000018")[0], "convert")
        self.assertEqual(parse_command("task", "转换 tk_000018")[0], "convert")
        self.assertEqual(parse_command("plan", "convert pl_000001")[0], "convert")
        self.assertEqual(parse_command("plan", "转换 pl_000001")[0], "convert")

    def test_parse_temp_task_and_reminder_list(self):
        sub, args = parse_command("task", "add")
        self.assertEqual(sub, "add")
        self.assertNotIn("plan_id", args)
        sub, args = parse_command("task", "add 临时任务 | 目标=买牛奶")
        self.assertEqual(args["title"], "临时任务")
        self.assertEqual(args["what"], "买牛奶")
        self.assertNotIn("plan_id", args)
        for text in ("reminders", "提醒列表", "remind list"):
            self.assertEqual(parse_command("plan", text)[0], "reminders")
        self.assertEqual(parse_command("task", "reminders")[0], "reminders")

    def test_parse_list_views(self):
        sub, args = parse_command("plan", "列表 逾期")
        self.assertEqual((sub, args["view"]), ("list", "overdue"))
        sub, args = parse_command("task", "列表 pl_000001")
        self.assertEqual((sub, args["plan_id"]), ("list", "pl_000001"))
        sub, args = parse_command("task", "列表 进行中")
        self.assertEqual(args["view"], "in_progress")

    def test_parse_remind_and_off(self):
        sub, args = parse_command(
            "plan", "提醒 tk_000002 2027-01-05 10:00 | 周期=每周 | until=2027-02-01"
        )
        self.assertEqual(sub, "remind")
        self.assertEqual(args["id"], "tk_000002")
        self.assertEqual(args["time"], "2027-01-05 10:00")
        self.assertEqual(args["repeat"], "weekly")
        self.assertEqual(args["until"], "2027-02-01")
        sub, args = parse_command("plan", "提醒 off pl_000001")
        self.assertEqual(sub, "unremind")
        self.assertEqual(args["id"], "pl_000001")

    def test_parse_remind_without_target(self):
        sub, args = parse_command(
            "plan", "remind | time=2027-01-02 09:00 | title=打字"
        )
        self.assertEqual(sub, "remind")
        self.assertEqual(args["time"], "2027-01-02 09:00")
        self.assertEqual(args["title"], "打字")
        self.assertNotIn("id", args)
        sub, args = parse_command("plan", "remind 23:21 | title=打字")
        self.assertEqual(args["time"], "23:21")
        self.assertEqual(args["title"], "打字")

    def test_relative_minutes_hours(self):
        now = datetime(2027, 1, 1, 12, 0, tzinfo=TZ)
        self.assertEqual(parse_time("+1m", TZ, now), now + timedelta(minutes=1))
        self.assertEqual(parse_time("+2h", TZ, now), now + timedelta(hours=2))
        self.assertEqual(parse_time("+30分钟", TZ, now), now + timedelta(minutes=30))

    def test_parse_edit_and_done_note(self):
        sub, args = parse_command("plan", "编辑 pl_000001 | 备注=更新备注")
        self.assertEqual((sub, args["note"]), ("edit", "更新备注"))
        sub, args = parse_command("task", "更新 tk_000002 | 备注=新备注")
        self.assertEqual((sub, args["note"]), ("edit", "新备注"))
        sub, args = parse_command("task", "完成 tk_000002 顺利")
        self.assertEqual((sub, args["note"]), ("done", "顺利"))
        sub, args = parse_command("task", "阻塞 tk_000002 等审批")
        self.assertEqual((sub, args["reason"]), ("block", "等审批"))

    def test_parse_invalid(self):
        with self.assertRaises(PlanError):
            parse_command("plan", "不存在的子命令")
        with self.assertRaises(PlanError):
            parse_command("plan", "add 标题 | 未知字段=1")
        with self.assertRaises(PlanError):
            parse_command("plan", "show")

    def test_plan_add_without_title(self):
        sub, args = parse_command("plan", "add")
        self.assertEqual(sub, "add")
        self.assertNotIn("title", args)
        sub, args = parse_command("plan", "添加 | 截止=2027-01-10")
        self.assertEqual(args.get("due"), "2027-01-10")

    def test_time_parsing(self):
        now = datetime(2027, 1, 1, 12, 0, tzinfo=TZ)
        self.assertEqual(parse_time("2027-01-10", TZ, now).strftime("%H:%M"), "23:59")
        self.assertEqual(parse_time("今天", TZ, now).day, 1)
        self.assertEqual(parse_time("明天", TZ, now).day, 2)
        self.assertEqual(parse_time("+3d", TZ, now).day, 4)
        self.assertEqual(parse_time("2027-01-05 10:30", TZ, now).hour, 10)
        with self.assertRaises(PlanError):
            parse_time("不是时间", TZ, now)
        with self.assertRaises(PlanError):
            parse_time("08:00", TZ, now, allow_time_only=True)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="abot-plan-store-")
        self.path = os.path.join(self.tmp, "plans.json")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_ids_and_persistence(self):
        store = PlanStore(self.path)
        pid = store.next_id("pl_")
        self.assertEqual(pid, "pl_000001")
        store.put_plan({"id": pid, "owner_id": "u1", "title": "t"})
        store.save()
        store2 = PlanStore(self.path)
        self.assertEqual(store2.get_plan(pid)["title"], "t")
        self.assertEqual(store2.next_id("tk_"), "tk_000002")

    def test_corrupt_backup(self):
        with open(self.path, "w", encoding="utf-8") as fp:
            fp.write("{broken")
        store = PlanStore(self.path)
        self.assertEqual(store.all_plans(), {})
        backups = [n for n in os.listdir(self.tmp) if ".corrupt." in n]
        self.assertEqual(len(backups), 1)

    def test_schema_too_new_read_only(self):
        with open(self.path, "w", encoding="utf-8") as fp:
            json.dump({"schema_version": SCHEMA_VERSION + 1, "plans": {}}, fp)
        store = PlanStore(self.path)
        store.load()
        self.assertTrue(store.read_only)
        with self.assertRaises(PlanError):
            store.save()


class BaseServiceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="abot-plan-svc-")
        self.path = os.path.join(self.tmp, "plans.json")
        self.now = datetime(2027, 1, 1, 12, 0, tzinfo=TZ)
        self.settings = PlanSettings.from_config(
            {
                "plan_timezone": "Asia/Shanghai",
                "plan_reply_language": "zh",
                "plan_private_whitelist": ["1782436063"],
                "plan_group_whitelist": ["999"],
                "plan_llm_max_retries": 1,
                "plan_llm_timeout_s": 2,
                "plan_llm_confidence_threshold": 0.6,
                "plan_max_reminders_per_item": 2,
            }
        )
        self.store = PlanStore(self.path)
        self.service = PlanService(
            self.store, self.settings, now_fn=lambda: self.now
        )
        self.ctx = {
            "owner_id": "1782436063",
            "session": "aiocqhttp:FriendMessage:1782436063",
            "is_private": True,
            "group_id": "",
            "enforce_whitelist": True,
        }
        self.other_ctx = dict(self.ctx, owner_id="2222")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add_plan(self, text="add 每周写周报", ctx=None):
        reply = self.service.handle("plan", text, ctx or self.ctx)
        self.assertIsInstance(reply, str)
        return reply


class PermissionTest(BaseServiceTest):
    def test_private_whitelist(self):
        allowed = self.service.handle("plan", "add 周报", self.ctx)
        self.assertIn("已添加计划", allowed)
        denied = self.service.handle("plan", "add 周报", self.other_ctx)
        self.assertIn("无权限", denied)
        self.assertEqual(len(self.store.all_plans()), 1)

    def test_group_whitelist(self):
        group_ok = dict(self.ctx, is_private=False, group_id="999")
        reply = self.service.handle("plan", "add 群计划", group_ok)
        self.assertIn("已添加计划", reply)
        group_bad = dict(self.ctx, is_private=False, group_id="111")
        self.assertIsNone(self.service.handle("plan", "add 群计划", group_bad))

    def test_group_owner_isolation(self):
        group_ok = dict(self.ctx, is_private=False, group_id="999")
        self.service.handle("plan", "add 我的计划", group_ok)
        plan_id = list(self.store.all_plans().keys())[0]
        other = dict(group_ok, owner_id="2222")
        reply = self.service.handle("plan", f"show {plan_id}", other)
        self.assertIn("未找到", reply)

    def test_cli_without_enforcement(self):
        ctx = dict(self.ctx, owner_id="local")
        ctx.pop("enforce_whitelist")
        reply = self.service.handle("plan", "add CLI", ctx)
        self.assertIn("已添加计划", reply)


class PlanCrudTest(BaseServiceTest):
    def test_add_list_show(self):
        reply = self.add_plan("add 每周写周报 | due=2027-01-10 | prio=1 | tag=work")
        self.assertIn("pl_000001", reply)
        self.assertIn("每周写周报", reply)
        listing = self.service.handle("plan", "list", self.ctx)
        self.assertIn("pl_000001", listing)
        self.assertIn("#work", listing)
        show = self.service.handle("plan", "show pl_000001", self.ctx)
        self.assertIn("每周写周报", show)
        self.assertIn("进行中", show)
        self.assertIn("截止 2027-01-10", show)

    def test_chinese_and_english_keywords_same_result(self):
        r1 = self.service.handle("plan", "添加 中文计划", self.ctx)
        self.assertIn("已添加计划", r1)
        self.service.handle("plan", "lang en", self.ctx)
        r2 = self.service.handle("plan", "add English plan", self.ctx)
        self.assertIn("Plan added", r2)
        self.assertEqual(len(self.store.all_plans()), 2)

    def test_edit_and_clear_due(self):
        self.add_plan("add 计划 | due=2027-01-10 | prio=2 | tag=a")
        reply = self.service.handle("plan", "edit pl_000001 | 截止= | 优先级=1 | 标题=新标题", self.ctx)
        self.assertIn("已更新计划", reply)
        plan = self.store.get_plan("pl_000001")
        self.assertIsNone(plan["due_at"])
        self.assertEqual(plan["priority"], 1)
        self.assertEqual(plan["title"], "新标题")
        empty = self.service.handle("plan", "edit pl_000001", self.ctx)
        self.assertIn("没有要修改的字段", empty)

    def test_plan_add_default_title(self):
        reply = self.service.handle("plan", "add", self.ctx)
        self.assertIn("已添加计划", reply)
        self.assertIn("新计划", reply)
        plan = list(self.store.all_plans().values())[0]
        self.assertEqual(plan["title"], "新计划")

    def test_plan_add_5w1h_fields_and_defaults(self):
        reply = self.service.handle(
            "plan",
            "add 学英语 | why=提升工作能力 | what=能流利交流 | who=1782436063,2222 "
            "| when=每天晚上 | where=家里 | how=每天背单词",
            self.ctx,
        )
        self.assertIn("已添加计划", reply)
        plan = self.store.get_plan("pl_000001")
        self.assertEqual(plan["why"], "提升工作能力")
        self.assertEqual(plan["what"], "能流利交流")
        self.assertEqual(plan["who"], ["1782436063", "2222"])
        self.assertEqual(plan["when"], "每天晚上")
        self.assertEqual(plan["where"], "家里")
        self.assertEqual(plan["how"], "每天背单词")
        self.assertNotIn("plan_type", plan)
        self.assertFalse(plan["is_default"])
        show = self.service.handle("plan", "show pl_000001", self.ctx)
        self.assertIn("为什么：提升工作能力", show)
        self.assertIn("如何：每天背单词", show)

    def test_plan_who_defaults_to_creator(self):
        self.add_plan("add 默认负责人")
        plan = self.store.get_plan("pl_000001")
        self.assertEqual(plan["who"], ["1782436063"])

    def test_plan_edit_5w_fields(self):
        self.add_plan()
        reply = self.service.handle(
            "plan",
            "edit pl_000001 | 为什么=原因 | 做什么=目标 | 谁=2222 "
            "| 何时=明天 | 何地=办公室 | 如何=分三步",
            self.ctx,
        )
        self.assertIn("已更新计划", reply)
        plan = self.store.get_plan("pl_000001")
        self.assertEqual(plan["why"], "原因")
        self.assertEqual(plan["what"], "目标")
        self.assertEqual(plan["who"], ["2222"])
        self.assertEqual(plan["when"], "明天")
        self.assertEqual(plan["where"], "办公室")
        self.assertEqual(plan["how"], "分三步")

    def test_task_what_how_who_fields(self):
        self.add_plan()
        reply = self.service.handle(
            "task",
            "add pl_000001 | 标题=任务一 | 目标=完成初稿 | 过程=先写大纲再写正文 | 谁=2222",
            self.ctx,
        )
        self.assertIn("tk_000002", reply)
        task = self.store.get_task("tk_000002")
        self.assertEqual(task["what"], "完成初稿")
        self.assertEqual(task["how"], "先写大纲再写正文")
        self.assertEqual(task["who"], ["2222"])
        show = self.service.handle("task", "show tk_000002", self.ctx)
        self.assertIn("目标：完成初稿", show)
        self.assertIn("过程：先写大纲再写正文", show)

    def test_task_default_who_and_edit(self):
        self.add_plan()
        self.service.handle("task", "add pl_000001 | 标题=任务一", self.ctx)
        task = self.store.get_task("tk_000002")
        self.assertEqual(task["who"], ["1782436063"])
        self.service.handle(
            "task",
            "edit tk_000002 | 目标=新目标 | 过程=新过程 | 谁=abc | 备注=新备注",
            self.ctx,
        )
        task = self.store.get_task("tk_000002")
        self.assertEqual(task["what"], "新目标")
        self.assertEqual(task["how"], "新过程")
        self.assertEqual(task["who"], ["abc"])
        self.assertEqual(task["note"], "新备注")
        show = self.service.handle("task", "show tk_000002", self.ctx)
        self.assertIn("备注：新备注", show)

    def test_plan_add_default_title_english(self):
        self.service.handle("plan", "lang en", self.ctx)
        reply = self.service.handle("plan", "add", self.ctx)
        self.assertIn("Plan added", reply)
        plan = list(self.store.all_plans().values())[0]
        self.assertEqual(plan["title"], "New plan")

    def test_plan_state_machine(self):
        self.add_plan()
        self.assertIn("暂停", self.service.handle("plan", "pause pl_000001", self.ctx))
        self.assertEqual(self.store.get_plan("pl_000001")["status"], "paused")
        self.assertIn("进行中", self.service.handle("plan", "resume pl_000001", self.ctx))
        self.assertIn("已完成计划", self.service.handle("plan", "done pl_000001", self.ctx))
        plan = self.store.get_plan("pl_000001")
        self.assertEqual(plan["status"], "done")
        self.assertIsNotNone(plan["completed_at"])
        invalid = self.service.handle("plan", "pause pl_000001", self.ctx)
        self.assertIn("操作无效", invalid)
        self.assertIn("进行中", self.service.handle("plan", "reopen pl_000001", self.ctx))
        self.assertIsNone(self.store.get_plan("pl_000001")["completed_at"])

    def test_progress_and_task_lifecycle(self):
        self.add_plan("add 周计划")
        reply = self.service.handle("task", "add pl_000001 | 标题=第一周", self.ctx)
        self.assertIn("tk_000002", reply)
        self.service.handle("task", "add pl_000001 | 标题=第二周", self.ctx)
        self.service.handle("task", "add pl_000001 | 标题=第三周", self.ctx)
        self.service.handle("task", "done tk_000002 完成", self.ctx)
        self.service.handle("task", "cancel tk_000004", self.ctx)
        show = self.service.handle("plan", "show pl_000001", self.ctx)
        self.assertIn("进度：1/2", show)
        self.assertEqual(self.store.get_task("tk_000002")["status"], "done")
        self.assertIn("完成", self.store.get_task("tk_000002")["note"])

    def test_task_transitions(self):
        self.add_plan()
        self.service.handle("task", "add pl_000001 | 标题=任务一", self.ctx)
        self.assertIn("进行中", self.service.handle("task", "start tk_000002", self.ctx))
        self.assertIn("阻塞", self.service.handle("task", "block tk_000002 等审批", self.ctx))
        task = self.store.get_task("tk_000002")
        self.assertEqual(task["blocked_reason"], "等审批")
        self.assertIn("进行中", self.service.handle("task", "unblock tk_000002", self.ctx))
        self.assertIsNone(self.store.get_task("tk_000002")["blocked_reason"])
        self.assertIn("已完成任务", self.service.handle("task", "done tk_000002 顺利", self.ctx))
        self.assertIn("顺利", self.store.get_task("tk_000002")["note"])

    def test_task_requires_plan_and_plan_not_active(self):
        reply = self.service.handle("task", "add pl_999999 | 标题=任务", self.ctx)
        self.assertIn("未找到", reply)
        self.add_plan()
        self.service.handle("plan", "done pl_000001", self.ctx)
        reply = self.service.handle("task", "add pl_000001 | 标题=任务", self.ctx)
        self.assertIn("计划已结束", reply)

    def test_owner_isolation(self):
        self.add_plan("add 机密计划")
        other = dict(self.ctx, owner_id="2222", enforce_whitelist=False)
        self.assertIn("未找到", self.service.handle("plan", "show pl_000001", other))
        self.assertIn("未找到", self.service.handle("plan", "done pl_000001", other))
        self.assertIn("未找到", self.service.handle("task", "add pl_000001", other))

    def test_delete_cascade(self):
        self.add_plan()
        self.service.handle("task", "add pl_000001 | 标题=任务一", self.ctx)
        self.service.handle("plan", "remind pl_000001 2027-01-02 09:00", self.ctx)
        reply = self.service.handle("plan", "del pl_000001", self.ctx)
        self.assertIn("已删除计划", reply)
        self.assertEqual(self.store.all_plans(), {})
        self.assertEqual(self.store.all_tasks(), {})
        self.assertEqual(self.store.all_reminders(), {})

    def test_list_views_and_tag(self):
        self.add_plan("add 今天计划 | due=2027-01-01")
        self.add_plan("add 本周计划 | due=2027-01-05 | tag=work")
        self.add_plan("add 已过期 | due=2026-12-30")
        self.add_plan("add 已完成 | due=2027-01-03")
        self.service.handle("plan", "done pl_000004", self.ctx)
        self.assertIn("今天计划", self.service.handle("plan", "list today", self.ctx))
        self.assertIn("本周计划", self.service.handle("plan", "list week", self.ctx))
        self.assertIn("已过期", self.service.handle("plan", "list overdue", self.ctx))
        self.assertIn("已完成", self.service.handle("plan", "list done", self.ctx))
        self.assertIn("本周计划", self.service.handle("plan", "list all | 标签=work", self.ctx))
        self.assertNotIn("今天计划", self.service.handle("plan", "list all | 标签=work", self.ctx))

    def test_pagination(self):
        settings = PlanSettings.from_config(
            {
                "plan_timezone": "Asia/Shanghai",
                "plan_reply_language": "zh",
                "plan_page_size": 2,
            }
        )
        service = PlanService(PlanStore(self.path), settings, now_fn=lambda: self.now)
        ctx = dict(self.ctx)
        for i in range(3):
            service.handle("plan", f"add 计划{i}", ctx)
        page1 = service.handle("plan", "list all | page=1", ctx)
        self.assertIn("第 1/2 页", page1)
        page2 = service.handle("plan", "list all | page=2", ctx)
        self.assertIn("第 2/2 页", page2)
        page2_short = service.handle("plan", "list all page=2", ctx)
        self.assertIn("第 2/2 页", page2_short)

        for i in range(3):
            service.handle(
                "task", f"add pl_000001 | title=任务{i}", ctx
            )
        task_page1 = service.handle("task", "list", ctx)
        self.assertIn("第 1/2 页", task_page1)
        task_page2 = service.handle("task", "list page=2", ctx)
        self.assertIn("第 2/2 页", task_page2)

    def test_plan_lang_command(self):
        reply = self.service.handle("plan", "lang en", self.ctx)
        self.assertIn("English", reply)
        reply = self.service.handle("plan", "lang 中文", self.ctx)
        self.assertIn("中文", reply)
        reply = self.service.handle("plan", "lang xx", self.ctx)
        self.assertIn("语言无效", reply)


class SubPlanTest(BaseServiceTest):
    def test_create_subplan_tree_and_show(self):
        self.add_plan("add 学英语")
        reply = self.service.handle(
            "plan", "add 口语 | parent=pl_000001 | what=能流利交流", self.ctx
        )
        self.assertIn("pl_000002", reply)
        child = self.store.get_plan("pl_000002")
        self.assertEqual(child["parent_plan_id"], "pl_000001")
        self.service.handle("task", "add pl_000001 | 标题=根任务", self.ctx)
        self.service.handle("task", "add pl_000002 | 标题=口语练习", self.ctx)
        tree = self.service.handle("plan", "tree", self.ctx)
        self.assertIn("计划树", tree)
        self.assertIn("学英语", tree)
        self.assertIn("口语", tree)
        self.assertIn("↳", tree)
        self.assertIn("根任务", tree)
        self.assertIn("口语练习", tree)
        self.assertIn("•", tree)
        listing = self.service.handle("plan", "list", self.ctx)
        self.assertIn("学英语", listing)
        self.assertIn("口语", listing)
        self.assertIn("↳pl_000001", listing)
        parent_show = self.service.handle("plan", "show pl_000001", self.ctx)
        self.assertIn("子计划（1）", parent_show)
        self.assertIn("pl_000002", parent_show)
        child_show = self.service.handle("plan", "show pl_000002", self.ctx)
        self.assertIn("父计划：pl_000001 学英语", child_show)
        # 默认计划不和子计划混在一起，也不出现在计划树
        self.service.handle("task", "add 临时任务", self.ctx)
        tree = self.service.handle("plan", "tree", self.ctx)
        self.assertNotIn("pl_000000", tree)
        self.assertNotIn("默认计划", tree)

    def test_tree_mode_selection(self):
        self.add_plan("add 学英语")
        ctx = dict(self.ctx)
        text = self.service.handle("plan", "tree", ctx)
        self.assertTrue(text.startswith("计划树"))
        self.assertFalse(ctx.get("_plan_tree_image"))
        ctx = dict(self.ctx)
        self.service.handle("plan", "tree image", ctx)
        self.assertTrue(ctx.get("_plan_tree_image"))
        ctx = dict(self.ctx)
        self.service.handle("plan", "tree text", ctx)
        self.assertFalse(ctx.get("_plan_tree_image"))
        self.service.settings.tree_render_mode = "image"
        ctx = dict(self.ctx)
        self.service.handle("plan", "tree", ctx)
        self.assertTrue(ctx.get("_plan_tree_image"))
        self.service.settings.image_render = False
        ctx = dict(self.ctx)
        self.service.handle("plan", "tree", ctx)
        self.assertFalse(ctx.get("_plan_tree_image"))

    def test_task_and_reminder_list_mode_flags(self):
        self.add_plan("add 学英语")
        self.service.handle(
            "task", "add pl_000001 | title=背单词", self.ctx
        )
        ctx = dict(self.ctx)
        self.service.handle("task", "list", ctx)
        self.assertFalse(ctx.get("_task_list_image"))
        ctx = dict(self.ctx)
        self.service.handle("task", "list image", ctx)
        self.assertTrue(ctx.get("_task_list_image"))
        self.service.handle(
            "task", "remind tk_000002 2027-02-01 09:00", self.ctx
        )
        ctx = dict(self.ctx)
        self.service.handle("plan", "reminders", ctx)
        self.assertFalse(ctx.get("_reminder_list_image"))
        ctx = dict(self.ctx)
        self.service.handle("plan", "reminders image", ctx)
        self.assertTrue(ctx.get("_reminder_list_image"))

    def test_default_plan_cannot_be_parent(self):
        reply = self.service.handle(
            "plan", "add 子计划 | parent=pl_000000", self.ctx
        )
        self.assertIn("父计划无效", reply)
        self.assertEqual(self.store.all_plans(), {})

    def test_parent_validation_cycle_and_closed(self):
        self.add_plan("add 学英语")
        self.service.handle("plan", "add 单词", self.ctx)
        self.assertIn(
            "父子计划不能成环",
            self.service.handle("plan", "edit pl_000001 | parent=pl_000001", self.ctx),
        )
        self.assertIn(
            "已更新计划",
            self.service.handle("plan", "edit pl_000001 | parent=pl_000002", self.ctx),
        )
        self.assertIn(
            "父子计划不能成环",
            self.service.handle("plan", "edit pl_000002 | parent=pl_000001", self.ctx),
        )
        self.assertIn(
            "父计划无效",
            self.service.handle("plan", "add X | parent=pl_999999", self.ctx),
        )
        self.service.handle("plan", "done pl_000002", self.ctx)
        self.assertIn(
            "父计划已结束",
            self.service.handle("plan", "add 子项 | parent=pl_000002", self.ctx),
        )

    def test_recursive_progress_and_detach(self):
        self.add_plan("add 学英语")
        self.service.handle("plan", "add 口语 | parent=pl_000001", self.ctx)
        self.service.handle(
            "task", "add pl_000002 | 标题=口语练习", self.ctx
        )
        self.service.handle("task", "add pl_000001 | 标题=背单词", self.ctx)
        self.service.handle("task", "done tk_000003", self.ctx)
        parent_show = self.service.handle("plan", "show pl_000001", self.ctx)
        self.assertIn("进度：1/2", parent_show)
        child_show = self.service.handle("plan", "show pl_000002", self.ctx)
        self.assertIn("进度：1/1", child_show)
        self.assertIn(
            "进度 1/2",
            self.service.handle("plan", "list", self.ctx),
        )
        self.service.handle("plan", "edit pl_000002 | 父计划=", self.ctx)
        self.assertIsNone(self.store.get_plan("pl_000002")["parent_plan_id"])
        self.assertIn(
            "进度：0/1",
            self.service.handle("plan", "show pl_000001", self.ctx),
        )
        self.service.handle(
            "plan", "edit pl_000002 | 父计划=pl_000001", self.ctx
        )
        self.assertEqual(
            self.store.get_plan("pl_000002")["parent_plan_id"], "pl_000001"
        )

    def test_cascade_delete_parent_subtree(self):
        self.add_plan("add 学英语")
        self.service.handle("plan", "add 口语 | parent=pl_000001", self.ctx)
        self.service.handle(
            "task", "add pl_000002 | 标题=口语练习", self.ctx
        )
        self.service.handle(
            "task", "remind tk_000003 2027-01-02 09:00", self.ctx
        )
        reply = self.service.handle("plan", "del pl_000001", self.ctx)
        self.assertIn("已删除计划", reply)
        self.assertIn("1 个子计划", reply)
        self.assertEqual(self.store.all_plans(), {})
        self.assertEqual(self.store.all_tasks(), {})
        self.assertEqual(self.store.all_reminders(), {})

    def test_status_cascade_and_reopen_guard(self):
        self.add_plan("add 学英语")
        self.service.handle("plan", "add 口语 | parent=pl_000001", self.ctx)
        self.service.handle(
            "task", "add pl_000002 | 标题=口语练习", self.ctx
        )
        self.service.handle(
            "task", "remind tk_000003 2027-01-02 09:00", self.ctx
        )
        self.service.handle("plan", "done pl_000001", self.ctx)
        self.assertEqual(self.store.get_plan("pl_000002")["status"], "done")
        self.assertEqual(
            list(self.store.all_reminders().values())[0]["state"], "cancelled"
        )
        self.assertIn(
            "父计划已结束",
            self.service.handle("plan", "reopen pl_000002", self.ctx),
        )
        self.service.handle("plan", "reopen pl_000001", self.ctx)
        self.assertEqual(self.store.get_plan("pl_000001")["status"], "active")
        self.assertIn(
            "状态已更新",
            self.service.handle("plan", "reopen pl_000002", self.ctx),
        )
        self.assertEqual(self.store.get_plan("pl_000002")["status"], "active")

    def test_export_import_parent_links(self):
        self.add_plan("add 学英语")
        self.service.handle("plan", "add 口语 | parent=pl_000001", self.ctx)
        exported = self.service.handle("plan", "export", self.ctx)
        self.service.handle("plan", "del pl_000001", self.ctx)
        self.assertEqual(self.store.all_plans(), {})
        reply = self.service.handle("plan", "import " + exported, self.ctx)
        self.assertIn("已导入", reply)
        self.assertEqual(
            self.store.get_plan("pl_000002")["parent_plan_id"], "pl_000001"
        )
        self.assertEqual(self.store.get_plan("pl_000001")["parent_plan_id"], None)


class TaskConvertTest(BaseServiceTest):
    def _converted_plan(self):
        return next(
            (
                plan for plan in self.store.all_plans().values()
                if plan.get("parent_plan_id") == "pl_000001"
            ),
            None,
        )

    def test_convert_task_to_subplan(self):
        self.add_plan("add 学英语")
        self.service.handle(
            "task",
            "add pl_000001 | title=口语 | what=能流利交流 | how=每天练习 | due=2027-02-01",
            self.ctx,
        )
        reply = self.service.handle("task", "convert tk_000002", self.ctx)
        self.assertIn("已将任务", reply)
        self.assertIn("子计划", reply)
        plan = self._converted_plan()
        self.assertIsNotNone(plan)
        self.assertEqual(plan["title"], "口语")
        self.assertEqual(plan["what"], "能流利交流")
        self.assertEqual(plan["how"], "每天练习")
        self.assertIsNotNone(plan["due_at"])
        self.assertIsNone(self.store.get_task("tk_000002"))
        reminders = [
            rem for rem in self.store.all_reminders().values()
            if rem.get("target_id") == plan["id"]
        ]
        self.assertTrue(reminders)
        self.assertTrue(
            all(rem.get("target_kind") == "plan" for rem in reminders)
        )
        tree = self.service.handle("plan", "tree", self.ctx)
        self.assertIn(plan["id"], tree)

    def test_convert_cancelled_task(self):
        self.add_plan("add 学英语")
        self.service.handle(
            "task", "add pl_000001 | title=口语", self.ctx
        )
        self.service.handle("task", "cancel tk_000002", self.ctx)
        reply = self.service.handle("task", "convert tk_000002", self.ctx)
        self.assertIn("已将任务", reply)
        self.assertIsNotNone(self._converted_plan())
        self.assertIsNone(self.store.get_task("tk_000002"))

    def test_convert_task_from_default_plan_creates_root_plan(self):
        self.service.handle(
            "task", "add 临时任务 | title=口语", self.ctx
        )
        reply = self.service.handle("task", "convert tk_000001", self.ctx)
        self.assertIn("已将任务", reply)
        self.assertIn("根计划", reply)
        plan = next(
            (
                p for p in self.store.all_plans().values()
                if p.get("title") == "口语" and not p.get("is_default")
            ),
            None,
        )
        self.assertIsNotNone(plan)
        self.assertIsNone(plan["parent_plan_id"])
        self.assertIsNone(self.store.get_task("tk_000001"))
        self.assertIsNotNone(self.store.get_plan("pl_000000"))


class PlanConvertTest(BaseServiceTest):
    def _task_titled(self, title):
        return next(
            (
                task for task in self.store.all_tasks().values()
                if task.get("title") == title
            ),
            None,
        )

    def test_convert_leaf_plan_to_task(self):
        self.add_plan("add 父计划")
        self.service.handle(
            "plan",
            "add 子计划 | parent=pl_000001 | what=子目标 | how=子过程 | due=2027-02-01",
            self.ctx,
        )
        reply = self.service.handle("plan", "convert pl_000002", self.ctx)
        self.assertIn("已将计划", reply)
        self.assertIsNone(self.store.get_plan("pl_000002"))
        task = self._task_titled("子计划")
        self.assertIsNotNone(task)
        self.assertEqual(task["plan_id"], "pl_000001")
        self.assertEqual(task["what"], "子目标")
        self.assertEqual(task["how"], "子过程")
        self.assertIsNotNone(task["due_at"])
        reminders = [
            rem for rem in self.store.all_reminders().values()
            if rem.get("target_id") == task["id"]
        ]
        self.assertTrue(reminders)
        self.assertTrue(
            all(rem.get("target_kind") == "task" for rem in reminders)
        )

    def test_plan_with_children_cannot_convert(self):
        self.add_plan("add 父计划")
        self.service.handle(
            "plan", "add 子计划 | parent=pl_000001", self.ctx
        )
        reply = self.service.handle("plan", "convert pl_000001", self.ctx)
        self.assertIn("不能转换为任务", reply)
        self.assertIn("子计划", reply)
        self.assertIsNotNone(self.store.get_plan("pl_000001"))
        self.assertIsNotNone(self.store.get_plan("pl_000002"))

    def test_convert_plan_with_tasks_moves_tasks_to_parent(self):
        self.add_plan("add 父计划")
        self.service.handle(
            "plan", "add 子计划 | parent=pl_000001", self.ctx
        )
        self.service.handle(
            "task", "add pl_000002 | title=原任务", self.ctx
        )
        reply = self.service.handle("plan", "convert pl_000002", self.ctx)
        self.assertIn("已将计划", reply)
        self.assertIn("1 个任务", reply)
        self.assertIsNone(self.store.get_plan("pl_000002"))
        original = self.store.get_task("tk_000003")
        self.assertEqual(original["plan_id"], "pl_000001")
        converted = self._task_titled("子计划")
        self.assertIsNotNone(converted)
        self.assertEqual(converted["plan_id"], "pl_000001")

    def test_convert_root_plan_to_task_uses_default_plan(self):
        self.add_plan("add 根计划")
        reply = self.service.handle("plan", "convert pl_000001", self.ctx)
        self.assertIn("已将计划", reply)
        self.assertIn("默认计划", reply)
        self.assertIsNone(self.store.get_plan("pl_000001"))
        task = self._task_titled("根计划")
        self.assertIsNotNone(task)
        self.assertEqual(task["plan_id"], "pl_000000")
        self.assertIsNotNone(self.store.get_plan("pl_000000"))


class DefaultPlanTest(BaseServiceTest):
    def test_temp_task_uses_default_plan_and_plan_list_hides_it(self):
        reply = self.service.handle(
            "task", "add 临时任务 | 目标=做完 | 过程=一步步", self.ctx
        )
        self.assertIn("pl_000000", reply)
        task = self.store.get_task("tk_000001")
        self.assertIsNotNone(task)
        self.assertEqual(task["plan_id"], "pl_000000")
        self.assertEqual(task["what"], "做完")
        plan = self.store.get_plan("pl_000000")
        self.assertTrue(plan["is_default"])
        self.assertEqual(plan["title"], "默认计划")
        self.assertIsNone(self.store.get_plan("pl_000001"))
        listing = self.service.handle("plan", "list all", self.ctx)
        self.assertNotIn("pl_000000", listing)
        self.assertNotIn("默认计划", listing)
        tasks = self.service.handle("task", "list", self.ctx)
        self.assertIn("tk_000001", tasks)
        self.assertIn("临时任务", tasks)
        show = self.service.handle("plan", "show pl_000000", self.ctx)
        self.assertIn("临时任务", show)
        task_show = self.service.handle("task", "show tk_000001", self.ctx)
        self.assertIn("pl_000000", task_show)

    def test_default_plan_cannot_be_edited_deleted_or_changed(self):
        self.service.handle("task", "add 临时任务", self.ctx)
        for text in (
            "edit pl_000000 | 标题=改名",
            "del pl_000000",
            "pause pl_000000",
            "resume pl_000000",
            "done pl_000000",
            "cancel pl_000000",
            "reopen pl_000000",
        ):
            reply = self.service.handle("plan", text, self.ctx)
            self.assertIn("默认计划不可修改或删除", reply, text)
        plan = self.store.get_plan("pl_000000")
        self.assertEqual(plan["title"], "默认计划")
        self.assertEqual(plan["status"], "active")

    def test_reminder_views_show_default_plan_items(self):
        reply = self.service.handle(
            "plan", "remind | time=2027-01-01 13:00 | title=睡觉", self.ctx
        )
        self.assertIn("pl_000000", reply)
        listing = self.service.handle("plan", "reminders", self.ctx)
        self.assertIn("睡觉", listing)
        self.assertIn("tk_000001", listing)
        task_listing = self.service.handle("task", "reminders", self.ctx)
        self.assertIn("睡觉", task_listing)
        task_list = self.service.handle("task", "list", self.ctx)
        self.assertIn("睡觉", task_list)
        plan_list = self.service.handle("plan", "list all", self.ctx)
        self.assertNotIn("默认计划", plan_list)

    def test_export_import_does_not_modify_default_plan(self):
        self.service.handle("task", "add 临时任务", self.ctx)
        exported = self.service.handle("plan", "export", self.ctx)
        data = json.loads(exported)
        self.assertIn("pl_000000", data["plans"])
        data["plans"]["pl_000000"]["title"] = "被修改"
        reply = self.service.handle(
            "plan", "import " + json.dumps(data, ensure_ascii=False), self.ctx
        )
        self.assertIn("已导入", reply)
        default = self.store.get_plan("pl_000000")
        self.assertEqual(default["title"], "默认计划")
        self.assertTrue(default["is_default"])


class DefaultPlanMigrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="abot-default-migration-")
        self.path = os.path.join(self.tmp, "plans.json")
        self.now = datetime(2027, 1, 1, 12, 0, tzinfo=TZ)
        self.settings = PlanSettings.from_config(
            {"plan_timezone": "Asia/Shanghai", "plan_reply_language": "zh"}
        )

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_old_default_plan_is_merged_into_pl_000000(self):
        store = PlanStore(self.path)
        store.put_plan(
            {
                "id": "pl_000001",
                "owner_id": "1782436063",
                "title": "普通计划",
                "is_default": False,
                "status": "active",
                "created_at": "2027-01-01T08:00:00+08:00",
            }
        )
        store.put_plan(
            {
                "id": "pl_000002",
                "owner_id": "1782436063",
                "title": "默认计划",
                "is_default": True,
                "status": "done",
                "created_at": "2027-01-01T09:00:00+08:00",
            }
        )
        store.put_task(
            {
                "id": "tk_000003",
                "plan_id": "pl_000002",
                "owner_id": "1782436063",
                "title": "临时任务",
                "status": "todo",
            }
        )
        store.put_task(
            {
                "id": "tk_000004",
                "plan_id": "pl_000001",
                "owner_id": "1782436063",
                "title": "普通任务",
                "status": "todo",
            }
        )
        store.put_reminder(
            {
                "id": "rm_000005",
                "target_kind": "plan",
                "target_id": "pl_000002",
                "owner_id": "1782436063",
                "state": "scheduled",
                "fire_at": "2027-01-02T09:00:00+08:00",
                "fire_at_ts": datetime(2027, 1, 2, 9, 0, tzinfo=TZ).timestamp(),
            }
        )
        store.put_reminder(
            {
                "id": "rm_000006",
                "target_kind": "task",
                "target_id": "tk_000003",
                "owner_id": "1782436063",
                "state": "scheduled",
                "fire_at": "2027-01-02T10:00:00+08:00",
                "fire_at_ts": datetime(2027, 1, 2, 10, 0, tzinfo=TZ).timestamp(),
            }
        )
        store.save()
        PlanService(store, self.settings, now_fn=lambda: self.now)
        default = store.get_plan("pl_000000")
        self.assertIsNotNone(default)
        self.assertTrue(default["is_default"])
        self.assertEqual(default["title"], "默认计划")
        self.assertIsNone(store.get_plan("pl_000002"))
        self.assertEqual(store.get_task("tk_000003")["plan_id"], "pl_000000")
        self.assertEqual(store.get_reminder("rm_000005")["target_id"], "pl_000000")
        self.assertEqual(store.get_reminder("rm_000006")["target_id"], "tk_000003")
        self.assertEqual(store.get_task("tk_000004")["plan_id"], "pl_000001")
        self.assertEqual(
            len([p for p in store.all_plans().values() if p.get("is_default")]), 1
        )

    def test_multiple_default_plans_merge_into_existing_pl_000000(self):
        store = PlanStore(self.path)
        for pid, title in (("pl_000000", "默认计划"), ("pl_000004", "默认计划")):
            store.put_plan(
                {
                    "id": pid,
                    "owner_id": "1782436063",
                    "title": title,
                    "is_default": True,
                    "status": "active",
                    "created_at": "2027-01-01T08:00:00+08:00",
                }
            )
        store.put_task(
            {
                "id": "tk_000001",
                "plan_id": "pl_000000",
                "owner_id": "1782436063",
                "title": "任务A",
                "status": "todo",
            }
        )
        store.put_task(
            {
                "id": "tk_000002",
                "plan_id": "pl_000004",
                "owner_id": "1782436063",
                "title": "任务B",
                "status": "todo",
            }
        )
        store.put_reminder(
            {
                "id": "rm_000003",
                "target_kind": "plan",
                "target_id": "pl_000004",
                "owner_id": "1782436063",
                "state": "scheduled",
                "fire_at": "2027-01-02T09:00:00+08:00",
                "fire_at_ts": datetime(2027, 1, 2, 9, 0, tzinfo=TZ).timestamp(),
            }
        )
        store.save()
        PlanService(store, self.settings, now_fn=lambda: self.now)
        self.assertIsNone(store.get_plan("pl_000004"))
        self.assertEqual(store.get_task("tk_000001")["plan_id"], "pl_000000")
        self.assertEqual(store.get_task("tk_000002")["plan_id"], "pl_000000")
        self.assertEqual(store.get_reminder("rm_000003")["target_id"], "pl_000000")
        self.assertEqual(
            len([p for p in store.all_plans().values() if p.get("is_default")]), 1
        )


class ReminderTest(BaseServiceTest):
    def test_remind_and_unremind(self):
        self.add_plan()
        reply = self.service.handle("plan", "remind pl_000001 2027-01-02 09:00 | every=daily", self.ctx)
        self.assertIn("并设置提醒", reply)
        rem = list(self.store.all_reminders().values())[0]
        self.assertEqual(rem["repeat"], "daily")
        self.assertEqual(rem["state"], "scheduled")
        self.assertEqual(rem["target_kind"], "task")
        self.assertTrue(rem["target_id"].startswith("tk_"))
        self.assertEqual(rem["recipients"], ["1782436063"])
        self.assertEqual(rem["recipient_sessions"], [self.ctx["session"]])
        reply = self.service.handle("plan", "unremind pl_000001", self.ctx)
        self.assertIn("已取消", reply)
        self.assertEqual(list(self.store.all_reminders().values())[0]["state"], "cancelled")

    def test_task_reminder_text_includes_task_id_and_title(self):
        self.add_plan()
        self.service.handle("task", "add pl_000001 | 标题=任务一", self.ctx)
        self.service.handle(
            "task", "remind tk_000002 2027-01-02 09:00", self.ctx
        )
        rem = list(self.store.all_reminders().values())[0]
        task = self.store.get_task("tk_000002")
        text = self.service.reminder_text(rem, task)
        self.assertIn("任务提醒", text)
        self.assertIn("tk_000002", text)
        self.assertIn("任务一", text)

    def test_task_reminder_text_english_includes_id(self):
        self.service.handle("plan", "lang en", self.ctx)
        self.service.handle("plan", "add Plan", self.ctx)
        self.service.handle("task", "add pl_000001 | title=Task one", self.ctx)
        self.service.handle(
            "task", "remind tk_000002 2027-01-02 09:00", self.ctx
        )
        rem = list(self.store.all_reminders().values())[0]
        task = self.store.get_task("tk_000002")
        text = self.service.reminder_text(rem, task)
        self.assertIn("Task reminder", text)
        self.assertIn("tk_000002", text)
        self.assertIn("Task one", text)

    def test_remind_without_target_auto_creates_plan_and_task(self):
        reply = self.service.handle(
            "plan", "remind | time=2027-01-01 13:00 | title=打字", self.ctx
        )
        self.assertIn("已创建计划", reply)
        self.assertIn("提醒", reply)
        plans = list(self.store.all_plans().values())
        tasks = list(self.store.all_tasks().values())
        rems = list(self.store.all_reminders().values())
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0]["title"], "默认计划")
        self.assertTrue(plans[0]["is_default"])
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["title"], "打字")
        self.assertEqual(tasks[0]["plan_id"], plans[0]["id"])
        self.assertEqual(tasks[0]["what"], "打字")
        self.assertEqual(len(rems), 1)
        self.assertEqual(rems[0]["target_kind"], "task")
        self.assertEqual(rems[0]["target_id"], tasks[0]["id"])
        self.assertEqual(rems[0]["subject"], "打字")
        self.assertEqual(rems[0]["recipients"], ["1782436063"])
        self.assertEqual(rems[0]["recipient_sessions"], [self.ctx["session"]])

    def test_remind_without_target_creates_task_in_default_plan(self):
        self.service.handle(
            "plan", "remind | time=2027-01-01 13:00 | title=打字", self.ctx
        )
        reply = self.service.handle(
            "plan", "remind | time=2027-01-01 14:00 | title=打字", self.ctx
        )
        self.assertIn("已创建任务", reply)
        self.assertEqual(len(self.store.all_plans()), 1)
        self.assertEqual(len(self.store.all_tasks()), 2)
        self.assertEqual(len(self.store.all_reminders()), 2)

    def test_remind_without_target_no_title_uses_default(self):
        reply = self.service.handle("plan", "remind | time=2027-01-01 13:00", self.ctx)
        self.assertIn("已创建计划", reply)
        plan = list(self.store.all_plans().values())[0]
        self.assertEqual(plan["title"], "默认计划")
        task = list(self.store.all_tasks().values())[0]
        self.assertEqual(task["title"], "提醒")

    def test_remind_custom_recipients(self):
        reply = self.service.handle(
            "plan",
            "remind | time=2027-01-01 13:00 | title=吃药 | notify=2222,group:999",
            self.ctx,
        )
        self.assertIn("已创建计划", reply)
        rem = list(self.store.all_reminders().values())[0]
        self.assertEqual(rem["recipients"], ["2222", "group:999"])
        self.assertIn("aiocqhttp:FriendMessage:2222", rem["recipient_sessions"])
        self.assertIn("aiocqhttp:GroupMessage:999", rem["recipient_sessions"])
        self.assertNotIn(self.ctx["session"], rem["recipient_sessions"])

    def test_remind_validation(self):
        self.add_plan()
        past = self.service.handle("plan", "remind pl_000001 2027-01-01 10:00", self.ctx)
        self.assertIn("时间已过", past)
        bad = self.service.handle("plan", "remind pl_000001 2027-01-02 10:00 | every=yearly", self.ctx)
        self.assertIn("周期无效", bad)
        until = self.service.handle("plan", "remind pl_000001 2027-01-05 10:00 | until=2027-01-02", self.ctx)
        self.assertIn("until", until)
        self.service.handle("plan", "remind pl_000001 2027-01-02 09:00", self.ctx)
        self.service.handle("plan", "remind pl_000001 2027-01-03 09:00", self.ctx)
        limit = self.service.handle("plan", "remind pl_000001 2027-01-04 09:00", self.ctx)
        self.assertIn("最多 2 条提醒", limit)

    def test_done_plan_cancels_reminders(self):
        self.add_plan()
        self.service.handle("task", "add pl_000001 | 标题=任务一", self.ctx)
        self.service.handle("plan", "remind pl_000001 2027-01-02 09:00", self.ctx)
        self.service.handle("plan", "remind tk_000002 2027-01-02 10:00", self.ctx)
        self.service.handle("plan", "done pl_000001", self.ctx)
        states = [r["state"] for r in self.store.all_reminders().values()]
        self.assertTrue(all(s == "cancelled" for s in states))

    def test_remind_target_ownership(self):
        self.add_plan()
        other = dict(self.ctx, owner_id="2222", enforce_whitelist=False)
        reply = self.service.handle("plan", "remind pl_000001 2027-01-02 09:00", other)
        self.assertIn("未找到", reply)

    def test_remind_done_task_rejected(self):
        self.add_plan()
        self.service.handle("task", "add pl_000001 | 标题=任务一", self.ctx)
        self.service.handle("task", "done tk_000002", self.ctx)
        reply = self.service.handle("plan", "remind tk_000002 2027-01-02 09:00", self.ctx)
        self.assertIn("目标已结束", reply)


class AutoReminderTest(BaseServiceTest):
    def test_plan_due_creates_auto_reminder(self):
        reply = self.service.handle("plan", "add 周报 | due=2027-01-10", self.ctx)
        self.assertIn("已添加计划", reply)
        rems = list(self.store.all_reminders().values())
        self.assertEqual(len(rems), 1)
        rem = rems[0]
        self.assertTrue(rem["auto"])
        self.assertEqual(rem["target_kind"], "plan")
        self.assertEqual(rem["target_id"], "pl_000001")
        self.assertEqual(rem["fire_at"], "2027-01-10T23:59:00+08:00")
        self.assertEqual(rem["repeat"], "none")
        self.assertEqual(rem["recipients"], ["1782436063"])
        self.assertEqual(rem["recipient_sessions"], [self.ctx["session"]])
        listing = self.service.handle("plan", "list", self.ctx)
        self.assertIn("⏰ 1", listing)
        show = self.service.handle("plan", "show pl_000001", self.ctx)
        self.assertIn("待触发提醒：1", show)
        self.assertIn("⏰", show)

    def test_task_due_creates_auto_reminder(self):
        self.add_plan()
        self.service.handle(
            "task", "add pl_000001 | 标题=任务一 | due=2027-01-05", self.ctx
        )
        rems = list(self.store.all_reminders().values())
        self.assertEqual(len(rems), 1)
        rem = rems[0]
        self.assertTrue(rem["auto"])
        self.assertEqual(rem["target_kind"], "task")
        self.assertEqual(rem["target_id"], "tk_000002")
        self.assertEqual(rem["fire_at"], "2027-01-05T23:59:00+08:00")
        task_list = self.service.handle("task", "list", self.ctx)
        self.assertIn("⏰ 1", task_list)
        show = self.service.handle("task", "show tk_000002", self.ctx)
        self.assertIn("⏰", show)

    def test_plan_due_edit_syncs_and_clears(self):
        self.add_plan("add 计划 | due=2027-01-10")
        rem = list(self.store.all_reminders().values())[0]
        rem_id = rem["id"]
        self.service.handle("plan", "edit pl_000001 | 截止=2027-01-12", self.ctx)
        rems = list(self.store.all_reminders().values())
        self.assertEqual(len(rems), 1)
        self.assertEqual(rems[0]["id"], rem_id)
        self.assertEqual(rems[0]["fire_at"], "2027-01-12T23:59:00+08:00")
        self.assertEqual(rems[0]["state"], "scheduled")
        self.service.handle("plan", "edit pl_000001 | 截止=", self.ctx)
        self.assertEqual(
            list(self.store.all_reminders().values())[0]["state"], "cancelled"
        )
        self.service.handle("plan", "edit pl_000001 | 截止=2027-01-15", self.ctx)
        rem = list(self.store.all_reminders().values())[0]
        self.assertEqual(rem["state"], "scheduled")
        self.assertEqual(rem["fire_at"], "2027-01-15T23:59:00+08:00")

    def test_task_due_edit_syncs_and_reopen_restores_auto(self):
        self.add_plan()
        self.service.handle(
            "task", "add pl_000001 | 标题=任务一 | due=2027-01-05", self.ctx
        )
        self.service.handle("task", "edit tk_000002 | 截止=2027-01-06", self.ctx)
        rem = list(self.store.all_reminders().values())[0]
        self.assertEqual(rem["fire_at"], "2027-01-06T23:59:00+08:00")
        self.service.handle("task", "done tk_000002", self.ctx)
        self.assertEqual(
            list(self.store.all_reminders().values())[0]["state"], "cancelled"
        )
        self.service.handle("task", "reopen tk_000002", self.ctx)
        rem = list(self.store.all_reminders().values())[0]
        self.assertEqual(rem["state"], "scheduled")
        self.assertEqual(rem["fire_at"], "2027-01-06T23:59:00+08:00")

    def test_plan_done_cancels_and_reopen_restores_auto_reminder(self):
        self.add_plan("add 计划 | due=2027-01-10")
        self.assertEqual(
            list(self.store.all_reminders().values())[0]["state"], "scheduled"
        )
        self.service.handle("plan", "done pl_000001", self.ctx)
        self.assertEqual(
            list(self.store.all_reminders().values())[0]["state"], "cancelled"
        )
        self.service.handle("plan", "reopen pl_000001", self.ctx)
        rem = list(self.store.all_reminders().values())[0]
        self.assertEqual(rem["state"], "scheduled")
        self.assertEqual(rem["fire_at"], "2027-01-10T23:59:00+08:00")

    def test_no_due_no_auto_reminder(self):
        self.add_plan()
        self.service.handle("task", "add pl_000001 | 标题=任务一", self.ctx)
        self.assertEqual(self.store.all_reminders(), {})

    def test_auto_reminder_skipped_when_limit_reached(self):
        self.add_plan()
        self.service.handle("task", "add pl_000001 | 标题=任务一", self.ctx)
        self.service.handle(
            "task", "remind tk_000002 2027-01-02 09:00", self.ctx
        )
        self.service.handle(
            "task", "remind tk_000002 2027-01-03 09:00", self.ctx
        )
        self.service.handle("task", "edit tk_000002 | 截止=2027-01-06", self.ctx)
        rems = list(self.store.all_reminders().values())
        self.assertEqual(len(rems), 2)
        self.assertFalse(any(r.get("auto") for r in rems))

    def test_auto_reminder_skipped_if_same_time_manual_exists(self):
        self.add_plan()
        self.service.handle("task", "add pl_000001 | 标题=任务一", self.ctx)
        self.service.handle(
            "task", "remind tk_000002 2027-01-05 23:59", self.ctx
        )
        self.service.handle("task", "edit tk_000002 | 截止=2027-01-05", self.ctx)
        rems = list(self.store.all_reminders().values())
        self.assertEqual(len(rems), 1)
        self.assertFalse(rems[0].get("auto"))

    def test_sync_all_due_reminders_backfills_existing_data(self):
        self.add_plan("add 旧计划 | due=2027-01-10")
        self.service.handle(
            "task", "add pl_000001 | 标题=旧任务 | due=2027-01-05", self.ctx
        )
        for rid in list(self.store.all_reminders()):
            self.store.delete_reminder(rid)
        self.assertEqual(self.store.all_reminders(), {})
        self.service.sync_all_due_reminders()
        rems = list(self.store.all_reminders().values())
        self.assertEqual(len(rems), 2)
        self.assertTrue(all(r.get("auto") for r in rems))
        self.assertEqual(
            {r["target_id"] for r in rems}, {"pl_000001", "tk_000002"}
        )
        self.service.sync_all_due_reminders()
        self.assertEqual(len(self.store.all_reminders()), 2)

    def test_auto_plan_reminder_scheduler_sends(self):
        self.add_plan("add 到期计划 | due=2027-01-02 09:00")
        ctx = FakeContext()
        scheduler = ReminderScheduler(self.service, ctx, self.settings)
        count = asyncio.run(
            scheduler.scan_once(datetime(2027, 1, 2, 9, 0, tzinfo=TZ))
        )
        self.assertEqual(count, 1)
        self.assertEqual(len(ctx.sent), 1)
        self.assertIn("计划提醒", ctx.sent[0][1].chain[0].text)
        self.assertEqual(
            list(self.store.all_reminders().values())[0]["state"], "fired"
        )


class ExportImportTest(BaseServiceTest):
    def test_export_import_roundtrip(self):
        self.add_plan()
        self.service.handle("task", "add pl_000001 | 标题=任务一", self.ctx)
        self.service.handle("plan", "remind pl_000001 2027-01-02 09:00", self.ctx)
        exported = self.service.handle("plan", "export", self.ctx)
        data = json.loads(exported)
        self.assertEqual(len(data["plans"]), 1)
        self.assertEqual(len(data["tasks"]), 1)
        self.assertEqual(len(data["reminders"]), 1)
        self.service.handle("plan", "del pl_000001", self.ctx)
        imported = self.service.handle("plan", f"import {exported}", self.ctx)
        self.assertIn("已导入", imported)
        self.assertIn("pl_000001", self.store.all_plans())
        self.assertEqual(self.store.get_task("tk_000002")["plan_id"], "pl_000001")
        self.assertEqual(
            list(self.store.all_reminders().values())[0]["target_id"], "tk_000002"
        )

    def test_import_bad_json_and_schema(self):
        reply = self.service.handle("plan", "import {bad", self.ctx)
        self.assertIn("JSON 格式无效", reply)
        reply = self.service.handle(
            "plan", "import " + json.dumps({"schema_version": 999}), self.ctx
        )
        self.assertIn("版本不受支持", reply)


class RouterTest(BaseServiceTest):
    def make_router(self, responses):
        provider = FakeProvider(responses)
        router = PlanRouter(self.service, self.settings, provider)
        return router, provider

    def test_nl_plan_add_and_task_query(self):
        provider_json = json.dumps(
            {
                "need_clarification": False,
                "clarify_question": None,
                "language": "zh",
                "confidence": 0.95,
                "actions": [
                    {
                        "command": "plan.add",
                        "args": {"title": "每周写周报", "due": "2027-01-10", "priority": 2},
                    }
                ],
            },
            ensure_ascii=False,
        )
        router, provider = self.make_router([provider_json])
        reply = asyncio.run(
            router.handle_natural_language("帮我建一个每周写周报的计划", self.ctx)
        )
        self.assertIn("已添加计划", reply)
        self.assertTrue(self.store.all_plans())
        self.assertTrue(
            any(r.get("auto") for r in self.store.all_reminders().values())
        )
        self.assertEqual(len(provider.calls), 1)
        self.assertIn("User context", provider.calls[0]["prompt"])

    def test_nl_task_list_overdue(self):
        self.add_plan()
        self.service.handle("task", "add pl_000001 | 标题=逾期任务 | due=2026-12-30", self.ctx)
        response = json.dumps(
            {
                "confidence": 0.9,
                "actions": [{"command": "task.list", "args": {"view": "overdue"}}],
            }
        )
        router, _ = self.make_router([response])
        reply = asyncio.run(router.handle_natural_language("我有哪些逾期的任务", self.ctx))
        self.assertIn("tk_000002", reply)
        self.assertIn("逾期任务", reply)

    def test_nl_clarification_no_mutation(self):
        response = json.dumps(
            {
                "need_clarification": True,
                "clarify_question": "是哪个计划？",
                "confidence": 0.9,
                "actions": [],
            },
            ensure_ascii=False,
        )
        router, _ = self.make_router([response])
        reply = asyncio.run(router.handle_natural_language("删除那个计划", self.ctx))
        self.assertEqual(reply, "是哪个计划？")
        self.assertEqual(self.store.all_plans(), {})

    def test_nl_low_confidence(self):
        response = json.dumps(
            {
                "need_clarification": False,
                "clarify_question": None,
                "confidence": 0.2,
                "actions": [{"command": "plan.add", "args": {"title": "x"}}],
            },
            ensure_ascii=False,
        )
        router, _ = self.make_router([response])
        reply = asyncio.run(router.handle_natural_language("随便说点什么", self.ctx))
        self.assertIn("具体", reply)
        self.assertEqual(self.store.all_plans(), {})

    def test_nl_invalid_json_retry_success(self):
        valid = json.dumps(
            {
                "confidence": 0.9,
                "actions": [{"command": "plan.add", "args": {"title": "重试成功"}}],
            }
        )
        router, provider = self.make_router(["not json", valid])
        reply = asyncio.run(router.handle_natural_language("建个计划", self.ctx))
        self.assertIn("已添加计划", reply)
        self.assertEqual(len(provider.calls), 2)

    def test_nl_invalid_json_fallback(self):
        router, provider = self.make_router(["not json", "still not json"])
        reply = asyncio.run(router.handle_natural_language("建个计划", self.ctx))
        self.assertIsNone(reply)
        self.assertEqual(len(provider.calls), 2)
        self.assertEqual(self.store.all_plans(), {})

    def test_nl_destructive_rejected(self):
        response = json.dumps(
            {
                "confidence": 0.95,
                "actions": [{"command": "plan.del", "args": {"id": "pl_000001"}}],
            }
        )
        self.add_plan()
        router, provider = self.make_router([response, response])
        reply = asyncio.run(router.handle_natural_language("删除所有计划", self.ctx))
        self.assertIsNone(reply)
        self.assertTrue(self.store.get_plan("pl_000001"))

    def test_nl_unauthorized_no_provider_call(self):
        self.settings.private_whitelist = ["1782436063"]
        router, provider = self.make_router(['{"actions": []}'])
        reply = asyncio.run(router.handle_natural_language("建个计划", self.other_ctx))
        self.assertIsNone(reply)
        self.assertEqual(provider.calls, [])

    def test_nl_context_only_owner_data(self):
        self.add_plan("add 机密项目")
        settings = PlanSettings.from_config(
            {
                "plan_timezone": "Asia/Shanghai",
                "plan_reply_language": "zh",
                "plan_private_whitelist": ["1782436063", "2222"],
            }
        )
        service = PlanService(PlanStore(self.path), settings, now_fn=lambda: self.now)
        provider = FakeProvider(['{"confidence": 0.9, "actions": []}'])
        router = PlanRouter(service, settings, provider)
        other = dict(self.ctx, owner_id="2222")
        reply = asyncio.run(router.handle_natural_language("有什么计划", other))
        self.assertIsNone(reply)
        self.assertEqual(len(provider.calls), 1)
        self.assertNotIn("机密项目", provider.calls[0]["prompt"])

    def test_nl_multi_action(self):
        self.add_plan()
        response = json.dumps(
            {
                "confidence": 0.9,
                "actions": [
                    {"command": "plan.pause", "args": {"id": "pl_000001"}},
                    {"command": "task.add", "args": {"plan_id": "pl_000001", "title": "任务"}},
                ],
            }
        )
        router, _ = self.make_router([response])
        reply = asyncio.run(router.handle_natural_language("暂停计划并加个任务", self.ctx))
        self.assertIn("暂停", reply)
        self.assertEqual(self.store.get_plan("pl_000001")["status"], "paused")
        self.assertEqual(len(self.store.all_tasks()), 1)

    def test_nl_plan_add_missing_title_creates_default(self):
        response = json.dumps(
            {
                "confidence": 0.9,
                "actions": [{"command": "plan.add", "args": {}}],
            }
        )
        router, _ = self.make_router([response])
        reply = asyncio.run(router.handle_natural_language("创建一个计划", self.ctx))
        self.assertIn("已添加计划", reply)
        plans = list(self.store.all_plans().values())
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0]["title"], "新计划")

    def test_nl_quoted_message_and_history_in_prompt(self):
        provider = FakeProvider(['{"confidence": 0.9, "actions": []}'])
        router = PlanRouter(self.service, self.settings, provider)
        ctx = dict(
            self.ctx,
            quoted_text="计划 pl_000001：每日阅读，截止 2027-01-10",
            quoted_sender_name="ABot",
            history=[
                {"role": "user", "text": "刚才那个计划是什么"},
                {"role": "assistant", "text": "你有计划 pl_000001"},
            ],
        )
        reply = asyncio.run(router.handle_natural_language("这个计划完成了吗", ctx))
        self.assertIsNone(reply)
        prompt = provider.calls[0]["prompt"]
        self.assertIn("每日阅读", prompt)
        self.assertIn("刚才那个计划是什么", prompt)
        self.assertIn("quoted_message", prompt)

    def test_nl_reminder_without_plan_auto_creates(self):
        response = json.dumps(
            {
                "confidence": 0.9,
                "actions": [
                    {
                        "command": "plan.remind",
                        "args": {"title": "打字", "time": "2027-01-01 13:00"},
                    }
                ],
            },
            ensure_ascii=False,
        )
        router, provider = self.make_router([response])
        reply = asyncio.run(
            router.handle_natural_language("1分钟后提醒我打字", self.ctx)
        )
        self.assertIn("已创建计划", reply)
        self.assertEqual(len(self.store.all_plans()), 1)
        self.assertEqual(len(self.store.all_tasks()), 1)
        plan = list(self.store.all_plans().values())[0]
        self.assertEqual(plan["title"], "默认计划")
        self.assertTrue(plan["is_default"])
        rem = list(self.store.all_reminders().values())[0]
        self.assertEqual(rem["target_kind"], "task")
        self.assertEqual(rem["recipients"], ["1782436063"])
        self.assertIn("do NOT ask which plan", provider.calls[0]["system"])

    def test_nl_plan_add_5w1h(self):
        response = json.dumps(
            {
                "confidence": 0.9,
                "actions": [
                    {
                        "command": "plan.add",
                        "args": {
                            "title": "学英语",
                            "why": "升职需要",
                            "what": "能流利开会",
                            "when": "每晚",
                            "where": "家里",
                            "how": "背单词+口语练习",
                        },
                    }
                ],
            },
            ensure_ascii=False,
        )
        router, provider = self.make_router([response])
        reply = asyncio.run(
            router.handle_natural_language(
                "帮我建个学英语的计划，因为升职需要，目标是能流利开会，每晚在家背单词练口语",
                self.ctx,
            )
        )
        self.assertIn("已添加计划", reply)
        plan = list(self.store.all_plans().values())[0]
        self.assertEqual(plan["why"], "升职需要")
        self.assertEqual(plan["what"], "能流利开会")
        self.assertEqual(plan["when"], "每晚")
        self.assertEqual(plan["where"], "家里")
        self.assertEqual(plan["how"], "背单词+口语练习")
        self.assertEqual(plan["who"], ["1782436063"])
        self.assertIn("5W+1H", provider.calls[0]["system"])

    def test_nl_batch_create_multiple_plans(self):
        response = json.dumps(
            {
                "confidence": 0.95,
                "actions": [
                    {"command": "plan.add", "args": {"title": "计划A"}},
                    {"command": "plan.add", "args": {"title": "计划B"}},
                    {"command": "plan.add", "args": {"title": "计划C"}},
                ],
            },
            ensure_ascii=False,
        )
        router, _ = self.make_router([response])
        reply = asyncio.run(
            router.handle_natural_language("帮我建三个计划：计划A、计划B、计划C", self.ctx)
        )
        plans = list(self.store.all_plans().values())
        self.assertEqual(len(plans), 3)
        self.assertEqual({p["title"] for p in plans}, {"计划A", "计划B", "计划C"})
        self.assertEqual(reply.count("已添加计划"), 3)

    def test_nl_create_subplan(self):
        self.add_plan("add 学英语")
        response = json.dumps(
            {
                "confidence": 0.9,
                "actions": [
                    {
                        "command": "plan.add",
                        "args": {
                            "title": "口语",
                            "parent_plan_id": "pl_000001",
                        },
                    }
                ],
            },
            ensure_ascii=False,
        )
        router, provider = self.make_router([response])
        reply = asyncio.run(
            router.handle_natural_language("在学英语计划下创建口语子计划", self.ctx)
        )
        self.assertIn("已添加计划", reply)
        child = self.store.get_plan("pl_000002")
        self.assertEqual(child["parent_plan_id"], "pl_000001")
        self.assertIn("sub-plan", provider.calls[0]["system"])

    def test_nl_tree_image_propagates_flag(self):
        self.add_plan("add 学英语")
        response = json.dumps(
            {
                "confidence": 0.9,
                "actions": [
                    {
                        "command": "plan.tree",
                        "args": {"mode": "image"},
                    }
                ],
            },
            ensure_ascii=False,
        )
        router, _provider = self.make_router([response])
        ctx = dict(self.ctx)
        reply = asyncio.run(
            router.handle_natural_language("查看计划树图片", ctx)
        )
        self.assertIn("计划树", reply)
        self.assertTrue(ctx.get("_plan_tree_image"))

    def test_nl_explicit_image_request_for_tree_and_tasks(self):
        self.add_plan("add 学英语")
        self.service.handle(
            "task", "add pl_000001 | title=背单词", self.ctx
        )
        response = json.dumps(
            {
                "confidence": 0.9,
                "actions": [{"command": "plan.tree", "args": {}}],
            },
            ensure_ascii=False,
        )
        router, _provider = self.make_router([response])
        ctx = dict(self.ctx)
        asyncio.run(
            router.handle_natural_language("查看学英语计划树图片", ctx)
        )
        self.assertTrue(ctx.get("_plan_tree_image"))

        response = json.dumps(
            {
                "confidence": 0.9,
                "actions": [{"command": "task.list", "args": {}}],
            },
            ensure_ascii=False,
        )
        router, _provider = self.make_router([response])
        ctx = dict(self.ctx)
        asyncio.run(router.handle_natural_language("查看任务列表图片", ctx))
        self.assertTrue(ctx.get("_task_list_image"))

    def test_nl_explicit_text_overrides_image_default(self):
        self.add_plan("add 学英语")
        self.settings.tree_render_mode = "image"
        response = json.dumps(
            {
                "confidence": 0.9,
                "actions": [{"command": "plan.tree", "args": {}}],
            },
            ensure_ascii=False,
        )
        router, _provider = self.make_router([response])
        ctx = dict(self.ctx)
        asyncio.run(router.handle_natural_language("查看计划树文本", ctx))
        self.assertFalse(ctx.get("_plan_tree_image"))

    def test_nl_task_convert(self):
        self.add_plan("add 学英语")
        self.service.handle(
            "task", "add pl_000001 | title=口语", self.ctx
        )
        response = json.dumps(
            {
                "confidence": 0.9,
                "actions": [
                    {
                        "command": "task.convert",
                        "args": {"id": "tk_000002"},
                    }
                ],
            },
            ensure_ascii=False,
        )
        router, _provider = self.make_router([response])
        reply = asyncio.run(
            router.handle_natural_language("把tk_000002转换成计划", dict(self.ctx))
        )
        self.assertIn("已将任务", reply)
        converted = next(
            (
                plan for plan in self.store.all_plans().values()
                if plan.get("parent_plan_id") == "pl_000001"
            ),
            None,
        )
        self.assertIsNotNone(converted)
        self.assertIsNone(self.store.get_task("tk_000002"))

    def test_nl_plan_convert(self):
        self.add_plan("add 父计划")
        self.service.handle(
            "plan", "add 子计划 | parent=pl_000001", self.ctx
        )
        response = json.dumps(
            {
                "confidence": 0.9,
                "actions": [
                    {
                        "command": "plan.convert",
                        "args": {"id": "pl_000002"},
                    }
                ],
            },
            ensure_ascii=False,
        )
        router, _provider = self.make_router([response])
        reply = asyncio.run(
            router.handle_natural_language(
                "把pl_000002转换成任务", dict(self.ctx)
            )
        )
        self.assertIn("已将计划", reply)
        self.assertIsNone(self.store.get_plan("pl_000002"))
        converted = next(
            (
                task for task in self.store.all_tasks().values()
                if task.get("title") == "子计划"
            ),
            None,
        )
        self.assertIsNotNone(converted)
        self.assertEqual(converted["plan_id"], "pl_000001")

    def test_nl_task_edit_note_and_content(self):
        self.add_plan("add 学英语")
        self.service.handle(
            "task", "add pl_000001 | title=背单词", self.ctx
        )
        response = json.dumps(
            {
                "confidence": 0.9,
                "actions": [
                    {
                        "command": "task.edit",
                        "args": {
                            "id": "tk_000002",
                            "note": "每天 30 分钟",
                            "what": "积累词汇",
                            "how": "早晚各 15 分钟",
                        },
                    }
                ],
            },
            ensure_ascii=False,
        )
        router, _provider = self.make_router([response])
        reply = asyncio.run(
            router.handle_natural_language(
                "把tk_000002的备注改成每天30分钟，目标积累词汇", dict(self.ctx)
            )
        )
        self.assertIn("已更新任务", reply)
        task = self.store.get_task("tk_000002")
        self.assertEqual(task["note"], "每天 30 分钟")
        self.assertEqual(task["what"], "积累词汇")
        self.assertEqual(task["how"], "早晚各 15 分钟")

    def test_nl_temp_task_without_plan_uses_default(self):
        response = json.dumps(
            {
                "confidence": 0.9,
                "actions": [
                    {
                        "command": "task.add",
                        "args": {"title": "临时任务", "what": "买牛奶"},
                    }
                ],
            },
            ensure_ascii=False,
        )
        router, _ = self.make_router([response])
        reply = asyncio.run(
            router.handle_natural_language("加个临时任务买牛奶", self.ctx)
        )
        self.assertIn("pl_000000", reply)
        task = self.store.get_task("tk_000001")
        self.assertEqual(task["plan_id"], "pl_000000")
        self.assertEqual(task["title"], "临时任务")
        self.assertEqual(task["what"], "买牛奶")

    def test_nl_provider_timeout_fallback(self):
        provider = SlowProvider()
        settings = PlanSettings.from_config(
            {"plan_timezone": "Asia/Shanghai", "plan_llm_timeout_s": 0.05, "plan_llm_max_retries": 0}
        )
        router = PlanRouter(self.service, settings, provider)
        reply = asyncio.run(router.handle_natural_language("建个计划", self.ctx))
        self.assertIsNone(reply)


class SchedulerTest(BaseServiceTest):
    def setUp(self):
        super().setUp()
        self.settings.reminder_missed_grace_s = 3600
        self.settings.reminder_max_attempts = 2

    def _make_reminder(self, repeat="none"):
        self.add_plan()
        self.service.handle("task", "add pl_000001 | 标题=任务", self.ctx)
        reply = self.service.handle(
            "task", f"remind tk_000002 2027-01-02 09:00 | every={repeat}", self.ctx
        )
        self.assertIn("已添加提醒", reply)
        return list(self.store.all_reminders().values())[0]

    def test_scan_fires_once_and_marks_fired(self):
        self._make_reminder()
        ctx = FakeContext()
        scheduler = ReminderScheduler(self.service, ctx, self.settings)
        due = datetime(2027, 1, 2, 9, 0, tzinfo=TZ)
        count = asyncio.run(scheduler.scan_once(due))
        self.assertEqual(count, 1)
        self.assertEqual(len(ctx.sent), 1)
        rem = list(self.store.all_reminders().values())[0]
        self.assertEqual(rem["state"], "fired")
        self.assertEqual(ctx.sent[0][0], self.ctx["session"])
        self.assertIn("任务提醒", ctx.sent[0][1].chain[0].text)
        self.assertIn("tk_000002", ctx.sent[0][1].chain[0].text)
        asyncio.run(scheduler.scan_once(due))
        self.assertEqual(len(ctx.sent), 1)

    def test_repeat_advances_next_occurrence(self):
        self._make_reminder("daily")
        ctx = FakeContext()
        scheduler = ReminderScheduler(self.service, ctx, self.settings)
        due = datetime(2027, 1, 2, 9, 0, tzinfo=TZ)
        asyncio.run(scheduler.scan_once(due))
        rem = list(self.store.all_reminders().values())[0]
        self.assertEqual(rem["state"], "scheduled")
        self.assertEqual(rem["fire_at"], "2027-01-03T09:00:00+08:00")

    def test_target_done_cancels_without_send(self):
        self._make_reminder()
        self.service.handle("task", "done tk_000002", self.ctx)
        ctx = FakeContext()
        scheduler = ReminderScheduler(self.service, ctx, self.settings)
        asyncio.run(scheduler.scan_once(datetime(2027, 1, 2, 9, 0, tzinfo=TZ)))
        self.assertEqual(ctx.sent, [])
        self.assertEqual(list(self.store.all_reminders().values())[0]["state"], "cancelled")

    def test_missed_grace(self):
        self._make_reminder()
        ctx = FakeContext()
        scheduler = ReminderScheduler(self.service, ctx, self.settings)
        late = datetime(2027, 1, 2, 12, 0, tzinfo=TZ)  # 3h > grace 1h
        asyncio.run(scheduler.scan_once(late))
        self.assertEqual(ctx.sent, [])
        self.assertEqual(list(self.store.all_reminders().values())[0]["state"], "missed")

    def test_send_failure_retry_limit(self):
        self._make_reminder()
        ctx = FakeContext(fail=True)
        scheduler = ReminderScheduler(self.service, ctx, self.settings)
        due = datetime(2027, 1, 2, 9, 0, tzinfo=TZ)
        asyncio.run(scheduler.scan_once(due))
        self.assertEqual(list(self.store.all_reminders().values())[0]["state"], "scheduled")
        asyncio.run(scheduler.scan_once(due))
        self.assertEqual(list(self.store.all_reminders().values())[0]["state"], "missed")

    def test_send_return_false_counts_as_failure(self):
        self._make_reminder()
        ctx = FalseContext()
        scheduler = ReminderScheduler(self.service, ctx, self.settings)
        due = datetime(2027, 1, 2, 9, 0, tzinfo=TZ)
        asyncio.run(scheduler.scan_once(due))
        rem = list(self.store.all_reminders().values())[0]
        self.assertEqual(rem["state"], "scheduled")
        self.assertEqual(rem["attempts"], 1)
        asyncio.run(scheduler.scan_once(due))
        self.assertEqual(
            list(self.store.all_reminders().values())[0]["state"], "missed"
        )

    def test_sends_to_custom_recipients(self):
        self.add_plan()
        self.service.handle(
            "task", "add pl_000001 | 标题=吃药", self.ctx
        )
        self.service.handle(
            "task", "remind tk_000002 2027-01-02 09:00 | notify=2222", self.ctx
        )
        ctx = FakeContext()
        scheduler = ReminderScheduler(self.service, ctx, self.settings)
        asyncio.run(scheduler.scan_once(datetime(2027, 1, 2, 9, 0, tzinfo=TZ)))
        sessions = [session for session, _ in ctx.sent]
        self.assertIn("aiocqhttp:FriendMessage:2222", sessions)
        self.assertNotIn(self.ctx["session"], sessions)

    def test_monthly_clamp(self):
        self.add_plan()
        self.service.handle("task", "add pl_000001 | 标题=任务", self.ctx)
        self.service.handle(
            "task", "remind tk_000002 2027-01-31 09:00 | every=monthly", self.ctx
        )
        rem = list(self.store.all_reminders().values())[0]
        scheduler = ReminderScheduler(self.service, FakeContext(), self.settings)
        nxt = scheduler._next_occurrence(rem, datetime(2027, 1, 31, 9, 0, tzinfo=TZ))
        self.assertEqual(nxt[0], "2027-02-28T09:00:00+08:00")


class ProviderAdapterTest(unittest.TestCase):
    def test_llm_generate_current_provider(self):
        from ABot.plan_utils.provider import AstrBotProvider

        class Ctx:
            def __init__(self):
                self.calls = []

            async def get_current_chat_provider_id(self, umo):
                self.calls.append(("id", umo))
                return "p1"

            async def llm_generate(self, chat_provider_id, prompt, system_prompt=None):
                self.calls.append(("gen", chat_provider_id, prompt, system_prompt))

                class Resp:
                    completion_text = '{"actions": []}'

                return Resp()

        ctx = Ctx()
        settings = PlanSettings.from_config({"plan_timezone": "Asia/Shanghai"})
        provider = AstrBotProvider(ctx, settings)
        out = asyncio.run(provider.generate(system_prompt="sys", prompt="hi", umo="s1"))
        self.assertEqual(out, '{"actions": []}')
        self.assertEqual(ctx.calls[0], ("id", "s1"))
        self.assertEqual(ctx.calls[1][1], "p1")

    def test_configured_provider_id_skips_session_lookup(self):
        from ABot.plan_utils.provider import AstrBotProvider

        class Ctx:
            def __init__(self):
                self.gen_args = None

            async def get_current_chat_provider_id(self, umo):
                raise AssertionError("should not be called")

            async def llm_generate(self, chat_provider_id, prompt, system_prompt=None):
                self.gen_args = (chat_provider_id, prompt, system_prompt)

                class Resp:
                    completion_text = "ok"

                return Resp()

        ctx = Ctx()
        settings = PlanSettings.from_config({"plan_llm_provider_id": "pid-1"})
        out = asyncio.run(
            AstrBotProvider(ctx, settings).generate(system_prompt="s", prompt="p", umo=None)
        )
        self.assertEqual(out, "ok")
        self.assertEqual(ctx.gen_args[0], "pid-1")


class MainIntegrationTest(unittest.TestCase):
    def setUp(self):
        import ABot.db_utils.database as database
        import ABot.main as main
        import ABot.plan_utils.store as plan_store

        self.main = main
        self.database = database
        self.plan_store = plan_store
        self.tmp = tempfile.mkdtemp(prefix="abot-plan-main-")
        self._old_db_base = database.base_dir
        self._old_plan_file = plan_store.DEFAULT_FILE
        self._old_bot = main.bot
        self._old_cfg = main.plugin_config
        self._old_ctx = main.plugin_context
        main.bot = None
        main.plugin_config = None
        main.plugin_context = None
        main._dialog_history.clear()
        database.base_dir = self.tmp
        plan_store.DEFAULT_FILE = os.path.join(self.tmp, "plans.json")

    def tearDown(self):
        self.main.bot = self._old_bot
        self.main.plugin_config = self._old_cfg
        self.main.plugin_context = self._old_ctx
        self.database.base_dir = self._old_db_base
        self.plan_store.DEFAULT_FILE = self._old_plan_file
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_keyword_subcommand_via_process_event(self):
        reply = self.main.process_event("计划 添加 周报 | 截止=2027-01-10")
        self.assertIn("已添加计划", reply)
        listing = self.main.process_event("plan list")
        self.assertIn("pl_000001", listing)
        self.assertIn("周报", listing)

    def test_delete_shortcut_for_cancelled_plan_and_task(self):
        store = self.main._ensure_bot().plan_service.store
        self.main.process_event("plan add 旧计划")
        self.main.process_event("plan cancel pl_000001")
        reply = asyncio.run(self.main.handle_message("彻底删除pl_000001"))
        self.assertIn("已删除计划", reply)
        self.assertIsNone(store.get_plan("pl_000001"))

        self.main.process_event("plan add 任务计划")
        self.main.process_event("task add pl_000002 | title=待删除任务")
        reply = asyncio.run(self.main.handle_message("删除任务tk_000003"))
        self.assertIn("已删除任务", reply)
        self.assertIsNone(store.get_task("tk_000003"))

    def test_convert_task_shortcut(self):
        store = self.main._ensure_bot().plan_service.store
        self.main.process_event("plan add 学英语")
        self.main.process_event("task add pl_000001 | title=口语")
        reply = asyncio.run(self.main.handle_message("tk_000002 转换成计划"))
        self.assertIn("已将任务", reply)
        converted = next(
            (
                plan for plan in store.all_plans().values()
                if plan.get("title") == "口语" and not plan.get("is_default")
            ),
            None,
        )
        self.assertIsNotNone(converted)
        self.assertEqual(converted["parent_plan_id"], "pl_000001")
        self.assertIsNone(store.get_task("tk_000002"))

    def test_plan_convert_shortcut(self):
        store = self.main._ensure_bot().plan_service.store
        self.main.process_event("plan add 父计划")
        self.main.process_event("plan add 子计划 | parent=pl_000001")
        reply = asyncio.run(self.main.handle_message("pl_000002 转换成任务"))
        self.assertIn("已将计划", reply)
        self.assertIsNone(store.get_plan("pl_000002"))
        converted = next(
            (
                task for task in store.all_tasks().values()
                if task.get("title") == "子计划"
            ),
            None,
        )
        self.assertIsNotNone(converted)
        self.assertEqual(converted["plan_id"], "pl_000001")

    def test_reminder_cancel_shortcut(self):
        store = self.main._ensure_bot().plan_service.store
        self.main.process_event("plan add 提醒测试")
        self.main.process_event("task add pl_000001 | title=被提醒任务")
        self.main.process_event("task remind tk_000002 2027-02-01 10:00")
        reply = asyncio.run(self.main.handle_message("取消提醒tk_000002"))
        self.assertIn("已取消", reply)
        cancelled = [
            r for r in store.all_reminders().values()
            if r.get("target_id") == "tk_000002"
            and r.get("state") == "cancelled"
        ]
        self.assertTrue(cancelled)

    def test_help_mentions_plan_and_task(self):
        reply = self.main.process_event("help")
        self.assertIn("abot plan", reply)
        self.assertIn("abot task", reply)

    def test_natural_language_falls_back_without_provider(self):
        reply = asyncio.run(self.main.handle_message("hello"))
        self.assertIn("sorry", reply)

    def test_plugin_config_injection(self):
        self.main.ABot(None, {"plan_private_whitelist": ["u1"], "plan_group_whitelist": ["g1"]})
        current = self.main._ensure_bot()
        self.assertEqual(current.plan_settings.private_whitelist, ["u1"])
        self.assertEqual(current.plan_settings.group_whitelist, ["g1"])

    def test_whitelist_enforced_via_process_event(self):
        ctx = {"owner_id": "u-other", "is_private": True, "enforce_whitelist": True}
        reply = self.main.process_event("plan add 未授权计划", ctx)
        self.assertIn("无权限", reply)
        self.assertIsNone(
            self.main.process_event(
                "plan add 未授权计划",
                {"owner_id": "u-other", "is_private": False, "group_id": "111", "enforce_whitelist": True},
            )
        )

    def test_plan_keyword_uses_owner_context(self):
        reply = self.main.process_event(
            "plan add 主人计划",
            {
                "owner_id": "1782436063",
                "session": "s1",
                "is_private": True,
                "enforce_whitelist": True,
            },
        )
        self.assertIn("已添加计划", reply)
        self.assertIn("pl_000001", self.main.bot.plan_service.store.all_plans())

    def test_quote_context_extracted_into_ctx(self):
        import astrbot.api.message_components as Comp

        class FakeMessageObj:
            def __init__(self):
                self.message = [
                    Comp.Reply(
                        sender_id="10001",
                        sender_nickname="ABot",
                        message_str="计划 pl_000001：每日阅读",
                    )
                ]
                self.raw_message = None

        class FakeEvent:
            message_str = "这个计划完成了吗"
            unified_msg_origin = "aiocqhttp:FriendMessage:1782436063"
            message_obj = FakeMessageObj()

            def get_sender_id(self):
                return "1782436063"

            def get_group_id(self):
                return ""

            def is_private_chat(self):
                return True

        ctx = self.main._event_ctx(FakeEvent())
        self.assertIn("每日阅读", ctx["quoted_text"])
        self.assertEqual(ctx["quoted_sender_name"], "ABot")

    def test_dialog_history_recorded(self):
        ctx = {"owner_id": "u1", "session": "s1", "is_private": True}
        asyncio.run(self.main.handle_message("hello", ctx))
        history = self.main._get_history("s1::u1")
        self.assertTrue(any(e["role"] == "user" and "hello" in e["text"] for e in history))
        self.assertTrue(any(e["role"] == "assistant" for e in history))


if __name__ == "__main__":
    unittest.main(verbosity=2)
