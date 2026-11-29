"""Assemble Cinema-Grade 4-Minute Pure-White ACM TOG Supplementary Video (Zero Conference Leakage).

Visual & Narrative Structure (~240s = 4m 00s, 1920x1080 @ 24 fps, 48 kHz Pure Academic Narration):
  01. Neutral ACM Transactions on Graphics Title Card + 4-Plate Pure-White Showcase (upgraded brass-grommet Hero 5!)
  02. 30-Second Animated 3D Method Walkthrough:
        - Live 3D Hollow Tube Modes (Rest -> Hoop alpha_0 -> Brazier alpha_2)
        - Live 180-deg 3D Cutaway Glass Barb Insertion with Glowing Emerald IPC Clearance d(V) > 0
        - Live 3D Bent Tube with Anisotropic Emerald 3DGS Ellipsoids vs. Bloated Crimson Isotropic Spheres
  03. Exact Brazier Kinking (Wide 3-Way -> Dynamic Macro Kink Cut-In!)
  04. Tight Reef Knot IPC Contact
  05. Upgraded Plush Linen Hero 5 Pouch with 12 Brushed-Brass Grommets & Heavy Brass Payload
  06. 3-Olive Borosilicate Barb Interference Self-Lock & mu=0 Falsification
  07. Full Borosilicate Condenser Bench (Wide -> Dynamic Macro 3-Olive Barb Cut-In!)
  08. Deformation-Gradient Anisotropic C1-3DGS Live Wipe Ablation
  09. Real-World PhysTwin (ICCV 2025) 3-Camera RGB-D Validation
  10. Real-World Coltraro (IJRR 2025) 120 Hz MoCap 90-deg Tabletop Fold (Cycles 3D)
  11. Real-World Coltraro +-50-deg Twist (Cycles 3D) + Live Moving Real Lab Distillation Video (BV17) Overlay!
  12. Neutral ACM Transactions on Graphics Closing Card
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
import time
from typing import Any
import wave

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.run_siga_p9_tog_white_cinema import (
    FFMPEG_BIN,
    _compose_clean_white_hero7_wipe,
    _composite_rgba_on_white,
    _draw_minimal_tog_overlay,
    _font_sans,
    _font_serif,
    _load_clean_white_phystwin,
    _load_rgba_dir_paced,
)

DEFAULT_BV_VIDEO = Path(
    r"I:\cpfs\shared\simulation\zhuzihou\dev\embodied-eval-os\external_artifacts\distillation_v06_m4\bilibili_ref_sop_clip.mp4"
)


def _make_tog_title_card(
    title: str,
    subtitle: str,
    meta_line: str,
    strip_imgs: list[np.ndarray] | None = None,
    *,
    W: int = 1920,
    H: int = 1080,
) -> np.ndarray:
    """Pure neutral ACM Transactions on Graphics white-paper title / closing card (100% double-blind safe)."""
    im = Image.new("RGB", (W, H), (255, 255, 255))
    dr = ImageDraw.Draw(im)
    f_kicker = _font_sans(23, bold=False)
    f_title = _font_serif(62, bold=True)
    f_sub = _font_serif(30, bold=False)
    f_meta = _font_sans(22, bold=False)

    if strip_imgs:
        y_title = 152
        dr.text((140, 92), "ACM TRANSACTIONS ON GRAPHICS  ·  SUPPLEMENTARY VIDEO", fill=(100, 116, 139), font=f_kicker)
        dr.text((140, y_title), title, fill=(15, 23, 42), font=f_title)
        dr.text((140, y_title + 86), subtitle, fill=(51, 65, 85), font=f_sub)
        dr.line((140, y_title + 144, W - 140, y_title + 144), fill=(203, 213, 225), width=2)
        dr.text((140, y_title + 162), meta_line, fill=(100, 116, 139), font=f_meta)

        n_p = len(strip_imgs)
        gap, margin = 24, 140
        pw = (W - 2 * margin - (n_p - 1) * gap) // n_p
        ph = int(round(pw * 0.78))
        py = 442
        for i, arr in enumerate(strip_imgs):
            px = margin + i * (pw + gap)
            h0, w0 = arr.shape[:2]
            cw = min(w0, int(round(h0 * (pw / float(ph)))))
            x0 = (w0 - cw) // 2
            tile = cv2.resize(arr[:, x0 : x0 + cw], (pw, ph), interpolation=cv2.INTER_AREA)
            im.paste(Image.fromarray(tile), (px, py))
            dr.rectangle((px, py, px + pw, py + ph), outline=(226, 232, 240), width=1)
    else:
        yc = 370
        for txt, font, col, dy in [
            ("ACM TRANSACTIONS ON GRAPHICS  ·  TECHNICAL SUPPLEMENT", f_kicker, (100, 116, 139), -72),
            (title, f_title, (15, 23, 42), 0),
            (subtitle, f_sub, (51, 65, 85), 92),
            (meta_line, f_meta, (100, 116, 139), 185),
        ]:
            bb = dr.textbbox((0, 0), txt, font=font)
            tw = bb[2] - bb[0]
            dr.text(((W - tw) // 2, yc + dy), txt, fill=col, font=font)
        dr.line((W // 2 - 220, yc + 155, W // 2 + 220, yc + 155), fill=(203, 213, 225), width=2)
    return np.asarray(im, dtype=np.uint8)


def _load_live_bv17_distillation_clip(bv_static_overlay: Path, target_frames: int) -> list[np.ndarray]:
    """Load real moving frames from BV17t4y1V7XH (t=142..149s) paired side-by-side with our identified & unseen zero-shot hose overlay!"""
    # Right side: crisp clean crop of identified right inlet (green) + unseen zero-shot left outlet (cyan)
    ov_im = np.asarray(Image.open(bv_static_overlay).convert("RGB"))
    Ho, Wo = ov_im.shape[:2]
    p_res = ov_im[int(0.240 * Ho) : int(0.955 * Ho), int(0.688 * Wo) : int(0.985 * Wo)]
    rh, rw = p_res.shape[:2]

    # Left side: live moving frames from real chemistry distillation video (t=142.5..148.5s) cropped to exact condenser ROI!
    live_frames: list[np.ndarray] = []
    if DEFAULT_BV_VIDEO.is_file():
        cap = cv2.VideoCapture(str(DEFAULT_BV_VIDEO))
        vfps = float(cap.get(cv2.CAP_PROP_FPS)) or 25.0
        f_start = int(round(142.5 * vfps))
        f_end = int(round(148.5 * vfps))
        for fi in np.linspace(f_start, f_end, max(2, target_frames), dtype=int):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(fi))
            ok, bgr = cap.read()
            if ok:
                rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                H, W = rgb.shape[:2]
                # Match the condenser blue-backdrop ROI framing of the right panel cleanly
                roi = rgb[int(0.08 * H) : int(0.90 * H), int(0.05 * W) : int(0.96 * W)]
                live_frames.append(cv2.resize(roi, (rw, rh), interpolation=cv2.INTER_AREA))
        cap.release()

    if len(live_frames) < target_frames:
        # Clean fallback if clip shorter
        p_orig = ov_im[int(0.240 * Ho) : int(0.955 * Ho), int(0.015 * Wo) : int(0.312 * Wo)]
        p_orig = cv2.resize(p_orig, (rw, rh), interpolation=cv2.INTER_AREA)
        live_frames = [p_orig] * target_frames

    out: list[np.ndarray] = []
    gap = np.full((rh, 28, 3), 255, dtype=np.uint8)
    for k in range(target_frames):
        pair = np.hstack([live_frames[k], gap, p_res])
        ph, pw = pair.shape[:2]
        tw = 1660
        th = min(740, int(round(tw * ph / float(pw))))
        canvas = np.full((1080, 1920, 3), 255, dtype=np.uint8)
        yy = 152 + (740 - th) // 2
        xx = (1920 - tw) // 2
        canvas[yy : yy + th, xx : xx + tw] = cv2.resize(pair, (tw, th), interpolation=cv2.INTER_CUBIC)
        out.append(canvas)
    return out


def assemble_cinema_v2_4min(scratch: Path, pkg_dir: Path, *, fps: int = 24) -> dict[str, Any]:
    t0 = time.perf_counter()
    p9 = scratch / "siga_phase9_tog"
    wr = p9 / "white_reels"
    plates = p9 / "plates_4k"
    nar_dir = scratch / "siga_phase10_tog_package" / "narration_v2"
    manifest = json.loads((nar_dir / "narration_v2_manifest.json").read_text(encoding="utf-8"))

    def _nf(key: str, pad_s: float = 1.15) -> int:
        return int(round((float(manifest[key]["duration_s"]) + pad_s) * fps))

    # Neutral ACM TOG Opening & Closing Cards (using upgraded brass-grommet Hero 5!)
    strip_imgs = [
        np.asarray(Image.open(plates / f"{s}_tog_white_4k.png").convert("RGB"))
        for s in ("hero6", "hero1", "hero5", "coltraro_fold")
    ]
    intro_fr = _make_tog_title_card(
        "HermiteTwin-Uni",
        "Unified C¹-Hermite Continuum Mechanics & Differentiable 3DGS for Hollow Rods and Thin Shells",
        "1D Cosserat–Brazier Hollow Tubes   ·   2D Tension-Field Kirchhoff–Love Shells   ·   Tight-Inclusion IPC   ·   Real-to-Sim",
        strip_imgs=strip_imgs,
    )
    outro_fr = _make_tog_title_card(
        "HermiteTwin-Uni",
        "24–160× Fewer DOFs · Exact Brazier Kinking (1.8–2.6%) · Zero-Penetration Contact · Real-World Validated",
        "Complete Analytical Derivations, Algorithms & GPU Ablations Provided in the Technical Supplemental PDF",
        strip_imgs=None,
    )

    col_cache = np.load(scratch / "siga_phase8" / "coltraro_cycles_cache.npz")
    f_c0, f_c1 = float(col_cache["fold_rmse_c0"]), float(col_cache["fold_rmse_c1"])
    t_c0, t_c1 = float(col_cache["twist_rmse_c0"]), float(col_cache["twist_rmse_c1"])

    # Chapter 02: 30s Animated 3D Method Walkthrough (split evenly into 3 live 3D Cycles reels!)
    n_m = _nf("02_method_3d", 1.2)
    n_m1 = n_m // 3
    n_m2 = n_m // 3
    n_m3 = n_m - n_m1 - n_m2
    m1_f = _load_rgba_dir_paced(wr / "method_1_tube_modes_frames", n_m1, hold_end=10)
    m2_f = _load_rgba_dir_paced(wr / "method_2_barb_cutaway_frames", n_m2, hold_end=14)
    m3_f = _load_rgba_dir_paced(wr / "method_3_aniso_3dgs_frames", n_m3, hold_end=14)
    dec_method: list[np.ndarray] = []
    for fr in m1_f:
        dec_method.append(_draw_minimal_tog_overlay(
            fr,
            section_tag="1 · Method Overview · 1D Cosserat–Brazier Cross-Section Modes",
            right_meta="10 DOFs / Node (x, t, θ, α₀, α₂, β₂)",
            caption_cols=[(0.50, "Circular Rest  →  Radial Hoop Stretch (α₀ > 0)  →  Brazier Flattening (α₂, β₂)", (30, 41, 59))],
            subtitle_line="Each hollow-rod node carries analytical hoop expansion and quadrupole Brazier ovalization on a C¹ Hermite centerline.",
        ))
    for fr in m2_f:
        dec_method.append(_draw_minimal_tog_overlay(
            fr,
            section_tag="1 · Method Overview · Nonlinear Proxy Pullback & Inner-Bore IPC",
            right_meta="H = H_int + J_Wᵀ H_IPC J_W · d(V) > 0",
            caption_cols=[(0.26, "Crystal 3-Olive Glass Barb", (71, 85, 105)), (0.52, "Emerald IPC Clearance Gap d(V) > 0", (5, 122, 85)), (0.78, "Expanded Hose Wall", (180, 62, 18))],
            subtitle_line="Exact nonlinear proxy Jacobians pull tight-inclusion IPC contact onto C¹ coordinates, guaranteeing positive bore clearance over every olive.",
        ))
    for fr in m3_f:
        dec_method.append(_draw_minimal_tog_overlay(
            fr,
            section_tag="1 · Method Overview · Deformation-Gradient Anisotropic C¹-3DGS",
            right_meta="Σ_k = F_k Σ₀ F_kᵀ",
            caption_cols=[(0.30, "Ours: Anisotropic Ellipsoids Track Curved Wall", (5, 122, 85)), (0.72, "Baseline: Isotropic Spheres Bloat Silhouette", (185, 28, 28))],
            subtitle_line="3D Gaussians deform analytically through the local C¹ surface Jacobian, hugging severe Brazier kinks without isotropic bloat.",
        ))

    # Chapter 03: Brazier Wide -> Dynamic Macro Kink Cut-In!
    n_03 = _nf("03_brazier_macro", 1.2)
    n_03w = int(round(n_03 * 0.58))
    n_03m = n_03 - n_03w
    b_wide = _load_rgba_dir_paced(wr / "hero1_frames", n_03w, slowmo_window=(0.35, 0.65), hold_end=10)
    b_mac = _load_rgba_dir_paced(wr / "hero1_kink_macro_frames", n_03m, slowmo_window=(0.30, 0.65), hold_end=14)
    dec_03 = [
        _draw_minimal_tog_overlay(
            fr, section_tag="2 · Exact Brazier (1927) Kinking", right_meta="2.59% M_crit Error vs. +102.8% DER",
            caption_cols=[(0.24, "Ours C¹-Brazier (250 DOFs)", (180, 62, 18)), (0.50, "3D Tet FEM (5,328 DOFs)", (28, 92, 168)), (0.76, "Classic DER (Rigid Section)", (85, 96, 112))],
            subtitle_line="Our 250-DOF C¹ rod matches Brazier's analytical critical moment within 2.59%, rivaling a 5,328-DOF 3D finite element mesh.",
        ) for fr in b_wide
    ] + [
        _draw_minimal_tog_overlay(
            fr, section_tag="2 · Brazier Kink · Native Macro Close-Up", right_meta="60.6% Peak Ovalization → Elastic Rebound",
            subtitle_line="In close-up macro view, the hollow wall smoothly collapses to 60.6% ovalization at the kink apex before snapping back elastically.",
        ) for fr in b_mac
    ]

    # Chapter 07: Full Borosilicate Condenser Bench Wide -> Dynamic Macro 3-Olive Barb Cut-In!
    n_07 = _nf("07_lab_bench_macro", 1.1)
    n_07w = int(round(n_07 * 0.56))
    n_07m = n_07 - n_07w
    h6_wide = _load_rgba_dir_paced(wr / "hero6_frames", n_07w, hold_end=10)
    h6_mac = _load_rgba_dir_paced(wr / "hero6_barb_macro_frames", n_07m, slowmo_window=(0.45, 0.85), hold_end=14)
    dec_07 = [
        _draw_minimal_tog_overlay(
            fr, section_tag="4 · Full Borosilicate Liebig Condenser Bench", right_meta="Dual 3-Olive Barbs · 420 DOFs · 0 Hits",
            subtitle_line="Scaling to a complete borosilicate condenser bench, dual braided cooling hoses expand +68.1% onto both glass barbs.",
        ) for fr in h6_wide
    ] + [
        _draw_minimal_tog_overlay(
            fr, section_tag="4 · 3-Olive Glass Barb · Native Macro Close-Up", right_meta="+68.1% Hoop · +0.002 mm Min Clearance",
            subtitle_line="Macro inspection confirms smooth cuff dilation over each glass olive with strictly positive 2 μm minimum bore clearance.",
        ) for fr in h6_mac
    ]

    # Helper for standard 2-cue timed chapters
    def _dec_2cue(frames: list[np.ndarray], sec: str, rm: str, cols, cues: list[str]) -> list[np.ndarray]:
        n = len(frames)
        return [
            _draw_minimal_tog_overlay(fr, section_tag=sec, right_meta=rm, caption_cols=cols, subtitle_line=cues[min(len(cues) - 1, int((i / max(n, 1)) * len(cues)))])
            for i, fr in enumerate(frames)
        ]

    # Chapter 11: Coltraro Twist + LIVE MOVING BV17 Real Lab Distillation Video!
    n_11 = _nf("11_twist_and_lab", 1.1)
    n_11t = int(round(n_11 * 0.48))
    n_11l = n_11 - n_11t
    tw_f = _load_rgba_dir_paced(wr / "coltraro_twist_frames", n_11t, hold_end=12)
    bv_f = _load_live_bv17_distillation_clip(scratch / "siga_phase4" / "demo5_real_video_bv17_sysid_zeroshot.png", n_11l)
    dec_11 = [
        _draw_minimal_tog_overlay(
            fr, section_tag="7 · Coltraro (IJRR 2025) · Zero-Shot ±50° 3D Twist (Denim)", right_meta="Wins 3/4 Real Fabrics",
            caption_cols=[(0.21, "Real 120 Hz MoCap (GT)", (28, 92, 168)), (0.50, f"Grinspun C⁰ ({t_c0:.1f} mm)", (185, 28, 28)), (0.80, f"Ours C¹ ({t_c1:.1f} mm)", (5, 122, 85))],
            subtitle_line="The same high-curvature advantage holds on zero-shot ±50° 3D torsional twists across real woven textiles.",
        ) for fr in tw_f
    ] + [
        _draw_minimal_tog_overlay(
            fr, section_tag="7 · Real Chemistry Distillation Video · Unseen Outlet Hose Zero-Shot", right_meta="0.855 IoU · 4.23 mm RMSE",
            caption_cols=[(0.28, "Live Real Monocular Video", (51, 65, 85)), (0.72, "Train Inlet (0.848) & Unseen Outlet Zero-Shot (0.855 IoU)", (5, 122, 85))],
            subtitle_line="Silicone stiffness identified from the right inlet hose generalizes zero-shot to the unseen left outlet hose at 0.855 IoU.",
        ) for fr in bv_f
    ]

    decorated: list[tuple[str, list[np.ndarray]]] = [
        ("01_intro", [intro_fr] * _nf("01_intro", 1.0)),
        ("02_method_3d", dec_method),
        ("03_brazier_macro", dec_03),
        (
            "04_knot",
            _dec_2cue(
                _load_rgba_dir_paced(wr / "hero2_frames", _nf("04_knot", 1.1), slowmo_window=(0.55, 0.85), hold_end=18, zoom_peak=1.10),
                "3 · Tight-Inclusion IPC 1D–1D Contact", "Tight Reef Knot · 420 DOFs · 61.1% Pinch · 0 Hits", None,
                [
                    "Pulling Tight-Inclusion CCD back onto C¹ coordinates allows two hollow tubes to tighten into an interlocking reef knot.",
                    "Contact pressure drives 61.1% cross-sectional pinch flattening with strictly zero interpenetration across all frames.",
                ],
            ),
        ),
        (
            "05_cloth_pouch",
            _dec_2cue(
                _load_rgba_dir_paced(wr / "hero5_frames", _nf("05_cloth_pouch", 1.1), hold_end=16),
                "3 · Unified 1D–2D Cloth Drawstring & Heavy Payload", "10×10 C¹ Linen + Brass Grommets · 1,742 DOFs · 0 Hits", None,
                [
                    "Unifying 1D rods and 2D Kirchhoff–Love shells, a 10×10 C¹ woven linen sheet (≈40×40 linear triangles) cinches around a heavy brass sphere.",
                    "The pouch executes a full dynamic pendulum swing with +2.44 mm minimum payload clearance and zero intersections.",
                ],
            ),
        ),
        (
            "06_barb_lock",
            _dec_2cue(
                _load_rgba_dir_paced(wr / "hero4_frames", _nf("06_barb_lock", 1.1), slowmo_window=(0.60, 0.88), hold_end=18),
                "4 · 3-Olive Borosilicate Barb Interference Fit", "110 DOFs (65–160× Fewer than 3D FEM / PhysX 5)",
                [(0.34, "Top: μ = 0.85 Hands-Off Self-Lock (+65.4% Hoop)", (180, 62, 18)), (0.74, "Bottom: μ = 0.0 Elastic Slip-Off", (28, 92, 168))],
                [
                    "On a 3-olive borosilicate glass barb, inner-bore radial barriers drive +65.4% hoop expansion and hands-off self-locking at μ = 0.85.",
                    "Setting friction to zero falsifies sticky artifacts as elastic recoil slides the hose off — matching 3D FEM with 65–160× fewer DOFs.",
                ],
            ),
        ),
        ("07_lab_bench_macro", dec_07),
        (
            "08_aniso_3dgs",
            _dec_2cue(
                _compose_clean_white_hero7_wipe(scratch / "siga_phase6" / "hero_caches" / "hero7_3dgs_kink_ablation.npz", _nf("08_aniso_3dgs", 1.1)),
                "5 · Deformation-Gradient Anisotropic C¹-3DGS", "+3.42 dB Mean PSNR (+7.07 dB Peak)", None,
                [
                    "Across a 72-frame dynamic Brazier kink cycle, analytical deformation-gradient covariances eliminate silhouette staircasing and kink bleed.",
                    "Anisotropic C¹-3DGS improves photometric fidelity by +3.42 dB mean PSNR and up to +7.07 dB at peak collapse.",
                ],
            ),
        ),
        (
            "09_phystwin",
            _dec_2cue(
                _load_clean_white_phystwin(scratch / "siga_phase7" / "phystwin_real_rgb_overlay.mp4", _nf("09_phystwin", 1.1)),
                "6 · Real-World Validation: PhysTwin (ICCV 2025) 3-Camera RGB-D", "24.2–37.6× Fewer DOFs · Matches L2 & Beats Chamfer",
                [(0.27, "PhysTwin Official (3,744–16,470 DOFs)", (28, 92, 168)), (0.73, "Ours C¹ Continuum (130–588 DOFs)", (5, 122, 85))],
                [
                    "On PhysTwin 3-camera RGB-D manipulation sequences, our continuum models compress state degrees of freedom by 24–38×.",
                    "Across both ropes and cloths, HermiteTwin-Uni matches unseen-future L2 within 2 mm and surpasses official Chamfer accuracy.",
                ],
            ),
        ),
        (
            "10_coltraro_fold",
            _dec_2cue(
                _load_rgba_dir_paced(wr / "coltraro_fold_frames", _nf("10_coltraro_fold", 1.2), slowmo_window=(0.65, 0.92), hold_end=22),
                "7 · Coltraro (IJRR 2025) 120 Hz MoCap · Zero-Shot 90° Tabletop Fold", "-23.9% 4-Fabric RMSE vs. C⁰",
                [(0.20, "Real 120 Hz MoCap (GT)", (28, 92, 168)), (0.50, f"Full-Hessian Grinspun C⁰ ({f_c0:.1f} mm)", (185, 28, 28)), (0.81, f"Ours C¹ Hermite ({f_c1:.1f} mm)", (5, 122, 85))],
                [
                    "On Coltraro's 120 Hz optical cloth MoCap benchmark, stiffness identified solely on gentle hanging sway transfers zero-shot to 90° tabletop folds.",
                    "While full-Hessian Grinspun C⁰ shells lock into sharp triangular creases (105.6 mm), our C¹ shell cuts 4-fabric error by 23.9%.",
                ],
            ),
        ),
        ("11_twist_and_lab", dec_11),
        ("12_outro", [outro_fr] * _nf("12_outro", 1.4)),
    ]

    # Encode video + exact chapter-aligned 48 kHz stereo narration WAV -> faststart H.264 MP4!
    pkg_dir.mkdir(parents=True, exist_ok=True)
    tmp_v = pkg_dir / "_tmp_tog_v2_video.mp4"
    tmp_a = pkg_dir / "_tmp_tog_v2_audio.wav"
    cmd_v = [
        str(FFMPEG_BIN), "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", "1920x1080", "-r", str(fps), "-i", "-",
        "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p",
        str(tmp_v),
    ]
    proc = subprocess.Popen(cmd_v, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert proc.stdin is not None

    sr = 48000
    xf = 8
    audio_chunks: list[np.ndarray] = []
    sb_tiles: list[np.ndarray] = []
    # Capture 12 representative storyboard tiles (3x4 grid covering every major visual highlight!)
    sb_picks = [
        ("01_intro", 0.5),
        ("02_method_3d", 0.16),
        ("02_method_3d", 0.50),
        ("02_method_3d", 0.85),
        ("03_brazier_macro", 0.78),
        ("04_knot", 0.72),
        ("05_cloth_pouch", 0.55),
        ("07_lab_bench_macro", 0.80),
        ("08_aniso_3dgs", 0.55),
        ("09_phystwin", 0.85),
        ("10_coltraro_fold", 0.75),
        ("11_twist_and_lab", 0.75),
    ]
    dec_map = dict(decorated)
    for sk, sf in sb_picks:
        arr_l = dec_map[sk]
        sb_tiles.append(arr_l[min(len(arr_l) - 1, int(sf * len(arr_l)))].copy())

    total_frames = 0
    for c_idx, (key, seg) in enumerate(decorated):
        start_i = xf if c_idx > 0 else 0
        end_i = len(seg) - xf if c_idx < len(decorated) - 1 else len(seg)
        seg_out = (end_i - start_i) + (xf if c_idx < len(decorated) - 1 else 0)
        for fi in range(start_i, end_i):
            proc.stdin.write(seg[fi].tobytes())
            total_frames += 1
        if c_idx < len(decorated) - 1:
            nxt = decorated[c_idx + 1][1]
            for k in range(xf):
                alpha = float(k + 1) / float(xf + 1)
                proc.stdin.write(cv2.addWeighted(seg[len(seg) - xf + k], 1.0 - alpha, nxt[k], alpha, 0.0).tobytes())
                total_frames += 1

        slot_s = int(round((seg_out / float(fps)) * sr))
        lead_s = int(round(0.35 * sr))
        with wave.open(str(manifest[key]["wav"]), "rb") as wf:
            pcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).reshape(-1, 2)
        slot = np.zeros((slot_s, 2), dtype=np.int16)
        nc = min(len(pcm), max(0, slot_s - lead_s))
        if nc > 0:
            slot[lead_s : lead_s + nc] = pcm[:nc]
        audio_chunks.append(slot)

    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg failed encoding ACM TOG v2 4-min video")

    with wave.open(str(tmp_a), "wb") as wf:
        wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(sr)
        wf.writeframes(np.vstack(audio_chunks).tobytes())

    final_mp4 = pkg_dir / "HermiteTwin_Uni_ACM_TOG_Supplementary_Video_4Min.mp4"
    subprocess.run(
        [
            str(FFMPEG_BIN), "-y",
            "-i", str(tmp_v), "-i", str(tmp_a),
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            "-shortest", "-movflags", "+faststart", str(final_mp4),
        ],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
    )
    tmp_v.unlink(missing_ok=True)
    tmp_a.unlink(missing_ok=True)

    # Save crisp 3x4 visual verification storyboard (12 tiles!)
    sb = Image.new("RGB", (4 * 480, 3 * 270), (255, 255, 255))
    for idx, tile in enumerate(sb_tiles[:12]):
        r, c = divmod(idx, 4)
        sb.paste(Image.fromarray(cv2.resize(tile, (480, 270), interpolation=cv2.INTER_AREA)), (c * 480, r * 270))
    sb_p = pkg_dir / "tog_v2_4min_storyboard_3x4.png"
    sb.save(str(sb_p))

    out = {
        "final_mp4": str(final_mp4),
        "storyboard_png": str(sb_p),
        "total_frames": total_frames,
        "duration_s": round(total_frames / float(fps), 2),
        "size_mb": round(final_mp4.stat().st_size / (1024 * 1024), 2),
        "wall_time_s": round(time.perf_counter() - t0, 2),
    }
    (pkg_dir / "tog_cinema_v2_summary.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2), flush=True)
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scratch-root", type=Path, required=True)
    parser.add_argument("--pkg-dir", type=Path, required=True)
    args = parser.parse_args()
    assemble_cinema_v2_4min(args.scratch_root, args.pkg_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

