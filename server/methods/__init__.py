"""載入所有分析方法（import 時自動登錄）。"""
from . import descriptive, compare, categorical, regression, survival, diagnostic, power, cutpoint  # noqa: F401
from .registry import METHODS, public_specs  # noqa: F401
