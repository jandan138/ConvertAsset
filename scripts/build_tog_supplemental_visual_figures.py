"""Build All 7 Visual-First Museum-Grade ACM TOG Supplemental Figures (figS1–figS7).

Every figure follows strict ACM Transactions on Graphics pure-white editorial design:
  - Pure #FFFFFF studio canvas, STIXGeneral serif typography, Morandi scientific palette.
  - Combines high-resolution Blender 4.4.3 Cycles OptiX pure-white 3D plates, temporal
    filmstrips, circular 4K macro loupes, real-world RGB-D/video frames, and despined plots.
  - Saves both 300-DPI PNG (for mandatory visual audit) and print-ready vector/300-DPI PDF.

Figures generated into `paper/figures/`:
  1. figS1_3d_mechanics_gallery       — Page-1 4-sculpture 3D mechanics visual banner (Eqs. S1–S15)
  2. figS2_hero_temporal_filmstrips   — 4 hero scenes x 5 timestamps pure-white Cycles filmstrips
  3. figS3_barb_phase_and_macro       — Hero 4 dynamic filmstrip + 4K macro loupe + mu phase plots
  4. figS4_tension_field_visual_ablation — NEW 4-way Cycles 3D cloth render + gamma_c sweep curves
  5. figS5_brazier_thickness_scaling  — NEW 3-way Cycles 3D tube wall-thickness strip + h/R scaling
  6. figS6_phystwin_4x4_real_gallery  — 4 real PhysTwin episodes x 4 RealSense D455 frames (Ours vs PT)
  7. figS7_coltraro_and_lab_gallery   — Coltraro 90-deg fold + +/-50-deg twist filmstrips + BV17 3-stage
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import cv2
import matplotlib

matplotlib.use("Agg")
import matplotlib.patches as patches
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image

# ── ACM TOG Museum-Grade Editorial Style Tokens ──────────────────────────────
C_OURS = "#1b785c"    # Morandi emerald
C_STEEL = "#285f94"   # Steel sapphire
C_BRICK = "#b5453c"   # Terracotta / crimson
C_AMBER = "#c06c2b"   # Warm ochre
C_DARK = "#1a202c"    # Deep editorial charcoal
C_MUTED = "#475569"   # Secondary slate text
C_RULE = "#dbe2ea"    # Hairline editorial divider
C_GRID = "#edf2f7"    # Whisper-light plot grid

plt.rcParams.update({
    "font.family": "serif",
    "font.serif": ["STIXGeneral", "DejaVu Serif", "Times New Roman"],
    "mathtext.fontset": "stix",
    "axes.edgecolor": "#94a3b8",
    "axes.linewidth": 0.75,
    "axes.labelcolor": C_DARK,
    "axes.titlesize": 9.6,
    "axes.titleweight": "bold",
    "axes.labelsize": 8.6,
    "xtick.labelsize": 7.9,
    "ytick.labelsize": 7.9,
    "xtick.color": C_DARK,
    "ytick.color": C_DARK,
    "legend.fontsize": 7.6,
    "grid.color": C_GRID,
    "grid.linewidth": 0.65,
    "figure.facecolor": "#ffffff",
    "axes.facecolor": "#ffffff",
    "savefig.facecolor": "#ffffff",
})


def _despine(ax: plt.Axes) -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#94a3b8")
    ax.spines["bottom"].set_color("#94a3b8")
    ax.tick_params(length=3.2, width=0.75, colors=C_DARK)


def _save_fig(fig: plt.Figure, out_dir: Path, stem: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_dir / f"{stem}.png", dpi=300, facecolor="#ffffff", bbox_inches="tight", pad_inches=0.06)
    fig.savefig(out_dir / f"{stem}.pdf", dpi=300, facecolor="#ffffff", bbox_inches="tight", pad_inches=0.06)
    plt.close(fig)
    print(f"  [Saved] {stem}.png + {stem}.pdf", flush=True)


def _load_white_rgb(path: Path) -> np.ndarray:
    """Load an RGB or transparent-RGBA Blender Cycles plate cleanly composited over pure #FFFFFF."""
    im = Image.open(path).convert("RGBA")
    bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
    comp = Image.alpha_composite(bg, im).convert("RGB")
    return np.asarray(comp)


def _tight_white_bbox(img: np.ndarray, thresh: int = 247, pad_frac: float = 0.04) -> tuple[int, int, int, int]:
    """Compute tight bounding box (x0, y0, x1, y1) of non-white subject pixels."""
    H, W = img.shape[:2]
    mask = np.any(img < thresh, axis=2)
    ys = np.where(mask.any(axis=1))[0]
    xs = np.where(mask.any(axis=0))[0]
    if len(ys) == 0 or len(xs) == 0:
        return 0, 0, W, H
    y0, y1 = int(ys[0]), int(ys[-1]) + 1
    x0, x1 = int(xs[0]), int(xs[-1]) + 1
    pw = max(4, int((x1 - x0) * pad_frac))
    ph = max(4, int((y1 - y0) * pad_frac))
    return max(0, x0 - pw), max(0, y0 - ph), min(W, x1 + pw), min(H, y1 + ph)


def _crop_to_aspect(img: np.ndarray, target_aspect: float, *, bbox: tuple[int, int, int, int] | None = None, pad_frac: float = 0.05) -> np.ndarray:
    """Crop a pure-white Cycles frame around its subject bbox to match `target_aspect = W/H`, padding with #FFFFFF if needed."""
    H, W = img.shape[:2]
    x0, y0, x1, y1 = bbox if bbox is not None else _tight_white_bbox(img, pad_frac=pad_frac)
    bw, bh = max(1, x1 - x0), max(1, y1 - y0)
    cx, cy = 0.5 * (x0 + x1), 0.5 * (y0 + y1)
    if bw / bh < target_aspect:
        new_w = int(round(bh * target_aspect))
        new_h = bh
    else:
        new_w = bw
        new_h = int(round(bw / target_aspect))
    nx0 = int(round(cx - 0.5 * new_w))
    ny0 = int(round(cy - 0.5 * new_h))
    nx1 = nx0 + new_w
    ny1 = ny0 + new_h
    canvas = np.full((new_h, new_w, 3), 255, dtype=np.uint8)
    sx0, sy0 = max(0, nx0), max(0, ny0)
    sx1, sy1 = min(W, nx1), min(H, ny1)
    dx0, dy0 = sx0 - nx0, sy0 - ny0
    if sx1 > sx0 and sy1 > sy0:
        canvas[dy0 : dy0 + (sy1 - sy0), dx0 : dx0 + (sx1 - sx0)] = img[sy0:sy1, sx0:sx1]
    return canvas


def _union_bbox_for_frames(frames: list[np.ndarray], thresh: int = 246, pad_frac: float = 0.045) -> tuple[int, int, int, int]:
    """Compute a single consistent union bounding box across all frames in a temporal filmstrip row."""
    H, W = frames[0].shape[:2]
    x0, y0, x1, y1 = W, H, 0, 0
    for fr in frames:
        fx0, fy0, fx1, fy1 = _tight_white_bbox(fr, thresh=thresh, pad_frac=0.0)
        x0 = min(x0, fx0); y0 = min(y0, fy0); x1 = max(x1, fx1); y1 = max(y1, fy1)
    if x1 <= x0 or y1 <= y0:
        return 0, 0, W, H
    pw = max(6, int((x1 - x0) * pad_frac))
    ph = max(6, int((y1 - y0) * pad_frac))
    return max(0, x0 - pw), max(0, y0 - ph), min(W, x1 + pw), min(H, y1 + ph)


def _crop_dark_framed_photo(rgb: np.ndarray, cx: int, cy: int, dark_thresh: float = 34.0) -> np.ndarray:
    """Cleanly extract a real photograph pane embedded inside a dark navy canvas without a single dark border pixel."""
    H, W = rgb.shape[:2]
    gray = rgb.mean(axis=2)
    y0 = cy
    while y0 > 0 and gray[y0, max(0, cx - 60) : min(W, cx + 60)].mean() > dark_thresh:
        y0 -= 1
    y1 = cy
    while y1 < H - 1 and gray[y1, max(0, cx - 60) : min(W, cx + 60)].mean() > dark_thresh:
        y1 += 1
    my0, my1 = min(y0 + 18, y1 - 1), max(y1 - 18, y0 + 2)
    x0 = cx
    while x0 > 0 and gray[my0:my1, x0].mean() > dark_thresh:
        x0 -= 1
    x1 = cx
    while x1 < W - 1 and gray[my0:my1, x1].mean() > dark_thresh:
        x1 += 1
    return rgb[y0 + 3 : y1 - 2, x0 + 3 : x1 - 2]


def _load_reel_frames(reel_dir: Path, indices: list[int]) -> list[np.ndarray]:
    all_pngs = sorted(reel_dir.glob("frame_*.png"))
    if not all_pngs:
        raise FileNotFoundError(f"No frame_*.png in {reel_dir}")
    out = []
    for idx in indices:
        i_clamped = max(0, min(len(all_pngs) - 1, idx))
        out.append(_load_white_rgb(all_pngs[i_clamped]))
    return out


# ==============================================================================
# Fig. S1 — Page-1 3D Mechanics Visual Banner (4 Pure-White Cycles Sculptures)
# ==============================================================================
def build_figS1(sc: Path, out_dir: Path) -> None:
    fig_dir = sc / "siga_phase9_tog" / "fig2_3d"
    items = [
        (
            fig_dir / "fig2_1a_tube_modes_white.png",
            "(a) Hollow-Rod Brazier Modes",
            r"$\lambda_\parallel(\zeta) = 1 - \frac{3}{2}\zeta\;\;(\zeta \leq 0.56)$",
            "Eqs. (S1)–(S4)",
            C_OURS,
        ),
        (
            fig_dir / "fig2_1b_shell_patch_white.png",
            r"(b) $C^1$ Shell & Exact Pipkin–Steigmann",
            r"$\mathbf{S} = \gamma_c \mathbf{S}_0 + (1-\gamma_c)\mathbf{S}_{\mathrm{PS}}(\mathbf{E})$",
            "Eqs. (S5)–(S8)",
            C_STEEL,
        ),
        (
            fig_dir / "fig2_2_barb_cutaway_white.png",
            "(c) Proxy IPC & Curved CCD",
            r"$\mathbf{H}_{\mathrm{IPC}}^{\mathrm{GN}} = \mathbf{J}_W^\top \mathbf{H}_V^{\mathrm{PSD}} \mathbf{J}_W$",
            "Eqs. (S9)–(S18)",
            C_AMBER,
        ),
        (
            fig_dir / "fig2_3_aniso_3dgs_white.png",
            r"(d) Aniso. $C^1$-3DGS & Adjoint",
            r"$\nabla_{\boldsymbol{\theta}}\mathcal{L} = \boldsymbol{\lambda}^\top \partial_{\boldsymbol{\theta}}\mathbf{g}$",
            "Eq. (S19) & Alg. 2",
            C_BRICK,
        ),
    ]

    fig = plt.figure(figsize=(12.6, 3.20), facecolor="#ffffff")
    pw = 0.236
    gap = 0.014
    x_starts = [0.008 + i * (pw + gap) for i in range(4)]

    # 1. Image axes FIRST (zorder=1)
    for i, (img_p, _, _, _, _) in enumerate(items):
        raw = _load_white_rgb(img_p)
        crop = _crop_to_aspect(raw, target_aspect=1.42, pad_frac=0.05)
        ax = fig.add_axes([x_starts[i], 0.145, pw, 0.675], zorder=1)
        ax.imshow(crop)
        ax.axis("off")

    # 2. Top transparent editorial annotation axes LAST (zorder=20)
    ov = fig.add_axes([0.0, 0.0, 1.0, 1.0], zorder=20)
    ov.patch.set_alpha(0.0)
    ov.set_xlim(0.0, 1.0); ov.set_ylim(0.0, 1.0); ov.axis("off")

    for i, (_, title, eq_str, badge, col) in enumerate(items):
        cx = x_starts[i] + 0.5 * pw
        # Thin Morandi top accent bar above each sculpture
        ov.plot([x_starts[i] + 0.015, x_starts[i] + pw - 0.015], [0.958, 0.958], color=col, lw=2.0, solid_capstyle="round")
        ov.text(cx, 0.915, title, ha="center", va="top", fontsize=9.2, fontweight="bold", color=C_DARK)
        ov.text(cx, 0.840, badge, ha="center", va="top", fontsize=7.6, color=col, fontweight="bold")
        ov.text(cx, 0.092, eq_str, ha="center", va="center", fontsize=8.8, color=C_DARK)
        if i < 3:
            vx = x_starts[i] + pw + 0.5 * gap
            ov.plot([vx, vx], [0.08, 0.94], color=C_RULE, lw=0.75)

    _save_fig(fig, out_dir, "figS1_3d_mechanics_gallery")


# ==============================================================================
# Fig. S2 — 4 Hero Dynamic Temporal Filmstrips (4 Scenes x 5 Pure-White Frames)
# ==============================================================================
def build_figS2(sc: Path, out_dir: Path) -> None:
    reels = sc / "siga_phase9_tog" / "white_reels"
    rows_spec = [
        (
            "Hero 1 · Brazier Kink & Rebound",
            "250 DOFs · 60.6% oval → 0.5% rebound · 0/96 isect.",
            reels / "hero1_frames",
            [0, 24, 48, 72, 95],
            C_OURS,
        ),
        (
            "Hero 4 · Interlocking Dual-Tube Clasp",
            "420 DOFs · 61.1% pinch ovalization · 0/64 isect.",
            reels / "hero2_frames",
            [0, 16, 32, 48, 63],
            C_AMBER,
        ),
        (
            "Hero 5 · 12-Grommet Linen Pouch",
            "1,742 DOFs · 1D–2D–Rigid IPC · +2.44 mm min gap",
            reels / "hero5_frames",
            [0, 24, 48, 72, 95],
            C_STEEL,
        ),
        (
            "Hero 6 · Borosilicate Lab Bench",
            "420 DOFs · Dual Barb +68.1% hoop · +2.0 μm clearance",
            reels / "hero6_frames",
            [0, 24, 48, 72, 95],
            C_BRICK,
        ),
    ]
    time_labels = [r"$t = 0.00$", r"$t = 0.25$", r"$t = 0.50$", r"$t = 0.75$", r"$t = 1.00$"]

    fig = plt.figure(figsize=(12.6, 8.10), facecolor="#ffffff")
    left_m = 0.012
    right_m = 0.992
    col_gap = 0.008
    n_cols = 5
    cw = (right_m - left_m - (n_cols - 1) * col_gap) / n_cols

    row_h = 0.184
    row_stride = 0.232
    top_y = 0.935

    # 1. Image axes FIRST
    for r_idx, (_, _, rdir, f_ids, _) in enumerate(rows_spec):
        frames = _load_reel_frames(rdir, f_ids)
        ubox = _union_bbox_for_frames(frames, thresh=246, pad_frac=0.035)
        y_bot = top_y - (r_idx + 1) * row_stride + 0.014
        for c_idx, fr in enumerate(frames):
            crop = _crop_to_aspect(fr, target_aspect=1.54, bbox=ubox)
            x0 = left_m + c_idx * (cw + col_gap)
            ax = fig.add_axes([x0, y_bot, cw, row_h], zorder=1)
            ax.imshow(crop)
            ax.axis("off")

    # 2. Overlay annotations LAST
    ov = fig.add_axes([0.0, 0.0, 1.0, 1.0], zorder=20)
    ov.patch.set_alpha(0.0)
    ov.set_xlim(0.0, 1.0); ov.set_ylim(0.0, 1.0); ov.axis("off")

    # Clean horizontal timeline bar across the top
    ov.plot([left_m + 0.02, right_m - 0.02], [0.960, 0.960], color="#cbd5e1", lw=1.0)
    for c_idx, t_lbl in enumerate(time_labels):
        cx = left_m + c_idx * (cw + col_gap) + 0.5 * cw
        ov.plot([cx], [0.960], "o", color=C_OURS, ms=4.5)
        ov.text(cx, 0.973, t_lbl, ha="center", va="bottom", fontsize=8.8, fontweight="bold", color=C_DARK)

    for r_idx, (r_title, r_sub, _, _, col) in enumerate(rows_spec):
        y_hdr = top_y - r_idx * row_stride - 0.008
        ov.plot([left_m, left_m], [y_hdr - 0.016, y_hdr - 0.001], color=col, lw=3.2, solid_capstyle="butt")
        ov.text(left_m + 0.009, y_hdr - 0.009, r_title, ha="left", va="center", fontsize=9.0, fontweight="bold", color=C_DARK)
        ov.text(right_m, y_hdr - 0.009, r_sub, ha="right", va="center", fontsize=8.0, color=C_MUTED)
        if r_idx < 3:
            y_div = top_y - (r_idx + 1) * row_stride + 0.004
            ov.plot([left_m, right_m], [y_div, y_div], color=C_RULE, lw=0.65)

    _save_fig(fig, out_dir, "figS2_hero_temporal_filmstrips")


# ==============================================================================
# Fig. S3 — 3-Olive Glass Barb Dynamic Filmstrip + 4K Macro Loupe + mu Phase Plot
# ==============================================================================
def build_figS3(sc: Path, ab_data: dict[str, Any], out_dir: Path) -> None:
    reels = sc / "siga_phase9_tog" / "white_reels"
    macro_p = sc / "siga_phase9_tog" / "plates_4k" / "hero6_barb_macro_tog_white_4k.png"
    h4_frames = _load_reel_frames(reels / "hero4_frames", [0, 20, 42, 65])
    ubox = _union_bbox_for_frames(h4_frames, thresh=246, pad_frac=0.04)
    macro_rgb = _load_white_rgb(macro_p)
    macro_crop = _crop_to_aspect(macro_rgb, target_aspect=1.0, pad_frac=0.02)

    ab1 = ab_data["ablation1_barb_friction"]
    mus = [r["mu"] for r in ab1["rows"]]
    pulls = [r["pull_off_capacity_n"] for r in ab1["rows"]]
    clrs = [r["min_bore_clearance_mm"] * 1000.0 for r in ab1["rows"]]
    w_n = ab1["hose_weight_n"]
    mu_c = ab1["mu_crit_theory"]

    fig = plt.figure(figsize=(12.4, 5.90), facecolor="#ffffff")

    # 1. Top row: 4 dynamic Hero 4 pure-white frames (left 75%) + circular 4K macro loupe (right 22%)
    fw = 0.175
    fgap = 0.010
    for i, fr in enumerate(h4_frames):
        crop = _crop_to_aspect(fr, target_aspect=1.18, bbox=ubox)
        ax = fig.add_axes([0.015 + i * (fw + fgap), 0.565, fw, 0.345], zorder=1)
        ax.imshow(crop)
        ax.axis("off")

    # Circular 4K Macro Loupe on right!
    ax_m = fig.add_axes([0.772, 0.558, 0.212, 0.375], zorder=2)
    im_m = ax_m.imshow(macro_crop)
    h_m, w_m = macro_crop.shape[:2]
    circ = patches.Circle((w_m * 0.5, h_m * 0.5), radius=min(w_m, h_m) * 0.475, transform=ax_m.transData)
    im_m.set_clip_path(circ)
    ring = patches.Circle((w_m * 0.5, h_m * 0.5), radius=min(w_m, h_m) * 0.475, fill=False, ec=C_OURS, lw=2.0)
    ax_m.add_patch(ring)
    ax_m.set_xlim(0, w_m); ax_m.set_ylim(h_m, 0); ax_m.set_aspect("equal"); ax_m.axis("off")

    # 2. Bottom row: Despined STIX quantitative plots (a) & (b)
    ax0 = fig.add_axes([0.068, 0.095, 0.410, 0.365], zorder=3)
    ax1 = fig.add_axes([0.562, 0.095, 0.418, 0.365], zorder=3)
    _despine(ax0); _despine(ax1)

    ax0.axvspan(0.0, mu_c, color="#fef2f2", alpha=0.90, zorder=0)
    ax0.axvspan(mu_c, 1.04, color="#f0faf6", alpha=0.92, zorder=0)
    ax0.axhline(w_n, color=C_BRICK, ls="--", lw=1.25, label=rf"Hose Weight $W = {w_n:.2f}\,$N")
    ax0.axvline(mu_c, color=C_DARK, ls=":", lw=1.15, label=rf"Critical $\mu_{{\mathrm{{crit}}}} = {mu_c:.3f}$")
    ax0.plot(mus, pulls, "o-", color=C_OURS, lw=2.1, ms=5.0, label="Max Axial Pull-Off Capacity (N)")
    ax0.text(0.042, 3.62, "Slip\nOff", ha="center", fontsize=7.5, color=C_BRICK, fontweight="bold")
    ax0.text(0.55, 3.68, "Hands-Off Self-Locking Regime\n(Emergent Hoop-Clamped Friction)", ha="center", fontsize=7.6, color=C_OURS, fontweight="bold")
    ax0.set_xlabel(r"Silicone–Glass Coulomb Friction Coefficient $\mu$")
    ax0.set_ylabel("Axial Pull-Off Capacity (N)")
    ax0.set_title("(c) Coulomb Friction Self-Locking Phase Transition", pad=7)
    ax0.set_xlim(-0.02, 1.04); ax0.set_ylim(-0.10, 4.55)
    ax0.grid(True, axis="y", alpha=0.9); ax0.legend(loc="lower right", frameon=False, fontsize=7.3)

    ax1.plot(mus, clrs, "s-", color=C_STEEL, lw=1.9, ms=5.0, label=r"Min Inner-Bore Clearance ($\mu$m)")
    ax1.axhline(2.0, color=C_AMBER, ls="--", lw=1.2, label=r"CCD Feasibility Floor ($+2.0\,\mu$m)")
    ax1.fill_between(mus, 0.0, 2.0, color="#fff7ed", alpha=0.75)
    ax1.text(0.50, 0.95, "Forbidden Penetration Barrier Zone (Never Entered)", ha="center", va="center", fontsize=7.3, color=C_AMBER, style="italic")
    ax1.set_xlabel(r"Silicone–Glass Coulomb Friction Coefficient $\mu$")
    ax1.set_ylabel(r"Minimum Inner-Bore Clearance ($\mu$m)")
    ax1.set_title(r"(d) Strictly Positive Inner-Bore Clearance Across All $\mu$", pad=7)
    ax1.set_ylim(0, 7.6); ax1.set_xlim(-0.02, 1.04)
    ax1.grid(True, axis="y", alpha=0.9); ax1.legend(loc="upper right", frameon=False, fontsize=7.3)

    # 3. Transparent overlay annotations LAST
    ov = fig.add_axes([0.0, 0.0, 1.0, 1.0], zorder=20)
    ov.patch.set_alpha(0.0); ov.set_xlim(0, 1); ov.set_ylim(0, 1); ov.axis("off")

    step_lbls = [
        r"(a1) Approach ($t=0.00$)",
        r"(a2) Olive-1 Expansion ($t=0.31$)",
        r"(a3) Full 3-Olive Seat ($t=0.65$)",
        r"(a4) Self-Lock vs. $\mu=0$ Slip",
    ]
    for i, sl in enumerate(step_lbls):
        cx = 0.015 + i * (fw + fgap) + 0.5 * fw
        ov.text(cx, 0.946, sl, ha="center", va="top", fontsize=8.3, fontweight="bold", color=C_DARK)
    ov.text(0.878, 0.968, "(b) 4K Macro Inner-Bore Loupe", ha="center", va="top", fontsize=8.5, fontweight="bold", color=C_OURS)
    ov.text(0.878, 0.544, r"Zero Glass Interpenetration ($\geq +2.0\,\mu$m)", ha="center", va="top", fontsize=7.6, color=C_MUTED)
    ov.plot([0.015, 0.985], [0.515, 0.515], color=C_RULE, lw=0.75)

    _save_fig(fig, out_dir, "figS3_barb_phase_and_macro")


# ==============================================================================
# Fig. S4 — Pipkin-Steigmann Tension-Field 4-Way 3D Cycles Render + Sweep Plots
# ==============================================================================
def build_figS4(sc: Path, ab_data: dict[str, Any], out_dir: Path) -> None:
    raw_plate = _load_white_rgb(sc / "siga_phase10_tog_package" / "supp_3d" / "supp_tension_field_3d_white.png")
    # Tight-crop vertically & horizontally to aspect ~3.45:1 so all 4 cloths fill full width boldly!
    bx0, by0, bx1, by1 = _tight_white_bbox(raw_plate, thresh=246, pad_frac=0.025)
    plate = raw_plate[by0:by1, bx0:bx1]

    ab2 = ab_data["ablation2_tension_field"]
    gcs = [r["gamma_c"] for r in ab2["rows"]]
    l2s = [r["test_l2_mm"] for r in ab2["rows"]]
    chs = [r["test_chamfer_mm"] for r in ab2["rows"]]
    sps = [r["final_spread_mm"] for r in ab2["rows"]]

    fig = plt.figure(figsize=(12.4, 6.55), facecolor="#ffffff")

    # 1. Top row: Museum-grade 4-way Cycles 3D cloth visual ablation render (full width!)
    ax_img = fig.add_axes([0.025, 0.545, 0.950, 0.365], zorder=1)
    ax_img.imshow(plate, aspect="equal")
    ax_img.axis("off")

    # 2. Bottom row: Quantitative gamma_c sweep curves
    ax0 = fig.add_axes([0.068, 0.088, 0.410, 0.352], zorder=3)
    ax1 = fig.add_axes([0.562, 0.088, 0.418, 0.352], zorder=3)
    _despine(ax0); _despine(ax1)

    ax0.semilogx(gcs, l2s, "o-", color=C_STEEL, lw=2.0, ms=5.2, label=r"Ours $C^1$ Unseen-Future L2 (mm)")
    ax0.semilogx(gcs, chs, "D-", color=C_OURS, lw=2.1, ms=5.4, label=r"Ours $C^1$ Unseen-Future Chamfer (mm)")
    ax0.axhline(ab2["phystwin_official_test_chamfer_mm"], color=C_BRICK, ls="--", lw=1.25,
                label=f"PhysTwin Official Chamfer ({ab2['phystwin_official_test_chamfer_mm']:.2f} mm)")
    ax0.invert_xaxis()
    ax0.annotate("StVK Umbrella Lock\n" + rf"($\gamma_c = 1.0 \rightarrow {chs[0]:.1f}\,$mm Ch)", xy=(1.0, chs[0]), xytext=(0.48, 43.5),
                 arrowprops=dict(arrowstyle="->", color=C_BRICK, lw=1.0), fontsize=7.2, color=C_BRICK, fontweight="bold")
    best_ch = ab2["rows"][5]["test_chamfer_mm"]
    ax0.annotate("Tension-Field Optimum\n" + rf"($\gamma_c = 0.004 \rightarrow {best_ch:.2f}\,$mm)", xy=(0.004, best_ch), xytext=(0.085, 31.0),
                 arrowprops=dict(arrowstyle="->", color=C_OURS, lw=1.0), fontsize=7.2, color=C_OURS, fontweight="bold")
    ax0.set_xlabel(r"Compressive Membrane Scale $\gamma_c$ (log scale, StVK $1.0 \rightarrow$ Tension-Field)")
    ax0.set_ylabel("Unseen-Future 3D Error (mm)")
    ax0.set_title(r"(b) Real PhysTwin single_lift_cloth_1: Error vs. $\gamma_c$", pad=6)
    ax0.set_ylim(13.0, 76.5)
    ax0.grid(True, axis="y", alpha=0.9)
    ax0.legend(loc="center right", bbox_to_anchor=(1.0, 0.47), frameon=False, fontsize=7.1)

    ax1.semilogx(gcs, sps, "s-", color=C_AMBER, lw=2.0, ms=5.3, label="Predicted Conical Spread Radius (mm)")
    ax1.axhline(ab2["gt_final_spread_mm"], color=C_DARK, ls=":", lw=1.4,
                label=f"Real 3-Cam RGB-D GT Spread ({ab2['gt_final_spread_mm']:.1f} mm)")
    ax1.invert_xaxis()
    ax1.set_xlabel(r"Compressive Membrane Scale $\gamma_c$ (log scale)")
    ax1.set_ylabel("Final Radial Spread from Centroid (mm)")
    ax1.set_title("(c) Conical Drape Collapse vs. Real RGB-D Ground Truth", pad=6)
    ax1.grid(True, axis="y", alpha=0.9); ax1.legend(loc="upper right", frameon=False, fontsize=7.3)

    # 3. Overlay annotations LAST — compute exact rendered x-span of `plate` inside `ax_img`!
    fig.canvas.draw()
    pos_img = ax_img.get_position()
    xL, xR = pos_img.x0, pos_img.x1
    wI = xR - xL
    ov = fig.add_axes([0.0, 0.0, 1.0, 1.0], zorder=20)
    ov.patch.set_alpha(0.0); ov.set_xlim(0, 1); ov.set_ylim(0, 1); ov.axis("off")

    ov.text(0.50, 0.986, "(a) 3D Physical Comparison at Peak Unseen-Future Lift on Real PhysTwin Cloth (Cycles OptiX Pure-White Studio)",
            ha="center", va="top", fontsize=9.4, fontweight="bold", color=C_DARK)
    # Fractional centers of the 4 cloths inside tight-cropped `plate` — 100% JSON-verified numbers!
    ch_stvk = ab2["rows"][0]["test_chamfer_mm"]
    ch_mid = ab2["rows"][2]["test_chamfer_mm"]
    ch_ours = ab2["rows"][5]["test_chamfer_mm"]
    pct_drop = (1.0 - ch_ours / ch_stvk) * 100.0
    cols = [
        (xL + 0.125 * wI, "Real 3-Cam RGB-D GT", f"Sensor Point Cloud · Spread {ab2['gt_final_spread_mm']:.1f} mm", C_STEEL),
        (xL + 0.375 * wI, r"StVK ($\gamma_c = 1.0$)", f"Rigid Umbrella Lock · Ch {ch_stvk:.2f} mm", C_BRICK),
        (xL + 0.625 * wI, r"Intermediate ($\gamma_c = 0.10$)", f"Partial Fold · Ch {ch_mid:.2f} mm", C_AMBER),
        (xL + 0.875 * wI, r"Ours Tension-Field ($\gamma_c = 0.004$)", f"Conical Collapse · Ch {ch_ours:.2f} mm (−{pct_drop:.1f}%)", C_OURS),
    ]
    for cx, t1, t2, col in cols:
        ov.text(cx, 0.946, t1, ha="center", va="top", fontsize=8.4, fontweight="bold", color=col)
        ov.text(cx, 0.538, t2, ha="center", va="top", fontsize=7.5, color=C_MUTED)
    ov.plot([0.015, 0.985], [0.503, 0.503], color=C_RULE, lw=0.75)

    _save_fig(fig, out_dir, "figS4_tension_field_visual_ablation")


# ==============================================================================
# Fig. S5 — Brazier Wall-Thickness 3-Way 3D Cycles Render + Quadratic Scaling
# ==============================================================================
def build_figS5(sc: Path, ab_data: dict[str, Any], out_dir: Path) -> None:
    raw_plate = _load_white_rgb(sc / "siga_phase10_tog_package" / "supp_3d" / "supp_brazier_thickness_3d_white.png")
    bx0, by0, bx1, by1 = _tight_white_bbox(raw_plate, thresh=246, pad_frac=0.025)
    plate = raw_plate[by0:by1, bx0:bx1]

    ab3 = ab_data["ablation3_brazier_scaling"]
    hrs = [r["h_over_R"] for r in ab3["rows"]]
    m_th = [r["m_theory_mnm"] for r in ab3["rows"]]
    m_sm = [r["m_sim_mnm"] for r in ab3["rows"]]
    errs = [r["rel_err_pct"] for r in ab3["rows"]]

    fig = plt.figure(figsize=(12.4, 6.25), facecolor="#ffffff")

    # 1. Top row: 3-way thick-walled hollow tube render (tight-cropped!)
    ax_img = fig.add_axes([0.030, 0.555, 0.940, 0.345], zorder=1)
    ax_img.imshow(plate, aspect="equal")
    ax_img.axis("off")

    # 2. Bottom row: Log-log scaling + error bars
    ax0 = fig.add_axes([0.068, 0.092, 0.410, 0.362], zorder=3)
    ax1 = fig.add_axes([0.562, 0.092, 0.418, 0.362], zorder=3)
    _despine(ax0); _despine(ax1)

    ax0.loglog(hrs, m_th, "--", color=C_DARK, lw=1.6, label=r"Brazier (1927) Exact $M_{\mathrm{crit}} \propto E R h^2$")
    ax0.loglog(hrs, m_sm, "D-", color=C_OURS, lw=2.1, ms=5.8,
               label=rf"Ours kink_exact (Slope $= {ab3['fitted_scaling_exponent']:.3f}$)")
    ax0.set_xlabel(r"Wall-Thickness Ratio $h/R$ (log scale)")
    ax0.set_ylabel(r"Critical Collapse Torque $M_{\mathrm{crit}}$ ($\mathrm{mN\cdot m}$)")
    ax0.set_title(r"(b) Brazier Quadratic Wall-Thickness Scaling ($N = 16$)", pad=6)
    ax0.grid(True, which="both", axis="y", alpha=0.8); ax0.legend(loc="upper left", frameon=False, fontsize=7.4)

    x_i = np.arange(len(hrs))
    bar_cols = [C_OURS if h <= 0.13 else C_STEEL for h in hrs]
    bars = ax1.bar(x_i, errs, 0.52, color=bar_cols, alpha=0.90)
    for b, e in zip(bars, errs):
        ax1.text(b.get_x() + b.get_width() / 2.0, e + 0.14, f"{e:.2f}%", ha="center", va="bottom", fontsize=7.6, fontweight="bold", color=C_DARK)
    ax1.axhline(5.0, color=C_BRICK, ls=":", lw=1.15, label="5% Engineering Tolerance")
    ax1.set_xticks(x_i); ax1.set_xticklabels([f"{h:.2f}" if h != 0.128 else "0.128" for h in hrs])
    ax1.set_xlabel(r"Wall-Thickness Ratio $h/R$")
    ax1.set_ylabel(r"Relative Error vs. Exact $M_{\mathrm{crit}}$ (%)")
    ax1.set_title(f"(c) Uniform Accuracy Across Thin-Walled Regime (Mean {ab3['mean_rel_err_pct']:.2f}%)", pad=6)
    ax1.set_ylim(0, 6.2)
    ax1.grid(True, axis="y", alpha=0.9); ax1.legend(loc="upper left", frameon=False, fontsize=7.4)

    # 3. Overlay annotations LAST — aligned to exact rendered bounding box of `plate`!
    fig.canvas.draw()
    pos_img = ax_img.get_position()
    xL, xR = pos_img.x0, pos_img.x1
    wI = xR - xL
    ov = fig.add_axes([0.0, 0.0, 1.0, 1.0], zorder=20)
    ov.patch.set_alpha(0.0); ov.set_xlim(0, 1); ov.set_ylim(0, 1); ov.axis("off")

    ov.text(0.50, 0.986, "(a) Thick-Walled Hollow-Tube Geometry & Critical Brazier Flattening Across Wall-Thickness Ratios",
            ha="center", va="top", fontsize=9.4, fontweight="bold", color=C_DARK)
    r_thin, r_nom, r_thk = ab3["rows"][0], ab3["rows"][3], ab3["rows"][5]
    tubes = [
        (xL + 0.155 * wI, r"Ultra-Thin ($h/R = 0.06$)", rf"$M_{{\mathrm{{sim}}}} = {r_thin['m_sim_mnm']:.2f}\,\mathrm{{mN\cdot m}}$ · ${r_thin['rel_err_pct']:.2f}\%$ err", C_OURS),
        (xL + 0.500 * wI, r"Nominal Lab Hose ($h/R = 0.128$)", rf"$M_{{\mathrm{{sim}}}} = {r_nom['m_sim_mnm']:.2f}\,\mathrm{{mN\cdot m}}$ · ${r_nom['rel_err_pct']:.2f}\%$ err", C_AMBER),
        (xL + 0.845 * wI, r"Thick-Walled ($h/R = 0.18$)", rf"$M_{{\mathrm{{sim}}}} = {r_thk['m_sim_mnm']:.2f}\,\mathrm{{mN\cdot m}}$ · ${r_thk['rel_err_pct']:.2f}\%$ err", C_STEEL),
    ]
    for cx, t1, t2, col in tubes:
        ov.text(cx, 0.946, t1, ha="center", va="top", fontsize=8.6, fontweight="bold", color=col)
        ov.text(cx, 0.548, t2, ha="center", va="top", fontsize=7.8, color=C_MUTED)
    ov.plot([0.015, 0.985], [0.515, 0.515], color=C_RULE, lw=0.75)

    _save_fig(fig, out_dir, "figS5_brazier_thickness_scaling")


# ==============================================================================
# Fig. S6 — Complete Real-World PhysTwin 4 Episodes x 4 RealSense D455 Gallery
# ==============================================================================
def build_figS6(sc: Path, out_dir: Path) -> None:
    vid_p = sc / "siga_phase7" / "phystwin_real_rgb_overlay.mp4"
    cap = cv2.VideoCapture(str(vid_p))
    if not cap.isOpened():
        raise FileNotFoundError(f"Cannot open {vid_p}")

    def _get_pane(v_idx: int, side: str) -> np.ndarray:
        """Exact pixel-locked extraction from 1280x560 overlay video (pw=616, ph=350 at (16,118) & (648,118))."""
        cap.set(cv2.CAP_PROP_POS_FRAMES, v_idx)
        ok, bgr = cap.read()
        if not ok or bgr is None:
            raise RuntimeError(f"Failed to read frame {v_idx} of {vid_p}")
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        if side == "left":
            return rgb[120:466, 18:630]
        return rgb[120:466, 650:1262]

    # Exact episode video frame ranges in phystwin_real_rgb_overlay.mp4 (50 + 66 + 58 + 55 = 229 frames)
    episodes = [
        ("single_lift_rope",    "130 vs 4,890 DOFs (37.6×) · Ch 7.97 vs 8.05 mm",   0,   50,  C_OURS),
        ("rope_double_hand",    "130 vs 3,744 DOFs (28.8×) · L2 15.0 vs 12.2 mm",   50,  116, C_STEEL),
        ("double_lift_cloth_1", "588 vs 14,226 DOFs (24.2×) · L2 22.1 vs 21.2 mm",  116, 174, C_AMBER),
        ("single_lift_cloth_1", "588 vs 16,470 DOFs (28.0×) · Ch 18.72 vs 19.30 mm", 174, 229, C_BRICK),
    ]

    fig = plt.figure(figsize=(12.6, 8.20), facecolor="#ffffff")
    left_m, right_m = 0.012, 0.992
    col_gap = 0.012
    mid_extra = 0.018
    cw = (right_m - left_m - 3 * col_gap - mid_extra) / 4.0
    xs = [
        left_m,
        left_m + cw + col_gap,
        left_m + 2 * (cw + col_gap) + mid_extra,
        left_m + 3 * (cw + col_gap) + mid_extra,
    ]
    row_h = 0.178
    row_stride = 0.228
    top_y = 0.935

    # 1. Image axes FIRST — every single pane has identical 612x346 (1.769:1) pixel geometry!
    for r_idx, (_, _, s_f, e_f, _) in enumerate(episodes):
        n_ep = e_f - s_f
        f0 = s_f + 1
        f1 = s_f + int(0.48 * (n_ep - 1))
        f_test = s_f + int(0.88 * (n_ep - 1))
        panes = [
            _get_pane(f0, "right"),      # Ours C1 Rest (Train)
            _get_pane(f1, "right"),      # Ours C1 Mid (Train)
            _get_pane(f_test, "right"),  # Ours C1 Unseen Future (Test)
            _get_pane(f_test, "left"),   # PhysTwin Official Unseen Future (Test)
        ]
        y_bot = top_y - (r_idx + 1) * row_stride + 0.014
        for c_idx, im in enumerate(panes):
            ax = fig.add_axes([xs[c_idx], y_bot, cw, row_h], zorder=1)
            ax.imshow(im, aspect="auto")
            ax.set_xticks([]); ax.set_yticks([])
            for sp in ax.spines.values():
                sp.set_edgecolor(C_OURS if c_idx == 2 else (C_STEEL if c_idx == 3 else "#cbd5e1"))
                sp.set_linewidth(1.5 if c_idx in (2, 3) else 0.7)
    cap.release()

    # 2. Overlay annotations LAST
    ov = fig.add_axes([0.0, 0.0, 1.0, 1.0], zorder=20)
    ov.patch.set_alpha(0.0); ov.set_xlim(0, 1); ov.set_ylim(0, 1); ov.axis("off")

    col_hdrs = [
        (r"Train: Initial Rest ($t = 0.00$)", C_DARK),
        (r"Train: Mid Motion ($t = 0.48$)", C_DARK),
        (r"Unseen Future: Ours $C^1$ ($t = 0.88$)", C_OURS),
        (r"Unseen Future: PhysTwin Official ($t = 0.88$)", C_STEEL),
    ]
    for c_idx, (ch, col) in enumerate(col_hdrs):
        ov.text(xs[c_idx] + 0.5 * cw, 0.968, ch, ha="center", va="bottom", fontsize=8.7, fontweight="bold", color=col)

    x_div = xs[1] + cw + 0.5 * (col_gap + mid_extra)
    ov.plot([x_div, x_div], [0.028, 0.985], ls="--", color="#94a3b8", lw=1.1)

    for r_idx, (ep_nm, ep_stat, _, _, col) in enumerate(episodes):
        y_hdr = top_y - r_idx * row_stride - 0.008
        ov.plot([left_m, left_m], [y_hdr - 0.016, y_hdr - 0.001], color=col, lw=3.2, solid_capstyle="butt")
        ov.text(left_m + 0.009, y_hdr - 0.008, ep_nm, ha="left", va="center", fontsize=8.8, fontweight="bold", color=C_DARK, family="monospace")
        ov.text(right_m, y_hdr - 0.008, ep_stat, ha="right", va="center", fontsize=8.0, color=C_MUTED)

    ov.text(0.50, 0.008,
            r"All 4 episodes captured on calibrated 3-camera Intel RealSense D455 (Camera 0 projection). Green overlay: Ours $C^1$ HermiteIPC (130–588 DOFs). Cyan overlay: PhysTwin official rollout (3,744–16,470 DOFs).",
            ha="center", va="bottom", fontsize=7.6, color=C_MUTED, style="italic")

    _save_fig(fig, out_dir, "figS6_phystwin_4x4_real_gallery")


# ==============================================================================
# Fig. S7 — Coltraro 90-deg Fold + +/-50-deg Twist Filmstrips + BV17 3-Stage
# ==============================================================================
def build_figS7(sc: Path, out_dir: Path) -> None:
    reels = sc / "siga_phase9_tog" / "white_reels"
    fold_frames = _load_reel_frames(reels / "coltraro_fold_frames", [0, 22, 46, 69])
    twist_frames = _load_reel_frames(reels / "coltraro_twist_frames", [0, 15, 30, 44])
    ub_fold = _union_bbox_for_frames(fold_frames, thresh=246, pad_frac=0.04)
    ub_twist = _union_bbox_for_frames(twist_frames, thresh=246, pad_frac=0.04)

    # Cleanly strip the 3 real distillation video panes from demo5_real_video_bv17_sysid_zeroshot.png
    bv_rgb = np.asarray(Image.open(sc / "siga_phase4" / "demo5_real_video_bv17_sysid_zeroshot.png").convert("RGB"))
    bH, bW = bv_rgb.shape[:2]
    bv_panes = [
        _crop_dark_framed_photo(bv_rgb, cx=int(bW * 0.16), cy=int(bH * 0.62), dark_thresh=38.0),
        _crop_dark_framed_photo(bv_rgb, cx=int(bW * 0.50), cy=int(bH * 0.62), dark_thresh=38.0),
        _crop_dark_framed_photo(bv_rgb, cx=int(bW * 0.84), cy=int(bH * 0.62), dark_thresh=38.0),
    ]

    fig = plt.figure(figsize=(12.6, 7.70), facecolor="#ffffff")
    left_m, right_m = 0.012, 0.992

    # 1. Row 1 (Coltraro 90-deg Fold, 4 frames) & Row 2 (Coltraro +/-50-deg Twist, 4 frames)
    gap4 = 0.010
    w4 = (right_m - left_m - 3 * gap4) / 4.0
    for c_idx, fr in enumerate(fold_frames):
        crop = _crop_to_aspect(fr, target_aspect=1.62, bbox=ub_fold)
        ax = fig.add_axes([left_m + c_idx * (w4 + gap4), 0.690, w4, 0.232], zorder=1)
        ax.imshow(crop); ax.axis("off")

    for c_idx, fr in enumerate(twist_frames):
        crop = _crop_to_aspect(fr, target_aspect=1.62, bbox=ub_twist)
        ax = fig.add_axes([left_m + c_idx * (w4 + gap4), 0.390, w4, 0.232], zorder=1)
        ax.imshow(crop); ax.axis("off")

    # 2. Row 3 (Real Lab Distillation BV17, 3 wide video panes)
    gap3 = 0.014
    w3 = (right_m - left_m - 2 * gap3) / 3.0
    bv_borders = ["#cbd5e1", C_BRICK, C_OURS]
    for c_idx, im in enumerate(bv_panes):
        ax = fig.add_axes([left_m + c_idx * (w3 + gap3), 0.048, w3, 0.268], zorder=1)
        ax.imshow(im, aspect="auto"); ax.set_xticks([]); ax.set_yticks([])
        for sp in ax.spines.values():
            sp.set_edgecolor(bv_borders[c_idx])
            sp.set_linewidth(1.5 if c_idx == 2 else 0.9)

    # 3. Overlay annotations LAST (all $C^0$/$C^1$ in STIX math — zero missing Unicode superscript glyphs!)
    ov = fig.add_axes([0.0, 0.0, 1.0, 1.0], zorder=20)
    ov.patch.set_alpha(0.0); ov.set_xlim(0, 1); ov.set_ylim(0, 1); ov.axis("off")

    # Row 1 Header
    ov.plot([left_m, left_m], [0.946, 0.964], color=C_OURS, lw=3.2, solid_capstyle="butt")
    ov.text(left_m + 0.009, 0.955, r"(a) Coltraro (IJRR 2025) Zero-Shot $90^\circ$ Tabletop Fold — Real 120 Hz MoCap (Blue) vs. Grinspun $C^0$ (Red) vs. Ours $C^1$ (Green)",
            ha="left", va="center", fontsize=8.8, fontweight="bold", color=C_DARK)
    ov.text(right_m, 0.955, r"Mean $-23.8\%$ RMSE vs. coarse $1\times\,C^0$", ha="right", va="center", fontsize=8.2, fontweight="bold", color=C_OURS)
    for c_idx, tl in enumerate([r"$t=0.00$ (Approach)", r"$t=0.32$ (Contact)", r"$t=0.67$ (Crease Buckling)", r"$t=1.00$ ($90^\circ$ Fold)"]):
        ov.text(left_m + c_idx * (w4 + gap4) + 0.5 * w4, 0.930, tl, ha="center", va="top", fontsize=7.8, color=C_MUTED)

    ov.plot([left_m, right_m], [0.672, 0.672], color=C_RULE, lw=0.75)

    # Row 2 Header
    ov.plot([left_m, left_m], [0.643, 0.661], color=C_STEEL, lw=3.2, solid_capstyle="butt")
    ov.text(left_m + 0.009, 0.652, r"(b) Coltraro (IJRR 2025) Zero-Shot $\pm 50^\circ$ Bilateral Twist — Smooth Helical Shear Without Triangular Hinge Lock",
            ha="left", va="center", fontsize=8.8, fontweight="bold", color=C_DARK)
    ov.text(right_m, 0.652, r"Dominates $C^0\;1\times\text{–}6\times$ (up to $4.6\times$ faster, same GPU)", ha="right", va="center", fontsize=8.0, fontweight="bold", color=C_STEEL)
    for c_idx, tl in enumerate([r"$t=0.00$ (Flat)", r"$t=0.34$ ($\pm 17^\circ$)", r"$t=0.68$ ($\pm 34^\circ$)", r"$t=1.00$ ($\pm 50^\circ$ Peak)"]):
        ov.text(left_m + c_idx * (w4 + gap4) + 0.5 * w4, 0.628, tl, ha="center", va="top", fontsize=7.8, color=C_MUTED)

    ov.plot([left_m, right_m], [0.372, 0.372], color=C_RULE, lw=0.75)

    # Row 3 Header + 3 sub-captions matching main.tex Table 3 Part C verbatim!
    ov.plot([left_m, left_m], [0.343, 0.361], color=C_AMBER, lw=3.2, solid_capstyle="butt")
    ov.text(left_m + 0.009, 0.352, "(c) Real Chemistry Laboratory Distillation Video (BV17t4y1V7XH) — Monocular Adjoint SysID & Cross-Hose Zero-Shot Transfer",
            ha="left", va="center", fontsize=8.8, fontweight="bold", color=C_DARK)
    bv_caps = [
        ("Raw Real Laboratory Footage (0.959 mm/px)", C_DARK),
        ("Untuned Initial Guess (IoU = 0.369)", C_BRICK),
        ("Ours Identified Inlet (0.848) + Unseen Outlet Zero-Shot (0.855, 4.23 mm)", C_OURS),
    ]
    for c_idx, (cap_s, col) in enumerate(bv_caps):
        ov.text(left_m + c_idx * (w3 + gap3) + 0.5 * w3, 0.036, cap_s, ha="center", va="top", fontsize=8.0, fontweight="bold", color=col)

    _save_fig(fig, out_dir, "figS7_coltraro_and_lab_gallery")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scratch-root", type=Path, required=True)
    parser.add_argument("--fig-out-dir", type=Path, required=True)
    args = parser.parse_args()

    ab_json = args.scratch_root / "siga_phase10_tog_package" / "tog_supplemental_ablations.json"
    ab_data = json.loads(ab_json.read_text(encoding="utf-8"))

    print("[Supplemental Figures] Building all 7 museum-grade visual figures...", flush=True)
    build_figS1(args.scratch_root, args.fig_out_dir)
    build_figS2(args.scratch_root, args.fig_out_dir)
    build_figS3(args.scratch_root, ab_data, args.fig_out_dir)
    build_figS4(args.scratch_root, ab_data, args.fig_out_dir)
    build_figS5(args.scratch_root, ab_data, args.fig_out_dir)
    build_figS6(args.scratch_root, args.fig_out_dir)
    build_figS7(args.scratch_root, args.fig_out_dir)
    print("[Supplemental Figures] ALL 7 FIGURES GENERATED SUCCESSFULLY.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

