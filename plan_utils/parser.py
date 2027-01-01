# -*- coding: utf-8 -*-
"""计划管理：关键字命令解析与时间解析。"""
from __future__ import annotations

import re
from datetime import datetime, time as dtime, timedelta

from .commands import (
    normalize_field_key,
    normalize_lang,
    normalize_repeat,
    normalize_tree_mode,
    resolve_subcommand,
    resolve_view,
)
from .errors import PlanError

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^\d{1,2}:\d{2}$")
_REL_RE = re.compile(r"^\+(\d+)\s*(?:d|天)$", re.I)
_REL_MIN_RE = re.compile(r"^\+(\d+)\s*(?:m|min|分钟|分)$", re.I)
_REL_HOUR_RE = re.compile(r"^\+(\d+)\s*(?:h|hour|小时)$", re.I)


def to_end_of_day(day, tz):
    return datetime.combine(day, dtime(23, 59, 0)).replace(tzinfo=tz)


def parse_time(value, tz, now, allow_time_only=False):
    raw = str(value or "").strip()
    if not raw:
        raise PlanError("invalid_time", value=raw)
    low = raw.lower()
    if low in ("today", "今天"):
        return to_end_of_day(now.date(), tz)
    if low in ("tomorrow", "明天"):
        return to_end_of_day(now.date() + timedelta(days=1), tz)
    match = _REL_RE.match(raw)
    if match:
        try:
            days = int(match.group(1))
        except ValueError:
            raise PlanError("invalid_time", value=raw)
        return to_end_of_day(now.date() + timedelta(days=days), tz)
    match = _REL_MIN_RE.match(raw)
    if match:
        try:
            minutes = int(match.group(1))
        except ValueError:
            raise PlanError("invalid_time", value=raw)
        return now + timedelta(minutes=minutes)
    match = _REL_HOUR_RE.match(raw)
    if match:
        try:
            hours = int(match.group(1))
        except ValueError:
            raise PlanError("invalid_time", value=raw)
        return now + timedelta(hours=hours)
    if _DATE_RE.match(raw):
        try:
            day = datetime.strptime(raw, "%Y-%m-%d").date()
        except ValueError:
            raise PlanError("invalid_time", value=raw)
        return to_end_of_day(day, tz)
    if allow_time_only and _TIME_RE.match(raw):
        hour_s, minute_s = raw.split(":", 1)
        hour, minute = int(hour_s), int(minute_s)
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise PlanError("invalid_time", value=raw)
        dt = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if dt <= now:
            raise PlanError("time_passed", value=raw)
        return dt
    text = raw.replace("Z", "+00:00")
    dt = None
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M", "%Y-%m-%d %H:%M:%S"):
            try:
                dt = datetime.strptime(raw, fmt)
                break
            except ValueError:
                continue
    if dt is None:
        raise PlanError("invalid_time", value=raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt


def parse_until(value, tz, now):
    raw = str(value or "").strip()
    if not raw:
        return None
    if _DATE_RE.match(raw) or raw.lower() in ("today", "今天", "tomorrow", "明天"):
        dt = parse_time(raw, tz, now)
        return dt.replace(hour=23, minute=59, second=59, microsecond=0)
    return parse_time(raw, tz, now)


def parse_stored_dt(value, tz=None):
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else (value.replace(tzinfo=tz) if tz else value)
    dt = datetime.fromisoformat(str(value))
    if dt.tzinfo is None and tz is not None:
        dt = dt.replace(tzinfo=tz)
    return dt


def format_dt(value, tz=None):
    dt = parse_stored_dt(value, tz)
    if dt is None:
        return "—"
    return dt.strftime("%Y-%m-%d %H:%M")


def split_head_fields(text):
    parts = str(text or "").split("|")
    head = parts[0].strip()
    fields = []
    for part in parts[1:]:
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise PlanError("invalid_field", field=part)
        key, value = part.split("=", 1)
        canonical = normalize_field_key(key)
        if canonical is None:
            raise PlanError("unknown_field", field=key.strip())
        fields.append((canonical, value.strip()))
    return head, fields


def fields_to_args(namespace, fields, allowed=None):
    args = {}
    for key, value in fields:
        if allowed is not None and key not in allowed:
            raise PlanError("unknown_field", field=key)
        if key in ("tags", "who", "recipients"):
            args.setdefault(key, []).extend(
                [piece.strip() for piece in value.split(",") if piece.strip()]
            )
        elif key == "priority":
            try:
                args[key] = int(value)
            except ValueError:
                raise PlanError("invalid_priority", value=value)
        elif key == "page":
            try:
                args[key] = int(value)
            except ValueError:
                raise PlanError("invalid_page", value=value)
        elif key == "repeat":
            try:
                args[key] = normalize_repeat(value)
            except ValueError:
                raise PlanError("invalid_repeat", value=value)
        elif key == "lang":
            try:
                args[key] = normalize_lang(value)
            except ValueError:
                raise PlanError("invalid_lang", value=value)
        elif key == "view":
            view = resolve_view(namespace, value)
            if view is None:
                raise PlanError("invalid_view", value=value)
            args[key] = view
        elif key == "mode":
            mode = normalize_tree_mode(value)
            if mode is None:
                raise PlanError("invalid_mode", value=value)
            args[key] = mode
        else:
            args[key] = value
    return args


def _require(args, key, namespace, sub):
    if not str(args.get(key) or "").strip():
        raise PlanError("usage", namespace=namespace, sub=sub)
    return str(args[key]).strip()


def parse_command(namespace, text):
    """解析关键字命令，返回 (canonical_subcommand, args_dict)。"""
    text = str(text or "").strip()
    if not text:
        return "help", {}
    parts = text.split(None, 1)
    first = parts[0]
    rest = parts[1] if len(parts) > 1 else ""
    low = first.lower()

    # plan import 保留原始 JSON（可能包含 |）
    if namespace == "plan" and resolve_subcommand("plan", first) == "import":
        if not rest.strip():
            raise PlanError("usage", namespace=namespace, sub="import")
        return "import", {"data": rest.strip()}

    # remind off -> unremind；remind list -> reminders
    if low in ("remind", "提醒"):
        rparts = rest.split(None, 1)
        action = rparts[0].lower() if rparts else ""
        if action in ("off", "关闭"):
            sub = "unremind"
            rest = rparts[1] if len(rparts) > 1 else ""
        elif action in ("list", "列表", "查看", "清单"):
            sub = "reminders"
            rest = rparts[1] if len(rparts) > 1 else ""
        else:
            sub = "remind"
    else:
        sub = resolve_subcommand(namespace, first)
    if sub is None:
        raise PlanError("unknown_subcommand", token=first)

    if sub == "help":
        return "help", {}

    head, fields = split_head_fields(rest)

    if sub == "reminders":
        args = fields_to_args(namespace, fields, {"mode"})
        if head:
            mode = normalize_tree_mode(head)
            if mode is None:
                raise PlanError("invalid_mode", value=head)
            args["mode"] = mode
        return sub, args

    if sub == "tree":
        args = fields_to_args(namespace, fields, {"mode"})
        if "mode" in args:
            mode = normalize_tree_mode(args["mode"])
            if mode is None:
                raise PlanError("invalid_mode", value=args["mode"])
            args["mode"] = mode
        if head:
            mode = normalize_tree_mode(head)
            if mode is None:
                raise PlanError("invalid_mode", value=head)
            args["mode"] = mode
        return sub, args

    if sub == "add":
        if namespace == "plan":
            args = fields_to_args(
                namespace,
                fields,
                {"title", "why", "what", "who", "when", "where", "how",
                 "parent_plan_id", "due", "priority", "tags", "note"},
            )
            if "title" not in args or not str(args["title"]).strip():
                # 标题缺省时由服务层使用默认标题，不要求用户补充
                if head:
                    args["title"] = head
        else:
            allowed = {"plan_id", "title", "what", "how", "who", "due", "note"}
            args = fields_to_args(namespace, fields, allowed)
            head_parts = head.split(None, 1)
            if head_parts:
                first = head_parts[0]
                rest_head = head_parts[1].strip() if len(head_parts) > 1 else ""
                if first.lower().startswith("pl_"):
                    args.setdefault("plan_id", first)
                    if rest_head and "title" not in args:
                        args["title"] = rest_head
                elif "title" not in args:
                    # 未给计划号时视为临时任务（服务层放入默认计划）
                    args["title"] = head.strip()
        return sub, args

    if sub == "list":
        allowed = (
            {"view", "tags", "page"} if namespace == "plan"
            else {"plan_id", "view", "page", "mode"}
        )
        args = fields_to_args(namespace, fields, allowed)
        if head:
            for token in head.split():
                if "=" in token:
                    key, value = token.split("=", 1)
                    canonical = normalize_field_key(key)
                    if canonical is None:
                        raise PlanError("unknown_field", field=key.strip())
                    args.update(
                        fields_to_args(namespace, [(canonical, value)], allowed)
                    )
                    continue
                if namespace == "task" and token.startswith("pl_"):
                    args["plan_id"] = token
                    continue
                if namespace == "task":
                    mode = normalize_tree_mode(token)
                    if mode is not None:
                        args["mode"] = mode
                        continue
                view = resolve_view(namespace, token)
                if view is None:
                    raise PlanError("invalid_view", value=token)
                args["view"] = view
        return sub, args

    if sub == "show":
        args = fields_to_args(namespace, fields, {"id"})
        args.setdefault("id", head.split(None, 1)[0] if head else "")
        _require(args, "id", namespace, sub)
        return sub, args

    if sub == "edit":
        allowed = (
            {"id", "title", "why", "what", "who", "when", "where", "how",
             "parent_plan_id", "note", "due", "priority", "tags"}
            if namespace == "plan"
            else {"id", "title", "what", "how", "who", "note", "due"}
        )
        args = fields_to_args(namespace, fields, allowed)
        args.setdefault("id", head.split(None, 1)[0] if head else "")
        _require(args, "id", namespace, sub)
        return sub, args

    if sub in ("pause", "resume", "done", "cancel", "reopen", "del"):
        args = fields_to_args(namespace, fields, {"id"})
        head_parts = head.split(None, 1)
        args.setdefault("id", head_parts[0] if head_parts else "")
        _require(args, "id", namespace, sub)
        if namespace == "task" and sub == "done":
            allowed_note = head_parts[1].strip() if len(head_parts) > 1 else ""
            if allowed_note and "note" not in args:
                args["note"] = allowed_note
        return sub, args

    if sub == "convert":
        args = fields_to_args(namespace, fields, {"id"})
        args.setdefault("id", head.split(None, 1)[0] if head else "")
        _require(args, "id", namespace, sub)
        return sub, args

    if sub == "start":
        args = fields_to_args(namespace, fields, {"id"})
        args.setdefault("id", head.split(None, 1)[0] if head else "")
        _require(args, "id", namespace, sub)
        return sub, args

    if sub == "block":
        args = fields_to_args(namespace, fields, {"id", "reason"})
        head_parts = head.split(None, 1)
        args.setdefault("id", head_parts[0] if head_parts else "")
        if len(head_parts) > 1 and "reason" not in args:
            args["reason"] = head_parts[1].strip()
        _require(args, "id", namespace, sub)
        return sub, args

    if sub == "unblock":
        args = fields_to_args(namespace, fields, {"id"})
        args.setdefault("id", head.split(None, 1)[0] if head else "")
        _require(args, "id", namespace, sub)
        return sub, args

    if sub == "remind":
        args = fields_to_args(
            namespace,
            fields,
            {"repeat", "until", "time", "title", "id", "plan_id", "recipients"},
        )
        if head:
            head_parts = head.split(None, 1)
            first = head_parts[0]
            rest = head_parts[1].strip() if len(head_parts) > 1 else ""
            if first.lower().startswith(("pl_", "tk_")):
                args.setdefault("id", first)
                if rest and "time" not in args:
                    args["time"] = rest
                elif rest and "title" not in args:
                    args["title"] = rest
            elif "time" in args:
                args.setdefault("title", head)
            else:
                args["time"] = head
        if not str(args.get("time") or "").strip():
            raise PlanError("usage", namespace=namespace, sub=sub)
        return sub, args

    if sub == "unremind":
        args = fields_to_args(namespace, fields, {"id", "reminder_id"})
        args.setdefault("id", head.split(None, 1)[0] if head else "")
        _require(args, "id", namespace, sub)
        return sub, args

    if sub == "export":
        return sub, {}

    if sub == "review":
        args = fields_to_args(namespace, fields, {"view"})
        if head:
            view = resolve_view(namespace, head)
            if view is None:
                raise PlanError("invalid_view", value=head)
            args["view"] = view
        return sub, args

    if sub == "lang":
        args = fields_to_args(namespace, fields, {"lang"})
        value = head or args.get("lang") or ""
        try:
            args["lang"] = normalize_lang(value)
        except ValueError:
            raise PlanError("invalid_lang", value=value)
        return sub, args

    raise PlanError("unknown_subcommand", token=first)
