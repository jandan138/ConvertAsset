"""Printable A4 300-DPI ChArUco Metric Calibration Mat Generator (Zero-Cost Desktop Ground Truth)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont


@dataclass(frozen=True)
class CharucoBoardSpec:
    """Exact metric specification for the tabletop A4 ChArUco calibration mat."""

    squares_x: int = 8
    squares_y: int = 6
    square_length_m: float = 0.032  # 32.0 mm exact squares -> 256 mm x 192 mm fits inside A4 (297 x 210 mm)!
    marker_length_m: float = 0.024  # 24.0 mm ArUco markers (75% of square)
    aruco_dict_name: str = "DICT_4X4_100"
    dpi: int = 300

    @property
    def board_width_m(self) -> float:
        return float(self.squares_x) * float(self.square_length_m)

    @property
    def board_height_m(self) -> float:
        return float(self.squares_y) * float(self.square_length_m)

    def build_cv2_board(self) -> tuple[Any, Any]:
        dict_id = getattr(cv2.aruco, self.aruco_dict_name)
        aruco_dict = cv2.aruco.getPredefinedDictionary(dict_id)
        board = cv2.aruco.CharucoBoard(
            (int(self.squares_x), int(self.squares_y)),
            float(self.square_length_m),
            float(self.marker_length_m),
            aruco_dict,
        )
        return aruco_dict, board

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def generate_printable_charuco_mat(
    out_dir: Path,
    spec: CharucoBoardSpec | None = None,
    *,
    filename_stem: str = "hermitetwin_a4_charuco_300dpi",
) -> dict[str, Path]:
    """Generate both an exact-scale A4 300-DPI printable PNG + PDF and a clean texture PNG for Blender HIL."""
    spec = spec or CharucoBoardSpec()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    _, board = spec.build_cv2_board()

    # Exact A4 landscape at 300 DPI: 297 mm x 210 mm -> 3508 x 2480 px
    px_per_m = float(spec.dpi) / 0.0254
    a4_w = int(round(0.297 * px_per_m))
    a4_h = int(round(0.210 * px_per_m))
    bw_px = int(round(spec.board_width_m * px_per_m))
    bh_px = int(round(spec.board_height_m * px_per_m))

    board_gray = board.generateImage((bw_px, bh_px), marginSize=0, borderBits=1)

    # Save pure board texture (exact aspect ratio, zero margin) for 3D simulation / Blender HIL testbench
    tex_path = out_dir / f"{filename_stem}_texture.png"
    cv2.imwrite(str(tex_path), board_gray)

    # Compose exact-scale A4 sheet with metric ruler check bars & printing instructions
    sheet = Image.new("RGB", (a4_w, a4_h), (255, 255, 255))
    ox = (a4_w - bw_px) // 2
    oy = (a4_h - bh_px) // 2 - 22
    sheet.paste(Image.fromarray(board_gray).convert("RGB"), (ox, oy))

    dr = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 34)
    except Exception:
        font = ImageFont.load_default()

    # Draw exact 100.0 mm ruler verification bar at bottom so user can check printer scale with a caliper/ruler!
    ruler_px = int(round(0.100 * px_per_m))
    ry = oy + bh_px + 38
    rx0 = ox
    dr.rectangle((rx0, ry, rx0 + ruler_px, ry + 14), fill=(0, 0, 0))
    for mm_tick in range(0, 101, 10):
        tx = rx0 + int(round((mm_tick * 1e-3) * px_per_m))
        dr.line((tx, ry - 10, tx, ry + 22), fill=(0, 0, 0), width=3)
    dr.text(
        (rx0 + ruler_px + 30, ry - 12),
        f"VERIFY 100.0 mm BAR (Print at 100% / Actual Size) | {spec.squares_x}x{spec.squares_y} sq={spec.square_length_m*1000:.1f}mm {spec.aruco_dict_name}",
        fill=(15, 23, 42),
        font=font,
    )
    dr.text(
        (ox, max(12, oy - 48)),
        "HermiteTwin-Uni SIGA 2027 · Desktop Multi-View Metric Calibration Mat (Origin = Top-Left Inner Corner, +X Right, +Y Down, Z=0 Plane)",
        fill=(15, 23, 42),
        font=font,
    )

    png_path = out_dir / f"{filename_stem}.png"
    pdf_path = out_dir / f"{filename_stem}.pdf"
    spec_path = out_dir / f"{filename_stem}_spec.json"

    sheet.save(str(png_path), dpi=(spec.dpi, spec.dpi))
    sheet.save(str(pdf_path), "PDF", resolution=float(spec.dpi))
    spec_path.write_text(json.dumps(spec.to_dict(), indent=2), encoding="utf-8")

    return {
        "a4_png": png_path,
        "a4_pdf": pdf_path,
        "board_texture_png": tex_path,
        "spec_json": spec_path,
    }

