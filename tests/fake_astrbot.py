# -*- coding: utf-8 -*-
"""最小 astrbot 桩: 让插件模块可以在没有真实 AstrBot 的环境下导入与测试。

只实现本插件用到的 API 形状:
- astrbot.api.logger
- astrbot.api.event.filter / AstrMessageEvent / EventMessageType
- astrbot.api.star.Context / Star / register
- astrbot.api.message_components.Plain / Record
"""
import sys
import types


def install_fake_astrbot():
    if "astrbot" in sys.modules:
        return

    class _Logger:
        def info(self, *args, **kwargs):
            pass

        def warning(self, *args, **kwargs):
            pass

        def warn(self, *args, **kwargs):
            pass

        def error(self, *args, **kwargs):
            pass

        def debug(self, *args, **kwargs):
            pass

    class _EventMessageType:
        ALL = "all"
        PRIVATE_MESSAGE = "private"
        GROUP_MESSAGE = "group"

    class _Filter:
        EventMessageType = _EventMessageType

        def command(self, name, **kwargs):
            def deco(fn):
                fn._abot_command = name
                return fn

            return deco

        def event_message_type(self, message_type):
            def deco(fn):
                return fn

            return deco

        def permission_type(self, permission_type):
            def deco(fn):
                return fn

            return deco

        def on_astrbot_loaded(self):
            def deco(fn):
                return fn

            return deco

        def on_llm_request(self):
            def deco(fn):
                return fn

            return deco

        def on_decorating_result(self):
            def deco(fn):
                return fn

            return deco

    astrbot = types.ModuleType("astrbot")
    api = types.ModuleType("astrbot.api")
    api.logger = _Logger()

    class AstrBotConfig(dict):
        pass

    api.AstrBotConfig = AstrBotConfig

    event_mod = types.ModuleType("astrbot.api.event")

    class AstrMessageEvent:
        pass

    class MessageChain:
        def __init__(self, chain=None):
            self.chain = list(chain or [])

    event_mod.filter = _Filter()
    event_mod.AstrMessageEvent = AstrMessageEvent
    event_mod.MessageChain = MessageChain
    event_mod.EventMessageType = _EventMessageType

    star_mod = types.ModuleType("astrbot.api.star")

    class Star:
        def __init__(self, context=None):
            self.context = context

    class Context:
        pass

    def register(name, desc, author):
        def deco(cls):
            return cls

        return deco

    star_mod.Star = Star
    star_mod.Context = Context
    star_mod.register = register

    comp_mod = types.ModuleType("astrbot.api.message_components")

    class _BaseComponent:
        pass

    class Plain(_BaseComponent):
        def __init__(self, text=""):
            self.text = text

    class Record(_BaseComponent):
        def __init__(self, file=None, url=None):
            self.file = file
            self.url = url

    class Image(_BaseComponent):
        def __init__(self, file=None, url=None):
            self.file = file
            self.url = url

    class Reply(_BaseComponent):
        def __init__(
            self,
            id=None,
            chain=None,
            sender_id=0,
            sender_nickname="",
            message_str="",
            time=0,
        ):
            self.id = id
            self.chain = chain or []
            self.sender_id = sender_id
            self.sender_nickname = sender_nickname
            self.message_str = message_str
            self.time = time

    comp_mod.Plain = Plain
    comp_mod.Record = Record
    comp_mod.Image = Image
    comp_mod.Reply = Reply

    astrbot.api = api
    api.event = event_mod
    api.star = star_mod
    api.message_components = comp_mod

    sys.modules["astrbot"] = astrbot
    sys.modules["astrbot.api"] = api
    sys.modules["astrbot.api.event"] = event_mod
    sys.modules["astrbot.api.star"] = star_mod
    sys.modules["astrbot.api.message_components"] = comp_mod
