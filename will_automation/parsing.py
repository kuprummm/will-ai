from __future__ import annotations

from datetime import date
import json
import logging
import re
import unicodedata
from typing import Any

from will_automation.parsers import load_json_object

LOGGER = logging.getLogger(__name__)

SCAN_TASK_TOKEN = "<s_will_extract>"
NUMBER_TASK_TOKEN = "<s_number_extract>"
NAME_TASK_TOKEN = "<s_name_extract>"


def _strip_wrappers(text: str, task_token: str) -> str:
    return (
        str(text or "")
        .replace("</s>", "")
        .replace("<s>", "")
        .replace("<pad>", "")
        .replace(task_token, "")
        .strip()
    )


def _log_repairs(model_name: str, raw: str, repaired: str, fixes: tuple[str, ...]) -> None:
    if not fixes and raw == repaired:
        return
    LOGGER.warning(
        "%s-модель вернула повреждённый JSON; применён автофикс %s: %r -> %r",
        model_name,
        ", ".join(fixes) or "формата",
        raw,
        repaired,
    )


def _casefold_keys(value: dict[str, Any]) -> dict[str, Any]:
    return {str(key).strip().casefold(): item for key, item in value.items()}


def _string_value(value: Any) -> str:
    if value is None:
        return "None"
    return str(value).strip()


_SCAN_KEYS = {
    "birth_date": ("birth_date", "birthday", "birth_share"),
    "will_date": ("will_date", "will_share"),
}


def _partial_scan(raw: str) -> dict[str, str] | None:
    # The decoder sometimes closes the object immediately after the next key.
    # Only accept complete members from a syntactically valid object prefix.
    tail = re.fullmatch(r'(\{.*),\s*"([^"\\]+)"\s*:?\s*\}?', raw, re.DOTALL)
    if not tail:
        return None
    missing = tail[2].casefold()
    if not any(missing in keys for keys in _SCAN_KEYS.values()):
        return None
    try:
        prefix = _casefold_keys(json.loads(tail[1] + "}"))
    except ValueError:
        return None
    recovered = dict.fromkeys(_SCAN_KEYS, "")
    for field, keys in _SCAN_KEYS.items():
        if missing in keys:
            continue
        for key in keys:
            if key not in prefix:
                continue
            text = _string_value(prefix[key])
            if text == "None":
                recovered[field] = text
            elif re.fullmatch(r"[0-9]{2}\.[0-9]{2}\.[0-9]{4}", text):
                day, month, year = map(int, text.split("."))
                try:
                    date(year, month, day)
                except ValueError:
                    pass
                else:
                    recovered[field] = text
            break
    return recovered if any(recovered.values()) else None


def parse_scan_output(text: str) -> dict[str, str]:
    raw = _strip_wrappers(text, SCAN_TASK_TOKEN)
    result = load_json_object(
        raw,
        expected_keys=("birth_date", "birthday", "birth_share", "will_date", "will_share"),
    )
    if result is None:
        partial = _partial_scan(raw)
        if partial is not None:
            return partial
        raise ValueError("Модель дат вернула неполный ответ. Надёжно извлечь поля не удалось.")

    _log_repairs("Scan", result.candidate, result.repaired, result.fixes)
    value = _casefold_keys(result.value)
    return {
        "birth_date": _string_value(value.get("birth_date", value.get("birthday", value.get("birth_share", "")))),
        "will_date": _string_value(value.get("will_date", value.get("will_share", ""))),
    }


def normalize_number(value: Any) -> str:
    """
    Оставляет диапазон от первой до последней цифры включительно.

    Благодаря этому OCR-буквы и служебный текст в начале/конце удаляются,
    а буквы между цифрами сохраняются: ``ABC12А34XYZ`` -> ``12А34``.
    """
    text = unicodedata.normalize("NFC", _string_value(value))
    text = (
        text.replace("\u00a0", " ")
        .replace("–", "-")
        .replace("—", "-")
        .replace("‑", "-")
        .strip()
    )
    digit_positions = [index for index, char in enumerate(text) if char.isdigit()]
    if not digit_positions:
        return "None"
    return text[digit_positions[0] : digit_positions[-1] + 1].strip() or "None"


def _normalize_number_collection(value: Any) -> str:
    if isinstance(value, list):
        items = [normalize_number(item) for item in value]
        items = [item for item in items if item != "None"]
        return " | ".join(items) or "None"
    return normalize_number(value)


def parse_number_output(text: str) -> str:
    """Поддерживает plain-text формат v3 и старую JSON-обёртку."""
    raw = _strip_wrappers(text, NUMBER_TASK_TOKEN)
    if not raw:
        return "None"

    result = load_json_object(
        raw,
        expected_keys=(
            "registry_numbers",
            "registry_number",
            "registery_numbers",
            "registery_number",
        ),
    )
    if result is not None:
        _log_repairs("Number", result.candidate, result.repaired, result.fixes)
        value = _casefold_keys(result.value)
        for key in (
            "registry_numbers",
            "registry_number",
            "registery_numbers",
            "registery_number",
        ):
            if key in value:
                return _normalize_number_collection(value[key])
    return normalize_number(raw)


def normalize_name(value: Any) -> str:
    text = unicodedata.normalize("NFC", str(value or ""))
    text = (
        text.replace("\u00a0", " ")
        .replace("–", "-")
        .replace("—", "-")
        .replace("‑", "-")
        .replace("’", "'")
        .replace("‘", "'")
    )
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s*-\s*", "-", text)
    text = re.sub(r"\s*'\s*", "'", text)
    return text.strip(" \t\r\n,.;:")


def parse_name_output(clean_text: str, raw_text: str = "") -> str:
    prediction = normalize_name(clean_text)
    if not prediction and raw_text:
        prediction = normalize_name(_strip_wrappers(raw_text, NAME_TASK_TOKEN))
    if not prediction:
        raise ValueError("Name-модель не сгенерировала ФИО")
    return prediction
