"""SIGGRAPH Asia 2027 Phase 9: Authentic Pure-White ACM TOG Studio Cycles Animation Batch
& Zero-AI-Vibe Minimalist 3-Minute Supplementary Video with Calm Academic English Narration.

Visual Language:
  - Pure seamless #FFFFFF studio backdrop + true Cycles Shadow Catcher contact shadows
  - Zero dark-blue cyberpunk HUDs, zero glowing cyan borders, zero bullet-point PowerPoint cards
  - Refined serif/sans ACM TOG minimalist typography directly on white paper margins
  - 100% dynamic motion across all 11 narrated chapters (~188s), including native Blender Cycles
    3D studio animations of Coltraro (IJRR 2025) 120 Hz Real MoCap 90-deg Fold & +-50-deg Twist
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import subprocess
import time
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

BLENDER_BIN = Path(r"G:\my_program\blender-4.4.3-windows-x64\blender.exe")
FFMPEG_BIN = Path(r"G:\my_program\ffmpeg-2023-06-04-git-b1c3d81e71-full_build\bin\ffmpeg.exe")
TOG_BLENDER_SCRIPT = Path(__file__).resolve().parents[1] / "convert_asset" / "hermitetwin_uni" / "blender_tog_white_studio.py"


def _font_serif(size: int, bold: bool = False) -> Any:
    cands = (
        (r"C:\Windows\Fonts\georgiab.ttf", r"C:\Windows\Fonts\timesbd.ttf")
        if bold
        else (r"C:\Windows\Fonts\georgia.ttf", r"C:\Windows\Fonts\times.ttf")
    )
    for fp in cands:
        if Path(fp).is_file():
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _font_sans(size: int, bold: bool = False) -> Any:
    cands = (
        (r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf")
        if bold
        else (r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf")
    )
    for fp in cands:
        if Path(fp).is_file():
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _composite_rgba_on_white(png_path: Path, W: int = 1920, H: int = 1080) -> np.ndarray:
    im = Image.open(png_path).convert("RGBA")
    if im.size != (W, H):
        im = im.resize((W, H), Image.Resampling.LANCZOS)
    bg = Image.new("RGBA", (W, H), (255, 255, 255, 255))
    return np.asarray(Image.alpha_composite(bg, im).convert("RGB"), dtype=np.uint8)


def _draw_minimal_tog_overlay(
    rgb: np.ndarray,
    *,
    section_tag: str = "",
    right_meta: str = "",
    caption_cols: list[tuple[float, str, tuple[int, int, int]]] | None = None,
    subtitle_line: str = "",
) -> np.ndarray:
    """Apply ultra-clean, borderless ACM TOG white-studio typography (ZERO dark HUD boxes or neon frames!)."""
    im = Image.fromarray(rgb)
    dr = ImageDraw.Draw(im)
    H, W = rgb.shape[:2]

    # Top-left quiet section header + optional top-right concise metric tag (never overlaps 3D subject!)
    if section_tag:
        f_tag = _font_sans(24, bold=False)
        dr.text((54, 32), section_tag, fill=(71, 85, 105), font=f_tag)
        dr.line((54, 68, W - 54, 68), fill=(226, 232, 240), width=1)
    if right_meta:
        f_rm = _font_sans(22, bold=True)
        bb = dr.textbbox((0, 0), right_meta, font=f_rm)
        tw = bb[2] - bb[0]
        dr.text((W - 54 - tw, 34), right_meta, fill=(30, 41, 59), font=f_rm)

    # Clean floating column labels (e.g. "Real MoCap (GT) | Grinspun C0 | Ours C1") directly on white studio space
    if caption_cols:
        f_col = _font_sans(25, bold=True)
        for frac_x, txt, col_rgb in caption_cols:
            cx = int(round(frac_x * W))
            bbox = dr.textbbox((0, 0), txt, font=f_col)
            tw = bbox[2] - bbox[0]
            dr.rectangle((cx - tw // 2 - 10, 82, cx + tw // 2 + 10, 120), fill=(255, 255, 255))
            dr.text((cx - tw // 2, 86), txt, fill=col_rgb, font=f_col)

    # Bottom restrained subtitle synced to calm narration (dark charcoal on soft pure white strip)
    if subtitle_line:
        f_sub = _font_sans(25, bold=False)
        words = subtitle_line.split()
        lines: list[str] = []
        cur = ""
        for w in words:
            if len(cur) + len(w) + 1 <= 104:
                cur = (cur + " " + w).strip()
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        lines = lines[:2]
        band_h = 46 + 34 * len(lines)
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        odr = ImageDraw.Draw(ov)
        odr.rectangle((0, H - band_h, W, H), fill=(255, 255, 255, 232))
        odr.line((180, H - band_h, W - 180, H - band_h), fill=(226, 232, 240, 255), width=1)
        im = Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")
        dr = ImageDraw.Draw(im)
        yy = H - band_h + 18
        for ln in lines:
            bb = dr.textbbox((0, 0), ln, font=f_sub)
            tw = bb[2] - bb[0]
            dr.text(((W - tw) // 2, yy), ln, fill=(30, 41, 59), font=f_sub)
            yy += 34

    return np.asarray(im, dtype=np.uint8)


def render_all_white_studio_sequences(scratch: Path) -> dict[str, Any]:
    """Render all 7 scenes in authentic pure-white ACM TOG Cycles OptiX studio (RGBA transparent shadow catcher)."""
    p5_c = scratch / "siga_phase5" / "hero_caches"
    p6_c = scratch / "siga_phase6" / "hero_caches"
    p8_c = scratch / "siga_phase8"
    out_dir = scratch / "siga_phase9_tog" / "white_reels"
    out_dir.mkdir(parents=True, exist_ok=True)

    # Stride=1 for Hero 1/2/4/5/6, Stride=2 for Coltraro Fold (70 frames = 2.9s smooth @ 24fps, paced nicely!) & Twist (45 frames -> smooth!)
    jobs = [
        ("hero1", p5_c / "hero1_3way_brazier_kinking.npz", 1, 14.0, 28),
        ("hero2", p5_c / "hero2_tight_reef_knot.npz", 1, 18.0, 28),
        ("hero4", p5_c / "hero4_3olive_barb_dynamic.npz", 1, 12.0, 32),
        ("hero5", p6_c / "hero5_12x12_cloth_payload_pouch.npz", 1, 20.0, 28),
        ("hero6", p6_c / "hero6_chem_lab_braided_hoses.npz", 1, 18.0, 32),
        ("coltraro_fold", p8_c / "coltraro_cycles_cache.npz", 2, 10.0, 28),
        ("coltraro_twist", p8_c / "coltraro_cycles_cache.npz", 2, 10.0, 28),
    ]
    res_map: dict[str, Any] = {}
    for name, cache_p, stride, orb, spp in jobs:
        t0 = time.perf_counter()
        fdir = out_dir / f"{name}_frames"
        if fdir.is_dir():
            for fp in fdir.glob("frame_*.png"):
                fp.unlink()
        print(f"[Phase 9 TOG White Studio] Rendering {name} (1080p RGBA, stride={stride}, orbit={orb} deg, spp={spp})...", flush=True)
        cmd = [
            str(BLENDER_BIN), "--background", "--python", str(TOG_BLENDER_SCRIPT), "--",
            "--scene", name, "--cache", str(cache_p), "--out-dir", str(out_dir),
            "--width", "1920", "--height", "1080", "--samples", str(spp),
            "--stride", str(stride), "--orbit-deg", str(orb), "--transparent-bg",
        ]
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if p.returncode != 0:
            raise RuntimeError(f"Blender failed on {name}:\n{p.stdout[-1200:]}")
        n_png = len(sorted(fdir.glob("frame_*.png")))
        w_s = round(time.perf_counter() - t0, 2)
        res_map[name] = {"frames_dir": str(fdir), "n_frames": n_png, "render_wall_s": w_s}
        print(f"  -> {name}: {n_png} RGBA frames in {w_s}s", flush=True)
    return res_map


def _load_rgba_dir_paced(
    frames_dir: Path,
    target_frames: int,
    *,
    slowmo_window: tuple[float, float] | None = None,
    hold_end: int = 16,
    zoom_peak: float = 1.0,
) -> list[np.ndarray]:
    pngs = sorted(frames_dir.glob("frame_*.png"))
    if not pngs:
        raise RuntimeError(f"No frames in {frames_dir}")
    N = len(pngs)
    play_n = max(2, target_frames - hold_end)

    # Build smooth frame index schedule (optional slow-motion highlight window!)
    if slowmo_window is not None:
        a, b = slowmo_window
        u = np.linspace(0.0, 1.0, play_n)
        # Slow down 2.2x inside [a, b]
        w = np.where((u >= a) & (u <= b), 0.42, 1.0)
        cdf = np.cumsum(w)
        cdf = (cdf - cdf[0]) / max(cdf[-1] - cdf[0], 1e-8)
        idxs = np.round(cdf * (N - 1)).astype(int).tolist()
    else:
        idxs = np.round(np.linspace(0, N - 1, play_n)).astype(int).tolist()
    idxs.extend([N - 1] * hold_end)

    # Cache unique decoded frames so slow-mo/holds cost zero redundant disk I/O!
    cache: dict[int, np.ndarray] = {}
    out: list[np.ndarray] = []
    for k, fi in enumerate(idxs):
        if fi not in cache:
            cache[fi] = _composite_rgba_on_white(pngs[fi], 1920, 1080)
        fr = cache[fi]
        if zoom_peak > 1.01 and slowmo_window is not None:
            u_k = float(k) / max(len(idxs) - 1, 1)
            a, b = slowmo_window
            if a <= u_k <= b:
                # Subtle smooth push-in zoom during slow-motion kink inspection
                t_z = math.sin(math.pi * (u_k - a) / max(b - a, 1e-6))
                zf = 1.0 + (zoom_peak - 1.0) * t_z
                H, W = fr.shape[:2]
                cw, ch = int(round(W / zf)), int(round(H / zf))
                x0, y0 = (W - cw) // 2, (H - ch) // 2
                fr = cv2.resize(fr[y0 : y0 + ch, x0 : x0 + cw], (W, H), interpolation=cv2.INTER_CUBIC)
        out.append(fr)
    return out


def _make_white_title_frame(
    title: str,
    subtitle: str,
    meta_line: str,
    bg_strip_imgs: list[np.ndarray] | None = None,
    *,
    W: int = 1920,
    H: int = 1080,
) -> np.ndarray:
    """Pure ACM TOG white-paper title/closing card — ZERO dark cyberpunk gradients or neon boxes!"""
    im = Image.new("RGB", (W, H), (255, 255, 255))
    dr = ImageDraw.Draw(im)

    f_kicker = _font_sans(24, bold=False)
    f_title = _font_serif(62, bold=True)
    f_sub = _font_serif(30, bold=False)
    f_meta = _font_sans(22, bold=False)

    if bg_strip_imgs:
        # Clean 4-panel miniature white-studio teaser strip across the lower half!
        y_title = 155
        dr.text((140, 95), "SIGGRAPH ASIA 2027  ·  SUPPLEMENTARY VIDEO", fill=(100, 116, 139), font=f_kicker)
        dr.text((140, y_title), title, fill=(15, 23, 42), font=f_title)
        dr.text((140, y_title + 86), subtitle, fill=(51, 65, 85), font=f_sub)
        dr.line((140, y_title + 144, W - 140, y_title + 144), fill=(203, 213, 225), width=2)
        dr.text((140, y_title + 162), meta_line, fill=(100, 116, 139), font=f_meta)

        n_p = len(bg_strip_imgs)
        gap = 24
        margin = 140
        pw = (W - 2 * margin - (n_p - 1) * gap) // n_p
        ph = int(round(pw * 0.78))
        py = 440
        for i, arr in enumerate(bg_strip_imgs):
            px = margin + i * (pw + gap)
            # Tight center crop
            h0, w0 = arr.shape[:2]
            cw = min(w0, int(round(h0 * (pw / float(ph)))))
            x0 = (w0 - cw) // 2
            tile = cv2.resize(arr[:, x0 : x0 + cw], (pw, ph), interpolation=cv2.INTER_AREA)
            im.paste(Image.fromarray(tile), (px, py))
            dr.rectangle((px, py, px + pw, py + ph), outline=(226, 232, 240), width=1)
    else:
        # Centered minimalist closing card
        yc = 370
        for txt, font, col, dy in [
            ("SIGGRAPH ASIA 2027  ·  TECHNICAL PAPER SUPPLEMENT", f_kicker, (100, 116, 139), -70),
            (title, f_title, (15, 23, 42), 0),
            (subtitle, f_sub, (51, 65, 85), 92),
            (meta_line, f_meta, (100, 116, 139), 185),
        ]:
            bb = dr.textbbox((0, 0), txt, font=font)
            tw = bb[2] - bb[0]
            dr.text(((W - tw) // 2, yc + dy), txt, fill=col, font=font)
        dr.line((W // 2 - 220, yc + 155, W // 2 + 220, yc + 155), fill=(203, 213, 225), width=2)

    return np.asarray(im, dtype=np.uint8)


def _compose_clean_white_hero7_wipe(h7_npz: Path, target_frames: int) -> list[np.ndarray]:
    """Minimalist pure-white Hero 7 3DGS sliding wipe (replaces dark neon HUD completely!)."""
    d = np.load(h7_npz)
    rgb_ref, rgb_ani, rgb_iso = d["rgb_ref"], d["rgb_aniso"], d["rgb_iso"]
    psnr_a, psnr_i = d["psnr_aniso"], d["psnr_iso"]
    ov = [float(o.max()) * 100.0 for o in d["ov"]]
    T = len(rgb_ref)
    idxs = np.round(np.linspace(0, T - 1, target_frames)).astype(int)
    f_hd = _font_sans(24, bold=True)
    f_sm = _font_sans(20, bold=False)

    out: list[np.ndarray] = []
    for k, fi in enumerate(idxs):
        canvas = Image.new("RGB", (1920, 1080), (255, 255, 255))
        dr = ImageDraw.Draw(canvas)
        # Top 3 crisp panes (Isotropic | Ours Aniso | Dense Reference)
        gap, margin = 24, 60
        pw = (1920 - 2 * margin - 2 * gap) // 3
        ph = int(round(pw * 360.0 / 540.0))
        y_top = 128
        for idx, (arr, lbl, col) in enumerate([
            (rgb_iso[fi], f"Isotropic Splat  ({psnr_i[fi]:.2f} dB)", (185, 28, 28)),
            (rgb_ani[fi], f"Ours Anisotropic C¹-3DGS  ({psnr_a[fi]:.2f} dB)", (5, 122, 85)),
            (rgb_ref[fi], "Dense Supersampled Reference", (30, 64, 175)),
        ]):
            x0 = margin + idx * (pw + gap)
            canvas.paste(Image.fromarray(cv2.resize(arr, (pw, ph), interpolation=cv2.INTER_CUBIC)), (x0, y_top))
            dr.rectangle((x0, y_top, x0 + pw, y_top + ph), outline=(203, 213, 225), width=1)
            dr.text((x0 + 4, y_top - 32), lbl, fill=col, font=f_hd)

        # Bottom row: Live Sliding Wipe (Left) + 5x Amplified Error Map (Right)
        y_bot = y_top + ph + 54
        bw = (1920 - 2 * margin - gap) // 2
        bh = 370
        wipe_frac = 0.50 + 0.30 * math.sin(2.0 * math.pi * k / max(target_frames - 1, 1))
        iso_b = cv2.resize(rgb_iso[fi], (bw, bh), interpolation=cv2.INTER_CUBIC)
        ani_b = cv2.resize(rgb_ani[fi], (bw, bh), interpolation=cv2.INTER_CUBIC)
        wx = int(round(wipe_frac * bw))
        wipe = ani_b.copy()
        wipe[:, :wx] = iso_b[:, :wx]
        canvas.paste(Image.fromarray(wipe), (margin, y_bot))
        dr.line((margin + wx, y_bot, margin + wx, y_bot + bh), fill=(255, 255, 255), width=3)
        dr.text((margin + 4, y_bot - 30), f"Live Wipe: Isotropic (Left) vs. Ours C¹-3DGS (Right)  ·  Ovalization {ov[fi]:.1f}%", fill=(51, 65, 85), font=f_sm)

        err_i = np.clip(np.mean(np.abs(rgb_iso[fi].astype(np.float32) - rgb_ref[fi].astype(np.float32)), axis=-1) * 5.5, 0, 255).astype(np.uint8)
        err_a = np.clip(np.mean(np.abs(rgb_ani[fi].astype(np.float32) - rgb_ref[fi].astype(np.float32)), axis=-1) * 5.5, 0, 255).astype(np.uint8)
        hm_i = cv2.cvtColor(cv2.applyColorMap(err_i, cv2.COLORMAP_TURBO), cv2.COLOR_BGR2RGB)
        hm_a = cv2.cvtColor(cv2.applyColorMap(err_a, cv2.COLORMAP_TURBO), cv2.COLOR_BGR2RGB)
        hw = bw // 2
        hm = np.hstack([cv2.resize(hm_i, (hw, bh)), cv2.resize(hm_a, (bw - hw, bh))])
        rx0 = margin + bw + gap
        canvas.paste(Image.fromarray(hm), (rx0, y_bot))
        dr.line((rx0 + hw, y_bot, rx0 + hw, y_bot + bh), fill=(255, 255, 255), width=2)
        dr.text((rx0 + 4, y_bot - 30), "5× Amplified Photometric Error: Isotropic (Left) vs. Ours C¹-3DGS (Right)", fill=(51, 65, 85), font=f_sm)
        out.append(np.asarray(canvas, dtype=np.uint8))
    return out


def _load_clean_white_phystwin(mp4_path: Path, target_frames: int) -> list[np.ndarray]:
    """Strip old dark HUD bars from PhysTwin real-camera overlay and present on crisp pure-white ACM TOG frame!"""
    cap = cv2.VideoCapture(str(mp4_path))
    raw: list[np.ndarray] = []
    while True:
        ok, bgr = cap.read()
        if not ok:
            break
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        H, W = rgb.shape[:2]
        # Clean crop of the two side-by-side Intel RealSense D455 RGB camera views (zero old dark HUD!)
        raw.append(rgb[int(0.172 * H) : int(0.838 * H), int(0.02 * W) : int(0.98 * W)])
    cap.release()
    idxs = np.round(np.linspace(0, len(raw) - 1, target_frames)).astype(int)
    out: list[np.ndarray] = []
    for fi in idxs:
        crop = raw[int(fi)]
        ch, cw = crop.shape[:2]
        # Fit cleanly centered on pure white 1920x1080 leaving breathing room for minimal header & subtitle
        tw = 1780
        th = int(round(tw * ch / float(cw)))
        th = min(th, 770)
        canvas = np.full((1080, 1920, 3), 255, dtype=np.uint8)
        res = cv2.resize(crop, (tw, th), interpolation=cv2.INTER_LANCZOS4)
        y0 = 148 + (770 - th) // 2
        x0 = (1920 - tw) // 2
        canvas[y0 : y0 + th, x0 : x0 + tw] = res
        out.append(canvas)
    return out


def _make_clean_lab_video_pan(bv_img_path: Path, target_frames: int) -> list[np.ndarray]:
    """Present Real Chemistry Lab Distillation Video cross-hose zero-shot cleanly on pure white with subtle Ken Burns pan."""
    im = np.asarray(Image.open(bv_img_path).convert("RGB"))
    H, W = im.shape[:2]
    # Cleanly crop Left (Real Frame) & Right (Identified Green + Unseen Left Outlet Zero-Shot Cyan) with zero pillarbox strips!
    p_orig = im[int(0.240 * H) : int(0.955 * H), int(0.015 * W) : int(0.312 * W)]
    p_res = im[int(0.240 * H) : int(0.955 * H), int(0.688 * W) : int(0.985 * W)]
    pair = np.hstack([p_orig, np.full((p_orig.shape[0], 24, 3), 255, dtype=np.uint8), p_res])
    ph, pw = pair.shape[:2]
    out: list[np.ndarray] = []
    for k in range(target_frames):
        zf = 1.0 + 0.05 * (k / max(target_frames - 1, 1))
        ch, cw = int(round(ph / zf)), int(round(pw / zf))
        y0, x0 = (ph - ch) // 2, (pw - cw) // 2
        sub = pair[y0 : y0 + ch, x0 : x0 + cw]
        tw = 1620
        th = min(740, int(round(tw * ch / float(cw))))
        canvas = np.full((1080, 1920, 3), 255, dtype=np.uint8)
        yy = 152 + (740 - th) // 2
        xx = (1920 - tw) // 2
        canvas[yy : yy + th, xx : xx + tw] = cv2.resize(sub, (tw, th), interpolation=cv2.INTER_CUBIC)
        out.append(canvas)
    return out


def assemble_tog_narrated_3min_video(scratch: Path, *, fps: int = 24) -> dict[str, Any]:
    """Assemble final zero-AI-vibe pure-white 3-minute SIGGRAPH supplementary video synced to calm English narration."""
    t0 = time.perf_counter()
    p9 = scratch / "siga_phase9_tog"
    wr = p9 / "white_reels"
    nar_dir = p9 / "narration"
    manifest = json.loads((nar_dir / "narration_manifest.json").read_text(encoding="utf-8"))
    plates = p9 / "plates_4k"

    # Build 11 exact narration-synced chapters (each chapter = speech duration + 1.1s natural academic pause)
    def _n_frames(key: str, pad_s: float = 1.15) -> int:
        return int(round((float(manifest[key]["duration_s"]) + pad_s) * fps))

    # Opening dynamic white teaser strip frames
    strip_imgs = [
        np.asarray(Image.open(plates / f"{s}_tog_white_4k.png").convert("RGB"))
        for s in ("hero1", "hero6", "hero5", "coltraro_fold")
    ]
    intro_fr = _make_white_title_frame(
        "HermiteTwin-Uni",
        "Unified C¹-Hermite Continuum Mechanics & Differentiable 3DGS for Hollow Rods and Thin Shells",
        "1D Cosserat–Brazier Hollow Tubes   ·   2D Tension-Field Kirchhoff–Love Shells   ·   Tight-Inclusion IPC   ·   Real-to-Sim",
        bg_strip_imgs=strip_imgs,
    )
    outro_fr = _make_white_title_frame(
        "HermiteTwin-Uni",
        "24–160× Fewer DOFs · Exact Brazier Kinking (2.59%) · Zero-Penetration Contact · Real-World Validated",
        "All 27/27 Automated Warp CUDA, PyTorch, and ipctk Regression Tests Verified",
        bg_strip_imgs=None,
    )

    col_cache = np.load(scratch / "siga_phase8" / "coltraro_cycles_cache.npz")
    f_c0, f_c1 = float(col_cache["fold_rmse_c0"]), float(col_cache["fold_rmse_c1"])
    t_c0, t_c1 = float(col_cache["twist_rmse_c0"]), float(col_cache["twist_rmse_c1"])

    # Clean written broadcast subtitles (2 timed cues per chapter — NEVER truncated mid-sentence, proper C¹ / 1D–2D math!)
    timed_subs: dict[str, list[str]] = {
        "02_brazier": [
            "Classic discrete elastic rods assume rigid circular cross-sections, missing Brazier ovalization and overpredicting collapse torque by over 100%.",
            "Enriching each C¹ Hermite node with analytical hoop and quadrupole shell modes matches Brazier's critical moment within 2.59% using just 250 DOFs.",
        ],
        "03_knot": [
            "Tight-Inclusion CCD and IPC contact barriers pull back onto compact C¹ coordinates via exact nonlinear proxy Jacobians.",
            "Two hollow elastomeric tubes tighten into an interlocking reef knot with 61% pinch flattening and strictly zero interpenetration.",
        ],
        "04_cloth_pouch": [
            "Unifying 1D hollow rods and 2D Kirchhoff–Love shells, a 10×10 C¹ woven linen sheet (≈40×40 linear triangles) cinches around a heavy brass sphere.",
            "The pouch executes a full pendulum swing with +2.44 mm minimum payload clearance and zero intersections at 1,742 total DOFs.",
        ],
        "05_barb_lock": [
            "On a 3-olive borosilicate glass barb, inner-bore radial barriers drive +65% hoop expansion and hands-off frictional self-locking at μ = 0.85.",
            "Setting friction to zero (bottom) falsifies sticky artifacts as elastic hoop recoil slides the hose cleanly off — matching 3D FEM with 65–160× fewer DOFs.",
        ],
        "06_lab_bench": [
            "Scaling to a complete borosilicate Liebig condenser bench, dual braided cooling hoses expand +68.1% onto both 3-olive glass barbs.",
            "Every frame maintains strictly positive inner-bore clearance (+0.002 mm) and zero rod-to-rod intersections using just 420 total DOFs.",
        ],
        "07_aniso_3dgs": [
            "To render severe cross-sectional flattening without silhouette bloat, we deform 3D Gaussians analytically through the local C¹ surface Jacobian.",
            "Deformation-gradient anisotropic C¹-3DGS improves photometric fidelity by +3.42 dB mean PSNR (and up to +7.07 dB at peak-kink closeups).",
        ],
        "08_phystwin": [
            "We validate across three public real-world datasets under strict unseen-future protocols: on PhysTwin 3-camera RGB-D, our continuum models use 24–38× fewer DOFs.",
            "Across both ropes and cloths, HermiteTwin-Uni matches unseen-future L2 within 2 mm and surpasses official Chamfer accuracy on both modalities.",
        ],
        "09_coltraro_fold": [
            "On Coltraro's 120 Hz optical cloth MoCap benchmark, stiffness identified solely on gentle hanging sway transfers zero-shot to severe 90° tabletop folds.",
            "While full-Hessian Grinspun C⁰ shells lock into sharp triangular creases (105.6 mm), our C¹ shell follows the real crease smoothly — cutting 4-fabric RMSE by 23.9%.",
        ],
    }

    chapters: list[tuple[str, list[np.ndarray], str, str, list[tuple[float, str, tuple[int, int, int]]] | None]] = [
        ("01_intro", [intro_fr] * _n_frames("01_intro", 1.0), "", "", None),
        (
            "02_brazier",
            _load_rgba_dir_paced(wr / "hero1_frames", _n_frames("02_brazier", 1.2), slowmo_window=(0.34, 0.62), hold_end=20, zoom_peak=1.14),
            "1 · Exact Brazier (1927) Kinking",
            "2.59% M_crit Error vs. +102.8% DER",
            [(0.24, "Ours C¹-Brazier (250 DOFs)", (180, 62, 18)), (0.50, "3D Tet FEM (5,328 DOFs)", (28, 92, 168)), (0.76, "Classic DER (Rigid Section)", (85, 96, 112))],
        ),
        (
            "03_knot",
            _load_rgba_dir_paced(wr / "hero2_frames", _n_frames("03_knot", 1.1), slowmo_window=(0.55, 0.85), hold_end=24, zoom_peak=1.12),
            "2 · Tight-Inclusion IPC 1D–1D Contact",
            "Tight Reef Knot · 420 DOFs · 61.1% Pinch · 0 Hits",
            None,
        ),
        (
            "04_cloth_pouch",
            _load_rgba_dir_paced(wr / "hero5_frames", _n_frames("04_cloth_pouch", 1.1), hold_end=18),
            "2 · Unified 1D–2D Cloth Drawstring & Heavy Payload",
            "10×10 C¹ Linen + Hollow Cord · 1,742 DOFs · 0 Hits",
            None,
        ),
        (
            "05_barb_lock",
            _load_rgba_dir_paced(wr / "hero4_frames", _n_frames("05_barb_lock", 1.1), slowmo_window=(0.60, 0.88), hold_end=22),
            "3 · 3-Olive Borosilicate Barb Interference Fit",
            "110 DOFs (65–160× Fewer than 3D FEM / PhysX 5)",
            [(0.34, "Top: μ = 0.85 Hands-Off Self-Lock (+65.4% Hoop)", (180, 62, 18)), (0.74, "Bottom: μ = 0.0 Elastic Slip-Off", (28, 92, 168))],
        ),
        (
            "06_lab_bench",
            _load_rgba_dir_paced(wr / "hero6_frames", _n_frames("06_lab_bench", 1.1), hold_end=20),
            "3 · Full Borosilicate Condenser Bench",
            "Dual 3-Olive Barbs · 420 DOFs · +0.002 mm Clear · 0 Hits",
            None,
        ),
        (
            "07_aniso_3dgs",
            _compose_clean_white_hero7_wipe(scratch / "siga_phase6" / "hero_caches" / "hero7_3dgs_kink_ablation.npz", _n_frames("07_aniso_3dgs", 1.1)),
            "4 · Deformation-Gradient Anisotropic C¹-3DGS",
            "+3.42 dB Mean PSNR (+7.07 dB Peak)",
            None,
        ),
        (
            "08_phystwin",
            _load_clean_white_phystwin(scratch / "siga_phase7" / "phystwin_real_rgb_overlay.mp4", _n_frames("08_phystwin", 1.2)),
            "5 · Real-World Validation: PhysTwin (ICCV 2025) 3-Camera RGB-D",
            "24.2–37.6× Fewer DOFs · Matches L2 & Beats Chamfer",
            [(0.27, "PhysTwin Official (3,744–16,470 DOFs)", (28, 92, 168)), (0.73, "Ours C¹ Continuum (130–588 DOFs)", (5, 122, 85))],
        ),
        (
            "09_coltraro_fold",
            _load_rgba_dir_paced(wr / "coltraro_fold_frames", _n_frames("09_coltraro_fold", 1.2), slowmo_window=(0.65, 0.92), hold_end=28),
            "6 · Coltraro (IJRR 2025) 120 Hz MoCap · Zero-Shot 90° Tabletop Fold",
            "-23.9% 4-Fabric RMSE vs. C⁰",
            [(0.20, "Real 120 Hz MoCap (GT)", (28, 92, 168)), (0.50, f"Full-Hessian Grinspun C⁰ ({f_c0:.1f} mm)", (185, 28, 28)), (0.81, f"Ours C¹ Hermite ({f_c1:.1f} mm)", (5, 122, 85))],
        ),
        (
            "10_coltraro_twist_and_lab",
            (
                _load_rgba_dir_paced(wr / "coltraro_twist_frames", int(round(10.0 * fps)), hold_end=16)
                + _make_clean_lab_video_pan(scratch / "siga_phase4" / "demo5_real_video_bv17_sysid_zeroshot.png", max(24, _n_frames("10_coltraro_twist_and_lab", 1.1) - int(round(10.0 * fps))))
            ),
            "6 · Zero-Shot ±50° Twist & Real Lab Distillation Video",
            "",
            None,
        ),
        ("11_outro", [outro_fr] * _n_frames("11_outro", 1.4), "", "", None),
    ]

    # Build aligned master audio WAV (48 kHz stereo) with exact chapter onset timestamps!
    import wave
    sr = 48000
    audio_chunks: list[np.ndarray] = []
    xf = 8  # smooth 0.33s dissolve between chapters

    video_noaudio = p9 / "_tmp_tog_video_noaudio.mp4"
    cmd_v = [
        str(FFMPEG_BIN), "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", "1920x1080", "-r", str(fps), "-i", "-",
        "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "17",
        "-pix_fmt", "yuv420p",
        str(video_noaudio),
    ]
    proc = subprocess.Popen(cmd_v, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert proc.stdin is not None

    # Pre-decorate chapters with timed broadcast subtitles & capture 9 clean storyboard tiles
    decorated: list[tuple[str, list[np.ndarray]]] = []
    for key, frames, sec_tag, r_meta, col_lbls in chapters:
        if key == "10_coltraro_twist_and_lab":
            split_i = int(round(10.0 * fps))
            dec_f = []
            for idx, fr in enumerate(frames):
                if idx < split_i:
                    dec_f.append(_draw_minimal_tog_overlay(
                        fr, section_tag="6 · Coltraro (IJRR 2025) · Zero-Shot ±50° 3D Twist (Denim)",
                        right_meta="Wins 3/4 Real Fabrics",
                        caption_cols=[(0.21, "Real 120 Hz MoCap (GT)", (28, 92, 168)), (0.50, f"Grinspun C⁰ ({t_c0:.1f} mm)", (185, 28, 28)), (0.80, f"Ours C¹ ({t_c1:.1f} mm)", (5, 122, 85))],
                        subtitle_line="The same curvature advantage holds on zero-shot ±50° 3D torsional twists across real woven textiles.",
                    ))
                else:
                    dec_f.append(_draw_minimal_tog_overlay(
                        fr, section_tag="6 · Real Chemistry Distillation Video · Unseen Outlet Hose Zero-Shot",
                        right_meta="0.855 IoU · 4.23 mm RMSE",
                        caption_cols=[(0.28, "Real Monocular Video Frame", (51, 65, 85)), (0.72, "Train Inlet (0.848) & Unseen Outlet Zero-Shot (0.855 IoU)", (5, 122, 85))],
                        subtitle_line="Silicone stiffness identified from one hose in a real distillation video transfers zero-shot to the unseen outlet hose at 0.855 IoU.",
                    ))
            decorated.append((key, dec_f))
        elif key in timed_subs:
            cues = timed_subs[key]
            n_f = len(frames)
            dec_f = []
            for idx, fr in enumerate(frames):
                cue_i = min(len(cues) - 1, int((idx / max(n_f, 1)) * len(cues)))
                dec_f.append(_draw_minimal_tog_overlay(
                    fr, section_tag=sec_tag, right_meta=r_meta, caption_cols=col_lbls, subtitle_line=cues[cue_i],
                ))
            decorated.append((key, dec_f))
        else:
            decorated.append((key, [_draw_minimal_tog_overlay(fr, section_tag=sec_tag, right_meta=r_meta, caption_cols=col_lbls, subtitle_line="") for fr in frames]))

    storyboard_keys = ["02_brazier", "03_knot", "04_cloth_pouch", "05_barb_lock", "06_lab_bench", "07_aniso_3dgs", "08_phystwin", "09_coltraro_fold", "10_coltraro_twist_and_lab"]
    sb_tiles: list[np.ndarray] = []

    total_frames = 0
    for c_idx, (key, seg) in enumerate(decorated):
        if key in storyboard_keys:
            pick = int(0.70 * len(seg)) if key != "10_coltraro_twist_and_lab" else int(0.35 * len(seg))
            sb_tiles.append(seg[pick].copy())

        start_i = xf if c_idx > 0 else 0
        end_i = len(seg) - xf if c_idx < len(decorated) - 1 else len(seg)
        seg_out_frames = (end_i - start_i) + (xf if c_idx < len(decorated) - 1 else 0)

        for fi in range(start_i, end_i):
            proc.stdin.write(seg[fi].tobytes())
            total_frames += 1
        if c_idx < len(decorated) - 1:
            nxt = decorated[c_idx + 1][1]
            for k in range(xf):
                alpha = float(k + 1) / float(xf + 1)
                blend = cv2.addWeighted(seg[len(seg) - xf + k], 1.0 - alpha, nxt[k], alpha, 0.0)
                proc.stdin.write(blend.tobytes())
                total_frames += 1

        # Align narration WAV cleanly inside this chapter's exact frame slot (0.35s lead-in silence)
        slot_samples = int(round((seg_out_frames / float(fps)) * sr))
        lead_samples = int(round(0.35 * sr))
        with wave.open(str(manifest[key]["wav"]), "rb") as wf:
            pcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).reshape(-1, 2)
        slot = np.zeros((slot_samples, 2), dtype=np.int16)
        n_copy = min(len(pcm), max(0, slot_samples - lead_samples))
        if n_copy > 0:
            slot[lead_samples : lead_samples + n_copy] = pcm[:n_copy]
        audio_chunks.append(slot)

    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg failed encoding pure-white TOG video")

    master_wav = p9 / "_tmp_master_narration.wav"
    all_pcm = np.vstack(audio_chunks)
    with wave.open(str(master_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(all_pcm.tobytes())

    final_mp4 = p9 / "HermiteTwin_Uni_SIGA2027_TOG_WhiteStudio_3Min_Narrated.mp4"
    subprocess.run(
        [
            str(FFMPEG_BIN), "-y",
            "-i", str(video_noaudio),
            "-i", str(master_wav),
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k",
            "-shortest", "-movflags", "+faststart",
            str(final_mp4),
        ],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
    )
    video_noaudio.unlink(missing_ok=True)
    master_wav.unlink(missing_ok=True)

    # Save crisp 3x3 visual verification storyboard
    sb = Image.new("RGB", (3 * 640, 3 * 360), (255, 255, 255))
    for i, tile in enumerate(sb_tiles[:9]):
        r, c = divmod(i, 3)
        sb.paste(Image.fromarray(cv2.resize(tile, (640, 360), interpolation=cv2.INTER_AREA)), (c * 640, r * 360))
    sb_p = p9 / "siga_p9_tog_white_3min_storyboard_3x3.png"
    sb.save(str(sb_p))

    return {
        "final_mp4": str(final_mp4),
        "storyboard_png": str(sb_p),
        "resolution": "1920x1080 (Pure-White TOG Studio @ 24 fps + 48 kHz Neural English Narration)",
        "total_frames": total_frames,
        "duration_s": round(total_frames / float(fps), 2),
        "size_mb": round(final_mp4.stat().st_size / (1024 * 1024), 2),
        "wall_time_s": round(time.perf_counter() - t0, 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scratch-root", type=Path, required=True)
    parser.add_argument("--render-reels", action="store_true")
    parser.add_argument("--edit-video", action="store_true")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()

    p9 = args.scratch_root / "siga_phase9_tog"
    p9.mkdir(parents=True, exist_ok=True)
    sum_p = p9 / "siga_p9_tog_cinema_summary.json"
    summary: dict[str, Any] = json.loads(sum_p.read_text(encoding="utf-8")) if sum_p.is_file() else {}

    if args.all or args.render_reels:
        summary["white_reels"] = render_all_white_studio_sequences(args.scratch_root)
    if args.all or args.edit_video:
        summary["tog_3min_narrated"] = assemble_tog_narrated_3min_video(args.scratch_root)

    sum_p.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
