# -*- coding: utf-8 -*-
"""计划管理系统：默认配置、状态常量与设置门面（PlanSettings）。"""
from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

SCHEMA_VERSION = 1
DEFAULT_PLAN_ID = "pl_000000"
DEFAULT_PLAN_TITLE = "默认计划"

PLAN_STATUSES = ("active", "paused", "done", "cancelled")
TASK_STATUSES = ("todo", "in_progress", "blocked", "done", "cancelled")
REPEAT_VALUES = ("none", "daily", "weekly", "monthly")
LANG_VALUES = ("auto", "zh", "en")

PLAN_TRANSITIONS = {
    "active": {"pause": "paused", "done": "done", "cancel": "cancelled"},
    "paused": {"resume": "active", "done": "done", "cancel": "cancelled"},
    "done": {"reopen": "active"},
    "cancelled": {"reopen": "active"},
}
TASK_TRANSITIONS = {
    "todo": {
        "start": "in_progress",
        "block": "blocked",
        "done": "done",
        "cancel": "cancelled",
    },
    "in_progress": {"block": "blocked", "done": "done", "cancel": "cancelled"},
    "blocked": {"unblock": "in_progress", "done": "done", "cancel": "cancelled"},
    "done": {"reopen": "todo"},
    "cancelled": {"reopen": "todo"},
}

DEFAULT_PRIVATE_WHITELIST = ["1782436063"]
DEFAULT_GROUP_WHITELIST = []
DEFAULT_PAGE_SIZE = 10
DEFAULT_IMAGE_RENDER = True
DEFAULT_TREE_RENDER_MODE = "text"
DEFAULT_REMINDER_SCAN_INTERVAL_S = 30
DEFAULT_REMINDER_MISSED_GRACE_S = 86400
DEFAULT_REMINDER_MAX_ATTEMPTS = 5
DEFAULT_MAX_TITLE_LEN = 200
DEFAULT_MAX_NOTE_LEN = 2000
DEFAULT_MAX_TAGS = 10
DEFAULT_MAX_TAG_LEN = 32
DEFAULT_MAX_REMINDERS_PER_ITEM = 5
DEFAULT_MAX_HISTORY = 50
DEFAULT_LLM_TIMEOUT_S = 20
DEFAULT_LLM_MAX_RETRIES = 1
DEFAULT_LLM_CONFIDENCE_THRESHOLD = 0.6
DEFAULT_LLM_MAX_ACTIONS = 5
DEFAULT_LLM_CONTEXT_ITEMS = 20

DEFAULT_NL_ALLOW_COMMANDS = [
    "plan.add",
    "plan.list",
    "plan.show",
    "plan.edit",
  "plan.convert",
    "plan.pause",
    "plan.resume",
    "plan.done",
    "plan.cancel",
    "plan.reopen",
    "task.add",
    "task.list",
    "task.show",
    "task.start",
    "task.block",
    "task.unblock",
    "task.done",
    "task.cancel",
    "task.reopen",
    "task.edit",
  "task.convert",
    "plan.remind",
    "plan.reminders",
    "task.reminders",
    "plan.tree",
    "plan.unremind",
    "plan.review",
    "plan.lang",
]

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def has_cjk(text):
    return bool(_CJK_RE.search(str(text or "")))


def parse_tz(name):
    name = str(name or "").strip()
    if not name:
        return datetime.now().astimezone().tzinfo
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return datetime.now().astimezone().tzinfo


def _cfg_get(cfg, key, default):
    if cfg is None:
        return default
    try:
        if isinstance(cfg, dict):
            value = cfg.get(key, default)
        else:
            getter = getattr(cfg, "get", None)
            if callable(getter):
                try:
                    value = getter(key, default)
                except TypeError:
                    value = getter(key)
            elif hasattr(cfg, key):
                value = getattr(cfg, key)
            else:
                value = default
    except Exception:
        return default
    if value is None:
        return default
    return value


def _as_bool(value, default):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("1", "true", "yes", "on"):
            return True
        if low in ("0", "false", "no", "off"):
            return False
        return default
    try:
        return bool(value)
    except Exception:
        return default


def _as_int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value, default):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_str_list(value, default):
    if value is None:
        return list(default)
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",")]
        return [item for item in items if item]
    if isinstance(value, (list, tuple, set)):
        return [str(item).strip() for item in value if str(item).strip()]
    return list(default)


class PlanSettings:
    """从 AstrBot 插件配置（AstrBotConfig/dict）读取计划系统设置，带默认值。"""

    def __init__(self, config=None):
        cfg = config
        self.private_whitelist = [
            str(item) for item in _as_str_list(
                _cfg_get(cfg, "plan_private_whitelist", DEFAULT_PRIVATE_WHITELIST),
                DEFAULT_PRIVATE_WHITELIST,
            )
        ]
        self.group_whitelist = [
            str(item) for item in _as_str_list(
                _cfg_get(cfg, "plan_group_whitelist", DEFAULT_GROUP_WHITELIST),
                DEFAULT_GROUP_WHITELIST,
            )
        ]
        reply_language = str(
            _cfg_get(cfg, "plan_reply_language", "auto") or "auto"
        ).strip().lower()
        self.reply_language = reply_language if reply_language in LANG_VALUES else "auto"
        self.timezone = str(_cfg_get(cfg, "plan_timezone", "") or "").strip()
        self.page_size = max(
            1, _as_int(_cfg_get(cfg, "plan_page_size", DEFAULT_PAGE_SIZE), DEFAULT_PAGE_SIZE)
        )
        self.image_render = _as_bool(
            _cfg_get(cfg, "plan_image_render", DEFAULT_IMAGE_RENDER),
            DEFAULT_IMAGE_RENDER,
        )
        tree_mode = str(
            _cfg_get(cfg, "plan_tree_render_mode", DEFAULT_TREE_RENDER_MODE) or "text"
        ).strip().lower()
        self.tree_render_mode = tree_mode if tree_mode in ("text", "image") else "text"
        task_mode = str(
            _cfg_get(cfg, "task_list_render_mode", DEFAULT_TREE_RENDER_MODE) or "text"
        ).strip().lower()
        self.task_list_render_mode = task_mode if task_mode in ("text", "image") else "text"
        reminder_mode = str(
            _cfg_get(cfg, "reminder_list_render_mode", DEFAULT_TREE_RENDER_MODE) or "text"
        ).strip().lower()
        self.reminder_list_render_mode = (
            reminder_mode if reminder_mode in ("text", "image") else "text"
        )
        self.reminder_scan_interval_s = max(
            1.0,
            _as_float(
                _cfg_get(
                    cfg,
                    "plan_reminder_scan_interval_s",
                    DEFAULT_REMINDER_SCAN_INTERVAL_S,
                ),
                DEFAULT_REMINDER_SCAN_INTERVAL_S,
            ),
        )
        self.reminder_missed_grace_s = max(
            0.0,
            _as_float(
                _cfg_get(
                    cfg,
                    "plan_reminder_missed_grace_s",
                    DEFAULT_REMINDER_MISSED_GRACE_S,
                ),
                DEFAULT_REMINDER_MISSED_GRACE_S,
            ),
        )
        self.reminder_max_attempts = max(
            1,
            _as_int(
                _cfg_get(
                    cfg,
                    "plan_reminder_max_attempts",
                    DEFAULT_REMINDER_MAX_ATTEMPTS,
                ),
                DEFAULT_REMINDER_MAX_ATTEMPTS,
            ),
        )
        self.max_title_len = max(
            1,
            _as_int(_cfg_get(cfg, "plan_max_title_len", DEFAULT_MAX_TITLE_LEN), DEFAULT_MAX_TITLE_LEN),
        )
        self.max_note_len = max(
            1,
            _as_int(_cfg_get(cfg, "plan_max_note_len", DEFAULT_MAX_NOTE_LEN), DEFAULT_MAX_NOTE_LEN),
        )
        self.max_tags = max(
            1,
            _as_int(_cfg_get(cfg, "plan_max_tags", DEFAULT_MAX_TAGS), DEFAULT_MAX_TAGS),
        )
        self.max_tag_len = max(
            1,
            _as_int(
                _cfg_get(cfg, "plan_max_tag_len", DEFAULT_MAX_TAG_LEN),
                DEFAULT_MAX_TAG_LEN,
            ),
        )
        self.max_reminders_per_item = max(
            1,
            _as_int(
                _cfg_get(
                    cfg,
                    "plan_max_reminders_per_item",
                    DEFAULT_MAX_REMINDERS_PER_ITEM,
                ),
                DEFAULT_MAX_REMINDERS_PER_ITEM,
            ),
        )
        self.max_history = max(
            1,
            _as_int(_cfg_get(cfg, "plan_max_history", DEFAULT_MAX_HISTORY), DEFAULT_MAX_HISTORY),
        )

        self.llm_enabled = _as_bool(
            _cfg_get(cfg, "plan_llm_enabled", True), True
        )
        self.llm_provider_id = str(
            _cfg_get(cfg, "plan_llm_provider_id", "") or ""
        ).strip()
        self.llm_timeout_s = max(
            1.0,
            _as_float(
                _cfg_get(cfg, "plan_llm_timeout_s", DEFAULT_LLM_TIMEOUT_S),
                DEFAULT_LLM_TIMEOUT_S,
            ),
        )
        self.llm_max_retries = max(
            0,
            _as_int(
                _cfg_get(cfg, "plan_llm_max_retries", DEFAULT_LLM_MAX_RETRIES),
                DEFAULT_LLM_MAX_RETRIES,
            ),
        )
        self.llm_confidence_threshold = min(
            1.0,
            max(
                0.0,
                _as_float(
                    _cfg_get(
                        cfg,
                        "plan_llm_confidence_threshold",
                        DEFAULT_LLM_CONFIDENCE_THRESHOLD,
                    ),
                    DEFAULT_LLM_CONFIDENCE_THRESHOLD,
                ),
            ),
        )
        self.llm_max_actions = max(
            1,
            _as_int(
                _cfg_get(cfg, "plan_llm_max_actions", DEFAULT_LLM_MAX_ACTIONS),
                DEFAULT_LLM_MAX_ACTIONS,
            ),
        )
        self.llm_context_items = max(
            0,
            _as_int(
                _cfg_get(cfg, "plan_llm_context_items", DEFAULT_LLM_CONTEXT_ITEMS),
                DEFAULT_LLM_CONTEXT_ITEMS,
            ),
        )
        self.nl_enabled = _as_bool(
            _cfg_get(cfg, "plan_nl_enabled", True), True
        )
        self.nl_allow_commands = _as_str_list(
            _cfg_get(cfg, "plan_nl_allow_commands", None),
            DEFAULT_NL_ALLOW_COMMANDS,
        ) or list(DEFAULT_NL_ALLOW_COMMANDS)
        self.nl_fallback_to_keyword = _as_bool(
            _cfg_get(cfg, "plan_nl_fallback_to_keyword", True), True
        )

    @classmethod
    def from_config(cls, config=None):
        return cls(config)

    def get_tz(self):
        return parse_tz(self.timezone)

    def is_llm_active(self):
        return bool(self.llm_enabled and self.nl_enabled)
