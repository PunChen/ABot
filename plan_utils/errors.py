# -*- coding: utf-8 -*-
class PlanError(Exception):
    """计划管理业务错误：code + 参数，由服务层翻译为当前语言的用户提示。"""

    def __init__(self, code, **params):
        super().__init__(code)
        self.code = code
        self.params = params
