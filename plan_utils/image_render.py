# -*- coding: utf-8 -*-
"""计划树图片卡片（Pillow 本地渲染）。

不依赖 AstrBot T2I 服务或网络；渲染失败时由调用方回退为纯文本。
"""
from __future__ import annotations

import glob
import os
import re
import sys
import tempfile
import time
import uuid
from functools import lru_cache

from .parser import format_dt

TEXT = "#0F172A"
MUTED = "#64748B"
BG = "#F3F5F9"
CARD = "#FFFFFF"
BORDER = "#E2E8F0"
ACCENT = "#2563EB"

STATUS_LABELS = {
    "active": ("进行中", "Active"),
    "paused": ("已暂停", "Paused"),
    "todo": ("待办", "To-do"),
    "in_progress": ("进行中", "In progress"),
    "blocked": ("阻塞", "Blocked"),
    "done": ("已完成", "Done"),
    "cancelled": ("已取消", "Cancelled"),
}
STATUS_COLORS = {
    "active": "#2563EB",
    "paused": "#D97706",
    "todo": "#64748B",
    "in_progress": "#0284C7",
    "blocked": "#DC2626",
    "done": "#16A34A",
    "cancelled": "#94A3B8",
}

HEADER_H = 80
TASK_H = 32
CHILD_GAP = 14
ROOT_GAP = 18
CARD_TOP_PAD = 26
WIDTH = 1000

_TEXT_REPLACEMENTS = {
    "➕": "+",
    "✚": "+",
    "＋": "+",
    "✅": "✓",
    "❌": "×",
}


def _display_text(text):
    text = str(text or "")
    for old, new in _TEXT_REPLACEMENTS.items():
        text = text.replace(old, new)
    return text.replace("\ufe0e", "").replace("\ufe0f", "")


def _get_pillow():
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception as exc:  # pragma: no cover - 依赖缺失时走文本回退
        raise RuntimeError("Pillow is not available") from exc
    return Image, ImageDraw, ImageFont


def _font_candidates(bold):
    paths = []

    def add(path):
        if path and path not in paths:
            paths.append(path)

    try:
        from astrbot.core.utils.astrbot_path import get_astrbot_data_path

        add(os.path.join(get_astrbot_data_path(), "font.ttf"))
    except Exception:
        pass
    if sys.platform.startswith("win"):
        windir = os.environ.get("WINDIR", r"C:\Windows")
        names = (
            ["msyhbd.ttc", "msyh.ttc", "simhei.ttf"]
            if bold
            else ["msyh.ttc", "msyhbd.ttc", "simhei.ttf"]
        )
        for name in names:
            add(os.path.join(windir, "Fonts", name))
    elif sys.platform == "darwin":
        for path in (
            "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/STHeiti Light.ttc",
        ):
            add(path)
    else:
        for path in (
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ):
            add(path)
    for name in ("msyh.ttc", "NotoSansCJK-Regular.ttc", "DejaVuSans.ttf", "Arial.ttf"):
        add(name)
    return paths


@lru_cache(maxsize=32)
def _load_font(size, bold=False):
    _Image, _ImageDraw, ImageFont = _get_pillow()
    for candidate in _font_candidates(bold):
        try:
            return ImageFont.truetype(candidate, size=size)
        except Exception:
            continue
    raise RuntimeError("no usable CJK font found")


def _labels(lang):
    zh = lang == "zh"
    return {
        "title": "计划树" if zh else "Plan tree",
        "plans": "个计划" if zh else "plans",
        "tasks": "个任务" if zh else "tasks",
        "due": "截止" if zh else "due",
        "tags": "标签" if zh else "tags",
        "none": "（无）" if zh else "(none)",
    }


def _status_label(status, lang):
    zh, en = STATUS_LABELS.get(status, (status, status))
    return zh if lang == "zh" else en


def _status_color(status):
    return STATUS_COLORS.get(status, "#64748B")


def _fit_text(draw, text, font, max_width):
    text = " ".join(_display_text(text).split())
    if max_width <= 0:
        return ""
    if draw.textlength(text, font=font) <= max_width:
        return text
    ellipsis = "…"
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if draw.textlength(text[:mid] + ellipsis, font=font) <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo] + ellipsis) if lo else ellipsis


def _count_nodes(nodes):
    plans = tasks = 0
    for node in nodes:
        plans += 1
        tasks += len(node["tasks"])
        child_plans, child_tasks = _count_nodes(node["children"])
        plans += child_plans
        tasks += child_tasks
    return plans, tasks


def _card_height(node):
    return HEADER_H + len(node["tasks"]) * TASK_H + 8


def _tree_height(node):
    height = _card_height(node)
    for child in node["children"]:
        height += CHILD_GAP + _tree_height(child)
    return height


def _default_cache_dir():
    active = None
    try:
        from ..file_utils.data_paths import get_active_data_dir

        active = get_active_data_dir()
    except Exception:
        active = None
    cache_dir = (
        os.path.join(active, "cache")
        if active
        else os.path.join(tempfile.gettempdir(), "abot_plan_cards")
    )
    os.makedirs(cache_dir, exist_ok=True)
    return cache_dir


def _cleanup_cache(cache_dir, keep=40):
    try:
        files = [
            (os.path.getmtime(path), path)
            for path in glob.glob(os.path.join(cache_dir, "plan_tree_*.png"))
        ]
        files.sort(reverse=True)
        for _mtime, path in files[keep:]:
            try:
                os.remove(path)
            except OSError:
                pass
    except Exception:
        pass


def _draw_checkbox(draw, x, y, status):
    size = 16
    box = [x, y, x + size, y + size]
    if status == "done":
        draw.rounded_rectangle(box, radius=4, fill=STATUS_COLORS["done"])
        draw.line(
            [(x + 4, y + 8), (x + 7, y + 11), (x + 12, y + 5)],
            fill="#FFFFFF",
            width=2,
        )
    elif status == "cancelled":
        draw.rounded_rectangle(box, radius=4, outline="#94A3B8", width=1)
        draw.line([(x + 4, y + 4), (x + 12, y + 12)], fill="#94A3B8", width=1)
        draw.line([(x + 12, y + 4), (x + 4, y + 12)], fill="#94A3B8", width=1)
    elif status == "blocked":
        draw.rounded_rectangle(box, radius=4, outline=STATUS_COLORS["blocked"], width=2)
        draw.line([(x + 8, y + 4), (x + 8, y + 9)], fill=STATUS_COLORS["blocked"], width=2)
        draw.ellipse(
            [x + 7, y + 11, x + 9, y + 13],
            fill=STATUS_COLORS["blocked"],
        )
    elif status == "in_progress":
        draw.rounded_rectangle(
            box, radius=4, fill="#DBEAFE", outline=STATUS_COLORS["in_progress"], width=2
        )
        draw.ellipse([x + 5, y + 5, x + 11, y + 11], fill=STATUS_COLORS["in_progress"])
    else:
        draw.rounded_rectangle(box, radius=4, outline="#94A3B8", width=1)


def _draw_task_row(draw, service, task, card_x, card_y, card_w, lang, labels, index):
    row_y = card_y + HEADER_H + index * TASK_H
    status = task.get("status", "todo")
    title_font = _load_font(15, False)
    meta_font = _load_font(11, False)
    row_x = card_x + 22
    _draw_checkbox(draw, row_x, row_y + 8, status)
    title_x = row_x + 26
    right = str(task.get("id") or "")
    due = format_dt(task.get("due_at"), service.tz) if task.get("due_at") else ""
    if due:
        right += " · " + due
    right_text = _fit_text(draw, right, meta_font, 210)
    right_w = draw.textlength(right_text, font=meta_font)
    max_title_w = (card_x + card_w - 16) - title_x - right_w - 12
    title = _fit_text(draw, task.get("title", ""), title_font, max_title_w)
    color = "#94A3B8" if status in ("done", "cancelled") else TEXT
    draw.text((title_x, row_y + 5), title, font=title_font, fill=color)
    if title and status in ("done", "cancelled"):
        width = draw.textlength(title, font=title_font)
        draw.line(
            [(title_x, row_y + 17), (title_x + width, row_y + 17)],
            fill="#94A3B8",
            width=1,
        )
    draw.text(
        (card_x + card_w - 16 - right_w, row_y + 8),
        right_text,
        font=meta_font,
        fill=MUTED,
    )


def _draw_plan_card(draw, service, node, card_x, card_y, card_w, lang, labels):
    plan = node["plan"]
    status = plan.get("status", "active")
    color = _status_color(status)
    draw.rounded_rectangle(
        [card_x, card_y, card_x + card_w, card_y + _card_height(node)],
        radius=14,
        fill=CARD,
        outline=BORDER,
        width=1,
    )
    draw.rounded_rectangle(
        [card_x, card_y + 14, card_x + 6, card_y + _card_height(node) - 14],
        radius=3,
        fill=color,
    )
    title_font = _load_font(19, True)
    meta_font = _load_font(12, False)
    small_font = _load_font(11, False)
    chip_font = _load_font(11, True)

    status_text = _status_label(status, lang)
    chip_w = int(draw.textlength(status_text, font=chip_font)) + 18
    chip_h = 22
    chip_x = card_x + card_w - 16 - chip_w
    chip_y = card_y + 10
    draw.rounded_rectangle(
        [chip_x, chip_y, chip_x + chip_w, chip_y + chip_h],
        radius=11,
        fill=color,
    )
    chip_tw = draw.textlength(status_text, font=chip_font)
    draw.text(
        (chip_x + (chip_w - chip_tw) / 2, chip_y + 4),
        status_text,
        font=chip_font,
        fill="#FFFFFF",
    )

    title_x = card_x + 20
    title_max = chip_x - title_x - 12
    title = _fit_text(draw, plan.get("title", ""), title_font, title_max)
    draw.text((title_x, card_y + 9), title, font=title_font, fill=TEXT)

    meta_parts = [str(plan.get("id") or ""), f"P{plan.get('priority', 3)}"]
    due = format_dt(plan.get("due_at"), service.tz) if plan.get("due_at") else ""
    if due:
        meta_parts.append(f"{labels['due']} {due}")
    tags = plan.get("tags") or []
    if tags:
        meta_parts.append(f"{labels['tags']} {','.join(str(t) for t in tags)}")
    meta = " · ".join(part for part in meta_parts if part)

    progress = service._plan_progress(plan.get("id"))
    progress_ratio = None
    progress_text = ""
    if progress and "/" in progress:
        try:
            done_s, total_s = progress.split("/", 1)
            done, total = int(done_s), int(total_s)
            if total > 0:
                progress_ratio = max(0.0, min(1.0, done / total))
                progress_text = f"{done}/{total}"
        except ValueError:
            progress_ratio = None

    meta_x = card_x + 20
    if progress_ratio is not None:
        bar_w, bar_h = 118, 8
        bar_x = card_x + card_w - 16 - bar_w
        bar_y = card_y + 58
        max_meta_w = bar_x - meta_x - 12
        draw.text((bar_x, card_y + 38), progress_text, font=small_font, fill=MUTED)
        draw.rounded_rectangle(
            [bar_x, bar_y, bar_x + bar_w, bar_y + bar_h],
            radius=4,
            fill="#E2E8F0",
        )
        fill_w = int(bar_w * progress_ratio)
        if fill_w:
            draw.rounded_rectangle(
                [bar_x, bar_y, bar_x + fill_w, bar_y + bar_h],
                radius=4,
                fill=color,
            )
    else:
        max_meta_w = card_x + card_w - 16 - meta_x
    meta_text = _fit_text(draw, meta, meta_font, max_meta_w)
    draw.text((meta_x, card_y + 40), meta_text, font=meta_font, fill=MUTED)

    for index, task in enumerate(node["tasks"]):
        _draw_task_row(draw, service, task, card_x, card_y, card_w, lang, labels, index)


def _draw_node(draw, service, node, depth, y, lang, labels):
    card_x = 32 + depth * 24
    card_w = WIDTH - 64 - depth * 24
    card_y = y
    _draw_plan_card(draw, service, node, card_x, card_y, card_w, lang, labels)
    y = card_y + _card_height(node)
    for child in node["children"]:
        y += CHILD_GAP
        y = _draw_node(draw, service, child, depth + 1, y, lang, labels)
    return y


def render_plan_tree_image(service, owner, lang="zh", now=None, output_dir=None):
    """将当前 owner 的计划树渲染为 PNG，返回文件路径。失败会抛异常。"""
    if lang not in ("zh", "en"):
        lang = "zh"
    Image, ImageDraw, _ImageFont = _get_pillow()
    nodes = service._plan_tree_structure(owner)
    labels = _labels(lang)
    plans_count, tasks_count = _count_nodes(nodes)

    board_y = 104
    if nodes:
        body_h = sum(_tree_height(node) + ROOT_GAP for node in nodes)
        height = board_y + body_h + 24
    else:
        height = 240
    if height > 12000:
        raise RuntimeError(f"plan tree too large to render ({height}px)")

    canvas = Image.new("RGB", (WIDTH, height), BG)
    draw = ImageDraw.Draw(canvas)

    title_font = _load_font(28, True)
    count_font = _load_font(13, False)
    draw.rounded_rectangle([32, 26, 38, 58], radius=3, fill=ACCENT)
    draw.text((50, 22), labels["title"], font=title_font, fill=TEXT)
    count_text = (
        f"{plans_count} {labels['plans']} · {tasks_count} {labels['tasks']}"
    )
    count_w = draw.textlength(count_text, font=count_font)
    draw.text(
        (WIDTH - 32 - count_w, 34),
        count_text,
        font=count_font,
        fill=MUTED,
    )

    if not nodes:
        draw.text(
            (32, board_y + 20),
            labels["none"],
            font=_load_font(16, False),
            fill=MUTED,
        )
    else:
        y = board_y
        for node in nodes:
            y = _draw_node(draw, service, node, 0, y, lang, labels)
            y += ROOT_GAP

    cache_dir = output_dir or _default_cache_dir()
    os.makedirs(cache_dir, exist_ok=True)
    safe_owner = re.sub(r"[^A-Za-z0-9_-]", "_", str(owner or "user")) or "user"
    filename = (
        f"plan_tree_{safe_owner}_{int(time.time() * 1000)}_"
        f"{uuid.uuid4().hex[:6]}.png"
    )
    path = os.path.join(cache_dir, filename)
    canvas.save(path, "PNG")
    _cleanup_cache(cache_dir)
    return path
