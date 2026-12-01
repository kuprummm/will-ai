from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass
from typing import Any, Iterable


@dataclass(frozen=True)
class JsonObjectResult:
    """Результат разбора JSON с перечнем выполненных исправлений."""

    value: dict[str, Any]
    source: str
    candidate: str
    repaired: str
    fixes: tuple[str, ...] = ()

    @property
    def was_repaired(self) -> bool:
        return bool(self.fixes) or self.candidate != self.repaired


_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)
_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")


def load_json_object(
    text: str,
    *,
    expected_keys: Iterable[str] = (),
) -> JsonObjectResult | None:
    """Разбирает объект JSON и исправляет частые ошибки генеративной модели.

    Исправления намеренно консервативны: преобразования имён ключей
    применяются только к ключам из ``expected_keys``.
    """

    source = str(text or "").strip()
    if not source:
        return None

    unfenced = _FENCE_RE.sub("", source).strip()
    candidate = _extract_object(unfenced)
    if candidate is None:
        return None

    strict = _try_json_object(candidate)
    if strict is not None:
        return JsonObjectResult(strict, source, candidate, candidate)

    repaired = candidate
    fixes: list[str] = []

    normalized = _normalize_quotes(repaired)
    if normalized != repaired:
        repaired = normalized
        fixes.append("normalized_quotes")

    keys = tuple(dict.fromkeys(str(key).strip() for key in expected_keys if str(key).strip()))
    for key in keys:
        repaired, key_fixes = _repair_expected_key(repaired, key)
        fixes.extend(key_fixes)

    without_trailing_commas = _TRAILING_COMMA_RE.sub(r"\1", repaired)
    if without_trailing_commas != repaired:
        repaired = without_trailing_commas
        fixes.append("removed_trailing_comma")

    value = _try_json_object(repaired)
    if value is not None:
        return _result(value, source, candidate, repaired, fixes)

    # Поддержка Python-подобного вывода: одинарные кавычки, None/True/False.
    value = _try_python_object(repaired)
    if value is not None:
        fixes.append("python_literal")
        return _result(value, source, candidate, repaired, fixes)

    return None


def _result(
    value: dict[str, Any],
    source: str,
    candidate: str,
    repaired: str,
    fixes: list[str],
) -> JsonObjectResult:
    return JsonObjectResult(
        value=value,
        source=source,
        candidate=candidate,
        repaired=repaired,
        fixes=tuple(dict.fromkeys(fixes)),
    )


def _extract_object(text: str) -> str | None:
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return None
    return text[start : end + 1].strip()


def _try_json_object(candidate: str) -> dict[str, Any] | None:
    try:
        value = json.loads(candidate)
    except (json.JSONDecodeError, TypeError):
        return None
    return value if isinstance(value, dict) else None


def _try_python_object(candidate: str) -> dict[str, Any] | None:
    try:
        value = ast.literal_eval(candidate)
    except (SyntaxError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _normalize_quotes(text: str) -> str:
    return (
        text.replace("“", '"')
        .replace("”", '"')
        .replace("„", '"')
        .replace("«", '"')
        .replace("»", '"')
        .replace("‘", "'")
        .replace("’", "'")
    )


def _repair_expected_key(text: str, key: str) -> tuple[str, list[str]]:
    fixes: list[str] = []
    escaped = re.escape(key)

    # Пример модели: "will_date:"07.02.1996"
    # Ожидается:       "will_date":"07.02.1996"
    colon_inside_key = re.compile(
        rf"(?P<quote>[\"']){escaped}\s*:(?P=quote)",
        re.IGNORECASE,
    )
    updated, count = colon_inside_key.subn(f'"{key}":"', text)
    if count:
        text = updated
        fixes.append(f"colon_inside_key:{key}")

    # Пример: {will_date:"07.02.1996"}
    unquoted_key = re.compile(
        rf"(?P<prefix>[{{,]\s*){escaped}\s*:",
        re.IGNORECASE,
    )
    updated, count = unquoted_key.subn(lambda match: f'{match.group("prefix")}"{key}":', text)
    if count:
        text = updated
        fixes.append(f"quoted_key:{key}")

    # Пример: "will_date":07.02.1996" или "will_date":None"
    # Ограничиваем значения датой/пустым маркером, чтобы не менять произвольный текст.
    missing_value_quote = re.compile(
        rf'(?P<prefix>[\"\']{escaped}[\"\']\s*:\s*)'
        rf'(?P<value>None|null|NULL|\d{{1,2}}[.\-/]\d{{1,2}}[.\-/]\d{{2,4}})[\"\']',
        re.IGNORECASE,
    )
    updated, count = missing_value_quote.subn(
        lambda match: f'{match.group("prefix")}"{match.group("value")}"',
        text,
    )
    if count:
        text = updated
        fixes.append(f"opened_value_quote:{key}")

    return text, fixes
