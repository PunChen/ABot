# -*- coding: utf-8 -*-
"""计划管理：提醒调度器（扫描到期提醒并通过 AstrBot 主动推送）。"""
from __future__ import annotations

import asyncio
import calendar
from datetime import datetime, timedelta

import astrbot.api.message_components as Comp
from astrbot.api import logger

try:
    from astrbot.api.event import MessageChain
except ImportError:  # 兼容未从 api.event 导出 MessageChain 的版本
    from astrbot.core.message.message_event_result import MessageChain

from .parser import parse_stored_dt


class ReminderScheduler:
    def __init__(self, service, context=None, settings=None):
        self.service = service
        self.context = context
        self.settings = settings or service.settings
        self.tz = service.tz
        self._task = None

    # ---------- lifecycle ----------

    def start(self):
        if self._task is not None and not self._task.done():
            return
        self._task = asyncio.create_task(self._loop())

    async def stop(self):
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def _loop(self):
        try:
            # 启动时补建历史数据（升级前创建的到期计划/任务）的自动提醒
            try:
                await asyncio.to_thread(self.service.sync_all_due_reminders)
            except Exception as exc:
                logger.error(f"plan due reminder backfill failed: {exc}")
            while True:
                try:
                    await self.scan_once()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.error(f"plan reminder scan failed: {exc}")
                await asyncio.sleep(self.settings.reminder_scan_interval_s)
        except asyncio.CancelledError:
            raise

    # ---------- due handling ----------

    async def scan_once(self, now=None):
        if isinstance(now, datetime):
            now_dt = now if now.tzinfo else now.replace(tzinfo=self.tz)
        elif now is None:
            now_dt = datetime.now(self.tz)
        else:
            now_dt = datetime.fromtimestamp(float(now), self.tz)
        now_ts = now_dt.timestamp()
        store = self.service.store
        due = [
            rem for rem in store.all_reminders().values()
            if rem.get("state") == "scheduled"
            and float(rem.get("fire_at_ts") or 0) <= now_ts
        ]
        due.sort(key=lambda r: float(r.get("fire_at_ts") or 0))
        for rem in due:
            await self._handle_one(rem, now_dt, now_ts)
        return len(due)

    async def _handle_one(self, rem, now_dt, now_ts):
        store = self.service.store
        kind, target = self.service.reminder_targets(rem)
        reason = None
        if target is None:
            reason = "target missing"
        elif target.get("status") in ("done", "cancelled"):
            reason = "target closed"
        elif kind == "task":
            plan = store.get_plan(target.get("plan_id"))
            if plan is None or plan.get("status") in ("done", "cancelled"):
                reason = "parent plan closed"
        if reason:
            rem["state"] = "cancelled"
            store.save()
            return

        age = now_ts - float(rem.get("fire_at_ts") or 0)
        grace = self.settings.reminder_missed_grace_s
        repeat = rem.get("repeat", "none")
        if repeat == "none" and age > grace:
            rem["state"] = "missed"
            store.save()
            return
        if repeat != "none" and age > grace:
            nxt = self._next_occurrence(rem, now_dt)
            if nxt is None:
                rem["state"] = "fired" if rem.get("last_fired_at") else "cancelled"
            else:
                rem["fire_at"], rem["fire_at_ts"] = nxt
            store.save()
            return

        text = self.service.reminder_text(rem, target)
        sessions = rem.get("recipient_sessions") or [rem.get("session")]
        sessions = [s for s in sessions if s]
        try:
            if self.context is None:
                raise RuntimeError("no AstrBot context")
            if not sessions:
                raise RuntimeError("no recipient session")
            for session in sessions:
                sent = await self.context.send_message(
                    session, MessageChain([Comp.Plain(text)])
                )
                if sent is False:
                    raise RuntimeError(f"no platform found for session {session}")
        except Exception as exc:
            rem["attempts"] = int(rem.get("attempts") or 0) + 1
            if rem["attempts"] >= self.settings.reminder_max_attempts:
                rem["state"] = "missed"
            logger.warning(f"plan reminder send failed ({rem.get('id')}): {exc}")
            store.save()
            return

        rem["attempts"] = 0
        rem["last_fired_at"] = now_dt.isoformat()
        if repeat == "none":
            rem["state"] = "fired"
        else:
            nxt = self._next_occurrence(rem, now_dt)
            if nxt is None:
                rem["state"] = "fired"
            else:
                rem["fire_at"], rem["fire_at_ts"] = nxt
        rem["updated_at"] = now_dt.isoformat()
        store.save()

    # ---------- recurrence ----------

    def _next_occurrence(self, rem, after_dt):
        repeat = rem.get("repeat", "none")
        base = parse_stored_dt(rem.get("fire_at"), self.tz)
        if base is None:
            return None
        until = parse_stored_dt(rem.get("until"), self.tz) if rem.get("until") else None
        if repeat == "daily":
            nxt = base + timedelta(days=1)
        elif repeat == "weekly":
            nxt = base + timedelta(days=7)
        elif repeat == "monthly":
            nxt = _add_month(base)
        else:
            return None
        guard = 0
        while nxt <= after_dt and (until is None or nxt <= until):
            guard += 1
            if guard > 10000:
                break
            if repeat == "daily":
                nxt = nxt + timedelta(days=1)
            elif repeat == "weekly":
                nxt = nxt + timedelta(days=7)
            else:
                nxt = _add_month(nxt)
        if until is not None and nxt > until:
            return None
        if nxt <= after_dt:
            return None
        return nxt.isoformat(), nxt.timestamp()


def _add_month(dt):
    year, month = dt.year, dt.month
    if month == 12:
        year, month = year + 1, 1
    else:
        month += 1
    last_day = calendar.monthrange(year, month)[1]
    day = min(dt.day, last_day)
    return dt.replace(year=year, month=month, day=day)
