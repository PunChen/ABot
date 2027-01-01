# -*- coding: utf-8 -*-
"""计划管理命令注册表（唯一事实来源）。

关键字解析、帮助文本、LLM 路由 schema 均从本模块生成。
"""
from __future__ import annotations

from .constants import DEFAULT_NL_ALLOW_COMMANDS

NAMESPACE_ALIASES = {
    "plan": "plan",
    "计划": "plan",
    "task": "task",
    "任务": "task",
}

FIELD_ALIASES = {
    "due": "due",
    "截止": "due",
    "time": "time",
    "时间": "time",
    "prio": "priority",
    "priority": "priority",
    "优先级": "priority",
    "tag": "tags",
    "tags": "tags",
    "标签": "tags",
    "note": "note",
    "备注": "note",
    "title": "title",
    "标题": "title",
    "every": "repeat",
    "repeat": "repeat",
    "周期": "repeat",
    "until": "until",
    "直到": "until",
    "page": "page",
    "页": "page",
    "rm": "reminder_id",
    "reminder_id": "reminder_id",
    "提醒": "reminder_id",
    "plan": "plan_id",
    "plan_id": "plan_id",
    "计划": "plan_id",
    "view": "view",
    "视图": "view",
    "mode": "mode",
    "模式": "mode",
    "reason": "reason",
    "原因": "reason",
    "lang": "lang",
    "语言": "lang",
    "id": "id",
    "编号": "id",
    "data": "data",
    "数据": "data",
    # 5W+1H 与任务目标/过程
    "why": "why",
    "为什么": "why",
    "what": "what",
    "做什么": "what",
    "目标": "what",
    "goal": "what",
    "who": "who",
    "谁": "who",
    "负责人": "who",
    "assignee": "who",
    "执行人": "who",
    "when": "when",
    "何时": "when",
    "where": "where",
    "何地": "where",
    "地点": "where",
    "how": "how",
    "如何": "how",
    "过程": "how",
    "process": "how",
    # 提醒对象（默认创建者）
    "notify": "recipients",
    "通知": "recipients",
    "通知对象": "recipients",
    "recipients": "recipients",
    # 子计划
    "parent": "parent_plan_id",
    "parent_plan_id": "parent_plan_id",
    "父计划": "parent_plan_id",
    "上级计划": "parent_plan_id",
    "父": "parent_plan_id",
}

REPEAT_ALIASES = {
    "none": "none",
    "无": "none",
    "daily": "daily",
    "每日": "daily",
    "每天": "daily",
    "weekly": "weekly",
    "每周": "weekly",
    "monthly": "monthly",
    "每月": "monthly",
}

LANG_ALIASES = {
    "auto": "auto",
    "自动": "auto",
    "zh": "zh",
    "中文": "zh",
    "en": "en",
    "英文": "en",
}

TREE_MODE_ALIASES = {
    "text": "text",
    "文本": "text",
    "文字": "text",
    "copy": "text",
    "image": "image",
    "img": "image",
    "pic": "image",
    "picture": "image",
    "图片": "image",
    "图": "image",
    "卡片": "image",
}


def normalize_tree_mode(value):
    return _lookup_alias(TREE_MODE_ALIASES, value)

VIEW_ALIASES = {
    "plan": {
        "all": "all",
        "全部": "all",
        "today": "today",
        "今天": "today",
        "week": "week",
        "本周": "week",
        "overdue": "overdue",
        "逾期": "overdue",
        "active": "active",
        "进行中": "active",
        "paused": "paused",
        "暂停": "paused",
        "done": "done",
        "已完成": "done",
        "cancelled": "cancelled",
        "已取消": "cancelled",
    },
    "task": {
        "all": "all",
        "全部": "all",
        "today": "today",
        "今天": "today",
        "week": "week",
        "本周": "week",
        "overdue": "overdue",
        "逾期": "overdue",
        "todo": "todo",
        "待办": "todo",
        "in_progress": "in_progress",
        "进行中": "in_progress",
        "blocked": "blocked",
        "阻塞": "blocked",
        "done": "done",
        "已完成": "done",
        "cancelled": "cancelled",
        "已取消": "cancelled",
    },
}

VIEW_NAMES = {
    "plan": {
        "all": ("全部", "all"),
        "today": ("今天", "today"),
        "week": ("本周", "week"),
        "overdue": ("逾期", "overdue"),
        "active": ("进行中", "active"),
        "paused": ("暂停", "paused"),
        "done": ("已完成", "done"),
        "cancelled": ("已取消", "cancelled"),
    },
    "task": {
        "all": ("全部", "all"),
        "today": ("今天", "today"),
        "week": ("本周", "week"),
        "overdue": ("逾期", "overdue"),
        "todo": ("待办", "todo"),
        "in_progress": ("进行中", "in_progress"),
        "blocked": ("阻塞", "blocked"),
        "done": ("已完成", "done"),
        "cancelled": ("已取消", "cancelled"),
    },
}

# ---------------- command registry ----------------
# spec: type in string/int/float/bool/list/object; required bool; enum optional; items optional

COMMANDS = {
    # ----- plan -----
    ("plan", "add"): {
        "aliases": ["添加", "新增", "新建"],
        "args": {
            "title": {"type": "string"},
            "parent_plan_id": {"type": "string"},
            "why": {"type": "string"},
            "what": {"type": "string"},
            "who": {"type": "array", "items": {"type": "string"}},
            "when": {"type": "string"},
            "where": {"type": "string"},
            "how": {"type": "string"},
            "due": {"type": "string"},
            "priority": {"type": "integer", "enum": [1, 2, 3, 4]},
            "tags": {"type": "array", "items": {"type": "string"}},
            "note": {"type": "string"},
        },
        "desc_zh": "创建整体计划（支持 5W+1H；可用 parent=父计划ID 创建子计划）",
        "desc_en": "Create an overall plan (supports 5W+1H; use parent=<plan_id> for a sub-plan)",
        "usage_zh": "add [标题] [| parent=<父计划ID> | why=... | what=... | who=... | when=... | where=... | how=... | due=YYYY-MM-DD | prio=1-4 | tag=...]",
        "usage_en": "add [title] [| parent=<parent_plan_id> | why=... | what=... | who=... | when=... | where=... | how=... | due=YYYY-MM-DD | prio=1-4 | tag=...]",
    },
    ("plan", "list"): {
        "aliases": ["列表"],
        "args": {
            "view": {"type": "string"},
            "tags": {"type": "array", "items": {"type": "string"}},
            "page": {"type": "integer"},
        },
        "desc_zh": "列出计划",
        "desc_en": "List plans",
        "usage_zh": "list [all|today|week|overdue|active|paused|done|cancelled] [| tag=... | page=N]",
        "usage_en": "list [all|today|week|overdue|active|paused|done|cancelled] [| tag=... | page=N]",
    },
    ("plan", "show"): {
        "aliases": ["详情", "显示"],
        "args": {"id": {"type": "string", "required": True}},
        "desc_zh": "查看计划详情（含任务与提醒）",
        "desc_en": "Show a plan with its tasks and reminders",
        "usage_zh": "show <id>",
        "usage_en": "show <id>",
    },
    ("plan", "edit"): {
        "aliases": ["编辑", "修改", "更新"],
        "args": {
            "id": {"type": "string", "required": True},
            "title": {"type": "string"},
            "parent_plan_id": {"type": "string"},
            "why": {"type": "string"},
            "what": {"type": "string"},
            "who": {"type": "array", "items": {"type": "string"}},
            "when": {"type": "string"},
            "where": {"type": "string"},
            "how": {"type": "string"},
            "note": {"type": "string"},
            "due": {"type": "string"},
            "priority": {"type": "integer", "enum": [1, 2, 3, 4]},
            "tags": {"type": "array", "items": {"type": "string"}},
        },
        "desc_zh": "修改计划字段（含 5W+1H、备注 note、父计划）",
        "desc_en": "Edit plan fields (including 5W+1H and parent plan)",
        "usage_zh": "edit <id> | parent=<父计划ID> | why=... | what=... | who=... | when=... | where=... | how=... | title=... | note=... | due=... | prio=...",
        "usage_en": "edit <id> | parent=<parent_plan_id> | why=... | what=... | who=... | when=... | where=... | how=... | title=... | note=... | due=... | prio=...",
    },
    ("plan", "del"): {
        "aliases": ["delete", "删除"],
        "args": {"id": {"type": "string", "required": True}},
        "desc_zh": "删除计划（级联任务与提醒）",
        "desc_en": "Delete a plan (cascade tasks and reminders)",
        "usage_zh": "del <id>",
        "usage_en": "del <id>",
    },
    ("plan", "pause"): {
        "aliases": ["暂停"],
        "args": {"id": {"type": "string", "required": True}},
        "desc_zh": "暂停计划",
        "desc_en": "Pause a plan",
        "usage_zh": "pause <id>",
        "usage_en": "pause <id>",
    },
    ("plan", "resume"): {
        "aliases": ["继续", "恢复"],
        "args": {"id": {"type": "string", "required": True}},
        "desc_zh": "恢复暂停的计划",
        "desc_en": "Resume a paused plan",
        "usage_zh": "resume <id>",
        "usage_en": "resume <id>",
    },
    ("plan", "done"): {
        "aliases": ["完成"],
        "args": {"id": {"type": "string", "required": True}},
        "desc_zh": "完成计划",
        "desc_en": "Mark a plan done",
        "usage_zh": "done <id>",
        "usage_en": "done <id>",
    },
    ("plan", "cancel"): {
        "aliases": ["取消"],
        "args": {"id": {"type": "string", "required": True}},
        "desc_zh": "取消计划",
        "desc_en": "Cancel a plan",
        "usage_zh": "cancel <id>",
        "usage_en": "cancel <id>",
    },
    ("plan", "reopen"): {
        "aliases": ["重开", "重新打开"],
        "args": {"id": {"type": "string", "required": True}},
        "desc_zh": "重新打开已完成/已取消的计划",
        "desc_en": "Reopen a done/cancelled plan",
        "usage_zh": "reopen <id>",
        "usage_en": "reopen <id>",
    },
    ("plan", "remind"): {
        "aliases": ["提醒"],
        "args": {
            "id": {"type": "string"},
            "time": {"type": "string", "required": True},
            "title": {"type": "string"},
            "plan_id": {"type": "string"},
            "recipients": {"type": "array", "items": {"type": "string"}},
            "repeat": {"type": "string", "enum": ["none", "daily", "weekly", "monthly"]},
            "until": {"type": "string"},
        },
        "desc_zh": "为任务添加提醒（无目标时自动在默认计划创建任务；通知对象默认创建者）",
        "desc_en": "Add a reminder to a task (auto-creates task in default plan if no target; recipients default to creator)",
        "usage_zh": "remind [目标ID] <时间> [| title=... | plan=... | notify=... | every=... | until=...]",
        "usage_en": "remind [target_id] <time> [| title=... | plan=... | notify=... | every=... | until=...]",
    },
    ("plan", "convert"): {
        "aliases": [
            "to_task",
            "convert",
            "转换为任务",
            "转换成任务",
            "转成任务",
            "转为任务",
            "转任务",
            "转换",
        ],
        "args": {"id": {"type": "string", "required": True}},
        "desc_zh": "把无子计划的计划转换为任务（任务移到父计划；根计划移到默认计划）",
        "desc_en": "Convert a plan with no sub-plans into a task (moves tasks to the parent plan; root plans go to the default plan)",
        "usage_zh": "convert <pl_id>",
        "usage_en": "convert <plan_id>",
    },
    ("plan", "tree"): {
        "aliases": ["树", "树形", "计划树", "树状"],
        "args": {"mode": {"type": "string", "enum": ["text", "image"]}},
        "desc_zh": "查看计划树（默认文本；加 image 输出图片；默认计划不显示）",
        "desc_en": "Show the plan tree (text by default; use image for a picture; default plan hidden)",
        "usage_zh": "tree [text|image]",
        "usage_en": "tree [text|image]",
    },
    ("plan", "reminders"): {
        "aliases": ["提醒列表", "提醒清单", "查看提醒"],
        "args": {"mode": {"type": "string", "enum": ["text", "image"]}},
        "desc_zh": "查看当前用户的提醒（默认文本；加 image 输出图片；默认计划下的临时提醒也会包含）",
        "desc_en": "List the user's reminders (text by default; use image for a picture; includes temporary reminders in the default plan)",
        "usage_zh": "reminders [text|image]",
        "usage_en": "reminders [text|image]",
    },
    ("plan", "unremind"): {
        "aliases": ["remind off", "取消提醒", "关闭提醒"],
        "args": {
            "id": {"type": "string", "required": True},
            "reminder_id": {"type": "string"},
        },
        "desc_zh": "取消目标提醒",
        "desc_en": "Cancel reminders of a target",
        "usage_zh": "unremind <目标ID> [| rm=<提醒ID>]",
        "usage_en": "unremind <target_id> [| rm=<reminder_id>]",
    },
    ("plan", "export"): {
        "aliases": ["导出"],
        "args": {},
        "desc_zh": "导出当前用户数据为 JSON",
        "desc_en": "Export current user data as JSON",
        "usage_zh": "export",
        "usage_en": "export",
    },
    ("plan", "import"): {
        "aliases": ["导入"],
        "args": {"data": {"type": "object", "required": True}},
        "desc_zh": "导入 JSON 数据",
        "desc_en": "Import JSON data",
        "usage_zh": "import <JSON>",
        "usage_en": "import <JSON>",
    },
    ("plan", "review"): {
        "aliases": ["复盘", "总结"],
        "args": {"view": {"type": "string"}},
        "desc_zh": "汇总统计（今日/本周）",
        "desc_en": "Review summary (today/week)",
        "usage_zh": "review [today|week]",
        "usage_en": "review [today|week]",
    },
    ("plan", "lang"): {
        "aliases": ["语言"],
        "args": {"lang": {"type": "string", "required": True}},
        "desc_zh": "设置回复语言",
        "desc_en": "Set reply language",
        "usage_zh": "lang auto|zh|en",
        "usage_en": "lang auto|zh|en",
    },
    ("plan", "help"): {
        "aliases": ["帮助"],
        "args": {},
        "desc_zh": "显示计划管理帮助",
        "desc_en": "Show plan help",
        "usage_zh": "help",
        "usage_en": "help",
    },
    # ----- task -----
    ("task", "add"): {
        "aliases": ["添加", "新增", "新建"],
        "args": {
            "plan_id": {"type": "string"},
            "title": {"type": "string"},
            "what": {"type": "string"},
            "how": {"type": "string"},
            "who": {"type": "array", "items": {"type": "string"}},
            "due": {"type": "string"},
            "note": {"type": "string"},
        },
        "desc_zh": "创建任务（未给计划时放入默认计划；what=目标，how=过程）",
        "desc_en": "Add a task (if no plan is given it goes to the default plan; what=goal, how=process)",
        "usage_zh": "add [<plan_id>] [| title=... | what=... | how=... | who=... | due=... | note=...]",
        "usage_en": "add [<plan_id>] [| title=... | what=... | how=... | who=... | due=... | note=...]",
    },
    ("task", "list"): {
        "aliases": ["列表"],
        "args": {
            "plan_id": {"type": "string"},
            "view": {"type": "string"},
            "page": {"type": "integer"},
            "mode": {"type": "string", "enum": ["text", "image"]},
        },
        "desc_zh": "列出任务（默认文本；加 image 输出图片）",
        "desc_en": "List tasks (text by default; use image for a picture)",
        "usage_zh": "list [plan_id|all|today|week|overdue|todo|in_progress|blocked|done|cancelled] [| page=N | mode=text|image]",
        "usage_en": "list [plan_id|all|today|week|overdue|todo|in_progress|blocked|done|cancelled] [| page=N | mode=text|image]",
    },
    ("task", "show"): {
        "aliases": ["详情", "显示"],
        "args": {"id": {"type": "string", "required": True}},
        "desc_zh": "查看任务详情",
        "desc_en": "Show a task",
        "usage_zh": "show <id>",
        "usage_en": "show <id>",
    },
    ("task", "start"): {
        "aliases": ["开始"],
        "args": {"id": {"type": "string", "required": True}},
        "desc_zh": "开始任务（待办 → 进行中）",
        "desc_en": "Start a task (todo -> in_progress)",
        "usage_zh": "start <id>",
        "usage_en": "start <id>",
    },
    ("task", "block"): {
        "aliases": ["阻塞"],
        "args": {
            "id": {"type": "string", "required": True},
            "reason": {"type": "string"},
        },
        "desc_zh": "阻塞任务（可带原因）",
        "desc_en": "Block a task (optional reason)",
        "usage_zh": "block <id> [原因]",
        "usage_en": "block <id> [reason]",
    },
    ("task", "unblock"): {
        "aliases": ["解除阻塞"],
        "args": {"id": {"type": "string", "required": True}},
        "desc_zh": "解除阻塞",
        "desc_en": "Unblock a task",
        "usage_zh": "unblock <id>",
        "usage_en": "unblock <id>",
    },
    ("task", "convert"): {
        "aliases": [
            "to_plan",
            "convert",
            "转换为计划",
            "转换成计划",
            "转成计划",
            "转为计划",
            "转计划",
            "转换",
        ],
        "args": {"id": {"type": "string", "required": True}},
        "desc_zh": "把任务转换为原计划下的子计划（继承字段、转移提醒、移除原任务）",
        "desc_en": "Convert a task into a sub-plan under its current plan (inherits fields, transfers reminders, removes the task)",
        "usage_zh": "convert <tk_id>",
        "usage_en": "convert <task_id>",
    },
    ("task", "done"): {
        "aliases": ["完成"],
        "args": {
            "id": {"type": "string", "required": True},
            "note": {"type": "string"},
        },
        "desc_zh": "完成任务（可带备注）",
        "desc_en": "Mark a task done (optional note)",
        "usage_zh": "done <id> [备注]",
        "usage_en": "done <id> [note]",
    },
    ("task", "cancel"): {
        "aliases": ["取消"],
        "args": {"id": {"type": "string", "required": True}},
        "desc_zh": "取消任务",
        "desc_en": "Cancel a task",
        "usage_zh": "cancel <id>",
        "usage_en": "cancel <id>",
    },
    ("task", "reopen"): {
        "aliases": ["重开", "重新打开"],
        "args": {"id": {"type": "string", "required": True}},
        "desc_zh": "重开已完成/已取消的任务",
        "desc_en": "Reopen a done/cancelled task",
        "usage_zh": "reopen <id>",
        "usage_en": "reopen <id>",
    },
    ("task", "edit"): {
        "aliases": ["编辑", "修改", "更新"],
        "args": {
            "id": {"type": "string", "required": True},
            "title": {"type": "string"},
            "what": {"type": "string"},
            "how": {"type": "string"},
            "who": {"type": "array", "items": {"type": "string"}},
            "note": {"type": "string"},
            "due": {"type": "string"},
        },
        "desc_zh": "修改任务字段（title/what=目标/how=过程/who/note=备注/due）",
        "desc_en": "Edit task fields (what=goal, how=process)",
        "usage_zh": "edit <id> | title=... | what=... | how=... | who=... | note=... | due=...",
        "usage_en": "edit <id> | title=... | what=... | how=... | who=... | note=... | due=...",
    },
    ("task", "del"): {
        "aliases": ["delete", "删除"],
        "args": {"id": {"type": "string", "required": True}},
        "desc_zh": "删除任务（级联提醒）",
        "desc_en": "Delete a task (cascade reminders)",
        "usage_zh": "del <id>",
        "usage_en": "del <id>",
    },
    ("task", "remind"): {
        "aliases": ["提醒"],
        "args": {
            "id": {"type": "string"},
            "time": {"type": "string", "required": True},
            "title": {"type": "string"},
            "plan_id": {"type": "string"},
            "recipients": {"type": "array", "items": {"type": "string"}},
            "repeat": {"type": "string", "enum": ["none", "daily", "weekly", "monthly"]},
            "until": {"type": "string"},
        },
        "desc_zh": "为任务添加提醒（无目标时自动在默认计划创建任务；通知对象默认创建者）",
        "desc_en": "Add a reminder to a task (auto-creates task in default plan; recipients default to creator)",
        "usage_zh": "remind [目标ID] <时间> [| title=... | plan=... | notify=... | every=...]",
        "usage_en": "remind [target_id] <time> [| title=... | plan=... | notify=... | every=...]",
    },
    ("task", "reminders"): {
        "aliases": ["提醒列表", "提醒清单", "查看提醒"],
        "args": {"mode": {"type": "string", "enum": ["text", "image"]}},
        "desc_zh": "查看当前用户的提醒（默认文本；加 image 输出图片；默认计划下的临时提醒也会包含）",
        "desc_en": "List the user's reminders (text by default; use image for a picture; includes temporary reminders in the default plan)",
        "usage_zh": "reminders [text|image]",
        "usage_en": "reminders [text|image]",
    },
    ("task", "unremind"): {
        "aliases": ["remind off", "取消提醒", "关闭提醒"],
        "args": {
            "id": {"type": "string", "required": True},
            "reminder_id": {"type": "string"},
        },
        "desc_zh": "取消目标提醒",
        "desc_en": "Cancel reminders of a target",
        "usage_zh": "unremind <目标ID> [| rm=<提醒ID>]",
        "usage_en": "unremind <target_id> [| rm=<reminder_id>]",
    },
    ("task", "help"): {
        "aliases": ["帮助"],
        "args": {},
        "desc_zh": "显示任务管理帮助",
        "desc_en": "Show task help",
        "usage_zh": "help",
        "usage_en": "help",
    },
}


def _lookup_alias(table, token):
    if token is None:
        return None
    raw = str(token).strip()
    if not raw:
        return None
    if raw in table:
        return table[raw]
    low = raw.lower()
    if low in table:
        return table[low]
    return None


def resolve_subcommand(namespace, token):
    raw = str(token or "").strip()
    if not raw:
        return None
    low = raw.lower()
    for (ns, name), meta in COMMANDS.items():
        if ns != namespace:
            continue
        if low == name:
            return name
        for alias in meta.get("aliases", []):
            if alias == raw or alias.lower() == low:
                return name
    return None


def normalize_field_key(field):
    key = str(field or "").strip()
    if not key:
        return None
    if key in FIELD_ALIASES:
        return FIELD_ALIASES[key]
    return FIELD_ALIASES.get(key.lower())


def normalize_repeat(value):
    val = _lookup_alias(REPEAT_ALIASES, value)
    if val is None:
        raise ValueError(str(value))
    return val


def normalize_lang(value):
    val = _lookup_alias(LANG_ALIASES, value)
    if val is None:
        raise ValueError(str(value))
    return val


def resolve_view(namespace, token):
    return _lookup_alias(VIEW_ALIASES.get(namespace, {}), token)


def default_view(namespace):
    return "active" if namespace == "plan" else "open"


def get_command(command_name):
    if "." not in str(command_name or ""):
        return None
    ns, name = str(command_name).split(".", 1)
    meta = COMMANDS.get((ns, name))
    if meta is None:
        return None
    return ns, name, meta


def all_command_names():
    return [f"{ns}.{name}" for (ns, name) in COMMANDS.keys()]


def allowed_commands(config_allowed):
    names = list(config_allowed) if config_allowed else list(DEFAULT_NL_ALLOW_COMMANDS)
    return [name for name in names if get_command(name) is not None]


def _convert_arg(ns, key, spec, value):
    if value is None:
        return None
    typ = spec.get("type", "string")
    if typ == "integer":
        if isinstance(value, bool):
            raise ValueError(key)
        try:
            num = int(value)
        except (TypeError, ValueError):
            raise ValueError(key)
        allowed = spec.get("enum")
        if allowed is not None and num not in allowed:
            raise ValueError(key)
        return num
    if typ == "float":
        try:
            return float(value)
        except (TypeError, ValueError):
            raise ValueError(key)
    if typ == "bool":
        if isinstance(value, bool):
            return value
        low = str(value).strip().lower()
        if low in ("true", "1", "yes", "on"):
            return True
        if low in ("false", "0", "no", "off"):
            return False
        raise ValueError(key)
    if typ == "array":
        if isinstance(value, str):
            items = [part.strip() for part in value.split(",") if part.strip()]
        elif isinstance(value, (list, tuple, set)):
            items = [str(item).strip() for item in value if str(item).strip()]
        else:
            raise ValueError(key)
        return items
    if typ == "object":
        if isinstance(value, (dict, list)):
            return value
        return value
    # string
    if isinstance(value, (str, int, float)):
        return str(value)
    return value


def validate_args(command_name, raw_args):
    """校验并规范化 LLM/结构化参数，返回 canonical 参数 dict。

    失败抛出 ValueError（参数名），由 router 转成重试/澄清。
    """
    parsed = get_command(command_name)
    if parsed is None:
        raise ValueError("command")
    ns, name, meta = parsed
    specs = meta.get("args", {})
    source = raw_args if isinstance(raw_args, dict) else {}
    out = {}
    for key, value in source.items():
        canonical = normalize_field_key(key)
        if canonical is None or canonical not in specs:
            raise ValueError(str(key))
        if value is None or value == "":
            if specs[canonical].get("required"):
                raise ValueError(str(key))
            continue
        out[canonical] = _convert_arg(ns, canonical, specs[canonical], value)
    for arg_name, spec in specs.items():
        if spec.get("required") and arg_name not in out:
            raise ValueError(arg_name)
    # normalize enum-valued fields
    if "repeat" in out:
        out["repeat"] = normalize_repeat(out["repeat"])
    if "lang" in out:
        out["lang"] = normalize_lang(out["lang"])
    if "view" in out:
        view = resolve_view(ns, out["view"])
        if view is None:
            raise ValueError("view")
        out["view"] = view
    if "mode" in out:
        mode = normalize_tree_mode(out["mode"])
        if mode is None:
            raise ValueError("mode")
        out["mode"] = mode
    return out


def nl_schema(allowed_names):
    allowed = set(allowed_names)
    schema = []
    for (ns, name), meta in COMMANDS.items():
        full = f"{ns}.{name}"
        if full not in allowed:
            continue
        args = {}
        for arg_name, spec in meta.get("args", {}).items():
            entry = {"type": spec.get("type", "string")}
            if spec.get("required"):
                entry["required"] = True
            if spec.get("enum"):
                entry["enum"] = spec["enum"]
            args[arg_name] = entry
        schema.append(
            {
                "name": full,
                "description": f"{meta['desc_zh']} / {meta['desc_en']}",
                "args": args,
            }
        )
    return schema


def help_text(namespace, lang="zh"):
    lines = []
    if lang == "zh":
        lines.append(f"计划管理命令（abot {namespace} ...）：")
    else:
        lines.append(f"Plan management commands (abot {namespace} ...):")
    for (ns, name), meta in COMMANDS.items():
        if ns != namespace:
            continue
        usage = meta["usage_zh"] if lang == "zh" else meta["usage_en"]
        desc = meta["desc_zh"] if lang == "zh" else meta["desc_en"]
        zh_aliases = [a for a in meta.get("aliases", []) if any("\u4e00" <= ch <= "\u9fff" for ch in a)]
        alias_txt = ""
        if zh_aliases and lang == "zh":
            alias_txt = "（别名：" + " / ".join(zh_aliases) + "）"
        lines.append(f"  {usage} — {desc}{alias_txt}")
    return "\n".join(lines)
