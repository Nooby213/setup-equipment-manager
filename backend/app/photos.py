"""사진 검증과 저장. 다른 저장소(S3, R2 등)로 옮길 때는 save와 load만 바꾸면 된다."""

import io
import threading

from PIL import Image, ImageOps
from sqlalchemy.orm import Session

from .models import PhotoFile

MAX_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 50_000_000
MAX_SIDE = 2000
THUMB_SIDE = 400
# 메모리가 작은 서버(512MB)에서 여러 장을 한꺼번에 펼치지 않도록 한 장씩 처리한다.
_one_at_a_time = threading.Lock()


class InvalidPhoto(ValueError):
    pass


def _jpeg(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def process(data: bytes) -> tuple[bytes, bytes]:
    """(본문, 썸네일). JPG로 다시 저장하므로 위치 정보 같은 EXIF는 남지 않는다."""
    if len(data) > MAX_BYTES:
        raise InvalidPhoto("사진이 너무 큽니다. 20MB 이하만 올릴 수 있습니다.")
    try:
        with (
            _one_at_a_time,
            Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP", "BMP", "GIF"]) as image,
        ):
            if image.width * image.height > MAX_PIXELS:
                raise InvalidPhoto("사진 해상도가 너무 큽니다.")
            exif = image.getexif()
            if image.mode != "RGB":
                image = image.convert("RGB")
            image.thumbnail((MAX_SIDE, MAX_SIDE))
            image.getexif().update(exif)
            image = ImageOps.exif_transpose(image)
    except InvalidPhoto:
        raise
    except Exception as e:  # Pillow는 손상된 파일에 여러 종류의 예외를 낸다
        raise InvalidPhoto("사진 파일을 읽을 수 없습니다.") from e
    clean = Image.new("RGB", image.size)
    clean.paste(image)
    full = _jpeg(clean)
    clean.thumbnail((THUMB_SIDE, THUMB_SIDE))
    return full, _jpeg(clean)


def save(db: Session, photo_id: str, data: bytes) -> None:
    """photos 행이 먼저 있어야 한다. 사진을 지우면 외래 키로 함께 지워진다."""
    full, thumb = process(data)
    db.add_all(
        [
            PhotoFile(photo_id=photo_id, thumb=False, data=full),
            PhotoFile(photo_id=photo_id, thumb=True, data=thumb),
        ]
    )


def load(db: Session, photo_id: str, thumb: bool) -> bytes | None:
    file = db.get(PhotoFile, (photo_id, thumb))
    return file.data if file else None
