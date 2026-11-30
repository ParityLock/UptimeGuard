"""Crisp anti-aliased tray icons (supersampled 128->32) with 3 styles & vertical offset."""

from __future__ import annotations

from PIL import Image, ImageDraw, ImageFont

LEVEL_COLORS: dict[str, tuple[int, int, int]] = {
    "OK": (34, 197, 94),       # Green
    "WARN": (234, 179, 8),     # Yellow
    "ALERT": (249, 115, 22),   # Orange
    "CRITICAL": (220, 38, 38), # Red
}


def render_tray_icon(
    level: str,
    style: str = "halo",
    offset_y: int = -2,
    uptime_hours: float = 0.0,
) -> Image.Image:
    """Render a 32x32 RGBA tray icon via 4x supersampling (128x128 -> 32x32)."""
    scale = 4
    size = 32 * scale  # 128
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    r, g, b = LEVEL_COLORS.get(level, LEVEL_COLORS["OK"])
    cy = (size / 2.0) + (max(-6, min(6, int(offset_y))) * scale)
    cx = size / 2.0

    if style == "ring":
        rad = 12.0 * scale
        width = 3.2 * scale
        draw.ellipse(
            (cx - rad, cy - rad, cx + rad, cy + rad),
            outline=(r, g, b, 255),
            width=int(width),
        )
        inner_rad = 4.2 * scale
        draw.ellipse(
            (cx - inner_rad, cy - inner_rad, cx + inner_rad, cy + inner_rad),
            fill=(r, g, b, 190),
        )
    elif style == "days":
        rad = 13.5 * scale
        draw.ellipse(
            (cx - rad, cy - rad, cx + rad, cy + rad),
            fill=(r, g, b, 235),
        )
        days = int(uptime_hours // 24)
        label = f"{days}d" if days >= 1 else f"{int(uptime_hours)}h"
        try:
            font = ImageFont.truetype("segoeuib.ttf", int(12.5 * scale))
        except Exception:
            try:
                font = ImageFont.load_default(size=int(12.5 * scale))
            except TypeError:
                font = ImageFont.load_default()
        bbox = draw.textbbox((0, 0), label, font=font)
        tw = bbox[2] - bbox[0]
        th = bbox[3] - bbox[1]
        draw.text(
            (cx - tw / 2.0, cy - th / 2.0 - bbox[1]),
            label,
            fill=(15, 15, 18, 255),
            font=font,
        )
    else:
        # "halo": classic 19.5px solid inner dot + 1.5x (29px) 50% opacity outer glow
        outer_rad = 14.5 * scale  # diameter 29px
        inner_rad = 9.75 * scale  # diameter 19.5px
        # Clamp cy so outer halo doesn't clip off top/bottom
        cy = max(outer_rad, min(size - outer_rad, cy))
        draw.ellipse(
            (cx - outer_rad, cy - outer_rad, cx + outer_rad, cy + outer_rad),
            fill=(r, g, b, 128),
        )
        draw.ellipse(
            (cx - inner_rad, cy - inner_rad, cx + inner_rad, cy + inner_rad),
            fill=(r, g, b, 255),
        )

    return img.resize((32, 32), Image.Resampling.LANCZOS)
