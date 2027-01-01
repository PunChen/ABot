# -*- coding: utf-8 -*-
"""计划管理：JSON 存储（plans.json）与并发/容错。"""
from __future__ import annotations

import json
import os
import re
import threading
import time

from astrbot.api import logger

from ..file_utils import FileUtils
from .constants import SCHEMA_VERSION
from .errors import PlanError

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LEGACY_DEFAULT_FILE = os.path.join(BASE_DIR, "data", "plans.json")
DEFAULT_FILE = LEGACY_DEFAULT_FILE


class PlanStore:
    """plans.json 读写。惰性加载；所有读写经 RLock；原子写。"""

    def __init__(self, file_path=None):
        self.file_path = file_path or DEFAULT_FILE
        self.lock = threading.RLock()
        self._loaded = False
        self._data = None
        self.read_only = False

    # ---------- load / save ----------

    def _empty_data(self):
        return {
            "schema_version": SCHEMA_VERSION,
            "meta": {"next_id": 1},
            "plans": {},
            "tasks": {},
            "reminders": {},
            "prefs": {},
        }

    @staticmethod
    def _normalize(data):
        if not isinstance(data, dict):
            return None
        base = {
            "schema_version": SCHEMA_VERSION,
            "meta": {"next_id": 1},
            "plans": {},
            "tasks": {},
            "reminders": {},
            "prefs": {},
        }
        for key in ("plans", "tasks", "reminders", "prefs"):
            value = data.get(key)
            if isinstance(value, dict):
                base[key] = value
        meta = data.get("meta")
        if isinstance(meta, dict):
            base["meta"]["next_id"] = meta.get("next_id", 1)
        version = data.get("schema_version", SCHEMA_VERSION)
        base["schema_version"] = version if isinstance(version, int) else SCHEMA_VERSION
        return base

    def _ensure_loaded(self):
        if self._loaded:
            return
        with self.lock:
            if self._loaded:
                return
            data = None
            if os.path.exists(self.file_path):
                try:
                    with open(self.file_path, "r", encoding="utf-8") as fp:
                        text = fp.read().strip()
                    data = json.loads(text) if text else None
                except Exception as exc:
                    backup = f"{self.file_path}.corrupt.{int(time.time())}"
                    try:
                        os.replace(self.file_path, backup)
                        logger.error(
                            f"plans.json corrupted, backup to {backup}: {exc}"
                        )
                    except OSError as rename_exc:
                        logger.error(
                            f"plans.json corrupted and backup failed: {rename_exc}"
                        )
                    data = None
            if data is None:
                data = self._empty_data()
            else:
                data = self._normalize(data)
                if data is None:
                    data = self._empty_data()
            version = data["schema_version"]
            if version > SCHEMA_VERSION:
                self.read_only = True
                logger.warning(
                    f"plans.json schema_version {version} > supported {SCHEMA_VERSION}; read-only"
                )
            else:
                data["schema_version"] = SCHEMA_VERSION
            # sync next_id with existing IDs
            max_num = 0
            for name in ("plans", "tasks", "reminders"):
                for key in data[name].keys():
                    match = re.search(r"(\d+)$", str(key))
                    if match:
                        max_num = max(max_num, int(match.group(1)))
            try:
                next_id = int(data["meta"].get("next_id", 1))
            except (TypeError, ValueError):
                next_id = 1
            data["meta"]["next_id"] = max(next_id, max_num + 1, 1)
            self._data = data
            self._loaded = True

    def load(self):
        self._ensure_loaded()

    def ensure_writable(self):
        self._ensure_loaded()
        if self.read_only:
            raise PlanError("storage_read_only")

    def save(self):
        with self.lock:
            self._ensure_loaded()
            if self.read_only:
                raise PlanError("storage_read_only")
            directory = os.path.dirname(self.file_path)
            if directory:
                os.makedirs(directory, exist_ok=True)
            ok = FileUtils.write_json(self.file_path, self._data)
            if not ok:
                raise PlanError("storage_write_failed")

    # ---------- accessors ----------

    @property
    def data(self):
        self._ensure_loaded()
        return self._data

    def next_id(self, prefix):
        self._ensure_loaded()
        n = int(self._data["meta"].get("next_id", 1))
        self._data["meta"]["next_id"] = n + 1
        return f"{prefix}{n:06d}"

    def get_plan(self, plan_id):
        self._ensure_loaded()
        return self._data["plans"].get(plan_id)

    def get_task(self, task_id):
        self._ensure_loaded()
        return self._data["tasks"].get(task_id)

    def get_reminder(self, reminder_id):
        self._ensure_loaded()
        return self._data["reminders"].get(reminder_id)

    def all_plans(self):
        self._ensure_loaded()
        return self._data["plans"]

    def all_tasks(self):
        self._ensure_loaded()
        return self._data["tasks"]

    def all_reminders(self):
        self._ensure_loaded()
        return self._data["reminders"]

    def put_plan(self, plan):
        self._ensure_loaded()
        self._data["plans"][plan["id"]] = plan

    def put_task(self, task):
        self._ensure_loaded()
        self._data["tasks"][task["id"]] = task

    def put_reminder(self, reminder):
        self._ensure_loaded()
        self._data["reminders"][reminder["id"]] = reminder

    def delete_plan(self, plan_id):
        self._ensure_loaded()
        return self._data["plans"].pop(plan_id, None) is not None

    def delete_task(self, task_id):
        self._ensure_loaded()
        return self._data["tasks"].pop(task_id, None) is not None

    def delete_reminder(self, reminder_id):
        self._ensure_loaded()
        return self._data["reminders"].pop(reminder_id, None) is not None

    def get_pref(self, owner_id):
        self._ensure_loaded()
        pref = self._data["prefs"].get(owner_id)
        if not isinstance(pref, dict):
            pref = {}
            self._data["prefs"][owner_id] = pref
        return pref

    def set_pref(self, owner_id, key, value):
        pref = self.get_pref(owner_id)
        pref[key] = value
