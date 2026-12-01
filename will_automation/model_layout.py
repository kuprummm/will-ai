from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


PROCESSOR_FILENAMES = (
    "tokenizer.json",
    "tokenizer_config.json",
    "sentencepiece.bpe.model",
    "spiece.model",
)


@dataclass(frozen=True)
class ModelLayout:
    """Фактические пути к весам и processor каждого экстрактора."""

    scan_model: Path
    scan_processor: Path
    number_model: Path
    number_processor: Path
    name_model: Path
    name_processor: Path
    modern_number: Path | None = None

    @classmethod
    def from_models_dir(
        cls,
        models_dir: Path,
        *,
        name_checkpoint: str | None = None,
        scan_model: str | None = None,
        scan_processor: str | None = None,
        number_model: str | None = None,
        number_processor: str | None = None,
        name_model: str | None = None,
        name_processor: str | None = None,
    ) -> "ModelLayout":
        root = models_dir.expanduser().resolve()

        if (root / "number_general").is_dir() or (root / "number_modern").is_dir():
            date = _resolve_override(scan_model, root / "date")
            number = _resolve_override(number_model, root / "number_general")
            name = _resolve_override(name_model, root / "name" / (name_checkpoint or ""))
            modern = root / "number_modern"
            return cls(date, _resolve_override(scan_processor, date),
                       number, _resolve_override(number_processor, number),
                       name, _resolve_override(name_processor, name), modern if modern.is_dir() else None)

        scan_v7 = root / "will_scan_extractor_v7"
        scan_default = scan_v7 if scan_v7.exists() else root / "will_scan_extractor_v6"
        scan_model_path = _resolve_override(scan_model, scan_default)
        number_v4 = root / "will_number_extractor_plain_v4"
        number_default = number_v4 if number_v4.exists() else root / "will_number_extractor_plain_v3"
        number_model_path = _resolve_override(number_model, number_default)
        name_v7 = root / "will_name_extractor_v7"
        name_root = root / "will_name_extractor_v6"
        name_default = (
            name_v7
            if name_checkpoint is None and name_v7.exists()
            else name_root / (name_checkpoint or "checkpoint-8702")
        )
        name_model_path = _resolve_override(name_model, name_default)
        if name_model_path == name_v7.resolve():
            name_candidates = (name_model_path, name_model_path / "processor")
            name_fallback = name_model_path
        else:
            name_candidates = (
                name_model_path,
                name_root / "processor",
                name_root,
                name_model_path.parent / "processor",
                name_model_path.parent,
            )
            name_fallback = name_root / "processor"

        return cls(
            scan_model=scan_model_path,
            scan_processor=_select_processor(
                explicit=scan_processor,
                candidates=(scan_model_path, scan_model_path / "processor"),
                fallback=scan_model_path,
            ),
            number_model=number_model_path,
            number_processor=_select_processor(
                explicit=number_processor,
                candidates=(number_model_path, number_model_path / "processor"),
                fallback=number_model_path,
            ),
            name_model=name_model_path,
            name_processor=_select_processor(
                explicit=name_processor,
                candidates=name_candidates,
                fallback=name_fallback,
            ),
        )

    def validate(self) -> list[str]:
        errors: list[str] = []
        _validate_model_dir(self.scan_model, "Модель дат", errors)
        _validate_processor_dir(
            self.scan_processor,
            "Processor модели дат",
            errors,
        )
        _validate_model_dir(
            self.number_model,
            "Модель номера",
            errors,
        )
        _validate_processor_dir(
            self.number_processor,
            "Processor модели номера",
            errors,
        )
        _validate_model_dir(
            self.name_model,
            "Модель ФИО",
            errors,
        )
        _validate_processor_dir(
            self.name_processor,
            "Processor модели ФИО",
            errors,
        )
        if self.modern_number is not None:
            _validate_model_dir(self.modern_number, "Модель современных номеров", errors)
            _validate_processor_dir(self.modern_number, "Processor современных номеров", errors)
        return errors

    def describe(self) -> list[tuple[str, Path]]:
        paths = [
            ("Scan weights", self.scan_model),
            ("Scan processor", self.scan_processor),
            ("Number weights", self.number_model),
            ("Number processor", self.number_processor),
            ("Name weights", self.name_model),
            ("Name processor", self.name_processor),
        ]
        if self.modern_number is not None:
            paths.append(("Modern number model and processor", self.modern_number))
        return paths


def has_processor_files(path: Path) -> bool:
    if not path.is_dir() or not (path / "preprocessor_config.json").is_file():
        return False
    return any((path / filename).is_file() for filename in PROCESSOR_FILENAMES)


def _select_processor(
    *,
    explicit: str | None,
    candidates: tuple[Path, ...],
    fallback: Path,
) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()

    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.expanduser().resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if has_processor_files(resolved):
            return resolved
    return fallback.expanduser().resolve()


def _resolve_override(value: str | None, default: Path) -> Path:
    return Path(value).expanduser().resolve() if value else default.resolve()


def _has_weights(path: Path) -> bool:
    direct = (path / "model.safetensors").is_file() or (path / "pytorch_model.bin").is_file()
    sharded = any(path.glob("model-*.safetensors")) or any(path.glob("pytorch_model-*.bin"))
    return direct or sharded


def _validate_model_dir(path: Path, label: str, errors: list[str]) -> None:
    if not path.is_dir():
        errors.append(f"{label}: папка не найдена: {path}")
        return
    if not (path / "config.json").is_file():
        errors.append(f"{label}: отсутствует config.json: {path}")
    if not _has_weights(path):
        errors.append(f"{label}: не найдены model.safetensors/pytorch_model.bin: {path}")


def _validate_processor_dir(path: Path, label: str, errors: list[str]) -> None:
    if not path.is_dir():
        errors.append(
            f"{label}: папка не найдена: {path}. "
            "Распакуйте проект с объединением папок models или задайте отдельный путь ключом."
        )
        return
    if not has_processor_files(path):
        errors.append(
            f"{label}: нужны preprocessor_config.json и tokenizer.json/"
            f"tokenizer_config.json: {path}"
        )
