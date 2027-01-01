# -*- coding: utf-8 -*-
"""ABot 插件入口。

- `abot` 命令: 单一入口, 子命令在 process_event 内统一分发
- 语音消息监听: Record/silk -> wav -> ASR -> 按当前模式处理
所有阻塞操作(db/tts/asr/crawl)经 asyncio.to_thread 下放线程池, 不卡事件循环。
"""
import asyncio
import re

import astrbot.api.message_components as Comp
from .bot_utils.bot import Bot
from .command_utils.Command import Command
from .file_utils.data_paths import configure_data_paths
from .lang_utils import language
from .plan_utils.constants import PlanSettings
from .plan_utils.scheduler import ReminderScheduler
from astrbot.api import logger
from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star

try:
    from astrbot.api import AstrBotConfig
except ImportError:  # 兼容没有导出 AstrBotConfig 的旧环境
    AstrBotConfig = object

bot = None
plugin_config = None
plugin_context = None
_scheduler = None
# 每个会话（session + owner）最近几轮对话，供自然语言路由理解“这个/刚才”等指代
_dialog_history = {}
MAX_HISTORY_ENTRIES = 8

# 语音回复朗读上限(字符), 防止整段列表/帮助被朗读导致长时间阻塞
TTS_MAX_CHARS = 200

HELP_TEXT = """abot commands:
  abot <text>                  talk to abot (depends on mode)
  abot switch <0-3>            switch mode: 0=init 1=talk 2=record 3=learn
  abot records [clear]         show / clear records
  abot summary [keep]          import records into knowledge
  abot forget <question>       remove a learned entry
  abot crawl <url>             learn terms from a webpage
  abot lang <chinese|english>  language for voice
  abot voice <on|off>          reply with voice
  abot voice <private|group>   voice input scope
  abot plan <sub>              plan management (see 'abot plan help')
  abot task <sub>              task management (see 'abot task help')
  abot stop                    stop abot and save
  abot help                    show this help
learn mode: 'abot <question> => <answer>' or 'abot <url>'"""


def _ensure_bot():
    global bot
    if bot is None:
        configure_data_paths()
        settings = PlanSettings.from_config(plugin_config)
        bot = Bot(settings=settings, context=plugin_context)
        bot.set_running(True)
    return bot


_DELETE_SHORTCUT_RE = re.compile(
    r"^\s*(?:请|帮我|请帮我)?\s*(?:彻底)?(?:删除|删掉|移除|delete|remove)\s*"
    r"(?:计划|任务|plan|task)?\s*(pl_\d+|tk_\d+)\s*(?:吧|。|！|!)?\s*$",
    re.I,
)
_REMINDER_SHORTCUT_RE = re.compile(
    r"^\s*(?:请|帮我|请帮我)?\s*(?:彻底)?(?:删除|删掉|移除|取消|delete|remove|cancel)\s*"
    r"(?:提醒|reminder)\s*(pl_\d+|tk_\d+)\s*(?:吧|。|！|!)?\s*$",
    re.I,
)
_CONVERT_SHORTCUT_RE = re.compile(
    r"^\s*(?:请|帮我|请帮我)?\s*(?:(?:把|将)\s*)?(?:任务\s*)?(tk_\d+)\s*"
    r"(?:转换成|转换为|转成|转为|转作|升级为|变成|转)\s*(?:子)?计划\s*"
    r"(?:吧|。|！|!)?\s*$",
    re.I,
)
_CONVERT_EN_SHORTCUT_RE = re.compile(
    r"^\s*(?:please\s+)?(?:convert|turn)\s+(?:task\s+)?(tk_\d+)\s+"
    r"(?:in)?to\s+(?:a\s+)?(?:sub)?plan\s*$",
    re.I,
)
_CONVERT_PLAN_TO_TASK_RE = re.compile(
    r"^\s*(?:请|帮我|请帮我)?\s*(?:(?:把|将)\s*)?(?:计划\s*)?(pl_\d+)\s*"
    r"(?:转换成|转换为|转成|转为|转作|升级为|变成|转)\s*任务\s*"
    r"(?:吧|。|！|!)?\s*$",
    re.I,
)
_CONVERT_PLAN_TO_TASK_EN_RE = re.compile(
    r"^\s*(?:please\s+)?(?:convert|turn)\s+(?:plan\s+)?(pl_\d+)\s+"
    r"(?:in)?to\s+(?:a\s+)?task\s*$",
    re.I,
)


def _normalize_task_convert_shortcut(text):
    """把“tk_000018 转换成计划”归一化为 task convert。"""
    raw = str(text or "").strip()
    match = _CONVERT_SHORTCUT_RE.fullmatch(raw) or _CONVERT_EN_SHORTCUT_RE.fullmatch(raw)
    if not match:
        return raw
    target_id = match.group(1)
    if re.search(r"[\u4e00-\u9fff]", raw):
        return f"任务 转换 {target_id}"
    return f"task convert {target_id}"


def _normalize_plan_to_task_shortcut(text):
    """把“pl_000009 转换成任务”归一化为 plan convert。"""
    raw = str(text or "").strip()
    match = (
        _CONVERT_PLAN_TO_TASK_RE.fullmatch(raw)
        or _CONVERT_PLAN_TO_TASK_EN_RE.fullmatch(raw)
    )
    if not match:
        return raw
    target_id = match.group(1)
    if re.search(r"[\u4e00-\u9fff]", raw):
        return f"计划 转换 {target_id}"
    return f"plan convert {target_id}"


def _normalize_shortcuts(text):
    raw = _normalize_delete_shortcut((text or "").strip())
    raw = _normalize_task_convert_shortcut(raw)
    return _normalize_plan_to_task_shortcut(raw)


def _normalize_delete_shortcut(text):
    """把“删除 pl_000005 / 彻底删除 tk_... / 取消提醒 tk_...”归一化为显式命令。"""
    raw = str(text or "").strip()
    reminder_match = _REMINDER_SHORTCUT_RE.fullmatch(raw)
    if reminder_match:
        target_id = reminder_match.group(1)
        namespace = "plan" if target_id.startswith("pl_") else "task"
        if re.search(r"[\u4e00-\u9fff]", raw):
            label = "计划" if namespace == "plan" else "任务"
            return f"{label} 取消提醒 {target_id}"
        return f"{namespace} unremind {target_id}"
    match = _DELETE_SHORTCUT_RE.fullmatch(raw)
    if not match:
        return raw
    target_id = match.group(1)
    namespace = "plan" if target_id.startswith("pl_") else "task"
    if re.search(r"[\u4e00-\u9fff]", raw):
        label = "计划" if namespace == "plan" else "任务"
        return f"{label} 删除 {target_id}"
    return f"{namespace} del {target_id}"


def process_event(text, ctx=None):
    """同步命令分发与对话入口(插件线程池与 CLI 共用)。"""
    ctx = ctx or {}
    text = _normalize_shortcuts((text or "").strip())
    if not text:
        return HELP_TEXT
    _ensure_bot()
    cmd, args = Command.match(text)
    # 停止状态下仅保留 help/stop/switch(用于重启)
    if cmd == Command.HELP:
        return HELP_TEXT
    if cmd == Command.STOP:
        if bot.is_running():
            bot.set_running(False)
            return "bot stopped, data saved. send 'abot switch <mode>' to restart"
        return "bot is already stopped"
    if cmd == Command.SWITCH:
        value = args.split()[0] if args else ""
        if not value.lstrip("-").isdigit():
            return "usage: switch <0-3>  (0=init 1=talk 2=record 3=learn)"
        return bot.switch_status(int(value))
    if not bot.is_running():
        return "bot is stopped. send 'abot switch <1-3>' to restart"
    if cmd == Command.RECORDS:
        if args.strip() == "clear":
            return bot.clear_records()
        return bot.on_records()
    if cmd == Command.SUMMARY:
        return bot.summarize_records(keep=args.strip() == "keep")
    if cmd == Command.FORGET:
        if not args.strip():
            return "usage: forget <question>"
        return bot.forget(args.strip())
    if cmd == Command.LANG:
        return bot.set_language(args)
    if cmd == Command.VOICE:
        value = args.strip().lower()
        if value in ("private", "group", "私聊", "群聊"):
            return bot.set_voice_scope(value)
        return bot.set_voice_reply(value)
    if cmd == Command.CRAWL:
        return bot.learn_url(args.strip())
    if cmd == Command.PLAN:
        return bot.on_plan(args, ctx)
    if cmd == Command.TASK:
        return bot.on_task(args, ctx)
    # 普通文本: 按当前模式处理
    return bot.on_text(text)


async def handle_message(text, ctx=None):
    """异步入口：关键字命令走同步分发；否则 TALK 模式下尝试 LLM 自然语言路由。"""
    caller_ctx = ctx if isinstance(ctx, dict) else None
    ctx = dict(ctx or {})
    text = (text or "").strip()
    history_text = text
    text = _normalize_shortcuts(text)
    if not text:
        return HELP_TEXT
    history_key = _history_key(ctx)
    if history_key:
        ctx.setdefault("history", _get_history(history_key))
    current = _ensure_bot()
    cmd, _args = Command.match(text)
    reply = None
    if cmd is None:
        try:
            routed = await current.route_natural_language(text, ctx)
        except Exception as exc:
            logger.warning(f"natural language routing failed: {exc}")
            routed = None
        if routed is not None:
            reply = routed
    if reply is None:
        reply = await asyncio.to_thread(process_event, text, ctx)
    if history_key and reply:
        _remember_exchange(history_key, history_text, reply)
    if caller_ctx is not None:
        for key in (
            "_plan_tree_image",
            "_task_list_image",
            "_reminder_list_image",
        ):
            if key in ctx:
                caller_ctx[key] = ctx[key]
    return reply


def _history_key(ctx):
    session = str((ctx or {}).get("session") or "")
    if not session:
        return ""
    owner = str((ctx or {}).get("owner_id") or "")
    return f"{session}::{owner}"


def _get_history(key):
    return list(_dialog_history.get(key, []))


def _remember_exchange(key, user_text, reply):
    if not key or not reply:
        return
    entries = _dialog_history.setdefault(key, [])
    entries.append({"role": "user", "text": str(user_text)})
    entries.append({"role": "assistant", "text": str(reply)})
    del entries[:-MAX_HISTORY_ENTRIES]


# ---------- 语音消息辅助 ----------

def _is_private_chat(event):
    try:
        return bool(event.is_private_chat())
    except Exception:
        return True


def _message_chains(event):
    """给出消息链候选: AstrBot 消息链 -> get_messages() 兼容接口。"""
    chains = []
    try:
        chain = getattr(event.message_obj, "message", None)
        if chain:
            chains.append(list(chain))
    except Exception:
        pass
    try:
        getter = getattr(event, "get_messages", None)
        if callable(getter):
            chain = getter()
            if chain:
                chains.append(list(chain))
    except Exception:
        pass
    return chains


def _extract_voice_source(event):
    """从消息链/原始 OneBot 事件中提取语音来源(本地路径或 URL)。

    AstrBot 开启 provider STT 时会把 Record 段替换成 Plain,
    所以要同时检查原始 OneBot 事件兜底, 并兼容 get_messages() 形态。
    """
    # 1) 消息链(STT 未替换时 Record 仍在)
    for chain in _message_chains(event):
        for seg in chain:
            if isinstance(seg, Comp.Record):
                src = getattr(seg, "url", None) or getattr(seg, "file", None)
                if src:
                    return str(src)
    # 2) 原始 OneBot 事件兜底
    try:
        raw = getattr(event.message_obj, "raw_message", None)
        segments = (
            raw.get("message") if isinstance(raw, dict)
            else getattr(raw, "message", None)
        )
        if isinstance(segments, list):
            for seg in segments:
                if isinstance(seg, dict) and seg.get("type") == "record":
                    data = seg.get("data") or {}
                    src = data.get("url") or data.get("file")
                    if src:
                        return str(src)
    except Exception:
        pass
    return None


def _extract_reply_context(event):
    """提取引用回复的消息内容，供自然语言路由理解“这个/刚才”的指代。"""
    reply_cls = getattr(Comp, "Reply", None)
    if reply_cls is None:
        return {}
    try:
        for seg in (event.message_obj.message or []):
            if isinstance(seg, reply_cls):
                return {
                    "quoted_text": str(getattr(seg, "message_str", "") or ""),
                    "quoted_sender_name": str(getattr(seg, "sender_nickname", "") or ""),
                    "quoted_sender_id": str(getattr(seg, "sender_id", "") or ""),
                }
    except Exception:
        pass
    return {}


def _event_ctx(event):
    ctx = {
        "owner_id": str(event.get_sender_id()),
        "session": event.unified_msg_origin,
        "is_private": _is_private_chat(event),
        "group_id": str(event.get_group_id() or ""),
        "enforce_whitelist": True,
    }
    try:
        ctx.update(_extract_reply_context(event))
    except Exception:
        pass
    return ctx


class ABot(Star):
    def __init__(self, context: Context, config: AstrBotConfig = None):
        configure_data_paths()
        super().__init__(context)
        global plugin_config, plugin_context
        plugin_config = config
        plugin_context = context
        self._scheduler = None

    def _ensure_scheduler(self):
        global _scheduler
        if _scheduler is not None:
            return
        if self.context is None:
            return
        current = _ensure_bot()
        _scheduler = ReminderScheduler(
            current.plan_service, self.context, current.plan_settings
        )
        _scheduler.start()
        self._scheduler = _scheduler

    @filter.on_astrbot_loaded()
    async def on_astrbot_loaded(self):
        """AstrBot 加载完成后启动提醒调度器。"""
        try:
            self._ensure_scheduler()
        except Exception as exc:
            logger.error(f"start plan scheduler failed: {exc}")

    @filter.command("abot")
    async def abot(self, event: AstrMessageEvent):
        """abot 命令: 对话/学习/记录/计划管理, 详见 'abot help'"""
        message_str = event.message_str.removeprefix("abot").strip()
        ctx = _event_ctx(event)
        try:
            self._ensure_scheduler()
        except Exception as exc:
            logger.warning(f"ensure plan scheduler failed: {exc}")
        message_ret = await handle_message(message_str, ctx)
        if message_ret is None:
            return
        result = await self._build_result_for(event, message_ret, ctx)
        yield result

    @filter.event_message_type(filter.EventMessageType.ALL)
    async def on_voice_message(self, event: AstrMessageEvent):
        """语音消息 -> ASR -> 按当前模式处理(语音输入闭环)。"""
        try:
            if bot is None or not bot.is_running():
                return
            if getattr(bot, "voice_scope_private", True) and not _is_private_chat(event):
                return
            try:
                self._ensure_scheduler()
            except Exception:
                pass
            source = _extract_voice_source(event)
            if not source:
                return  # 非语音消息, 交给命令处理器
            ctx = _event_ctx(event)
            # AstrBot STT 已转写时直接用转写文本
            text = (event.message_str or "").strip()
            if text:
                # 语音里带了唤醒词就去掉, 避免和命令处理器双重响应
                text = text.removeprefix("abot").strip() or text
            else:
                wav = await asyncio.to_thread(language.prepare_wav, source)
                if wav:
                    text = await asyncio.to_thread(
                        language.audio2text, wav, bot.language
                    )
                else:
                    logger.warning(f"voice prepare failed: {source}")
            if not text:
                result = event.plain_result("sorry, i can not understand the audio")
                event.stop_event()
                yield result
                return
            logger.info(f"voice recognized: {text}")
            message_ret = await handle_message(text, ctx)
            if message_ret is None:
                return
            result = await self._build_result_for(event, message_ret, ctx)
            event.stop_event()  # 已处理, 阻止其他插件/LLM 重复响应
            yield result
        except Exception as e:
            logger.error(f"handle voice failed: {e}")

    async def _image_result_path(self, message_ret, ctx):
        if bot is None:
            return None
        settings = getattr(bot, "plan_settings", None)
        if settings is None or not getattr(settings, "image_render", False):
            return None
        ctx = ctx or {}
        text = str(message_ret or "").strip()
        service = bot.plan_service
        owner = str(ctx.get("owner_id", "local"))
        lang = service.resolve_lang(ctx, text)

        kind = None
        if ctx.get("_plan_tree_image") and (
            text.startswith("计划树（") or text.startswith("Plan tree (")
        ):
            kind = "plan_tree"
        elif ctx.get("_task_list_image") and (
            text.startswith("任务（") or text.startswith("Tasks (")
        ):
            kind = "task_list"
        elif ctx.get("_reminder_list_image") and (
            text.startswith("提醒（") or text.startswith("Reminders (")
        ):
            kind = "reminder_list"
        if kind is None:
            return None
        try:
            from .plan_utils.image_render import (
                render_plan_tree_image,
                render_reminder_list_image,
                render_task_list_image,
            )

            if kind == "plan_tree":
                return await asyncio.to_thread(
                    render_plan_tree_image, service, owner, lang, service.now()
                )
            if kind == "task_list":
                payload = ctx.get("_task_list_image")
                args = payload.get("args") if isinstance(payload, dict) else {}
                return await asyncio.to_thread(
                    render_task_list_image,
                    service,
                    owner,
                    lang,
                    args or {},
                    service.now(),
                )
            return await asyncio.to_thread(
                render_reminder_list_image, service, owner, lang, service.now()
            )
        except Exception as exc:
            logger.warning(f"render plan image failed ({kind}): {exc}")
            return None

    async def _build_result_for(self, event, message_ret, ctx):
        image_path = await self._image_result_path(message_ret, ctx)
        if image_path:
            return event.image_result(image_path)
        return await self._build_result(event, message_ret)

    async def _build_result(self, event, message_ret):
        """语音回复开关开启且 TTS 成功 -> 语音消息, 否则纯文本。"""
        if bot is not None and bot.voice_reply:
            speak = str(message_ret)
            if len(speak) > TTS_MAX_CHARS:
                # 超长内容(如 records 列表/帮助)只朗读开头, 避免长时间阻塞
                logger.info(
                    f"tts truncated: {len(speak)} -> {TTS_MAX_CHARS} chars"
                )
                speak = speak[:TTS_MAX_CHARS]
            path = await asyncio.to_thread(
                language.text2audio, speak, bot.language
            )
            if path:
                return event.chain_result([Comp.Record(file=path, url=path)])
            logger.warning("tts failed, fallback to plain text")
        return event.plain_result(message_ret)

    async def terminate(self):
        """插件被卸载/停用时调用: 停止调度器并保存。"""
        global bot, _scheduler
        if _scheduler is not None:
            try:
                await _scheduler.stop()
            except Exception as exc:
                logger.warning(f"stop plan scheduler failed: {exc}")
            _scheduler = None
        if bot is not None:
            bot.set_running(False)
            bot = None
        self._scheduler = None
        logger.info("abot plugin stopped")


if __name__ == "__main__":
    # 本地 CLI 调试: 在本目录的父目录下执行 `python -m ABot.main`
    print("abot (cli). type 'help' for commands, ctrl+c to exit.")
    while True:
        try:
            text = input("abot> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nbye")
            break
        ret = process_event(text)
        if ret:
            print(ret)
