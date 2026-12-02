"""QR-код для TOTP-настройки (этап 7)."""

import base64
import io

import qrcode
from qrcode.constants import ERROR_CORRECT_M


def qr_data_uri(value: str, box_size: int = 8, border: int = 2) -> str:
    """PNG-QR в виде data:image/png;base64 для веба и десктопа."""
    code = qrcode.QRCode(
        version=None,
        error_correction=ERROR_CORRECT_M,
        box_size=box_size,
        border=border,
    )
    code.add_data(value)
    code.make(fit=True)
    image = code.make_image(fill_color="#2A3122", back_color="#FFFFFF")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(
        buffer.getvalue()
    ).decode("ascii")
