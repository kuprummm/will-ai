from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Generic, Sequence, TypeVar

from will_automation.imaging import prepare_name_image, prepare_number_image, prepare_scan_image
from will_automation.parsing import (
    NAME_TASK_TOKEN,
    NUMBER_TASK_TOKEN,
    SCAN_TASK_TOKEN,
    parse_name_output,
    parse_number_output,
    parse_scan_output,
)

from .runtime import DonutRuntime, GeneratedText

T = TypeVar("T")


class _BaseExtractor(Generic[T]):
    def __init__(self, runtime: DonutRuntime) -> None:
        self.runtime = runtime

    def __enter__(self) -> "_BaseExtractor[T]":
        self.runtime.load()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.runtime.close()

    def parse_generated(self, generated: GeneratedText) -> T:
        raise NotImplementedError

    def predict_images(self, images: Sequence[Any]) -> list[T | Exception]:
        generated_values = self.runtime.generate_batch(images)
        results: list[T | Exception] = []
        for generated in generated_values:
            try:
                results.append(self.parse_generated(generated))
            except Exception as exc:  # Ошибка ответа относится только к одному PDF.
                results.append(exc)
        return results

    def predict_image(self, image: Any) -> T:
        generated = self.runtime.generate(image)
        return self.parse_generated(generated)


class ScanExtractor(_BaseExtractor[dict[str, str]]):
    def __init__(
        self,
        model_dir: Path,
        processor_dir: Path,
        *,
        device: str,
        precision: str,
        dpi: int,
        page_fraction: float,
    ) -> None:
        super().__init__(
            DonutRuntime(
                model_dir=model_dir,
                processor_dir=processor_dir,
                task_token=SCAN_TASK_TOKEN,
                # Значение из generation_config scan v6.
                max_length=256,
                device=device,
                precision=precision,
            )
        )
        self.dpi = dpi
        self.page_fraction = page_fraction

    def prepare(self, pdf_path: Path) -> Any:
        return prepare_scan_image(pdf_path, dpi=self.dpi, page_fraction=self.page_fraction)

    def parse_generated(self, generated: GeneratedText) -> dict[str, str]:
        return parse_scan_output(generated.raw)

    def predict(self, pdf_path: Path) -> dict[str, str]:
        return self.predict_image(self.prepare(pdf_path))


class NumberExtractor(_BaseExtractor[str]):
    def __init__(
        self,
        model_dir: Path,
        processor_dir: Path,
        *,
        device: str,
        precision: str,
        dpi: int,
        start_fraction: float,
    ) -> None:
        super().__init__(
            DonutRuntime(
                model_dir=model_dir,
                processor_dir=processor_dir,
                task_token=NUMBER_TASK_TOKEN,
                # Значение из generation_config number plain v3.
                max_length=128,
                device=device,
                precision=precision,
            )
        )
        self.dpi = dpi
        self.start_fraction = start_fraction

    def prepare(self, pdf_path: Path) -> Any:
        return prepare_number_image(pdf_path, dpi=self.dpi, start_fraction=self.start_fraction)

    def parse_generated(self, generated: GeneratedText) -> str:
        return parse_number_output(generated.raw)

    def predict(self, pdf_path: Path) -> str:
        return self.predict_image(self.prepare(pdf_path))


class NameExtractor(_BaseExtractor[str]):
    def __init__(
        self,
        model_dir: Path,
        processor_dir: Path,
        *,
        device: str,
        precision: str,
        dpi: int,
        page_fraction: float,
    ) -> None:
        super().__init__(
            DonutRuntime(
                model_dir=model_dir,
                processor_dir=processor_dir,
                task_token=NAME_TASK_TOKEN,
                # В checkpoint-8702 generation_config содержит max_length=43.
                # Ранее ядро жёстко ставило 64 и могло делать лишние шаги.
                max_length=43,
                device=device,
                precision=precision,
            )
        )
        self.dpi = dpi
        self.page_fraction = page_fraction

    def prepare(self, pdf_path: Path) -> Any:
        return prepare_name_image(pdf_path, dpi=self.dpi, page_fraction=self.page_fraction)

    def parse_generated(self, generated: GeneratedText) -> str:
        return parse_name_output(generated.clean, generated.raw)

    def predict(self, pdf_path: Path) -> str:
        return self.predict_image(self.prepare(pdf_path))
