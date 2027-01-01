# -*- coding: utf-8 -*-
"""插件持久化数据路径与旧数据迁移。

默认使用 AstrBot 的持久化目录 ``data/plugin_data/ABot``（重新安装/升级插件时
默认保留），不再把用户数据放在插件代码目录内。首次运行会把旧版本留在插件目录
中的计划/知识库文件复制过去；目标已存在时不覆盖。

- 计划/任务/提醒：plans.json
- 知识词条：data.json
- 语录记录：record.json

可用环境变量 ``ABOT_DATA_DIR`` 覆盖数据目录；无法解析 AstrBot 数据目录时
（如本地 CLI 调试）保持原有相对路径，不改变行为。
"""
import os
import shutil

from astrbot.api import logger

PLUGIN_NAME = "ABot"
ENV_DATA_DIR = "ABOT_DATA_DIR"
_ACTIVE_DATA_DIR = None


def get_active_data_dir():
    """返回已配置的持久化数据目录（未配置时为 None）。"""
    return _ACTIVE_DATA_DIR


def _resolve_plugin_data_dir():
    override = os.environ.get(ENV_DATA_DIR)
    if override:
        return os.path.abspath(os.path.expanduser(override))
    try:
        from astrbot.api.star import StarTools

        return str(StarTools.get_data_dir(PLUGIN_NAME))
    except Exception:
        pass
    try:
        from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path

        path = os.path.join(get_astrbot_plugin_data_path(), PLUGIN_NAME)
        os.makedirs(path, exist_ok=True)
        return path
    except Exception:
        return ""


def _copy_missing(src, dst):
    if not os.path.isfile(src) or os.path.exists(dst):
        return False
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)
    return True


def configure_data_paths(plugin_data_dir=None, legacy_plan_file=None, legacy_db_dir=None):
    """解析持久化目录、迁移旧文件并切换 PlanStore / 知识库路径。

    返回实际使用的数据目录；无法解析（CLI/测试环境）时返回 None，不修改原路径。
    """
    data_dir = plugin_data_dir or _resolve_plugin_data_dir()
    if not data_dir:
        return None
    data_dir = os.path.abspath(data_dir)
    global _ACTIVE_DATA_DIR
    try:
        from ..plan_utils import store as plan_store
        from ..db_utils import database

        legacy_plan = legacy_plan_file or plan_store.LEGACY_DEFAULT_FILE
        legacy_db = legacy_db_dir or database.LEGACY_BASE_DIR
        os.makedirs(data_dir, exist_ok=True)
        migrated = []
        if _copy_missing(legacy_plan, os.path.join(data_dir, "plans.json")):
            migrated.append("plans.json")
        for name in ("data.json", "record.json"):
            if _copy_missing(os.path.join(legacy_db, name), os.path.join(data_dir, name)):
                migrated.append(name)
        plan_store.DEFAULT_FILE = os.path.join(data_dir, "plans.json")
        database.base_dir = data_dir
        _ACTIVE_DATA_DIR = data_dir
    except Exception as exc:
        logger.error(f"configure plugin data paths failed: {exc}")
        return None
    if migrated:
        logger.info(
            f"migrated legacy ABot data files to {data_dir}: {', '.join(migrated)}"
        )
    return data_dir
