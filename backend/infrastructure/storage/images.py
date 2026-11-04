"""Private local object storage. No public mount and no client-controlled paths."""
import base64
import hashlib
from io import BytesIO
from pathlib import Path
import re
import warnings
from uuid import uuid4

from PIL import Image, ImageOps, UnidentifiedImageError
from backend.core.errors import ApiError

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 24_000_000


class LocalImageStorage:
    backend = "local"

    def __init__(self, root):
        self.root = Path(root).resolve()

    def path(self, key):
        if not re.fullmatch(r"[0-9a-f]{32}/(original|display)\.(bin|jpg)", key):
            raise ApiError(404, "ASSET_NOT_FOUND", "图片不存在")
        target = (self.root / key).resolve()
        if not target.is_relative_to(self.root):
            raise ApiError(404, "ASSET_NOT_FOUND", "图片不存在")
        return target

    def put(self, raw: bytes):
        if not raw or len(raw) > MAX_IMAGE_BYTES:
            raise ApiError(413, "IMAGE_SIZE_LIMIT", "每张图片不能超过10 MiB")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(BytesIO(raw)) as image:
                    fmt = image.format
                    if fmt not in {"PNG", "JPEG", "WEBP"} or getattr(image, "n_frames", 1) != 1:
                        raise ValueError()
                    width, height = image.size
                    if width * height > MAX_PIXELS or max(width, height) > 24000 or min(width, height) > 4096:
                        raise ApiError(422, "IMAGE_DIMENSION_LIMIT", "图片过大，请拆分；最多2400万像素，短边4096、长边24000")
                    image.load()
                    display = ImageOps.exif_transpose(image).convert("RGB")
                    width, height = display.size
                    if ((width + 1919) // 1920) * ((height + 1919) // 1920) > 16:
                        raise ApiError(422, "IMAGE_TILE_LIMIT", "长图分片超过16，请手动拆图")
                    safe = BytesIO()
                    display.save(safe, "JPEG", quality=95, exif=b"", icc_profile=None)
        except ApiError:
            raise
        except (ValueError, OSError, UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise ApiError(422, "INVALID_IMAGE", "只接受可解码的单帧 PNG、JPEG、WebP 图片") from None
        folder = uuid4().hex
        original, preview = f"{folder}/original.bin", f"{folder}/display.jpg"
        self.path(original).parent.mkdir(parents=True, exist_ok=False)
        try:
            self.path(original).write_bytes(raw)
            self.path(preview).write_bytes(safe.getvalue())
        except Exception:
            self.remove(original)
            self.remove(preview)
            raise
        return {"object_key": original, "display_key": preview, "mime_type": Image.MIME[fmt],
                "byte_size": len(raw), "sha256": hashlib.sha256(raw).hexdigest(), "width": width, "height": height}

    def remove(self, key):
        self.path(key).unlink(missing_ok=True)

    def ocr_image(self, key):
        """Dedicated OCR reads the entire sanitized image once, without overlap."""
        image = self.path(key)
        if image.stat().st_size > 24 * 1024 * 1024:
            raise ApiError(422, "IMAGE_SIZE_LIMIT", "识别图片过大，请拆分后录入")
        return [(0, 0, "data:image/jpeg;base64," + base64.b64encode(image.read_bytes()).decode())]

    def tiles(self, key):
        """Full resolution horizontal/vertical tiles, with real overlap, one paid call."""
        parts = []
        with Image.open(self.path(key)) as image:
            for y in range(0, image.height, 1920):
                for x in range(0, image.width, 1920):
                    tile = image.crop((x, y, min(x + 2048, image.width), min(y + 2048, image.height)))
                    buf = BytesIO()
                    tile.save(buf, "JPEG", quality=95)
                    parts.append((x, y, "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()))
        if len(parts) > 16:
            raise ApiError(422, "IMAGE_TILE_LIMIT", "长图分片超过16，请手动拆图")
        return parts
