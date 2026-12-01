from __future__ import annotations

import gc
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class GeneratedText:
    raw: str
    clean: str


class DonutRuntime:
    """Загрузка Donut-модели и пакетный inference для одного этапа."""

    def __init__(
        self,
        *,
        model_dir: Path,
        processor_dir: Path,
        task_token: str,
        max_length: int | None,
        device: str = "auto",
        precision: str = "fp16",
        num_beams: int = 1,
    ) -> None:
        self.model_dir = model_dir
        self.processor_dir = processor_dir
        self.task_token = task_token
        self.max_length = max_length
        self.requested_device = device
        self.requested_precision = precision
        self.num_beams = num_beams

        self._torch: Any = None
        self._processor: Any = None
        self._model: Any = None
        self._device: Any = None
        self._dtype: Any = None
        self._decoder_prompt: Any = None
        self._effective_max_length: int | None = None

    def __enter__(self) -> "DonutRuntime":
        self.load()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    @property
    def device_type(self) -> str:
        self.load()
        return str(getattr(self._device, "type", self._device))

    @property
    def effective_max_length(self) -> int:
        self.load()
        assert self._effective_max_length is not None
        return self._effective_max_length

    def load(self) -> None:
        if self._model is not None:
            return
        try:
            import torch
            from transformers import DonutProcessor, VisionEncoderDecoderModel
        except ImportError as exc:
            raise RuntimeError(
                "Не установлены torch/transformers. Выполните: pip install -r requirements.txt"
            ) from exc

        device = self._resolve_device(torch)
        dtype = self._resolve_dtype(torch, device)

        if getattr(device, "type", "") == "cuda":
            # Формы входа каждого этапа постоянны, поэтому cuDNN может подобрать
            # наиболее быстрые ядра один раз и повторно использовать их.
            torch.backends.cudnn.benchmark = True

        LOGGER.info("Загрузка processor: %s", self.processor_dir)
        processor = DonutProcessor.from_pretrained(
            str(self.processor_dir),
            local_files_only=True,
        )
        LOGGER.info("Загрузка модели: %s", self.model_dir)
        model = VisionEncoderDecoderModel.from_pretrained(
            str(self.model_dir),
            local_files_only=True,
            torch_dtype=dtype,
        )

        tokenizer = processor.tokenizer
        task_ids = tokenizer(
            self.task_token,
            add_special_tokens=False,
            return_tensors="pt",
        ).input_ids
        if task_ids.numel() == 0 or (
            tokenizer.unk_token_id is not None
            and all(int(value) == tokenizer.unk_token_id for value in task_ids[0].tolist())
        ):
            raise RuntimeError(
                f"Task token {self.task_token!r} отсутствует в tokenizer: {self.processor_dir}"
            )

        model.to(device)
        model.eval()
        effective_max_length = int(
            self.max_length
            or getattr(getattr(model, "generation_config", None), "max_length", 0)
            or 64
        )

        self._torch = torch
        self._processor = processor
        self._model = model
        self._device = device
        self._dtype = dtype
        self._decoder_prompt = task_ids.to(device)
        self._effective_max_length = effective_max_length

        size = getattr(processor.image_processor, "size", {})
        gpu_name = ""
        if getattr(device, "type", "") == "cuda":
            gpu_name = f", GPU: {torch.cuda.get_device_name(device)}"
        LOGGER.info(
            "Модель готова, устройство: %s, точность: %s%s, вход: %sx%s, max_length: %d",
            device,
            str(dtype).replace("torch.", ""),
            gpu_name,
            size.get("width", "?"),
            size.get("height", "?"),
            effective_max_length,
        )

    def generate(self, image: Any) -> GeneratedText:
        return self.generate_batch([image])[0]

    def generate_batch(self, images: Sequence[Any]) -> list[GeneratedText]:
        """Один model.generate для нескольких изображений."""
        if not images:
            return []
        self.load()
        torch = self._torch
        processor = self._processor
        model = self._model
        tokenizer = processor.tokenizer
        batch_size = len(images)

        preprocess_started = time.perf_counter()
        try:
            processor_inputs = processor(
                images=list(images),
                return_tensors="pt",
                legacy=False,
            )
        except (TypeError, ValueError):
            processor_inputs = processor(images=list(images), return_tensors="pt")
        preprocess_seconds = time.perf_counter() - preprocess_started

        is_cuda = getattr(self._device, "type", "") == "cuda"
        pixel_values = processor_inputs.pixel_values.to(
            device=self._device,
            dtype=self._dtype,
            non_blocking=is_cuda,
        )
        decoder_input_ids = self._decoder_prompt.expand(batch_size, -1).contiguous()

        kwargs: dict[str, Any] = {
            "pixel_values": pixel_values,
            "decoder_input_ids": decoder_input_ids,
            "max_length": self.effective_max_length,
            "num_beams": self.num_beams,
            "do_sample": False,
            "pad_token_id": tokenizer.pad_token_id,
            "eos_token_id": tokenizer.eos_token_id,
            "use_cache": True,
        }
        if self.num_beams > 1:
            kwargs["early_stopping"] = True
        if tokenizer.unk_token_id is not None:
            kwargs["bad_words_ids"] = [[tokenizer.unk_token_id]]

        generation_started = time.perf_counter()
        with torch.inference_mode():
            output_ids = model.generate(**kwargs)
        generation_seconds = time.perf_counter() - generation_started

        raw_values = processor.batch_decode(
            output_ids,
            skip_special_tokens=False,
            clean_up_tokenization_spaces=False,
        )
        clean_values = processor.batch_decode(
            output_ids,
            skip_special_tokens=True,
            clean_up_tokenization_spaces=False,
        )
        LOGGER.info(
            "Batch %d: processor %.2f с, generate %.2f с (%.2f с/файл)",
            batch_size,
            preprocess_seconds,
            generation_seconds,
            generation_seconds / batch_size,
        )
        return [
            GeneratedText(raw=raw, clean=clean)
            for raw, clean in zip(raw_values, clean_values, strict=True)
        ]

    def is_cuda_oom(self, exc: BaseException) -> bool:
        torch = self._torch
        return bool(
            torch is not None
            and isinstance(exc, RuntimeError)
            and "out of memory" in str(exc).casefold()
        )

    def clear_cuda_cache(self) -> None:
        torch = self._torch
        if torch is not None and torch.cuda.is_available():
            torch.cuda.empty_cache()

    def close(self) -> None:
        if self._model is None:
            return

        torch = self._torch
        model = self._model
        processor = self._processor
        decoder_prompt = self._decoder_prompt
        self._model = None
        self._processor = None
        self._device = None
        self._dtype = None
        self._torch = None
        self._decoder_prompt = None
        self._effective_max_length = None
        del model, processor, decoder_prompt
        gc.collect()
        if torch is not None and torch.cuda.is_available():
            torch.cuda.empty_cache()
        LOGGER.info("Модель выгружена из памяти")

    def _resolve_device(self, torch: Any) -> Any:
        requested = self.requested_device.strip().lower()
        if requested == "auto":
            return torch.device("cuda" if torch.cuda.is_available() else "cpu")
        if requested.startswith("cuda") and not torch.cuda.is_available():
            raise RuntimeError(
                "Запрошена CUDA, но torch.cuda.is_available() == False. "
                "Проверьте CUDA-сборку PyTorch и драйвер NVIDIA."
            )
        try:
            return torch.device(requested)
        except (TypeError, RuntimeError) as exc:
            raise RuntimeError(f"Некорректное устройство: {self.requested_device}") from exc

    def _resolve_dtype(self, torch: Any, device: Any) -> Any:
        requested = self.requested_precision.strip().lower()
        if requested not in {"fp16", "fp32"}:
            raise RuntimeError(
                f"Некорректная точность: {self.requested_precision}. Допустимо: fp16, fp32"
            )
        if requested == "fp32":
            return torch.float32
        if getattr(device, "type", "") != "cuda":
            LOGGER.warning(
                "FP16 запрошен, но CUDA недоступна. Выполнение продолжится на %s в FP32; "
                "это основная причина медленной обработки. Для строгой проверки запускайте "
                "с --device cuda.",
                device,
            )
            return torch.float32
        return torch.float16
