from enum import Enum

# 命令关键字别名（中文关键字）：在 Command.match 中归一化
_COMMAND_ALIASES = {
    "计划": "plan",
    "任务": "task",
}


class Command(Enum):
    SWITCH = "switch"
    RECORDS = "records"
    STOP = "stop"
    HELP = "help"
    FORGET = "forget"
    SUMMARY = "summary"
    LANG = "lang"
    VOICE = "voice"
    CRAWL = "crawl"
    PLAN = "plan"
    TASK = "task"

    @staticmethod
    def values():
        return [c.value for c in Command]

    @staticmethod
    def match(text):
        """文本首词命中某命令时返回 (Command, 余下参数)，否则返回 (None, text)"""
        if not text:
            return None, text
        parts = text.split(None, 1)
        first = parts[0]
        rest = parts[1] if len(parts) > 1 else ""
        target = _COMMAND_ALIASES.get(first, first.lower())
        for cmd in Command:
            if cmd.value == target:
                return cmd, rest
        return None, text
