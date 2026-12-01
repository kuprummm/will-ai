"""Парсеры и безопасные исправления вывода моделей."""

from .json_fixer import JsonObjectResult, load_json_object

__all__ = ["JsonObjectResult", "load_json_object"]
