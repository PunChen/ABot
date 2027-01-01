# -*- coding: utf-8 -*-
"""持久化数据目录与旧数据迁移测试。"""
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for path in (os.path.dirname(ROOT), HERE):
    if path not in sys.path:
        sys.path.insert(0, path)

from fake_astrbot import install_fake_astrbot  # noqa: E402

install_fake_astrbot()

from ABot.db_utils import database  # noqa: E402
from ABot.file_utils import data_paths  # noqa: E402
from ABot.plan_utils import store as plan_store  # noqa: E402


class DataPathsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="abot-data-")
        self.old_plan_file = plan_store.DEFAULT_FILE
        self.old_db_base = database.base_dir
        self.old_env = os.environ.pop(data_paths.ENV_DATA_DIR, None)
        self.persistent = os.path.join(self.tmp, "plugin_data", "ABot")
        self.legacy_plan = os.path.join(self.tmp, "legacy", "plans.json")
        self.legacy_db = os.path.join(self.tmp, "legacy_db")
        os.makedirs(os.path.dirname(self.legacy_plan), exist_ok=True)
        os.makedirs(self.legacy_db, exist_ok=True)
        self._write(self.legacy_plan, {"schema_version": 1, "plans": {"pl_000001": {}}})
        self._write(os.path.join(self.legacy_db, "data.json"), {"q": "a"})
        self._write(os.path.join(self.legacy_db, "record.json"), [{"text": "rec"}])

    def tearDown(self):
        plan_store.DEFAULT_FILE = self.old_plan_file
        database.base_dir = self.old_db_base
        if self.old_env is None:
            os.environ.pop(data_paths.ENV_DATA_DIR, None)
        else:
            os.environ[data_paths.ENV_DATA_DIR] = self.old_env
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def _write(path, data):
        with open(path, "w", encoding="utf-8") as fp:
            json.dump(data, fp, ensure_ascii=False)

    @staticmethod
    def _read(path):
        with open(path, "r", encoding="utf-8") as fp:
            return json.load(fp)

    def test_migrates_legacy_files_to_plugin_data(self):
        result = data_paths.configure_data_paths(
            plugin_data_dir=self.persistent,
            legacy_plan_file=self.legacy_plan,
            legacy_db_dir=self.legacy_db,
        )
        self.assertEqual(result, self.persistent)
        self.assertEqual(
            plan_store.DEFAULT_FILE, os.path.join(self.persistent, "plans.json")
        )
        self.assertEqual(database.base_dir, self.persistent)
        self.assertEqual(
            self._read(os.path.join(self.persistent, "plans.json")),
            {"schema_version": 1, "plans": {"pl_000001": {}}},
        )
        self.assertEqual(
            self._read(os.path.join(self.persistent, "data.json")), {"q": "a"}
        )
        self.assertEqual(
            self._read(os.path.join(self.persistent, "record.json")),
            [{"text": "rec"}],
        )

    def test_existing_plugin_data_is_not_overwritten(self):
        os.makedirs(self.persistent, exist_ok=True)
        target_plan = os.path.join(self.persistent, "plans.json")
        target_data = os.path.join(self.persistent, "data.json")
        self._write(target_plan, {"schema_version": 1, "plans": {"keep": {}}})
        self._write(target_data, {"keep": "knowledge"})
        data_paths.configure_data_paths(
            plugin_data_dir=self.persistent,
            legacy_plan_file=self.legacy_plan,
            legacy_db_dir=self.legacy_db,
        )
        self.assertEqual(
            self._read(target_plan),
            {"schema_version": 1, "plans": {"keep": {}}},
        )
        self.assertEqual(self._read(target_data), {"keep": "knowledge"})
        self.assertTrue(os.path.exists(os.path.join(self.persistent, "record.json")))

    def test_env_override_is_used(self):
        os.environ[data_paths.ENV_DATA_DIR] = self.persistent
        result = data_paths.configure_data_paths(
            legacy_plan_file=self.legacy_plan,
            legacy_db_dir=self.legacy_db,
        )
        self.assertEqual(result, self.persistent)
        self.assertEqual(
            plan_store.DEFAULT_FILE, os.path.join(self.persistent, "plans.json")
        )
        self.assertEqual(database.base_dir, self.persistent)

    def test_star_tools_data_dir_resolution(self):
        from astrbot.api import star as star_mod

        old_star_tools = getattr(star_mod, "StarTools", None)

        class FakeStarTools:
            @classmethod
            def get_data_dir(cls, plugin_name=None):
                assert plugin_name == "ABot"
                os.makedirs(self.persistent, exist_ok=True)
                return self.persistent

        star_mod.StarTools = FakeStarTools
        try:
            result = data_paths.configure_data_paths(
                legacy_plan_file=self.legacy_plan,
                legacy_db_dir=self.legacy_db,
            )
        finally:
            if old_star_tools is None:
                delattr(star_mod, "StarTools")
            else:
                star_mod.StarTools = old_star_tools
        self.assertEqual(result, self.persistent)
        self.assertEqual(
            plan_store.DEFAULT_FILE, os.path.join(self.persistent, "plans.json")
        )
        self.assertEqual(database.base_dir, self.persistent)

    def test_no_data_dir_keeps_legacy_paths(self):
        old_plan = plan_store.DEFAULT_FILE
        old_db = database.base_dir
        result = data_paths.configure_data_paths()
        self.assertIsNone(result)
        self.assertEqual(plan_store.DEFAULT_FILE, old_plan)
        self.assertEqual(database.base_dir, old_db)


if __name__ == "__main__":
    unittest.main(verbosity=2)
