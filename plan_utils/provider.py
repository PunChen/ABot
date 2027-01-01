# -*- coding: utf-8 -*-
"""AstrBot Provider 适配：供计划系统的自然语言路由调用已配置的对话模型。"""
from __future__ import annotations

import inspect

from astrbot.api import logger


class AstrBotProvider:
    """兼容不同 AstrBot 版本的 Provider 调用。

    优先用计划配置里的 provider_id；为空时使用当前会话的对话 provider。
    """

    def __init__(self, context, settings):
        self.context = context
        self.settings = settings

    @staticmethod
    def _extract_text(resp):
        if resp is None:
            return None
        text = getattr(resp, "completion_text", None)
        if text is None and isinstance(resp, dict):
            text = resp.get("completion_text") or resp.get("text")
        if text is None:
            text = str(resp)
        text = str(text).strip()
        return text or None

    async def _resolve_provider_id(self, umo):
        provider_id = (self.settings.llm_provider_id or "").strip()
        if provider_id:
            return provider_id
        ctx = self.context
        getter = getattr(ctx, "get_current_chat_provider_id", None)
        if callable(getter):
            try:
                result = getter(umo=umo)
            except TypeError:
                result = getter(umo)
            except Exception as exc:
                logger.warning(f"plan router: get_current_chat_provider_id failed: {exc}")
                return ""
            if inspect.isawaitable(result):
                result = await result
            return str(result or "")
        return ""

    async def generate(self, system_prompt, prompt, umo=None):
        ctx = self.context
        if ctx is None:
            return None
        provider_id = await self._resolve_provider_id(umo)
        # 新版 AstrBot: Context.llm_generate(chat_provider_id=..., prompt=..., system_prompt=...)
        llm_generate = getattr(ctx, "llm_generate", None)
        if callable(llm_generate) and provider_id:
            resp = await llm_generate(
                chat_provider_id=provider_id,
                prompt=prompt,
                system_prompt=system_prompt,
            )
            return self._extract_text(resp)
        # 旧版/备用: 通过 Provider 实例调用 text_chat
        provider = None
        try:
            if provider_id and hasattr(ctx, "get_provider_by_id"):
                provider = ctx.get_provider_by_id(provider_id)
            if provider is None and hasattr(ctx, "get_using_provider"):
                provider = ctx.get_using_provider(umo)
        except Exception as exc:
            logger.warning(f"plan router: resolve provider failed: {exc}")
            return None
        if provider is None:
            return None
        try:
            resp = await provider.text_chat(
                prompt=prompt,
                system_prompt=system_prompt,
                contexts=[],
            )
        except TypeError:
            resp = await provider.text_chat(prompt=prompt, system_prompt=system_prompt)
        return self._extract_text(resp)
