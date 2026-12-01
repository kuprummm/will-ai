from __future__ import annotations

from pathlib import Path
from typing import Any


def _validate_fraction(value: float, option: str) -> float:
    if not 0.0 < value <= 1.0:
        raise ValueError(f"{option} должен быть в диапазоне (0, 1], получено: {value}")
    return value


def _validate_dpi(dpi: int) -> None:
    if dpi < 50:
        raise ValueError("--image-dpi должен быть не меньше 50")


def _pdf_dependencies() -> tuple[Any, Any]:
    try:
        import fitz
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError(
            "Для обработки PDF установите зависимости: pip install -r requirements.txt"
        ) from exc
    return fitz, Image


def _render_page(
    document: Any,
    page_index: int,
    dpi: int,
    image_module: Any,
    fitz_module: Any,
) -> Any:
    if document.page_count <= page_index:
        raise IndexError(f"В PDF нет страницы {page_index + 1}")
    page = document.load_page(page_index)
    zoom = dpi / 72.0
    pixmap = page.get_pixmap(matrix=fitz_module.Matrix(zoom, zoom), alpha=False)
    return image_module.frombytes("RGB", [pixmap.width, pixmap.height], pixmap.samples)


def _render_pdf_page(path: Path, page_index: int, dpi: int) -> Any:
    _validate_dpi(dpi)
    fitz, Image = _pdf_dependencies()
    document = fitz.open(path)
    try:
        return _render_page(document, page_index, dpi, Image, fitz)
    finally:
        document.close()


def _page_count(path: Path) -> int:
    fitz, _ = _pdf_dependencies()
    document = fitz.open(path)
    try:
        return document.page_count
    finally:
        document.close()


def _crop_top(image: Any, fraction: float) -> Any:
    fraction = _validate_fraction(fraction, "page_fraction")
    height = max(1, round(image.height * fraction))
    return image.crop((0, 0, image.width, height)).convert("RGB")


def prepare_scan_image(path: Path, *, dpi: int = 200, page_fraction: float = 0.4) -> Any:
    """Верхние 40% первой страницы — согласно schema.json scan-модели."""
    return _crop_top(_render_pdf_page(path, 0, dpi), page_fraction)


def prepare_name_image(path: Path, *, dpi: int = 200, page_fraction: float = 0.4) -> Any:
    """Верхняя часть первой страницы; доля вынесена в CLI и легко меняется."""
    return _crop_top(_render_pdf_page(path, 0, dpi), page_fraction)


def _resize_to_width(image: Any, width: int) -> Any:
    if image.width == width:
        return image
    from PIL import Image

    ratio = width / image.width
    height = max(1, round(image.height * ratio))
    return image.resize((width, height), Image.Resampling.LANCZOS)


def _stack_vertical(images: list[Any]) -> Any:
    from PIL import Image

    target_width = max(image.width for image in images)
    normalized = [_resize_to_width(image, target_width) for image in images]
    canvas = Image.new("RGB", (target_width, sum(image.height for image in normalized)), "white")
    y = 0
    for image in normalized:
        canvas.paste(image, (0, y))
        y += image.height
    return canvas


def prepare_number_image(
    path: Path,
    *,
    dpi: int = 200,
    start_fraction: float = 0.55,
) -> Any:
    """
    Сначала проверяет число страниц. Для одностраничного PDF возвращает только
    нижнюю часть первой страницы без лишней сборки холста. Если вторая страница
    есть, добавляет её полностью снизу.
    """
    start_fraction = _validate_fraction(start_fraction, "start_fraction")
    _validate_dpi(dpi)
    fitz, Image = _pdf_dependencies()

    document = fitz.open(path)
    try:
        if document.page_count < 1:
            raise ValueError(f"PDF не содержит страниц: {path}")

        # Проверка выполняется до рендера и объединения изображений.
        has_second_page = document.page_count >= 2
        first_page = _render_page(document, 0, dpi, Image, fitz)
        second_page = (
            _render_page(document, 1, dpi, Image, fitz).convert("RGB")
            if has_second_page
            else None
        )
    finally:
        document.close()

    top = min(first_page.height - 1, max(0, round(first_page.height * start_fraction)))
    first_tail = first_page.crop((0, top, first_page.width, first_page.height)).convert("RGB")

    if second_page is None:
        return first_tail
    return _stack_vertical([first_tail, second_page])
