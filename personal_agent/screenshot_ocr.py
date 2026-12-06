"""Read one screenshot in memory. The host mounts this router with its owner dependency."""
from functools import lru_cache
from io import BytesIO
from threading import Lock

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from .context import MAX_BYTES

router = APIRouter()
IMAGE_TYPES = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 16_000_000
MAX_SIDE = 8192
_ocr_lock = Lock()
_unavailable = "当前服务未能启动本地截图识别，可以粘贴文字继续。"


@lru_cache(maxsize=1)
def _engine():
    try:
        from rapidocr_onnxruntime import RapidOCR

        # Both models and dictionaries are bundled in the optional wheel.
        return RapidOCR(det_limit_type="max", det_limit_side_len=1920, det_model_path=None)
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(503, _unavailable) from exc


def _recognize(data: bytearray, expected_format: str) -> str:
    try:
        from PIL import Image, ImageOps, UnidentifiedImageError, features
        import numpy as np
    except (ImportError, OSError) as exc:
        raise HTTPException(503, _unavailable) from exc

    try:
        has_webp = features.check("webp")
        if expected_format == "WEBP" and not has_webp:
            raise HTTPException(503, "当前服务的 Pillow 缺少 WebP 解码支持，请转为 PNG 或 JPEG，或粘贴文字。")
        formats = list(IMAGE_TYPES.values()) if has_webp else ["PNG", "JPEG"]
        with Image.open(BytesIO(data), formats=formats) as source:
            if source.format != expected_format:
                raise HTTPException(415, "图片内容与声明的格式不同。")
            if max(source.size) > MAX_SIDE or source.width * source.height > MAX_PIXELS:
                raise HTTPException(413, "图片尺寸过大，请裁剪到需要核对的文字。")
            # A one-pixel strip can expand into a huge tensor during line recognition.
            if max(source.size) > min(source.size) * 64:
                raise HTTPException(422, "图片过于狭长，请分段裁剪文字区域。")
            if getattr(source, "is_animated", False):
                raise HTTPException(415, "请选择一张静态截图。")
            image = ImageOps.exif_transpose(source)
            if image.has_transparency_data:
                rgba = image.convert("RGBA")
                image = Image.new("RGB", rgba.size, "white")
                image.paste(rgba, mask=rgba.getchannel("A"))
            pixels = np.asarray(image.convert("RGB"))
    except Image.DecompressionBombError as exc:
        raise HTTPException(413, "图片尺寸过大，请裁剪到需要核对的文字。") from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise HTTPException(422, "无法读取图片，请重新选择或粘贴文字。") from exc

    engine = _engine()
    try:
        lines, _ = engine(pixels)
    except Exception as exc:
        raise HTTPException(422, "这张图未能识别，请裁剪文字区域，或直接粘贴文字。") from exc
    text = "\n".join(line[1] for line in (lines or [])).strip()
    if not text:
        raise HTTPException(422, "没有识别到文字，请裁剪文字区域，或直接粘贴文字。")
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise HTTPException(413, "识别文字超出导入上限，请裁剪截图。")
    return text


@router.post("/reports/screenshot-text")
async def screenshot_text(request: Request, read_allowed: bool = False):
    if not read_allowed:
        raise HTTPException(403, "请先允许本次读取截图。")
    expected_format = IMAGE_TYPES.get(request.headers.get("content-type", "").split(";")[0].strip().lower())
    if expected_format is None:
        raise HTTPException(415, "请选择静态 PNG、JPEG 或 WebP 图片。")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_IMAGE_BYTES:
            raise HTTPException(413, "图片超过 8 MiB，请裁剪后重试。")
        data.extend(chunk)
    if not data:
        raise HTTPException(422, "图片为空。")
    if not _ocr_lock.acquire(blocking=False):
        raise HTTPException(429, "截图识别正忙，请稍后再试。", headers={"Retry-After": "2"})
    try:
        return {"text": await run_in_threadpool(_recognize, data, expected_format)}
    finally:
        _ocr_lock.release()
