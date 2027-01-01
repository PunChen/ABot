# -*- coding: utf-8 -*-
"""计划管理：业务规则、状态机、白名单、提醒记录、导入导出。"""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta

from astrbot.api import logger

from ..lang_utils import text as text_utils
from .commands import (
    COMMANDS,
    FIELD_ALIASES,
    VIEW_ALIASES,
    get_command,
    help_text,
    normalize_lang,
    normalize_repeat,
    resolve_view,
    validate_args,
)
from .constants import (
    DEFAULT_PLAN_ID,
    DEFAULT_PLAN_TITLE,
    PLAN_STATUSES,
    PLAN_TRANSITIONS,
    SCHEMA_VERSION,
    TASK_STATUSES,
    TASK_TRANSITIONS,
    has_cjk,
)
from .errors import PlanError
from .parser import format_dt, parse_command, parse_stored_dt, parse_time, parse_until
from .store import PlanStore

STATUS_NAMES = {
    "active": ("进行中", "Active"),
    "paused": ("暂停", "Paused"),
    "todo": ("待办", "To-do"),
    "in_progress": ("进行中", "In progress"),
    "blocked": ("阻塞", "Blocked"),
    "done": ("已完成", "Done"),
    "cancelled": ("已取消", "Cancelled"),
}

STATUS_GLYPHS = {
    "active": "[>]",
    "paused": "[||]",
    "todo": "[ ]",
    "in_progress": "[~]",
    "blocked": "[!]",
    "done": "[x]",
    "cancelled": "[-]",
}

REPEAT_NAMES = {
    "none": ("一次", "once"),
    "daily": ("每日", "daily"),
    "weekly": ("每周", "weekly"),
    "monthly": ("每月", "monthly"),
}

OPEN_PLAN_STATUSES = ("active", "paused")
OPEN_TASK_STATUSES = ("todo", "in_progress", "blocked")


class PlanService:
    def __init__(self, store=None, settings=None, now_fn=None):
        from .constants import PlanSettings

        self.store = store if store is not None else PlanStore()
        self.settings = settings if settings is not None else PlanSettings.from_config(None)
        self.tz = self.settings.get_tz()
        self._now_fn = now_fn
        try:
            self._migrate_default_plan()
        except Exception as exc:
            logger.warning(f"migrate default plan failed: {exc}")

    # ---------- time / language / access ----------

    def now(self):
        if self._now_fn is not None:
            value = self._now_fn()
            if isinstance(value, datetime):
                return value if value.tzinfo else value.replace(tzinfo=self.tz)
        return datetime.now(self.tz)

    def _owner(self, ctx):
        return str((ctx or {}).get("owner_id", "local"))

    def _session(self, ctx):
        return str((ctx or {}).get("session", "local"))

    def _source(self, ctx):
        return str((ctx or {}).get("source", "command"))

    def resolve_lang(self, ctx, text=""):
        owner = self._owner(ctx)
        pref = None
        try:
            pref = self.store.get_pref(owner).get("lang")
        except Exception:
            pref = None
        if pref in ("zh", "en"):
            return pref
        cfg = self.settings.reply_language
        if cfg in ("zh", "en"):
            return cfg
        return "zh" if has_cjk(text) else "en"

    def check_access(self, ctx, lang):
        ctx = ctx or {}
        if not ctx.get("enforce_whitelist"):
            return True, None
        if ctx.get("is_private", True):
            owner = self._owner(ctx)
            if owner in self.settings.private_whitelist:
                return True, None
            text = (
                "无权限使用计划管理（你不在私聊白名单中）。"
                if lang == "zh"
                else "Not authorized: you are not in the plan private whitelist."
            )
            return False, text
        gid = str(ctx.get("group_id") or "")
        if gid and gid in self.settings.group_whitelist:
            return True, None
        return False, None  # 群聊未授权：静默

    # ---------- entrypoints ----------

    def handle(self, namespace, text, ctx=None):
        ctx = ctx or {}
        text = str(text or "").strip()
        lang = self.resolve_lang(ctx, text)
        allowed, denial = self.check_access(ctx, lang)
        if not allowed:
            return denial
        try:
            sub, args = parse_command(namespace, text)
            with self.store.lock:
                return self._execute(namespace, sub, args, ctx, lang)
        except PlanError as err:
            return self.error_text(err, lang)
        except Exception as exc:
            logger.error(f"plan command failed ({namespace} {text!r}): {exc}")
            return "计划管理内部错误，请稍后再试。" if lang == "zh" else "Internal plan error, please retry."

    def handle_action(self, command_name, args, ctx=None, lang=None):
        """执行一条结构化命令（供 LLM 路由使用），返回回复文本。"""
        ctx = ctx or {}
        parsed = get_command(command_name)
        if parsed is None:
            return self.error_text(PlanError("unknown_command", command=command_name), lang or "zh")
        namespace, sub, _meta = parsed
        if lang is None:
            lang = self.resolve_lang(ctx, str(args.get("title") or ""))
        allowed, denial = self.check_access(ctx, lang)
        if not allowed:
            return denial
        try:
            normalized = validate_args(command_name, args or {})
            with self.store.lock:
                return self._execute(namespace, sub, normalized, ctx, lang)
        except ValueError as exc:
            return self.error_text(PlanError("invalid_args", arg=str(exc)), lang)
        except PlanError as err:
            return self.error_text(err, lang)
        except Exception as exc:
            logger.error(f"plan action failed ({command_name}): {exc}")
            return "计划管理内部错误，请稍后再试。" if lang == "zh" else "Internal plan error, please retry."

    def _execute(self, namespace, sub, args, ctx, lang):
        if namespace == "plan":
            if sub in (
                "add", "list", "show", "edit", "del", "convert",
                "export", "import", "review", "lang", "help",
            ):
                return getattr(self, f"_plan_{sub}")(args, ctx, lang)
            if sub == "tree":
                return self._plan_tree(args, ctx, lang)
            if sub == "reminders":
                return self._plan_reminders(args, ctx, lang)
            if sub == "remind":
                return self._remind_add(args, ctx, lang)
            if sub == "unremind":
                return self._unremind(args, ctx, lang)
            if sub in ("pause", "resume", "done", "cancel", "reopen"):
                return self._plan_transition(sub, args, ctx, lang)
        elif namespace == "task":
            if sub in ("add", "list", "show", "edit", "del", "convert", "help"):
                return getattr(self, f"_task_{sub}")(args, ctx, lang)
            if sub == "reminders":
                return self._plan_reminders(args, ctx, lang)
            if sub == "remind":
                return self._remind_add(args, ctx, lang)
            if sub == "unremind":
                return self._unremind(args, ctx, lang)
            if sub in ("start", "block", "unblock", "done", "cancel", "reopen"):
                return self._task_transition(sub, args, ctx, lang)
        raise PlanError("unknown_subcommand", token=sub)

    # ---------- errors / formatting ----------

    def _status_name(self, status, lang):
        zh, en = STATUS_NAMES.get(status, (status, status))
        return zh if lang == "zh" else en

    def error_text(self, err, lang):
        code = err.code
        p = err.params
        zh = lang == "zh"
        if code == "usage":
            ns = p.get("namespace", "plan")
            sub = p.get("sub", "")
            meta = COMMANDS.get((ns, sub), {})
            usage = meta.get("usage_zh" if zh else "usage_en", sub)
            prefix = f"abot {ns} "
            return (f"用法：{prefix}{usage}" if zh else f"Usage: {prefix}{usage}")
        texts = {
            "unknown_subcommand": ("未知子命令：{token}", "Unknown subcommand: {token}"),
            "unknown_field": ("未知字段：{field}", "Unknown field: {field}"),
            "invalid_field": ("字段格式无效：{field}（应为 key=value）", "Invalid field: {field} (expected key=value)"),
            "invalid_time": ("时间格式无效：{value}", "Invalid time: {value}"),
            "time_passed": ("时间已过：{value}", "Time has passed: {value}"),
            "invalid_priority": ("优先级无效（应为 1-4）：{value}", "Invalid priority (1-4): {value}"),
            "invalid_page": ("页码无效：{value}", "Invalid page: {value}"),
            "invalid_repeat": ("周期无效：{value}", "Invalid repeat: {value}"),
            "invalid_lang": ("语言无效：{value}", "Invalid language: {value}"),
            "invalid_view": ("视图无效：{value}", "Invalid view: {value}"),
            "invalid_mode": (
                "展示模式无效（text/image）：{value}",
                "Invalid display mode (text/image): {value}",
            ),
            "title_required": ("标题不能为空", "Title is required"),
            "title_too_long": ("标题过长（最多 {max} 字符）", "Title too long (max {max} chars)"),
            "note_too_long": ("备注过长（最多 {max} 字符）", "Note too long (max {max} chars)"),
            "tags_too_many": ("标签过多（最多 {max} 个）", "Too many tags (max {max})"),
            "tag_too_long": ("标签过长（最多 {max} 字符）：{tag}", "Tag too long (max {max} chars): {tag}"),
            "not_found": ("未找到计划或任务：{id}", "Plan or task not found: {id}"),
            "plan_not_active": ("计划已结束，不能新增任务：{id}", "Plan is not active, cannot add task: {id}"),
            "plan_has_children": (
                "计划 {id} 还有 {count} 个子计划，不能转换为任务",
                "Plan {id} has {count} sub-plan(s) and cannot be converted to a task",
            ),
            "plan_ended": ("所属计划已结束：{id}", "The parent plan has ended: {id}"),
            "invalid_transition": (
                "操作无效：当前状态 {from} 不能执行 {action}",
                "Invalid operation: cannot {action} from status {from}",
            ),
            "no_fields": ("没有要修改的字段", "No fields to edit"),
            "invalid_until": ("until 不能早于提醒时间", "until cannot be earlier than the reminder time"),
            "reminder_limit": ("每个目标最多 {max} 条提醒", "At most {max} reminders per target"),
            "reminder_not_found": ("未找到提醒：{id}", "Reminder not found: {id}"),
            "target_closed": ("目标已结束，不能添加提醒：{id}", "Target has ended, cannot add reminder: {id}"),
            "storage_read_only": ("计划数据只读（版本不兼容），拒绝写入", "Plan data is read-only (schema too new); write refused"),
            "storage_write_failed": ("保存计划数据失败", "Failed to save plan data"),
            "bad_json": ("JSON 格式无效", "Invalid JSON"),
            "import_invalid": ("导入数据结构无效", "Invalid import structure"),
            "import_schema": ("导入数据版本不受支持", "Unsupported import schema version"),
            "invalid_args": ("参数无效：{arg}", "Invalid argument: {arg}"),
            "unknown_command": ("未知命令：{command}", "Unknown command: {command}"),
            "invalid_recipient": ("通知对象无效：{value}", "Invalid recipient: {value}"),
            "default_plan_locked": ("默认计划不可修改或删除", "The default plan cannot be modified or deleted"),
            "invalid_parent": ("父计划无效：{id}", "Invalid parent plan: {id}"),
            "parent_closed": ("父计划已结束：{id}", "Parent plan has ended: {id}"),
            "plan_cycle": ("父子计划不能成环：{id}", "Plan hierarchy cannot contain a cycle: {id}"),
        }
        if code == "invalid_transition":
            params = dict(p)
            params["from"] = self._status_name(p.get("from", ""), lang)
            return (texts[code][0] if zh else texts[code][1]).format(**params)
        zh_t, en_t = texts.get(code, (f"错误：{code}", f"Error: {code}"))
        template = zh_t if zh else en_t
        try:
            return template.format(**p)
        except Exception:
            return template

    def _tags(self, value):
        raw = []
        if isinstance(value, str):
            raw = value.split(",")
        elif isinstance(value, (list, tuple, set)):
            raw = list(value)
        out = []
        for item in raw:
            tag = str(item).strip().lower().lstrip("#")
            if tag and tag not in out:
                out.append(tag)
        if len(out) > self.settings.max_tags:
            raise PlanError("tags_too_many", max=self.settings.max_tags)
        for tag in out:
            if len(tag) > self.settings.max_tag_len:
                raise PlanError("tag_too_long", tag=tag, max=self.settings.max_tag_len)
        return out

    def _priority(self, value):
        if value is None or value == "":
            return 3
        try:
            num = int(value)
        except (TypeError, ValueError):
            raise PlanError("invalid_priority", value=value)
        if num not in (1, 2, 3, 4):
            raise PlanError("invalid_priority", value=value)
        return num

    def _page(self, value):
        if value is None or value == "":
            return 1
        try:
            num = int(value)
        except (TypeError, ValueError):
            raise PlanError("invalid_page", value=value)
        if num < 1:
            raise PlanError("invalid_page", value=value)
        return num

    def _check_title(self, title):
        if not title:
            raise PlanError("title_required")
        if len(title) > self.settings.max_title_len:
            raise PlanError("title_too_long", max=self.settings.max_title_len)
        return title

    def _check_note(self, note):
        if len(note) > self.settings.max_note_len:
            raise PlanError("note_too_long", max=self.settings.max_note_len)
        return note

    def _check_text(self, value):
        return self._check_note(str(value or "").strip())

    def _parse_who(self, value, owner):
        """5W 的 Who：默认创建者，可指定多个（逗号/数组）。"""
        if value is None or value == "" or value == []:
            return [owner]
        if isinstance(value, str):
            items = value.split(",")
        elif isinstance(value, (list, tuple, set)):
            items = list(value)
        else:
            items = [value]
        out = []
        for item in items:
            who = str(item).strip()
            if who and who not in out:
                out.append(who)
        return out or [owner]

    def _add_history(self, item, action, **extra):
        history = item.setdefault("history", [])
        entry = {"ts": self.now().isoformat(), "action": action}
        entry.update(extra)
        history.append(entry)
        max_history = self.settings.max_history
        if len(history) > max_history:
            del history[:-max_history]

    def _item_due(self, item):
        return parse_stored_dt(item.get("due_at"), self.tz)

    def _overdue_days(self, item, open_statuses, now):
        if item.get("status") not in open_statuses:
            return 0
        due = self._item_due(item)
        if due is None or due >= now:
            return 0
        seconds = (now - due).total_seconds()
        return max(1, int(math.ceil(seconds / 86400.0)))

    def _is_overdue(self, item, open_statuses, now):
        return self._overdue_days(item, open_statuses, now) > 0

    def _plan_progress(self, plan_id, owner=None):
        plan_ids = self._subtree_plan_ids(plan_id)
        tasks = [
            t for t in self.store.all_tasks().values()
            if str(t.get("plan_id")) in plan_ids
            and (owner is None or str(t.get("owner_id")) == owner)
        ]
        total = len([t for t in tasks if t.get("status") != "cancelled"])
        if total == 0:
            return None
        done = len([t for t in tasks if t.get("status") == "done"])
        return f"{done}/{total}"

    def _plan_line(self, plan, lang, now, show_parent=False):
        zh = lang == "zh"
        parts = [
            STATUS_GLYPHS.get(plan.get("status"), "[?]"),
            plan.get("id", "?"),
            str(plan.get("title", "")),
        ]
        due = self._item_due(plan)
        if due is not None:
            parts.append((f"截止 {format_dt(due)}" if zh else f"due {format_dt(due)}"))
        parts.append(f"P{plan.get('priority', 3)}")
        tags = plan.get("tags") or []
        if tags:
            parts.append(" ".join(f"#{tag}" for tag in tags))
        progress = self._plan_progress(plan.get("id"))
        if progress:
            parts.append((f"进度 {progress}" if zh else f"progress {progress}"))
        days = self._overdue_days(plan, OPEN_PLAN_STATUSES, now)
        if days:
            parts.append((f"逾期 {days} 天" if zh else f"overdue {days} day(s)"))
        reminder_count = self._scheduled_reminder_count(
            [plan.get("id")] + [t.get("id") for t in self._tasks_of_plan(plan.get("id"))]
        )
        if reminder_count:
            parts.append(f"⏰ {reminder_count}")
        if show_parent and plan.get("parent_plan_id"):
            parts.append(f"↳{plan.get('parent_plan_id')}")
        return " ".join(parts)

    def _task_line(self, task, lang, now):
        zh = lang == "zh"
        parts = [
            STATUS_GLYPHS.get(task.get("status"), "[?]"),
            task.get("id", "?"),
            str(task.get("title", "")),
        ]
        due = self._item_due(task)
        if due is not None:
            parts.append(f"@{format_dt(due)}")
        if task.get("plan_id"):
            parts.append(f"({task.get('plan_id')})")
        if task.get("status") == "blocked" and task.get("blocked_reason"):
            parts.append((f"阻塞：{task['blocked_reason']}" if zh else f"blocked: {task['blocked_reason']}"))
        days = self._overdue_days(task, OPEN_TASK_STATUSES, now)
        if days:
            parts.append((f"逾期 {days} 天" if zh else f"overdue {days} day(s)"))
        reminder_count = self._scheduled_reminder_count([task.get("id")])
        if reminder_count:
            parts.append(f"⏰ {reminder_count}")
        return " ".join(parts)

    def _tasks_of_plan(self, plan_id):
        return [
            t for t in self.store.all_tasks().values() if t.get("plan_id") == plan_id
        ]

    def _owned_plan(self, plan_id, owner):
        plan = self.store.get_plan(str(plan_id or ""))
        if not plan:
            raise PlanError("not_found", id=str(plan_id or ""))
        if self._is_default_plan(plan):
            return plan
        if str(plan.get("owner_id")) != owner:
            raise PlanError("not_found", id=str(plan_id or ""))
        return plan

    def _owned_task(self, task_id, owner):
        task = self.store.get_task(str(task_id or ""))
        if not task or str(task.get("owner_id")) != owner:
            raise PlanError("not_found", id=str(task_id or ""))
        return task

    # ---------- plan commands ----------

    def _plan_add(self, args, ctx, lang):
        owner = self._owner(ctx)
        now = self.now()
        default_title = "新计划" if lang == "zh" else "New plan"
        title = str(args.get("title") or "").strip() or default_title
        title = self._check_title(title)
        note = self._check_note(str(args.get("note") or ""))
        priority = self._priority(args.get("priority"))
        tags = self._tags(args.get("tags"))
        why = self._check_text(args.get("why"))
        what = self._check_text(args.get("what"))
        who = self._parse_who(args.get("who"), owner)
        when = self._check_text(args.get("when"))
        where = self._check_text(args.get("where"))
        how = self._check_text(args.get("how"))
        due_dt = parse_time(args["due"], self.tz, now) if str(args.get("due") or "").strip() else None
        with self.store.lock:
            self.store.ensure_writable()
            parent_id = self._validate_parent_plan(args.get("parent_plan_id"), owner)
            plan_id = self.store.next_id("pl_")
            plan = {
                "id": plan_id,
                "owner_id": owner,
                "session": self._session(ctx),
                "title": title,
                "note": note,
                "why": why,
                "what": what,
                "who": who,
                "when": when,
                "where": where,
                "how": how,
                "parent_plan_id": parent_id,
                "is_default": False,
                "status": "active",
                "priority": priority,
                "tags": tags,
                "due_at": due_dt.isoformat() if due_dt else None,
                "created_at": now.isoformat(),
                "updated_at": now.isoformat(),
                "completed_at": None,
                "source": self._source(ctx),
                "history": [],
            }
            self._add_history(plan, "created")
            self.store.put_plan(plan)
            auto_rem = self._sync_due_reminder("plan", plan, ctx, lang, now)
            self.store.save()
        extra = []
        if due_dt:
            extra.append(("截止 " if lang == "zh" else "due ") + format_dt(due_dt))
        extra.append(f"P{priority}")
        if tags:
            extra.append(("标签 " if lang == "zh" else "tags ") + " ".join(tags))
        if parent_id:
            extra.append(("父计划 " if lang == "zh" else "parent ") + parent_id)
        if auto_rem is not None and auto_rem.get("state") == "scheduled":
            extra.append("已设到期提醒" if lang == "zh" else "due reminder set")
        suffix = "（" + "，".join(extra) + "）" if lang == "zh" else " (" + ", ".join(extra) + ")"
        if lang == "zh":
            return f"已添加计划 {plan_id}：{title}{suffix}"
        return f"Plan added {plan_id}: {title}{suffix}"

    def _plan_list(self, args, ctx, lang):
        owner = self._owner(ctx)
        now = self.now()
        view = args.get("view") or "active"
        valid = set(VIEW_ALIASES["plan"].values())
        if view not in valid:
            raise PlanError("invalid_view", value=view)
        filter_tags = [
            str(tag).strip().lower().lstrip("#")
            for tag in (args.get("tags") or [])
            if str(tag).strip()
        ]
        page = self._page(args.get("page"))
        items = []
        for plan in self.store.all_plans().values():
            if str(plan.get("owner_id")) != owner:
                continue
            if self._is_default_plan(plan):
                # 默认计划仅在任务/提醒视图中体现，计划列表默认隐藏
                continue
            status = plan.get("status")
            if view == "all":
                ok = True
            elif view == "active":
                ok = status == "active"
            elif view == "paused":
                ok = status == "paused"
            elif view == "done":
                ok = status == "done"
            elif view == "cancelled":
                ok = status == "cancelled"
            elif view == "overdue":
                ok = self._is_overdue(plan, OPEN_PLAN_STATUSES, now)
            elif view in ("today", "week"):
                ok = self._in_time_window(plan, view, now)
            else:
                ok = False
            if not ok:
                continue
            if filter_tags and not all(tag in (plan.get("tags") or []) for tag in filter_tags):
                continue
            items.append(plan)
        items.sort(key=self._plan_sort_key)
        lines = [
            f"计划（{len(items)}）" if lang == "zh" else f"Plans ({len(items)})"
        ]
        slice_items, page, total_pages = self._paginate(items, page)
        if not slice_items:
            lines.append("（无）" if lang == "zh" else "(none)")
        else:
            lines.extend(self._plan_line(p, lang, now, show_parent=True) for p in slice_items)
        foot = self._page_footer("plan", page, total_pages, lang)
        if foot:
            lines.append(foot)
        return "\n".join(lines)

    def _plan_sort_key(self, item):
        finished = item.get("status") in ("done", "cancelled")
        due = self._item_due(item)
        due_ts = due.timestamp() if due else 0
        return (
            1 if finished else 0,
            0 if due else 1,
            due_ts,
            int(item.get("priority", 3)),
            str(item.get("created_at", "")),
        )

    def _in_time_window(self, item, view, now):
        status = item.get("status")
        open_statuses = OPEN_PLAN_STATUSES if item.get("id", "").startswith("pl_") else OPEN_TASK_STATUSES
        if status not in open_statuses:
            return False
        due = self._item_due(item)
        if due is None:
            return False
        due_date = due.astimezone(self.tz).date() if due.tzinfo else due.date()
        diff = (due_date - now.date()).days
        if view == "today":
            return diff == 0
        return 0 <= diff <= 7

    def _paginate(self, items, page):
        page_size = self.settings.page_size
        total = len(items)
        total_pages = max(1, (total + page_size - 1) // page_size)
        if page > total_pages:
            page = total_pages
        start = (page - 1) * page_size
        return items[start:start + page_size], page, total_pages

    def _page_footer(self, namespace, page, total_pages, lang):
        if total_pages <= 1:
            return ""
        if lang == "zh":
            if page < total_pages:
                return f"— 第 {page}/{total_pages} 页，用 abot {namespace} list page={page + 1} 继续 —"
            return f"— 第 {page}/{total_pages} 页 —"
        if page < total_pages:
            return f"— Page {page}/{total_pages}, use abot {namespace} list page={page + 1} for more —"
        return f"— Page {page}/{total_pages} —"

    def _plan_show(self, args, ctx, lang):
        owner = self._owner(ctx)
        now = self.now()
        plan = self._owned_plan(args.get("id"), owner)
        is_default = self._is_default_plan(plan)
        zh = lang == "zh"
        lines = [
            f"计划 {plan['id']}" if zh else f"Plan {plan['id']}",
            (f"标题：{plan.get('title','')}" if zh else f"Title: {plan.get('title','')}"),
            (
                f"状态：{self._status_name(plan.get('status'), lang)}  P{plan.get('priority',3)}  "
                f"截止 {format_dt(plan.get('due_at'), self.tz)}  标签 {', '.join(plan.get('tags') or []) or '无'}"
                if zh
                else f"Status: {self._status_name(plan.get('status'), lang)}  P{plan.get('priority',3)}  "
                f"due {format_dt(plan.get('due_at'), self.tz)}  tags {', '.join(plan.get('tags') or []) or 'none'}"
            ),
        ]
        parent_id = str(plan.get("parent_plan_id") or "")
        if parent_id:
            parent = self.store.get_plan(parent_id)
            parent_label = (
                f"{parent_id} {parent.get('title', '')}" if parent else parent_id
            )
            lines.append(
                ("父计划：" if zh else "Parent plan: ") + parent_label.strip()
            )
        children = sorted(
            [
                p for p in self.store.all_plans().values()
                if str(p.get("parent_plan_id")) == plan["id"]
                and not self._is_default_plan(p)
                and str(p.get("owner_id")) == owner
            ],
            key=self._plan_sort_key,
        )
        if children:
            lines.append(
                (f"子计划（{len(children)}）：" if zh else f"Sub-plans ({len(children)}):")
            )
            for child in children:
                lines.append("  " + self._plan_line(child, lang, now))
        for key, zh_label, en_label in (
            ("why", "为什么", "Why"),
            ("what", "做什么", "What"),
            ("who", "谁", "Who"),
            ("when", "何时", "When"),
            ("where", "何地", "Where"),
            ("how", "如何", "How"),
        ):
            value = plan.get(key)
            if key == "who":
                value = ", ".join(str(x) for x in (value or []))
            if value:
                lines.append(f"{zh_label}：{value}" if zh else f"{en_label}: {value}")
        if plan.get("note"):
            lines.append(("备注：" if zh else "Note: ") + str(plan["note"]))
        task_list = self._tasks_of_plan(plan["id"])
        if is_default:
            task_list = [t for t in task_list if str(t.get("owner_id")) == owner]
        progress = self._plan_progress(
            plan["id"], owner if is_default else None
        )
        if progress:
            lines.append(("进度：" if zh else "Progress: ") + progress)
        total_reminders = self._scheduled_reminder_count(
            [plan["id"]] + [t["id"] for t in task_list]
        )
        if total_reminders:
            lines.append(
                ("待触发提醒：" if zh else "Scheduled reminders: ")
                + str(total_reminders)
            )
        tasks = sorted(task_list, key=self._plan_sort_key)
        lines.append((f"任务（{len(tasks)}）：" if zh else f"Tasks ({len(tasks)}):"))
        if not tasks:
            lines.append(("（无）" if zh else "(none)"))
        else:
            lines.extend("  " + self._task_line(t, lang, now) for t in tasks)
        reminders = [
            r for r in self.store.all_reminders().values()
            if r.get("target_id") == plan["id"] and r.get("state") != "cancelled"
            and (not is_default or str(r.get("owner_id")) == owner)
        ]
        if reminders:
            lines.append((f"提醒（{len(reminders)}）：" if zh else f"Reminders ({len(reminders)}):"))
            for rem in reminders:
                lines.append("  " + self._reminder_line(rem, lang))
        return "\n".join(lines)

    def _plan_edit(self, args, ctx, lang):
        owner = self._owner(ctx)
        plan = self._owned_plan(args.get("id"), owner)
        if self._is_default_plan(plan):
            raise PlanError("default_plan_locked")
        changed = []
        with self.store.lock:
            self.store.ensure_writable()
            if "title" in args:
                plan["title"] = self._check_title(str(args["title"]).strip())
                changed.append("title")
            if "parent_plan_id" in args:
                plan["parent_plan_id"] = self._validate_parent_plan(
                    args.get("parent_plan_id"), owner, self_id=plan["id"]
                )
                changed.append("parent_plan_id")
            if "note" in args:
                plan["note"] = self._check_note(str(args["note"]))
                changed.append("note")
            for key in ("why", "what", "when", "where", "how"):
                if key in args:
                    plan[key] = self._check_text(args[key])
                    changed.append(key)
            if "who" in args:
                plan["who"] = self._parse_who(args["who"], owner)
                changed.append("who")
            if "due" in args:
                value = str(args.get("due") or "").strip()
                plan["due_at"] = parse_time(value, self.tz, self.now()).isoformat() if value else None
                changed.append("due")
            if "priority" in args:
                plan["priority"] = self._priority(args["priority"])
                changed.append("priority")
            if "tags" in args:
                plan["tags"] = self._tags(args["tags"])
                changed.append("tags")
            if not changed:
                raise PlanError("no_fields")
            plan["updated_at"] = self.now().isoformat()
            self._add_history(plan, "edited", fields=changed)
            self._sync_due_reminder("plan", plan, ctx, lang, self.now())
            self.store.save()
        return (f"已更新计划 {plan['id']}" if lang == "zh" else f"Plan updated {plan['id']}")

    def _plan_del(self, args, ctx, lang):
        owner = self._owner(ctx)
        plan = self._owned_plan(args.get("id"), owner)
        if self._is_default_plan(plan):
            raise PlanError("default_plan_locked")
        plan_ids = self._subtree_plan_ids(plan["id"])
        task_ids = [
            t["id"] for t in self.store.all_tasks().values()
            if str(t.get("plan_id")) in plan_ids
        ]
        reminders = [
            r for r in self.store.all_reminders().values()
            if str(r.get("target_id")) in plan_ids
            or str(r.get("target_id")) in {str(t) for t in task_ids}
        ]
        child_count = len(plan_ids) - 1
        with self.store.lock:
            self.store.ensure_writable()
            for rem in reminders:
                self.store.delete_reminder(rem["id"])
            for task_id in task_ids:
                self.store.delete_task(task_id)
            for plan_id in plan_ids:
                self.store.delete_plan(plan_id)
            self.store.save()
        if lang == "zh":
            child_part = f"、{child_count} 个子计划" if child_count else ""
            return (
                f"已删除计划 {plan['id']}{child_part}，及其 {len(task_ids)} 个任务、"
                f"{len(reminders)} 条提醒"
            )
        child_part = f", {child_count} sub-plan(s)" if child_count else ""
        return (
            f"Deleted plan {plan['id']}{child_part} with {len(task_ids)} task(s) "
            f"and {len(reminders)} reminder(s)"
        )

    def _plan_convert(self, args, ctx, lang):
        owner = self._owner(ctx)
        now = self.now()
        plan = self._owned_plan(args.get("id"), owner)
        if self._is_default_plan(plan):
            raise PlanError("default_plan_locked")
        children = [
            p for p in self.store.all_plans().values()
            if str(p.get("parent_plan_id") or "") == str(plan["id"])
        ]
        if children:
            raise PlanError(
                "plan_has_children", id=plan["id"], count=len(children)
            )
        if plan.get("parent_plan_id"):
            target_plan = self._owned_plan(plan["parent_plan_id"], owner)
            if self._is_default_plan(target_plan):
                raise PlanError("invalid_parent", id=plan["parent_plan_id"])
            if target_plan.get("status") not in OPEN_PLAN_STATUSES:
                raise PlanError("plan_ended", id=target_plan["id"])
        else:
            target_plan, _created = self._get_or_create_default_plan(
                ctx, lang, now
            )
            if target_plan.get("status") not in OPEN_PLAN_STATUSES:
                raise PlanError("plan_ended", id=target_plan["id"])
        title = self._check_title(str(plan.get("title") or ""))
        note = self._check_note(str(plan.get("note") or ""))
        what = self._check_text(plan.get("what"))
        how = self._check_text(plan.get("how"))
        who = list(plan.get("who") or [owner]) or [owner]
        plan_status = plan.get("status")
        if plan_status == "done":
            task_status = "done"
        elif plan_status == "cancelled":
            task_status = "cancelled"
        else:
            task_status = "todo"
        completed_at = (
            plan.get("completed_at") or now.isoformat()
            if task_status == "done"
            else None
        )
        with self.store.lock:
            self.store.ensure_writable()
            task_id = self.store.next_id("tk_")
            task = {
                "id": task_id,
                "plan_id": target_plan["id"],
                "owner_id": owner,
                "session": self._session(ctx),
                "title": title,
                "note": note,
                "what": what,
                "how": how,
                "who": who,
                "status": task_status,
                "due_at": plan.get("due_at"),
                "blocked_reason": None,
                "created_at": now.isoformat(),
                "updated_at": now.isoformat(),
                "completed_at": completed_at,
                "source": "plan_convert",
                "history": [],
            }
            self._add_history(
                task,
                "created",
                from_plan=plan["id"],
                plan_status=plan_status,
            )
            self.store.put_task(task)
            moved = 0
            for child_task in list(self.store.all_tasks().values()):
                if str(child_task.get("plan_id")) != str(plan["id"]):
                    continue
                child_task["plan_id"] = target_plan["id"]
                child_task["updated_at"] = now.isoformat()
                self._add_history(
                    child_task,
                    "reparented",
                    from_plan=plan["id"],
                    to_plan=target_plan["id"],
                )
                moved += 1
            transferred = 0
            for rem in self.store.all_reminders().values():
                if str(rem.get("target_id")) != str(plan["id"]):
                    continue
                rem["target_id"] = task_id
                rem["target_kind"] = "task"
                if not rem.get("subject"):
                    rem["subject"] = title
                rem["updated_at"] = now.isoformat()
                if task_status in ("done", "cancelled") and rem.get("state") == "scheduled":
                    rem["state"] = "cancelled"
                transferred += 1
            self.store.delete_plan(plan["id"])
            self._sync_due_reminder("task", task, ctx, lang, now)
            self.store.save()
        if lang == "zh":
            target_label = (
                "默认计划" if self._is_default_plan(target_plan) else "父计划"
            )
            return (
                f"已将计划 {plan['id']} 转换为任务 {task_id}：{title}"
                f"（所属{target_label} {target_plan['id']}）；"
                f"原计划的 {moved} 个任务已移入该计划，转移 {transferred} 条提醒，"
                "原计划已移除"
            )
        target_label = (
            "default plan"
            if self._is_default_plan(target_plan)
            else "parent plan"
        )
        return (
            f"Converted plan {plan['id']} to task {task_id}: {title} "
            f"(in {target_label} {target_plan['id']}); moved {moved} task(s), "
            f"transferred {transferred} reminder(s), original plan removed"
        )

    def _plan_transition(self, action, args, ctx, lang):
        owner = self._owner(ctx)
        plan = self._owned_plan(args.get("id"), owner)
        if self._is_default_plan(plan):
            raise PlanError("default_plan_locked")
        if action == "reopen":
            ancestor_ended = self._plan_ancestor_ended(plan)
            if ancestor_ended:
                raise PlanError("parent_closed", id=ancestor_ended)
        table = PLAN_TRANSITIONS.get(plan.get("status"), {})
        if action not in table:
            raise PlanError("invalid_transition", **{"from": plan.get("status"), "action": action})
        new_status = table[action]
        now = self.now()
        with self.store.lock:
            self.store.ensure_writable()
            old_status = plan.get("status")
            plan["status"] = new_status
            plan["updated_at"] = now.isoformat()
            if new_status == "done":
                plan["completed_at"] = now.isoformat()
            elif new_status == "active":
                plan["completed_at"] = None
            self._add_history(plan, "status_changed", **{"from": old_status, "to": new_status})
            subtree_ids = self._subtree_plan_ids(plan["id"])
            if new_status in ("done", "cancelled"):
                for other in self.store.all_plans().values():
                    other_id = str(other.get("id"))
                    if other_id == str(plan["id"]) or other_id not in subtree_ids:
                        continue
                    if other.get("status") not in OPEN_PLAN_STATUSES:
                        continue
                    other_old = other.get("status")
                    other["status"] = new_status
                    other["updated_at"] = now.isoformat()
                    if new_status == "done":
                        other["completed_at"] = now.isoformat()
                    self._add_history(
                        other,
                        "status_changed",
                        **{"from": other_old, "to": new_status},
                    )
                task_ids = [
                    t["id"] for t in self.store.all_tasks().values()
                    if str(t.get("plan_id")) in subtree_ids
                ]
                self._cancel_reminders(list(subtree_ids) + task_ids)
            elif action == "reopen":
                self._sync_due_reminder("plan", plan, ctx, lang, now)
                for task in self._tasks_of_plan(plan["id"]):
                    if task.get("status") in OPEN_TASK_STATUSES:
                        self._sync_due_reminder("task", task, ctx, lang, now)
            self.store.save()
        if action == "done":
            return (
                f"已完成计划 {plan['id']}：{plan.get('title', '')}"
                if lang == "zh"
                else f"Plan done {plan['id']}: {plan.get('title', '')}"
            )
        return (
            f"状态已更新 {plan['id']}：{self._status_name(old_status, lang)} → {self._status_name(new_status, lang)}"
            if lang == "zh"
            else f"Updated {plan['id']}: {self._status_name(old_status, lang)} -> {self._status_name(new_status, lang)}"
        )

    def _plan_review(self, args, ctx, lang):
        owner = self._owner(ctx)
        now = self.now()
        view = args.get("view") or "today"
        if view not in ("today", "week"):
            raise PlanError("invalid_view", value=view)
        plans = [
            p for p in self.store.all_plans().values()
            if str(p.get("owner_id")) == owner and not self._is_default_plan(p)
        ]
        tasks = [t for t in self.store.all_tasks().values() if str(t.get("owner_id")) == owner]
        plan_counts = {s: 0 for s in PLAN_STATUSES}
        for p in plans:
            if p.get("status") in plan_counts:
                plan_counts[p["status"]] += 1
        task_counts = {s: 0 for s in TASK_STATUSES}
        for t in tasks:
            if t.get("status") in task_counts:
                task_counts[t["status"]] += 1
        overdue = sorted(
            [t for t in tasks if self._is_overdue(t, OPEN_TASK_STATUSES, now)],
            key=self._plan_sort_key,
        )
        window = sorted(
            [t for t in tasks if self._in_time_window(t, view, now)],
            key=self._plan_sort_key,
        )
        zh = lang == "zh"
        lines = []
        header = (
            f"复盘（{now.date().isoformat()}，{'今日' if view == 'today' else '本周'}）"
            if zh
            else f"Review ({now.date().isoformat()}, {view})"
        )
        lines.append(header)
        if zh:
            lines.append(
                f"计划：共 {len(plans)}（进行中 {plan_counts['active']}，暂停 {plan_counts['paused']}，"
                f"已完成 {plan_counts['done']}，已取消 {plan_counts['cancelled']}）"
            )
            lines.append(
                f"任务：共 {len(tasks)}（待办 {task_counts['todo']}，进行中 {task_counts['in_progress']}，"
                f"阻塞 {task_counts['blocked']}，已完成 {task_counts['done']}，已取消 {task_counts['cancelled']}）"
            )
            lines.append(f"逾期任务（{len(overdue)}）：")
            lines.extend("  " + self._task_line(t, lang, now) for t in overdue) if overdue else lines.append("  （无）")
            lines.append(f"窗口到期任务（{len(window)}）：")
            lines.extend("  " + self._task_line(t, lang, now) for t in window) if window else lines.append("  （无）")
        else:
            lines.append(
                f"Plans: {len(plans)} (active {plan_counts['active']}, paused {plan_counts['paused']}, "
                f"done {plan_counts['done']}, cancelled {plan_counts['cancelled']})"
            )
            lines.append(
                f"Tasks: {len(tasks)} (todo {task_counts['todo']}, in_progress {task_counts['in_progress']}, "
                f"blocked {task_counts['blocked']}, done {task_counts['done']}, cancelled {task_counts['cancelled']})"
            )
            lines.append(f"Overdue tasks ({len(overdue)}):")
            lines.extend("  " + self._task_line(t, lang, now) for t in overdue) if overdue else lines.append("  (none)")
            lines.append(f"Due in window ({len(window)}):")
            lines.extend("  " + self._task_line(t, lang, now) for t in window) if window else lines.append("  (none)")
        return "\n".join(lines)

    def _plan_lang(self, args, ctx, lang):
        owner = self._owner(ctx)
        try:
            value = normalize_lang(args.get("lang"))
        except ValueError:
            raise PlanError("invalid_lang", value=args.get("lang"))
        with self.store.lock:
            self.store.ensure_writable()
            self.store.set_pref(owner, "lang", value)
            self.store.save()
        if value == "zh":
            return "语言已设置为：中文"
        if value == "en":
            return "Language set to: English"
        return "语言已设置为：自动" if lang == "zh" else "Language set to: auto"

    def _plan_help(self, args, ctx, lang):
        return help_text("plan", lang)

    def _plan_export(self, args, ctx, lang):
        owner = self._owner(ctx)
        data = {"schema_version": SCHEMA_VERSION, "plans": {}, "tasks": {}, "reminders": {}}
        default_plan = self.store.get_plan(DEFAULT_PLAN_ID)
        if default_plan is not None:
            # 默认计划随导出一起提供，保证临时任务/提醒的 plan_id 可还原
            data["plans"][DEFAULT_PLAN_ID] = default_plan
        for pid, plan in self.store.all_plans().items():
            if self._is_default_plan(plan):
                continue
            if str(plan.get("owner_id")) == owner:
                data["plans"][pid] = plan
        task_ids = set()
        for tid, task in self.store.all_tasks().items():
            if str(task.get("owner_id")) == owner:
                data["tasks"][tid] = task
                task_ids.add(tid)
        for rid, rem in self.store.all_reminders().items():
            if str(rem.get("owner_id")) == owner or rem.get("target_id") in task_ids or rem.get("target_id") in data["plans"]:
                data["reminders"][rid] = rem
        return json.dumps(data, ensure_ascii=False, indent=2)

    def _plan_import(self, args, ctx, lang):
        owner = self._owner(ctx)
        session = self._session(ctx)
        raw = args.get("data")
        if isinstance(raw, str):
            try:
                data = json.loads(raw)
            except Exception:
                raise PlanError("bad_json")
        elif isinstance(raw, dict):
            data = raw
        else:
            raise PlanError("bad_json")
        if not isinstance(data, dict):
            raise PlanError("import_invalid")
        try:
            version = int(data.get("schema_version", SCHEMA_VERSION))
        except (TypeError, ValueError):
            raise PlanError("import_schema")
        if version > SCHEMA_VERSION:
            raise PlanError("import_schema")
        plans_in = data.get("plans") or {}
        tasks_in = data.get("tasks") or {}
        rems_in = data.get("reminders") or {}
        if not all(isinstance(c, dict) for c in (plans_in, tasks_in, rems_in)):
            raise PlanError("import_invalid")
        for coll in (plans_in, tasks_in, rems_in):
            for item in coll.values():
                if not isinstance(item, dict):
                    raise PlanError("import_invalid")
        now = self.now()
        plan_count = task_count = rem_count = 0
        with self.store.lock:
            self.store.ensure_writable()
            plan_map = {}
            pending_parents = {}
            for old_id, src in plans_in.items():
                old_id = str(src.get("id") or old_id)
                if old_id == DEFAULT_PLAN_ID or src.get("is_default"):
                    self._get_or_create_default_plan(ctx, lang, now)
                    plan_map[old_id] = DEFAULT_PLAN_ID
                    plan_map[DEFAULT_PLAN_ID] = DEFAULT_PLAN_ID
                    continue
                existing = self.store.all_plans().get(old_id)
                if existing is not None and str(existing.get("owner_id")) != owner:
                    target_id = self.store.next_id("pl_")
                else:
                    target_id = old_id
                plan_map[old_id] = target_id
                pending_parents[target_id] = str(src.get("parent_plan_id") or "")
                plan = dict(src)
                plan["id"] = target_id
                plan["owner_id"] = owner
                plan["session"] = session
                plan["source"] = "import"
                plan["parent_plan_id"] = None
                plan.setdefault("title", old_id)
                plan.setdefault("note", "")
                plan.setdefault("status", "active")
                plan.setdefault("priority", 3)
                plan.setdefault("tags", [])
                plan.setdefault("due_at", None)
                plan.setdefault("created_at", now.isoformat())
                plan.setdefault("updated_at", now.isoformat())
                plan.setdefault("completed_at", None)
                plan.setdefault("history", [])
                self.store.put_plan(plan)
                plan_count += 1
            for target_id, old_parent in pending_parents.items():
                plan_obj = self.store.get_plan(target_id)
                if plan_obj is None:
                    continue
                new_parent = plan_map.get(old_parent)
                if (
                    not new_parent
                    or new_parent == DEFAULT_PLAN_ID
                    or new_parent == target_id
                ):
                    plan_obj["parent_plan_id"] = None
                else:
                    plan_obj["parent_plan_id"] = new_parent
            for target_id in pending_parents:
                seen = set()
                current = target_id
                broken = False
                while True:
                    if current in seen:
                        broken = True
                        break
                    seen.add(current)
                    plan_obj = self.store.get_plan(current)
                    if plan_obj is None:
                        break
                    parent_id = str(plan_obj.get("parent_plan_id") or "")
                    if not parent_id:
                        break
                    current = parent_id
                if broken:
                    plan_obj = self.store.get_plan(target_id)
                    if plan_obj is not None:
                        plan_obj["parent_plan_id"] = None
            task_map = {}
            for old_id, src in tasks_in.items():
                old_id = str(src.get("id") or old_id)
                old_plan_id = str(src.get("plan_id") or "")
                target_plan = plan_map.get(old_plan_id)
                if not target_plan and old_plan_id == DEFAULT_PLAN_ID:
                    self._get_or_create_default_plan(ctx, lang, now)
                    target_plan = DEFAULT_PLAN_ID
                if not target_plan:
                    existing_plan = self.store.get_plan(old_plan_id)
                    if existing_plan is not None and (
                        self._is_default_plan(existing_plan)
                        or str(existing_plan.get("owner_id")) == owner
                    ):
                        target_plan = old_plan_id
                if not target_plan:
                    continue
                existing = self.store.all_tasks().get(old_id)
                if existing is not None and str(existing.get("owner_id")) != owner:
                    target_id = self.store.next_id("tk_")
                else:
                    target_id = old_id
                task_map[old_id] = target_id
                task = dict(src)
                task["id"] = target_id
                task["plan_id"] = target_plan
                task["owner_id"] = owner
                task["session"] = session
                task["source"] = "import"
                task.setdefault("title", old_id)
                task.setdefault("note", "")
                task.setdefault("status", "todo")
                task.setdefault("due_at", None)
                task.setdefault("blocked_reason", None)
                task.setdefault("created_at", now.isoformat())
                task.setdefault("updated_at", now.isoformat())
                task.setdefault("completed_at", None)
                task.setdefault("history", [])
                self.store.put_task(task)
                task_count += 1
            for old_id, src in rems_in.items():
                old_id = str(src.get("id") or old_id)
                old_target = str(src.get("target_id") or "")
                target = plan_map.get(old_target) or task_map.get(old_target)
                if not target and old_target == DEFAULT_PLAN_ID:
                    self._get_or_create_default_plan(ctx, lang, now)
                    target = DEFAULT_PLAN_ID
                if not target:
                    continue
                existing = self.store.all_reminders().get(old_id)
                if existing is not None and str(existing.get("owner_id")) != owner:
                    target_id = self.store.next_id("rm_")
                else:
                    target_id = old_id
                rem = dict(src)
                rem["id"] = target_id
                rem["owner_id"] = owner
                rem["session"] = session
                rem["target_id"] = target
                rem["target_kind"] = "plan" if target.startswith("pl_") else "task"
                rem.setdefault("state", "scheduled")
                rem.setdefault("attempts", 0)
                rem.setdefault("last_fired_at", None)
                rem.setdefault("lang", lang)
                rem.setdefault("repeat", "none")
                rem.setdefault("until", None)
                rem.setdefault("created_at", now.isoformat())
                fire_at = rem.get("fire_at")
                if fire_at and not rem.get("fire_at_ts"):
                    dt = parse_stored_dt(fire_at, self.tz)
                    rem["fire_at_ts"] = dt.timestamp() if dt else now.timestamp()
                self.store.put_reminder(rem)
                rem_count += 1
            self.store.save()
        if lang == "zh":
            return f"已导入 {plan_count} 个计划、{task_count} 个任务、{rem_count} 条提醒"
        return f"Imported {plan_count} plan(s), {task_count} task(s), {rem_count} reminder(s)"

    # ---------- task commands ----------

    def _task_add(self, args, ctx, lang):
        owner = self._owner(ctx)
        now = self.now()
        plan_id = str(args.get("plan_id") or "").strip()
        with self.store.lock:
            self.store.ensure_writable()
            if plan_id:
                plan = self._owned_plan(plan_id, owner)
            else:
                # 临时任务：未指定计划时放入唯一的默认计划
                plan, _created = self._get_or_create_default_plan(ctx, lang, now)
                plan_id = plan["id"]
            if plan.get("status") not in OPEN_PLAN_STATUSES:
                raise PlanError("plan_not_active", id=plan_id)
            title = str(args.get("title") or "").strip()
            if not title:
                if self._is_default_plan(plan):
                    title = "临时任务" if lang == "zh" else "Temporary task"
                else:
                    count = len(self._tasks_of_plan(plan_id)) + 1
                    title = (
                        f"{plan.get('title', '')} · 第 {count} 次执行"
                        if lang == "zh"
                        else f"{plan.get('title', '')} · execution {count}"
                    )
            title = self._check_title(title)
            note = self._check_note(str(args.get("note") or ""))
            what = self._check_text(args.get("what"))
            how = self._check_text(args.get("how"))
            who = self._parse_who(args.get("who"), owner)
            due_dt = (
                parse_time(args["due"], self.tz, now)
                if str(args.get("due") or "").strip()
                else None
            )
            task_id = self.store.next_id("tk_")
            task = {
                "id": task_id,
                "plan_id": plan_id,
                "owner_id": owner,
                "session": self._session(ctx),
                "title": title,
                "note": note,
                "what": what,
                "how": how,
                "who": who,
                "status": "todo",
                "due_at": due_dt.isoformat() if due_dt else None,
                "blocked_reason": None,
                "created_at": now.isoformat(),
                "updated_at": now.isoformat(),
                "completed_at": None,
                "source": self._source(ctx),
                "history": [],
            }
            self._add_history(task, "created")
            self.store.put_task(task)
            auto_rem = self._sync_due_reminder("task", task, ctx, lang, now)
            self.store.save()
        if lang == "zh":
            suffix = f"（{format_dt(due_dt)}）" if due_dt else ""
            if auto_rem is not None and auto_rem.get("state") == "scheduled":
                suffix += "（已设到期提醒）"
            return f"已为 {plan_id} 添加任务 {task_id}：{title}{suffix}"
        suffix = f" ({format_dt(due_dt)})" if due_dt else ""
        if auto_rem is not None and auto_rem.get("state") == "scheduled":
            suffix += " (due reminder set)"
        return f"Task {task_id} added to {plan_id}: {title}{suffix}"

    def _task_list_frame(self, args, owner):
        now = self.now()
        view = args.get("view") or "open"
        plan_id = str(args.get("plan_id") or "").strip()
        if plan_id:
            self._owned_plan(plan_id, owner)
        page = self._page(args.get("page"))
        valid = set(VIEW_ALIASES["task"].values()) | {"open"}
        if view not in valid:
            raise PlanError("invalid_view", value=view)
        items = []
        for task in self.store.all_tasks().values():
            if str(task.get("owner_id")) != owner:
                continue
            if plan_id and task.get("plan_id") != plan_id:
                continue
            status = task.get("status")
            if view == "open":
                ok = status in OPEN_TASK_STATUSES
            elif view == "all":
                ok = True
            elif view in OPEN_TASK_STATUSES or view in ("done", "cancelled"):
                ok = status == view
            elif view == "overdue":
                ok = self._is_overdue(task, OPEN_TASK_STATUSES, now)
            elif view in ("today", "week"):
                ok = self._in_time_window(task, view, now)
            else:
                ok = False
            if ok:
                items.append(task)
        items.sort(key=self._plan_sort_key)
        slice_items, page, total_pages = self._paginate(items, page)
        return items, slice_items, page, total_pages

    def _task_list(self, args, ctx, lang):
        owner = self._owner(ctx)
        mode = self._display_mode(
            args.get("mode"),
            getattr(self.settings, "task_list_render_mode", "text"),
        )
        if mode == "image":
            ctx["_task_list_image"] = {
                "args": {k: v for k, v in args.items() if k != "mode"}
            }
        else:
            ctx.pop("_task_list_image", None)
        items, slice_items, page, total_pages = self._task_list_frame(args, owner)
        now = self.now()
        lines = [f"任务（{len(items)}）" if lang == "zh" else f"Tasks ({len(items)})"]
        if not slice_items:
            lines.append("（无）" if lang == "zh" else "(none)")
        else:
            lines.extend(self._task_line(t, lang, now) for t in slice_items)
        foot = self._page_footer("task", page, total_pages, lang)
        if foot:
            lines.append(foot)
        return "\n".join(lines)

    def _task_show(self, args, ctx, lang):
        owner = self._owner(ctx)
        task = self._owned_task(args.get("id"), owner)
        zh = lang == "zh"
        plan = self.store.get_plan(task.get("plan_id"))
        lines = [
            f"任务 {task['id']}" if zh else f"Task {task['id']}",
            (f"标题：{task.get('title','')}" if zh else f"Title: {task.get('title','')}"),
            (
                f"状态：{self._status_name(task.get('status'), lang)}  截止 {format_dt(task.get('due_at'), self.tz)}"
                if zh
                else f"Status: {self._status_name(task.get('status'), lang)}  due {format_dt(task.get('due_at'), self.tz)}"
            ),
        ]
        if plan:
            lines.append((f"所属计划：{plan.get('id')} {plan.get('title','')}" if zh else f"Plan: {plan.get('id')} {plan.get('title','')}"))
        for key, zh_label, en_label in (
            ("what", "目标", "What"),
            ("how", "过程", "How"),
            ("who", "谁", "Who"),
        ):
            value = task.get(key)
            if key == "who":
                value = ", ".join(str(x) for x in (value or []))
            if value:
                lines.append(f"{zh_label}：{value}" if zh else f"{en_label}: {value}")
        if task.get("note"):
            lines.append(("备注：" if zh else "Note: ") + str(task["note"]))
        if task.get("status") == "blocked" and task.get("blocked_reason"):
            lines.append(("阻塞原因：" if zh else "Blocked reason: ") + str(task["blocked_reason"]))
        reminders = [
            r for r in self.store.all_reminders().values()
            if r.get("target_id") == task["id"] and r.get("state") != "cancelled"
        ]
        if reminders:
            lines.append((f"提醒（{len(reminders)}）：" if zh else f"Reminders ({len(reminders)}):"))
            for rem in reminders:
                lines.append("  " + self._reminder_line(rem, lang))
        return "\n".join(lines)

    def _task_edit(self, args, ctx, lang):
        owner = self._owner(ctx)
        task = self._owned_task(args.get("id"), owner)
        changed = []
        with self.store.lock:
            self.store.ensure_writable()
            if "title" in args:
                task["title"] = self._check_title(str(args["title"]).strip())
                changed.append("title")
            if "note" in args:
                task["note"] = self._check_note(str(args["note"]))
                changed.append("note")
            for key in ("what", "how"):
                if key in args:
                    task[key] = self._check_text(args[key])
                    changed.append(key)
            if "who" in args:
                task["who"] = self._parse_who(args["who"], owner)
                changed.append("who")
            if "due" in args:
                value = str(args.get("due") or "").strip()
                task["due_at"] = parse_time(value, self.tz, self.now()).isoformat() if value else None
                changed.append("due")
            if not changed:
                raise PlanError("no_fields")
            task["updated_at"] = self.now().isoformat()
            self._add_history(task, "edited", fields=changed)
            self._sync_due_reminder("task", task, ctx, lang, self.now())
            self.store.save()
        return (f"已更新任务 {task['id']}" if lang == "zh" else f"Task updated {task['id']}")

    def _task_del(self, args, ctx, lang):
        owner = self._owner(ctx)
        task = self._owned_task(args.get("id"), owner)
        reminders = [
            r for r in self.store.all_reminders().values() if r.get("target_id") == task["id"]
        ]
        with self.store.lock:
            self.store.ensure_writable()
            for rem in reminders:
                self.store.delete_reminder(rem["id"])
            self.store.delete_task(task["id"])
            self.store.save()
        if lang == "zh":
            return f"已删除任务 {task['id']}，及其 {len(reminders)} 条提醒"
        return f"Deleted task {task['id']} with {len(reminders)} reminder(s)"

    def _task_convert(self, args, ctx, lang):
        owner = self._owner(ctx)
        now = self.now()
        task = self._owned_task(args.get("id"), owner)
        source_plan = self.store.get_plan(task.get("plan_id"))
        if source_plan is None or (
            not self._is_default_plan(source_plan)
            and str(source_plan.get("owner_id")) != owner
        ):
            raise PlanError("not_found", id=str(task.get("plan_id") or ""))
        source_is_default = self._is_default_plan(source_plan)
        parent_id = (
            None
            if source_is_default
            else self._validate_parent_plan(source_plan["id"], owner)
        )
        title = self._check_title(str(task.get("title") or ""))
        note = self._check_note(str(task.get("note") or ""))
        what = self._check_text(task.get("what"))
        how = self._check_text(task.get("how"))
        who = list(task.get("who") or [owner]) or [owner]
        with self.store.lock:
            self.store.ensure_writable()
            plan_id = self.store.next_id("pl_")
            plan = {
                "id": plan_id,
                "owner_id": owner,
                "session": self._session(ctx),
                "title": title,
                "note": note,
                "why": "",
                "what": what,
                "who": who,
                "when": "",
                "where": "",
                "how": how,
                "parent_plan_id": parent_id,
                "is_default": False,
                "status": "active",
                "priority": 3,
                "tags": [],
                "due_at": task.get("due_at"),
                "created_at": now.isoformat(),
                "updated_at": now.isoformat(),
                "completed_at": None,
                "source": "task_convert",
                "history": [],
            }
            self._add_history(
                plan,
                "created",
                from_task=task["id"],
                task_status=task.get("status"),
            )
            self.store.put_plan(plan)
            transferred = 0
            for rem in self.store.all_reminders().values():
                if str(rem.get("target_id")) != str(task["id"]):
                    continue
                rem["target_id"] = plan_id
                rem["target_kind"] = "plan"
                if not rem.get("subject"):
                    rem["subject"] = title
                rem["updated_at"] = now.isoformat()
                transferred += 1
            self.store.delete_task(task["id"])
            self._sync_due_reminder("plan", plan, ctx, lang, now)
            self.store.save()
        if lang == "zh":
            kind = "子计划" if parent_id else "计划"
            if parent_id:
                where = f"父计划 {parent_id}"
            else:
                where = "根计划（原任务属于默认计划，默认计划不能作为父计划）"
            return (
                f"已将任务 {task['id']} 转换为{kind} {plan_id}：{title}"
                f"（{where}）；原任务已移除，转移 {transferred} 条提醒"
            )
        kind = "sub-plan" if parent_id else "plan"
        if parent_id:
            where = f"parent plan {parent_id}"
        else:
            where = (
                "root plan (the source was the default plan; the default plan "
                "cannot be a parent)"
            )
        return (
            f"Converted task {task['id']} to {kind} {plan_id}: {title} "
            f"({where}); original task removed, {transferred} reminder(s) transferred"
        )

    def _task_transition(self, action, args, ctx, lang):
        owner = self._owner(ctx)
        task = self._owned_task(args.get("id"), owner)
        plan = self.store.get_plan(task.get("plan_id"))
        if plan is None or (
            not self._is_default_plan(plan)
            and str(plan.get("owner_id")) != owner
        ):
            raise PlanError("not_found", id=task.get("plan_id", ""))
        if plan.get("status") in ("done", "cancelled"):
            raise PlanError("plan_ended", id=plan["id"])
        table = TASK_TRANSITIONS.get(task.get("status"), {})
        if action not in table:
            raise PlanError("invalid_transition", **{"from": task.get("status"), "action": action})
        new_status = table[action]
        now = self.now()
        with self.store.lock:
            self.store.ensure_writable()
            old_status = task.get("status")
            task["status"] = new_status
            task["updated_at"] = now.isoformat()
            if action == "block":
                reason = str(args.get("reason") or "").strip()
                task["blocked_reason"] = reason or None
            elif new_status in ("in_progress", "todo", "done", "cancelled"):
                task["blocked_reason"] = None
            if new_status == "done":
                task["completed_at"] = now.isoformat()
                note = str(args.get("note") or "").strip()
                if note:
                    existing = str(task.get("note") or "")
                    task["note"] = (existing + "\n" + note).strip()
            elif action == "reopen":
                task["completed_at"] = None
            self._add_history(task, "status_changed", **{"from": old_status, "to": new_status})
            if new_status in ("done", "cancelled"):
                self._cancel_reminders([task["id"]])
            elif action == "reopen":
                self._sync_due_reminder("task", task, ctx, lang, now)
            self.store.save()
        if action == "done":
            return (
                f"已完成任务 {task['id']}：{task.get('title', '')}"
                if lang == "zh"
                else f"Task done {task['id']}: {task.get('title', '')}"
            )
        return (
            f"状态已更新 {task['id']}：{self._status_name(old_status, lang)} → {self._status_name(new_status, lang)}"
            if lang == "zh"
            else f"Updated {task['id']}: {self._status_name(old_status, lang)} -> {self._status_name(new_status, lang)}"
        )

    def _task_help(self, args, ctx, lang):
        return help_text("task", lang)

    def _plan_tree_structure(self, owner):
        plans = [
            p for p in self.store.all_plans().values()
            if str(p.get("owner_id")) == owner
            and not self._is_default_plan(p)
        ]
        ids = {str(p.get("id")) for p in plans}
        by_parent = {}
        roots = []
        for plan in plans:
            parent_id = str(plan.get("parent_plan_id") or "")
            if parent_id and parent_id in ids:
                by_parent.setdefault(parent_id, []).append(plan)
            else:
                roots.append(plan)
        roots.sort(key=self._plan_sort_key)
        visited = set()

        def build(plan):
            pid = str(plan.get("id") or "")
            if not pid or pid in visited:
                return None
            visited.add(pid)
            tasks = sorted(
                [
                    t for t in self._tasks_of_plan(pid)
                    if str(t.get("owner_id")) == owner
                ],
                key=lambda t: (str(t.get("created_at") or ""), str(t.get("id") or "")),
            )
            children = []
            for child in sorted(
                by_parent.get(pid, []),
                key=lambda p: (str(p.get("created_at") or ""), str(p.get("id") or "")),
            ):
                node = build(child)
                if node is not None:
                    children.append(node)
            return {"plan": plan, "tasks": tasks, "children": children}

        nodes = []
        for root in roots:
            node = build(root)
            if node is not None:
                nodes.append(node)
        # 孤儿或异常环中的计划也尽量展示
        for plan in sorted(plans, key=self._plan_sort_key):
            if str(plan.get("id")) not in visited:
                node = build(plan)
                if node is not None:
                    nodes.append(node)
        return nodes

    def _display_mode(self, requested, default):
        mode = str(requested or default or "text").strip().lower()
        if mode not in ("text", "image"):
            mode = "text"
        if mode == "image" and not getattr(self.settings, "image_render", True):
            mode = "text"
        return mode

    def _plan_tree(self, args, ctx, lang):
        owner = self._owner(ctx)
        now = self.now()
        zh = lang == "zh"
        mode = self._display_mode(
            args.get("mode"), getattr(self.settings, "tree_render_mode", "text")
        )
        if mode == "image":
            ctx["_plan_tree_image"] = True
        else:
            ctx.pop("_plan_tree_image", None)
        nodes = self._plan_tree_structure(owner)

        def count_nodes(items):
            return sum(1 + count_nodes(n["children"]) for n in items)

        lines = [
            (f"计划树（{count_nodes(nodes)}）" if zh else f"Plan tree ({count_nodes(nodes)})")
        ]
        if not nodes:
            lines.append("（无）" if zh else "(none)")
            return "\n".join(lines)

        def walk(node, depth):
            plan = node["plan"]
            pid = str(plan.get("id") or "")
            prefix = "  " * depth + ("↳ " if depth else "")
            lines.append(prefix + self._plan_line(plan, lang, now))
            for task in node["tasks"]:
                lines.append(
                    "  " * (depth + 1) + "• " + self._task_line(task, lang, now)
                )
            for child in node["children"]:
                walk(child, depth + 1)

        for node in nodes:
            walk(node, 0)
        return "\n".join(lines)

    def _reminder_list_items(self, owner):
        rems = [
            r for r in self.store.all_reminders().values()
            if str(r.get("owner_id")) == owner
            and r.get("state") != "cancelled"
        ]
        rems.sort(
            key=lambda r: (float(r.get("fire_at_ts") or 0), str(r.get("id")))
        )
        return rems

    def _plan_reminders(self, args, ctx, lang):
        owner = self._owner(ctx)
        mode = self._display_mode(
            args.get("mode"),
            getattr(self.settings, "reminder_list_render_mode", "text"),
        )
        if mode == "image":
            ctx["_reminder_list_image"] = True
        else:
            ctx.pop("_reminder_list_image", None)
        zh = lang == "zh"
        rems = self._reminder_list_items(owner)
        lines = [
            f"提醒（{len(rems)}）" if zh else f"Reminders ({len(rems)})"
        ]
        if not rems:
            lines.append("（无）" if zh else "(none)")
            return "\n".join(lines)
        repeat_names = {
            "none": ("一次", "once"),
            "daily": ("每天", "daily"),
            "weekly": ("每周", "weekly"),
            "monthly": ("每月", "monthly"),
        }
        state_names = {
            "scheduled": ("待触发", "scheduled"),
            "fired": ("已触发", "fired"),
            "missed": ("已错过", "missed"),
        }
        for rem in rems:
            _kind, target = self.reminder_targets(rem)
            subject = str(
                rem.get("subject")
                or ((target or {}).get("title") or "")
                or rem.get("target_id")
                or ""
            )
            target_id = str(rem.get("target_id") or "")
            repeat = repeat_names.get(rem.get("repeat", "none"), (rem.get("repeat", "none"),) * 2)
            state = state_names.get(rem.get("state", ""), (rem.get("state", ""),) * 2)
            fire = format_dt(rem.get("fire_at"), self.tz)
            if zh:
                lines.append(
                    f"⏰ {fire} {repeat[0]} {state[0]}：{target_id} {subject}"
                )
            else:
                lines.append(
                    f"⏰ {fire} {repeat[1]} {state[1]}: {target_id} {subject}"
                )
        return "\n".join(lines)

    # ---------- reminders ----------

    def _reminder_target(self, target_id, owner):
        target_id = str(target_id or "").strip()
        if target_id.startswith("pl_"):
            plan = self.store.get_plan(target_id)
            if plan and str(plan.get("owner_id")) == owner:
                return "plan", plan
        elif target_id.startswith("tk_"):
            task = self.store.get_task(target_id)
            if task and str(task.get("owner_id")) == owner:
                return "task", task
        raise PlanError("not_found", id=target_id)

    def _cancel_reminders(self, target_ids):
        ids = set(target_ids)
        for rem in self.store.all_reminders().values():
            if rem.get("target_id") in ids and rem.get("state") == "scheduled":
                rem["state"] = "cancelled"

    def _scheduled_reminder_count(self, target_ids):
        ids = {str(t) for t in target_ids if t}
        return sum(
            1
            for rem in self.store.all_reminders().values()
            if rem.get("state") == "scheduled" and str(rem.get("target_id")) in ids
        )

    def _auto_reminder_for(self, target_kind, target_id):
        for rem in self.store.all_reminders().values():
            if (
                rem.get("auto")
                and rem.get("target_kind") == target_kind
                and str(rem.get("target_id")) == str(target_id)
            ):
                return rem
        return None

    def _sync_due_reminder(self, target_kind, target, ctx, lang, now):
        """把计划/任务的 due_at 同步为一条自动到期提醒（auto=True，一次性）。"""
        owner = self._owner(ctx)
        session = self._session(ctx)
        existing = self._auto_reminder_for(target_kind, target["id"])
        due_dt = (
            parse_stored_dt(target.get("due_at"), self.tz)
            if target.get("due_at")
            else None
        )
        open_statuses = OPEN_PLAN_STATUSES if target_kind == "plan" else OPEN_TASK_STATUSES
        should_schedule = bool(
            due_dt is not None
            and due_dt > now
            and target.get("status") in open_statuses
        )
        if should_schedule and target_kind == "task":
            parent = self.store.get_plan(target.get("plan_id"))
            if parent is None or parent.get("status") not in OPEN_PLAN_STATUSES:
                should_schedule = False
        if not should_schedule:
            if existing is not None and existing.get("state") == "scheduled":
                existing["state"] = "cancelled"
                existing["updated_at"] = now.isoformat()
            return existing

        recipients = [owner]
        sessions = [session] if session else []
        # 已有同一时间的待触发手动提醒时，不再生成重复的到期自动提醒
        if existing is None:
            due_ts = due_dt.timestamp()
            for rem in self.store.all_reminders().values():
                if (
                    not rem.get("auto")
                    and rem.get("target_id") == target["id"]
                    and rem.get("state") == "scheduled"
                    and abs(float(rem.get("fire_at_ts") or 0) - due_ts) < 1
                ):
                    return None
        if existing is not None:
            same_fire = float(existing.get("fire_at_ts") or 0) == due_dt.timestamp()
            existing["fire_at"] = due_dt.isoformat()
            existing["fire_at_ts"] = due_dt.timestamp()
            existing["subject"] = str(target.get("title") or "")
            existing["recipients"] = recipients
            existing["recipient_sessions"] = sessions
            existing["session"] = session
            existing["lang"] = lang
            existing["updated_at"] = now.isoformat()
            if (
                not same_fire
                or existing.get("state") in ("cancelled", "missed")
            ):
                existing["state"] = "scheduled"
                existing["attempts"] = 0
            return existing

        scheduled = len([
            r for r in self.store.all_reminders().values()
            if r.get("target_id") == target["id"]
            and r.get("state") == "scheduled"
        ])
        if scheduled >= self.settings.max_reminders_per_item:
            logger.warning(
                f"due auto reminder skipped (limit {self.settings.max_reminders_per_item}) "
                f"for {target['id']}"
            )
            return None
        rid = f"rm_auto_{target['id']}"
        if self.store.get_reminder(rid) is not None:
            rid = self.store.next_id("rm_")
        rem = {
            "id": rid,
            "target_id": target["id"],
            "target_kind": target_kind,
            "auto": True,
            "subject": str(target.get("title") or ""),
            "owner_id": owner,
            "session": session,
            "recipients": recipients,
            "recipient_sessions": sessions,
            "fire_at": due_dt.isoformat(),
            "fire_at_ts": due_dt.timestamp(),
            "repeat": "none",
            "until": None,
            "state": "scheduled",
            "attempts": 0,
            "last_fired_at": None,
            "lang": lang,
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
        }
        self.store.put_reminder(rem)
        return rem

    def _lang_for_owner(self, owner):
        try:
            pref = self.store.get_pref(owner).get("lang")
        except Exception:
            pref = None
        if pref in ("zh", "en"):
            return pref
        cfg = self.settings.reply_language
        if cfg in ("zh", "en"):
            return cfg
        return "zh"

    def sync_all_due_reminders(self):
        """为已有的计划/任务补建到期提醒（兼容升级前数据；幂等）。"""
        now = self.now()
        touched = False
        with self.store.lock:
            self.store.ensure_writable()
            groups = (
                ("plan", list(self.store.all_plans().values()), OPEN_PLAN_STATUSES),
                ("task", list(self.store.all_tasks().values()), OPEN_TASK_STATUSES),
            )
            for kind, items, open_statuses in groups:
                for target in items:
                    owner = str(target.get("owner_id") or "")
                    if (
                        not owner
                        or not target.get("due_at")
                        or target.get("status") not in open_statuses
                    ):
                        continue
                    ctx = {
                        "owner_id": owner,
                        "session": str(target.get("session") or ""),
                    }
                    self._sync_due_reminder(
                        kind, target, ctx, self._lang_for_owner(owner), now
                    )
                    touched = True
            if touched:
                self.store.save()

    def _open_tasks(self, owner, plan_id=None):
        return [
            t for t in self.store.all_tasks().values()
            if str(t.get("owner_id")) == owner
            and t.get("status") in OPEN_TASK_STATUSES
            and (plan_id is None or t.get("plan_id") == plan_id)
        ]

    def _match_by_title(self, items, title):
        norm = text_utils.normalize(title)
        if not norm:
            return None
        exact = [i for i in items if text_utils.normalize(i.get("title")) == norm]
        if exact:
            pool = exact
        else:
            pool = [
                i for i in items
                if norm in text_utils.normalize(i.get("title"))
                or text_utils.normalize(i.get("title")) in norm
            ]
        if not pool:
            return None
        pool.sort(key=lambda i: str(i.get("created_at") or ""), reverse=True)
        return pool[0]

    def _new_plan_record(self, title, ctx, now, is_default=False):
        owner = self._owner(ctx)
        plan_id = self.store.next_id("pl_")
        plan = {
            "id": plan_id,
            "owner_id": owner,
            "session": self._session(ctx),
            "title": title,
            "note": "",
            "why": "",
            "what": "",
            "who": [owner],
            "when": "",
            "where": "",
            "how": "",
            "is_default": bool(is_default),
            "parent_plan_id": None,
            "status": "active",
            "priority": 3,
            "tags": [],
            "due_at": None,
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "completed_at": None,
            "source": self._source(ctx),
            "history": [],
        }
        self._add_history(plan, "created")
        self.store.put_plan(plan)
        return plan

    def _new_task_record(self, plan, title, ctx, now, due_dt=None, what=""):
        owner = self._owner(ctx)
        task_id = self.store.next_id("tk_")
        task = {
            "id": task_id,
            "plan_id": plan["id"],
            "owner_id": owner,
            "session": self._session(ctx),
            "title": title,
            "note": "",
            "what": str(what or ""),
            "how": "",
            "who": [owner],
            "status": "todo",
            "due_at": due_dt.isoformat() if due_dt else None,
            "blocked_reason": None,
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "completed_at": None,
            "source": self._source(ctx),
            "history": [],
        }
        self._add_history(task, "created")
        self.store.put_task(task)
        return task

    def _is_default_plan(self, plan):
        return bool(plan) and (
            str(plan.get("id")) == DEFAULT_PLAN_ID or bool(plan.get("is_default"))
        )

    def _subtree_plan_ids(self, plan_id):
        ids = {str(plan_id)}
        plans = list(self.store.all_plans().values())
        changed = True
        while changed:
            changed = False
            for plan in plans:
                pid = str(plan.get("id") or "")
                if not pid or pid in ids:
                    continue
                if str(plan.get("parent_plan_id") or "") in ids:
                    ids.add(pid)
                    changed = True
        return ids

    def _plan_ancestor_ended(self, plan):
        parent_id = str(plan.get("parent_plan_id") or "")
        seen = set()
        while parent_id:
            if parent_id in seen:
                return parent_id
            seen.add(parent_id)
            parent = self.store.get_plan(parent_id)
            if parent is None:
                return parent_id
            if parent.get("status") in ("done", "cancelled"):
                return parent_id
            parent_id = str(parent.get("parent_plan_id") or "")
        return None

    def _validate_parent_plan(self, parent_id, owner, self_id=None):
        parent_id = str(parent_id or "").strip()
        if not parent_id:
            return None
        if parent_id == DEFAULT_PLAN_ID:
            raise PlanError("invalid_parent", id=parent_id)
        current = self.store.get_plan(parent_id)
        if (
            current is None
            or self._is_default_plan(current)
            or str(current.get("owner_id")) != owner
        ):
            raise PlanError("invalid_parent", id=parent_id)
        seen = set()
        while current is not None:
            cid = str(current.get("id") or "")
            if self_id and cid == self_id:
                raise PlanError("plan_cycle", id=self_id)
            if cid in seen:
                break
            seen.add(cid)
            if current.get("status") not in OPEN_PLAN_STATUSES:
                raise PlanError("parent_closed", id=parent_id)
            nxt = str(current.get("parent_plan_id") or "")
            current = self.store.get_plan(nxt) if nxt else None
        return parent_id

    def _new_default_plan_record(self, ctx, now):
        owner = self._owner(ctx)
        plan = {
            "id": DEFAULT_PLAN_ID,
            "owner_id": owner,
            "session": self._session(ctx),
            "title": DEFAULT_PLAN_TITLE,
            "note": "",
            "why": "",
            "what": "",
            "who": [owner],
            "when": "",
            "where": "",
            "how": "",
            "is_default": True,
            "parent_plan_id": None,
            "status": "active",
            "priority": 3,
            "tags": [],
            "due_at": None,
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
            "completed_at": None,
            "source": self._source(ctx),
            "history": [],
        }
        self._add_history(plan, "created")
        self.store.put_plan(plan)
        return plan

    def _migrate_default_plan(self):
        """把旧版本按 owner 生成的默认计划合并为唯一的 pl_000000。"""
        with self.store.lock:
            plans = dict(self.store.all_plans())
            candidates = [p for p in plans.values() if self._is_default_plan(p)]
            if not candidates:
                return
            self.store.ensure_writable()
            now = self.now()
            target = plans.get(DEFAULT_PLAN_ID)
            old_target_id = ""
            if target is None:
                candidates.sort(key=lambda p: str(p.get("created_at") or ""))
                target = candidates[0]
                old_target_id = str(target.pop("id", ""))
                self.store.delete_plan(old_target_id)
                target["id"] = DEFAULT_PLAN_ID
                self.store.put_plan(target)
                for task in self.store.all_tasks().values():
                    if str(task.get("plan_id")) == old_target_id:
                        task["plan_id"] = DEFAULT_PLAN_ID
                for rem in self.store.all_reminders().values():
                    if str(rem.get("target_id")) == old_target_id:
                        rem["target_id"] = DEFAULT_PLAN_ID
            merge_ids = [
                str(p.get("id"))
                for p in candidates
                if p is not target and str(p.get("id")) != DEFAULT_PLAN_ID
            ]
            target["is_default"] = True
            target["title"] = DEFAULT_PLAN_TITLE
            target["status"] = "active"
            target["completed_at"] = None
            target["parent_plan_id"] = None
            target["updated_at"] = now.isoformat()
            for merge_id in set(merge_ids):
                for task in self.store.all_tasks().values():
                    if str(task.get("plan_id")) == merge_id:
                        task["plan_id"] = DEFAULT_PLAN_ID
                for rem in self.store.all_reminders().values():
                    if str(rem.get("target_id")) == merge_id:
                        rem["target_id"] = DEFAULT_PLAN_ID
                self.store.delete_plan(merge_id)
            forbidden_parents = {DEFAULT_PLAN_ID}
            if old_target_id:
                forbidden_parents.add(old_target_id)
            forbidden_parents.update(merge_ids)
            for plan in self.store.all_plans().values():
                if str(plan.get("parent_plan_id") or "") in forbidden_parents:
                    plan["parent_plan_id"] = None
                if str(plan.get("id")) != DEFAULT_PLAN_ID and plan.get("is_default"):
                    plan["is_default"] = False
            self.store.save()

    def _get_or_create_default_plan(self, ctx, lang, now):
        plan = self.store.get_plan(DEFAULT_PLAN_ID)
        if plan is not None:
            if not plan.get("is_default"):
                plan["is_default"] = True
                plan["title"] = DEFAULT_PLAN_TITLE
                plan["status"] = "active"
                plan["completed_at"] = None
                plan["parent_plan_id"] = None
                plan["updated_at"] = now.isoformat()
            return plan, False
        if any(p.get("is_default") for p in self.store.all_plans().values()):
            self._migrate_default_plan()
            plan = self.store.get_plan(DEFAULT_PLAN_ID)
            if plan is not None:
                return plan, False
        return self._new_default_plan_record(ctx, now), True

    def _task_for_plan_reminder(self, plan, title, ctx, now, fire_dt):
        tasks = self._open_tasks(self._owner(ctx), plan["id"])
        title = str(title or "").strip()
        if title:
            match = self._match_by_title(tasks, title)
            if match is not None:
                return match, False
            return (
                self._new_task_record(plan, title, ctx, now, due_dt=fire_dt, what=title),
                True,
            )
        if tasks:
            tasks.sort(key=lambda t: str(t.get("created_at") or ""), reverse=True)
            return tasks[0], False
        return (
            self._new_task_record(
                plan,
                str(plan.get("title") or "task"),
                ctx,
                now,
                due_dt=fire_dt,
                what=str(plan.get("title") or ""),
            ),
            True,
        )

    def _resolve_reminder_target(self, args, ctx, lang, now, fire_dt):
        owner = self._owner(ctx)
        target_id = str(args.get("id") or "").strip()
        raw_title = str(args.get("title") or "").strip()
        if target_id:
            if target_id.startswith("pl_"):
                plan = self._owned_plan(target_id, owner)
                if plan.get("status") in ("done", "cancelled"):
                    raise PlanError("target_closed", id=target_id)
                task, created = self._task_for_plan_reminder(
                    plan, raw_title, ctx, now, fire_dt
                )
                return task, None, created
            task = self._owned_task(target_id, owner)
            plan = self.store.get_plan(task.get("plan_id"))
            if task.get("status") in ("done", "cancelled") or (
                plan is not None and plan.get("status") in ("done", "cancelled")
            ):
                raise PlanError("target_closed", id=target_id)
            return task, None, False

        plan_id = str(args.get("plan_id") or "").strip()
        if plan_id:
            plan = self._owned_plan(plan_id, owner)
            if plan.get("status") not in OPEN_PLAN_STATUSES:
                raise PlanError("target_closed", id=plan_id)
            task, created = self._task_for_plan_reminder(
                plan, raw_title, ctx, now, fire_dt
            )
            return task, None, created

        # 默认：在“默认计划”下创建一个任务并关联提醒（不追问、不猜现有计划）
        plan, plan_created = self._get_or_create_default_plan(ctx, lang, now)
        title = raw_title or ("提醒" if lang == "zh" else "Reminder")
        task = self._new_task_record(
            plan, title, ctx, now, due_dt=fire_dt, what=title
        )
        return task, (plan if plan_created else None), True

    def _resolve_recipients(self, value, ctx, owner):
        """提醒对象：默认创建者；支持用户/群 ID 或完整会话字符串。"""
        session = self._session(ctx)
        raw = []
        if isinstance(value, str):
            raw = [p.strip() for p in value.split(",") if p.strip()]
        elif value:
            raw = [str(p).strip() for p in value if str(p).strip()]
        if not raw:
            raw = [owner]
        platform = session.split(":", 1)[0] if ":" in str(session) else ""
        recipients = []
        sessions = []
        for token in raw:
            token = str(token).strip()
            if not token:
                continue
            if token.count(":") >= 2:
                recipients.append(token)
                if token not in sessions:
                    sessions.append(token)
                continue
            prefix = ""
            ident = token
            if ":" in token:
                prefix, ident = token.split(":", 1)
                prefix = prefix.strip().lower()
                ident = ident.strip()
            if not ident:
                continue
            if token == owner and session:
                target_session = session
            elif prefix in ("group", "群", "群组"):
                target_session = f"{platform}:GroupMessage:{ident}" if platform else ""
            else:
                target_session = f"{platform}:FriendMessage:{ident}" if platform else ""
            if not target_session:
                if token == owner:
                    target_session = session or ""
                else:
                    raise PlanError("invalid_recipient", value=token)
            recipients.append(token)
            if target_session and target_session not in sessions:
                sessions.append(target_session)
        if not recipients:
            recipients = [owner]
            if session and session not in sessions:
                sessions.insert(0, session)
        return recipients, sessions

    def _remind_add(self, args, ctx, lang):
        owner = self._owner(ctx)
        now = self.now()
        time_value = str(args.get("time") or "").strip()
        if not time_value:
            raise PlanError("usage", namespace="plan", sub="remind")
        fire_dt = parse_time(time_value, self.tz, now, allow_time_only=True)
        if fire_dt <= now:
            raise PlanError("time_passed", value=time_value)
        try:
            repeat = normalize_repeat(args.get("repeat") or "none")
        except ValueError:
            raise PlanError("invalid_repeat", value=args.get("repeat"))
        until_dt = parse_until(args.get("until"), self.tz, now) if args.get("until") else None
        if until_dt is not None and fire_dt > until_dt:
            raise PlanError("invalid_until")
        with self.store.lock:
            self.store.ensure_writable()
            task, created_plan, created_task = self._resolve_reminder_target(
                args, ctx, lang, now, fire_dt
            )
            scheduled = len([
                r for r in self.store.all_reminders().values()
                if r.get("target_id") == task["id"]
                and r.get("state") == "scheduled"
            ])
            if scheduled >= self.settings.max_reminders_per_item:
                raise PlanError("reminder_limit", max=self.settings.max_reminders_per_item)
            recipients, recipient_sessions = self._resolve_recipients(
                args.get("recipients"), ctx, owner
            )
            rid = self.store.next_id("rm_")
            rem = {
                "id": rid,
                "target_id": task["id"],
                "target_kind": "task",
                "subject": str(task.get("title") or ""),
                "owner_id": owner,
                "session": self._session(ctx),
                "recipients": recipients,
                "recipient_sessions": recipient_sessions,
                "fire_at": fire_dt.isoformat(),
                "fire_at_ts": fire_dt.timestamp(),
                "repeat": repeat,
                "until": until_dt.isoformat() if until_dt else None,
                "state": "scheduled",
                "attempts": 0,
                "last_fired_at": None,
                "lang": lang,
                "created_at": now.isoformat(),
            }
            self.store.put_reminder(rem)
            self.store.save()
        repeat_name = REPEAT_NAMES[repeat][0 if lang == "zh" else 1]
        if created_plan is not None:
            if lang == "zh":
                return (
                    f"已创建计划 {created_plan['id']}、任务 {task['id']}，并设置提醒 {rid}："
                    f"{task['title']} 于 {format_dt(fire_dt)}（{repeat_name}）"
                )
            return (
                f"Plan {created_plan['id']} and task {task['id']} created, reminder {rid} set: "
                f"{task['title']} at {format_dt(fire_dt)} ({repeat_name})"
            )
        if created_task:
            if lang == "zh":
                return (
                    f"已创建任务 {task['id']}（计划 {task['plan_id']}）并设置提醒 {rid}："
                    f"{task['title']} 于 {format_dt(fire_dt)}（{repeat_name}）"
                )
            return (
                f"Task {task['id']} (plan {task['plan_id']}) created and reminder {rid} set: "
                f"{task['title']} at {format_dt(fire_dt)} ({repeat_name})"
            )
        if lang == "zh":
            return (
                f"已添加提醒 {rid}：{task['id']} {task['title']} 于 "
                f"{format_dt(fire_dt)}（{repeat_name}）"
            )
        return (
            f"Reminder {rid} added: {task['id']} {task['title']} at "
            f"{format_dt(fire_dt)} ({repeat_name})"
        )

    def _unremind(self, args, ctx, lang):
        owner = self._owner(ctx)
        target_id = str(args.get("id") or "").strip()
        if target_id.startswith("pl_"):
            plan = self._owned_plan(target_id, owner)
            ids = {plan["id"]} | {t["id"] for t in self._tasks_of_plan(plan["id"])}
        elif target_id.startswith("tk_"):
            task = self._owned_task(target_id, owner)
            ids = {task["id"]}
        else:
            raise PlanError("not_found", id=target_id)
        reminder_id = str(args.get("reminder_id") or "").strip()
        with self.store.lock:
            self.store.ensure_writable()
            count = 0
            if reminder_id:
                rem = self.store.get_reminder(reminder_id)
                if (
                    rem is None
                    or str(rem.get("owner_id")) != owner
                    or rem.get("target_id") not in ids
                ):
                    raise PlanError("reminder_not_found", id=reminder_id)
                if rem.get("state") == "scheduled":
                    rem["state"] = "cancelled"
                    count = 1
            else:
                for rem in self.store.all_reminders().values():
                    if (
                        str(rem.get("owner_id")) == owner
                        and rem.get("target_id") in ids
                        and rem.get("state") == "scheduled"
                    ):
                        rem["state"] = "cancelled"
                        count += 1
            if count:
                self.store.save()
        if count == 0:
            return "没有可取消的提醒" if lang == "zh" else "No scheduled reminders"
        if lang == "zh":
            return f"已取消 {count} 条提醒：{target_id}"
        return f"Cancelled {count} reminder(s): {target_id}"

    def _reminder_line(self, rem, lang):
        zh = lang == "zh"
        repeat_key = rem.get("repeat", "none")
        repeat_name = REPEAT_NAMES.get(repeat_key, (repeat_key, repeat_key))[0 if zh else 1]
        state = rem.get("state", "scheduled")
        state_names = {
            "scheduled": ("待触发", "scheduled"),
            "fired": ("已触发", "fired"),
            "cancelled": ("已取消", "cancelled"),
            "missed": ("已错过", "missed"),
        }
        state_name = state_names.get(state, (state, state))[0 if zh else 1]
        return f"⏰ {format_dt(rem.get('fire_at'), self.tz)} {repeat_name} {state_name}"

    def reminder_targets(self, rem):
        """供调度器读取提醒目标，返回 (kind, target) 或 (None, None)。"""
        if rem.get("target_kind") == "plan":
            return "plan", self.store.get_plan(rem.get("target_id"))
        return "task", self.store.get_task(rem.get("target_id"))

    def reminder_text(self, rem, target):
        lang = rem.get("lang") if rem.get("lang") in ("zh", "en") else "zh"
        title = str(rem.get("subject") or target.get("title", ""))
        target_id = str(target.get("id") or rem.get("target_id") or "")
        due = format_dt(target.get("due_at"), self.tz) if target.get("due_at") else None
        if rem.get("target_kind") == "plan":
            if lang == "zh":
                return f"⏰ 计划提醒：{title}（截止 {due}）" if due else f"⏰ 计划提醒：{title}"
            return f"⏰ Plan reminder: {title} (due {due})" if due else f"⏰ Plan reminder: {title}"
        prefix = f"{target_id} " if target_id else ""
        if lang == "zh":
            base = f"⏰ 任务提醒：{prefix}{title}"
            return f"{base}（{due}）" if due else base
        base = f"⏰ Task reminder: {prefix}{title}"
        return f"{base} ({due})" if due else base
