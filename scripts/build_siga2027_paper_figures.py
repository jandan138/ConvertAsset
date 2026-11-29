"""Authentic ACM Transactions on Graphics (SIGGRAPH Asia 2027) Publication Figure Generator.

Visual Standard (ACM TOG / ETH CRL / C-IPC):
  - Pure #FFFFFF seamless studio renders (Cycles OptiX Shadow Catcher + Linear RGB Morandi palette)
  - STIX/Times serif mathematical typography matching ACM Libertine body text
  - Despined axes (top & right removed), restrained low-saturation academic colors, zero exclamation marks
  - Visual-first schematic for Fig. 2 (Brazier cross-section modes, 2D C^1 BFS patch, proxy pullback,
    anisotropic 3DGS ellipsoid) instead of text-heavy flowcharts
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
from matplotlib.patches import FancyArrowPatch, Ellipse, Rectangle, Circle
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image


# Authentic ACM TOG Serif & Math Typography
plt.rcParams.update({
    "font.family": "serif",
    "font.serif": ["STIXGeneral", "Times New Roman", "Georgia", "DejaVu Serif"],
    "mathtext.fontset": "stix",
    "font.size": 8.6,
    "axes.titlesize": 9.2,
    "axes.labelsize": 8.6,
    "xtick.labelsize": 7.9,
    "ytick.labelsize": 7.9,
    "legend.fontsize": 7.5,
    "axes.edgecolor": "#475569",
    "axes.linewidth": 0.75,
    "xtick.color": "#334155",
    "ytick.color": "#334155",
    "xtick.direction": "out",
    "ytick.direction": "out",
    "xtick.major.size": 3.0,
    "ytick.major.size": 3.0,
    "grid.color": "#e2e8f0",
    "grid.linewidth": 0.55,
    "grid.linestyle": "-",
    "figure.facecolor": "#ffffff",
    "axes.facecolor": "#ffffff",
    "savefig.facecolor": "#ffffff",
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
})

# Restrained Museum-Grade Academic Palette (harmonized with Cycles Morandi materials)
C_OURS = "#1b785c"      # Deep muted emerald / sage-teal
C_OURS_LT = "#84c9b2"   # Soft sage fill
C_BASE = "#b83a34"      # Muted brick crimson
C_FEM = "#285f94"       # Deep steel blue
C_FEM_LT = "#8fb4d8"    # Soft slate blue
C_AMBER = "#c06c2b"     # Warm terracotta ochre
C_VIOLET = "#5b4f8c"    # Muted academic indigo
C_DARK = "#1e293b"      # Editorial charcoal ink
C_MUTED = "#64748b"     # Slate caption ink
C_HAIR = "#cbd5e1"      # Subtle hairline divider


def _despine(ax: plt.Axes, *, keep_right: bool = False) -> None:
    ax.spines["top"].set_visible(False)
    if not keep_right:
        ax.spines["right"].set_visible(False)
    else:
        ax.spines["right"].set_color("#64748b")
        ax.spines["right"].set_linewidth(0.75)
    ax.spines["left"].set_color("#475569")
    ax.spines["bottom"].set_color("#475569")
    ax.spines["left"].set_linewidth(0.75)
    ax.spines["bottom"].set_linewidth(0.75)


def _save_fig(fig: plt.Figure, out_dir: Path, stem: str, dpi: int = 300) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    png_p = out_dir / f"{stem}.png"
    pdf_p = out_dir / f"{stem}.pdf"
    fig.savefig(str(png_p), dpi=dpi, bbox_inches="tight", pad_inches=0.04, facecolor="#ffffff")
    fig.savefig(str(pdf_p), dpi=dpi, bbox_inches="tight", pad_inches=0.04, facecolor="#ffffff")
    plt.close(fig)
    return png_p


def _crop_center_aspect(
    img_path: Path,
    aspect_w_over_h: float,
    *,
    zoom: float = 1.0,
    shift_x: float = 0.0,
    shift_y: float = 0.0,
) -> np.ndarray:
    im = np.asarray(Image.open(img_path).convert("RGB"))
    H, W = im.shape[:2]
    if W / float(H) > aspect_w_over_h:
        ch = int(round(H / zoom))
        cw = int(round(ch * aspect_w_over_h))
    else:
        cw = int(round(W / zoom))
        ch = int(round(cw / aspect_w_over_h))
    cw = min(cw, W)
    ch = min(ch, H)
    cx = int(np.clip(W // 2 + int(shift_x * W), cw // 2, W - cw // 2))
    cy = int(np.clip(H // 2 + int(shift_y * H), ch // 2, H - ch // 2))
    return im[cy - ch // 2 : cy - ch // 2 + ch, cx - cw // 2 : cx - cw // 2 + cw]


def _crop_box(img: np.ndarray, fx0: float, fy0: float, fx1: float, fy1: float) -> np.ndarray:
    H, W = img.shape[:2]
    return img[int(fy0 * H) : int(fy1 * H), int(fx0 * W) : int(fx1 * W)]


def build_fig1_teaser(scratch: Path, out_dir: Path) -> Path:
    """Fig. 1: Full 2-Column Seamless Pure-White ACM TOG Teaser with Macro Zoom Insets."""
    pl = scratch / "siga_phase9_tog" / "plates_4k"
    m6 = json.loads((scratch / "siga_phase6" / "siga_p6_mega_scenes_summary.json").read_text(encoding="utf-8"))

    # Tight, balanced pure-white 1.18-aspect crops of our 4 flagship Cycles studio plates
    im_h1 = _crop_center_aspect(pl / "hero1_tog_white_4k.png", 1.18, zoom=1.08, shift_x=-0.04, shift_y=0.04)
    im_h6 = _crop_center_aspect(pl / "hero6_tog_white_4k.png", 1.18, zoom=1.02, shift_x=0.0, shift_y=-0.01)
    im_h5 = _crop_center_aspect(pl / "hero5_tog_white_4k.png", 1.18, zoom=1.24, shift_x=-0.01, shift_y=0.02)
    im_cf = _crop_center_aspect(pl / "coltraro_fold_tog_white_4k.png", 1.78, zoom=1.00, shift_x=0.0, shift_y=0.05)

    # Pad Coltraro wider 3-cloth panoramic plate cleanly onto pure #FFFFFF at 1.18 aspect so all 3 cloths remain unclipped!
    ch, cw = im_cf.shape[:2]
    tgt_h = int(round(cw / 1.18))
    pad_top = int(round((tgt_h - ch) * 0.44))
    pad_bot = tgt_h - ch - pad_top
    im_cf_pad = np.full((tgt_h, cw, 3), 255, dtype=np.uint8)
    im_cf_pad[pad_top : pad_top + ch, :] = im_cf

    h6_dofs = m6["hero6"]["total_dofs"]
    h6_hoop = m6["hero6"]["peak_hoop_expansion_pct"]
    h6_clr = m6["hero6"]["min_bore_clearance_mm"]

    fig, axes = plt.subplots(1, 4, figsize=(13.6, 3.35), facecolor="#ffffff")
    panels = [
        (im_h1, "(a) Brazier Kinking (250 vs. 5,328 DOFs)\n" r"$2.59\%\; M_{\mathrm{crit}}$ error vs. $+102.8\%$ DER"),
        (im_h6, f"(b) Dual-Barb Lab Bench ({h6_dofs} DOFs)\n" + rf"$+{h6_hoop:.0f}\%$ hoop, $+{h6_clr:.3f}\,$mm clear, 0 hits"),
        (im_h5, "(c) 1D–2D Linen Pouch & Payload (1,742 DOFs)\n" r"Tight-Inclusion IPC, $+2.44\,$mm clear, 0 hits"),
        (im_cf_pad, "(d) Real 120 Hz MoCap " r"$90^\circ$" " Table Fold\n" r"$-23.9\%$ RMSE vs. full-Hessian $C^0$ (4 fabrics)"),
    ]

    for idx, (ax, (im, cap)) in enumerate(zip(axes, panels)):
        ax.imshow(im)
        ax.set_xticks([]); ax.set_yticks([])
        # Pure ACM TOG seamless look: ZERO heavy rectangular box frames around white renders!
        for sp in ax.spines.values():
            sp.set_visible(False)
        ax.set_xlabel(cap, fontsize=8.2, color=C_DARK, labelpad=4)

        # Panel (a): Subtle inset zoom on Brazier flattened kink apex + minimal inline legend tags
        if idx == 0:
            ax.text(0.11, 0.94, r"Ours $C^1$", transform=ax.transAxes, fontsize=7.2, color=C_AMBER, fontweight="bold")
            ax.text(0.36, 0.94, "3D FEM", transform=ax.transAxes, fontsize=7.2, color=C_FEM)
            ax.text(0.61, 0.94, "DER", transform=ax.transAxes, fontsize=7.2, color=C_MUTED)
            # Clean macro inset of upper kink dimple
            ins = ax.inset_axes([0.62, 0.06, 0.35, 0.35])
            ins.imshow(_crop_box(im, 0.08, 0.16, 0.34, 0.42))
            ins.set_xticks([]); ins.set_yticks([])
            for sp in ins.spines.values():
                sp.set_edgecolor(C_AMBER); sp.set_linewidth(0.85)
            rect = Rectangle((0.08 * im.shape[1], 0.16 * im.shape[0]), 0.26 * im.shape[1], 0.26 * im.shape[0],
                             fill=False, edgecolor=C_AMBER, lw=0.75, ls="--")
            ax.add_patch(rect)

        # Panel (b): Subtle macro inset of the 3-olive borosilicate glass barb hoop bulge (placed over clean lower-left white space!)
        elif idx == 1:
            ins = ax.inset_axes([0.02, 0.04, 0.34, 0.34])
            ins.imshow(_crop_box(im, 0.28, 0.14, 0.48, 0.34))
            ins.set_xticks([]); ins.set_yticks([])
            for sp in ins.spines.values():
                sp.set_edgecolor(C_BASE); sp.set_linewidth(0.85)
            rect = Rectangle((0.28 * im.shape[1], 0.14 * im.shape[0]), 0.20 * im.shape[1], 0.20 * im.shape[0],
                             fill=False, edgecolor=C_BASE, lw=0.75, ls="--")
            ax.add_patch(rect)

        # Panel (d): Crisp minimal serif labels directly floating over the 3 Coltraro cloths on pure white!
        elif idx == 3:
            ax.text(0.18, 0.77, "Real MoCap\n(GT)", transform=ax.transAxes, ha="center", va="bottom", fontsize=7.1, color=C_FEM, fontweight="bold")
            ax.text(0.50, 0.77, r"Grinspun $C^0$" "\n(105.6 mm)", transform=ax.transAxes, ha="center", va="bottom", fontsize=7.1, color=C_BASE, fontweight="bold")
            ax.text(0.83, 0.77, r"Ours $C^1$" "\n(57.7 mm)", transform=ax.transAxes, ha="center", va="bottom", fontsize=7.1, color=C_OURS, fontweight="bold")

    fig.subplots_adjust(left=0.005, right=0.995, top=0.98, bottom=0.17, wspace=0.05)

    # Ultra-subtle vertical hairline separators between the 4 white-studio plates
    for pos_x in (0.250, 0.500, 0.750):
        fig.add_artist(plt.Line2D([pos_x, pos_x], [0.22, 0.94], transform=fig.transFigure, color="#e2e8f0", lw=0.75))

    return _save_fig(fig, out_dir, "fig1_teaser")


def build_fig2_pipeline_overview(scratch: Path, out_dir: Path) -> Path:
    """Fig. 2: Authentic Visual-First ACM TOG Method Schematic (Geometric Drawings + White-Studio Miniatures)."""
    pl = scratch / "siga_phase9_tog" / "plates_4k"
    fig = plt.figure(figsize=(13.4, 4.35), facecolor="#ffffff")
    ax = fig.add_axes([0.0, 0.0, 1.0, 1.0])
    ax.set_xlim(0, 100)
    ax.set_ylim(-3.5, 33.0)
    ax.axis("off")

    # Subtle column section headers & ultra-light paper-tint zone dividers (ZERO heavy PPT boxes!)
    zones = [
        (0.8, 25.0, "1. Unified " r"$C^1$" "-Hermite Kinematics"),
        (27.8, 22.8, "2. Nonlinear Proxy Pullback & IPC"),
        (53.4, 24.0, "3. Anisotropic " r"$C^1$" "-3DGS & Adjoint"),
        (80.2, 19.0, "4. Real & Sim Twins"),
    ]
    for zx, zw, zt in zones:
        bg = patches.FancyBboxPatch(
            (zx, 1.8), zw, 28.6,
            boxstyle="round,pad=0.2,rounding_size=0.8",
            facecolor="#f8fafc", edgecolor="#e2e8f0", linewidth=0.8, zorder=0,
        )
        ax.add_patch(bg)
        ax.text(zx + zw / 2.0, 31.3, zt, ha="center", va="bottom", fontsize=9.0, fontweight="bold", color=C_DARK)

    # ── ZONE 1A (Top): 1D Cosserat-Brazier Hollow Tube Cross-Section Visual Schematic ──
    ax.text(13.3, 28.8, r"1D Hollow Rod: $\mathbf{q}_{1\mathrm{D}} = (\mathbf{x}, \mathbf{t}, \theta, \alpha_0, \alpha_2, \beta_2)$",
            ha="center", va="top", fontsize=7.7, color=C_OURS, fontweight="bold")
    # Draw 3 miniature geometric cross-sections left-to-right: Circular -> Hoop alpha_0 -> Brazier Oval (alpha_2, beta_2)
    th = np.linspace(0, 2 * np.pi, 120)
    r_base = 2.05
    # (i) Rest circular tube
    cx1, cy1 = 4.5, 22.8
    ax.plot(cx1 + r_base * np.cos(th), cy1 + r_base * np.sin(th), color=C_MUTED, lw=1.4)
    ax.plot(cx1 + 0.65 * r_base * np.cos(th), cy1 + 0.65 * r_base * np.sin(th), color=C_MUTED, lw=0.8, ls=":")
    ax.text(cx1, 19.4, "Rest\n" r"($r_0$)", ha="center", va="top", fontsize=6.8, color=C_MUTED)

    # (ii) Radial hoop expansion alpha_0 > 0 (Barb locking)
    cx2, cy2 = 13.0, 22.8
    ax.plot(cx2 + r_base * np.cos(th), cy2 + r_base * np.sin(th), color="#94a3b8", lw=0.9, ls="--")
    r_hoop = r_base * 1.32
    ax.fill(cx2 + r_hoop * np.cos(th), cy2 + r_hoop * np.sin(th), color="#fef2f2", alpha=0.85)
    ax.plot(cx2 + r_hoop * np.cos(th), cy2 + r_hoop * np.sin(th), color=C_BASE, lw=1.6)
    ax.plot(cx2 + 0.72 * r_hoop * np.cos(th), cy2 + 0.72 * r_hoop * np.sin(th), color=C_BASE, lw=0.9, alpha=0.7)
    for ang in (0, np.pi / 2, np.pi, 3 * np.pi / 2):
        ax.annotate("", xy=(cx2 + 1.28 * r_base * np.cos(ang), cy2 + 1.28 * r_base * np.sin(ang)),
                    xytext=(cx2 + 0.85 * r_base * np.cos(ang), cy2 + 0.85 * r_base * np.sin(ang)),
                    arrowprops=dict(arrowstyle="->", color=C_BASE, lw=0.9, mutation_scale=6))
    ax.text(cx2, 19.4, "Hoop Stretch\n" r"($\alpha_0 > 0$)", ha="center", va="top", fontsize=6.8, color=C_BASE)

    # (iii) Brazier elliptical ovalization (alpha_2, beta_2)
    cx3, cy3 = 21.6, 22.8
    ax.plot(cx3 + r_base * np.cos(th), cy3 + r_base * np.sin(th), color="#94a3b8", lw=0.9, ls="--")
    a_ov, b_ov = r_base * 1.42, r_base * 0.56
    ax.fill(cx3 + a_ov * np.cos(th), cy3 + b_ov * np.sin(th), color="#ecfdf5", alpha=0.9)
    ax.plot(cx3 + a_ov * np.cos(th), cy3 + b_ov * np.sin(th), color=C_OURS, lw=1.6)
    ax.annotate("", xy=(cx3, cy3 + b_ov + 0.15), xytext=(cx3, cy3 + 2.35),
                arrowprops=dict(arrowstyle="->", color=C_OURS, lw=1.0, mutation_scale=7))
    ax.annotate("", xy=(cx3, cy3 - b_ov - 0.15), xytext=(cx3, cy3 - 2.35),
                arrowprops=dict(arrowstyle="->", color=C_OURS, lw=1.0, mutation_scale=7))
    ax.text(cx3, 19.4, "Brazier Kink\n" r"($\alpha_2, \beta_2$)", ha="center", va="top", fontsize=6.8, color=C_OURS)

    # Thin divider between 1A and 1B
    ax.plot([2.2, 24.4], [15.4, 15.4], color="#e2e8f0", lw=0.8)

    # ── ZONE 1B (Bottom): 2D Bicubic C^1 Kirchhoff-Love Patch Schematic ──
    ax.text(13.3, 14.3, r"2D Thin Shell: $C^1$ BFS Patch & Tension-Field $E_+$",
            ha="center", va="top", fontsize=7.7, color=C_FEM, fontweight="bold")
    # Curved parametric 2D surface patch with isoparametric lines + corner tangent arrows!
    u_g = np.linspace(0, 1, 28)
    v_g = np.linspace(0, 1, 28)
    def _patch_xy(u, v):
        px = 4.8 + 14.5 * u + 2.6 * v - 0.8 * np.sin(np.pi * u) * v
        py = 4.4 + 1.2 * np.sin(np.pi * u) + 6.4 * v + 1.15 * np.sin(np.pi * v) * np.sin(np.pi * u)
        return px, py

    for vv in np.linspace(0, 1, 5):
        px, py = _patch_xy(u_g, np.full_like(u_g, vv))
        ax.plot(px, py, color=C_FEM, lw=1.1 if vv in (0.0, 1.0) else 0.55, alpha=0.9 if vv in (0.0, 1.0) else 0.55)
    for uu in np.linspace(0, 1, 5):
        px, py = _patch_xy(np.full_like(v_g, uu), v_g)
        ax.plot(px, py, color=C_FEM, lw=1.1 if uu in (0.0, 1.0) else 0.55, alpha=0.9 if uu in (0.0, 1.0) else 0.55)
    # 4 Hermite corner nodes + tangent vectors (x_u, x_v, x_uv)
    for (uu, vv) in [(0, 0), (1, 0), (0, 1), (1, 1)]:
        nx, ny = _patch_xy(uu, vv)
        ax.scatter([nx], [ny], s=22, color=C_FEM, zorder=5)
    # Highlight tangents on bottom-left corner
    n0x, n0y = _patch_xy(0, 0)
    ax.annotate("", xy=(n0x + 4.3, n0y + 1.2), xytext=(n0x, n0y), arrowprops=dict(arrowstyle="-|>", color=C_AMBER, lw=1.2, mutation_scale=8))
    ax.annotate("", xy=(n0x + 1.1, n0y + 3.2), xytext=(n0x, n0y), arrowprops=dict(arrowstyle="-|>", color=C_OURS, lw=1.2, mutation_scale=8))
    ax.text(n0x + 4.6, n0y + 0.5, r"$\mathbf{x}_u$", fontsize=7.6, color=C_AMBER, fontweight="bold")
    ax.text(n0x - 1.4, n0y + 2.8, r"$\mathbf{x}_v$", fontsize=7.6, color=C_OURS, fontweight="bold")
    ax.text(13.3, 2.7, r"12 DOFs/node $(\mathbf{x},\mathbf{x}_u,\mathbf{x}_v,\mathbf{x}_{uv})$ · Warp CUDA",
            ha="center", va="bottom", fontsize=6.9, color=C_MUTED)

    # ── ZONE 2: Nonlinear Proxy Map V = W(q) & Monolithic Tight-Inclusion IPC ──
    # Top visual: Curved hollow tube proxy surface approaching a rigid 3-olive glass barb with barrier distance d > 0!
    ax.text(39.2, 28.8, r"Proxy Map $\mathbf{V} = \mathbf{W}(\mathbf{q})$ & Inner-Bore Barrier",
            ha="center", va="top", fontsize=7.6, color=C_AMBER, fontweight="bold")
    # Glass barb profile (3 smooth olives, steel-blue translucent silhouette)
    xb = np.linspace(29.8, 43.2, 120)
    rb = 1.35 + 0.52 * np.exp(-((xb - 32.5) / 0.85) ** 2) + 0.52 * np.exp(-((xb - 36.2) / 0.85) ** 2) + 0.52 * np.exp(-((xb - 39.9) / 0.85) ** 2)
    rb = np.where(xb > 41.2, rb * np.clip(1.0 - 0.35 * (xb - 41.2), 0.45, 1.0), rb)
    yb0 = 21.8
    ax.fill_between(xb, yb0 - rb, yb0 + rb, color="#e2e8f0", alpha=0.85, zorder=1)
    ax.plot(xb, yb0 + rb, color="#475569", lw=1.1, zorder=2)
    ax.plot(xb, yb0 - rb, color="#475569", lw=1.1, zorder=2)
    # Expanded hollow silicone hose wall wrapping cleanly around barb with positive gap d > 0!
    xh = np.linspace(31.2, 48.6, 120)
    rh_in = np.interp(xh, xb, rb, right=1.22) + 0.48
    rh_in = np.where(xh > 42.2, 1.45 + 0.45 * np.exp(-((xh - 42.2) / 1.4) ** 2), rh_in)
    rh_out = rh_in + 0.72
    ax.fill_between(xh, yb0 + rh_in, yb0 + rh_out, color="#fed7aa", alpha=0.85, zorder=3)
    ax.fill_between(xh, yb0 - rh_out, yb0 - rh_in, color="#fed7aa", alpha=0.85, zorder=3)
    ax.plot(xh, yb0 + rh_out, color=C_AMBER, lw=1.2, zorder=4)
    ax.plot(xh, yb0 + rh_in, color=C_BASE, lw=1.0, ls="--", zorder=4)
    ax.plot(xh, yb0 - rh_out, color=C_AMBER, lw=1.2, zorder=4)
    ax.plot(xh, yb0 - rh_in, color=C_BASE, lw=1.0, ls="--", zorder=4)
    # Clearance indicator arrow
    ax.annotate("", xy=(36.2, yb0 + 1.87), xytext=(36.2, yb0 + 2.38),
                arrowprops=dict(arrowstyle="<->", color=C_OURS, lw=1.1, mutation_scale=6))
    ax.text(36.2, yb0 + 3.65, r"$d(\mathbf{V}) > 0$ (CCD + IPC)", ha="center", va="bottom", fontsize=7.0, color=C_OURS, fontweight="bold")
    ax.text(39.2, 17.6, "Borosilicate Barb + Expanded Hose Proxy", ha="center", va="top", fontsize=6.7, color=C_MUTED)

    # Bottom visual: Monolithic Newton-IPC Pullback Formula Card (crisp math, ZERO bullet wall!)
    eq_box = patches.FancyBboxPatch((29.2, 3.4), 20.0, 11.6, boxstyle="round,pad=0.25,rounding_size=0.6",
                                    facecolor="#ffffff", edgecolor="#cbd5e1", linewidth=0.9)
    ax.add_patch(eq_box)
    ax.text(39.2, 13.7, "Monolithic Sparse Newton-IPC", ha="center", va="top", fontsize=7.7, fontweight="bold", color=C_DARK)
    ax.text(39.2, 10.6, r"$\mathbf{H} = \mathbf{H}_{\mathrm{int}} + \mathbf{J}_W^\top \mathbf{H}_{\mathrm{IPC}} \mathbf{J}_W$",
            ha="center", va="center", fontsize=8.5, color=C_DARK)
    ax.text(39.2, 7.2, r"$\mathbf{J}_W = \partial \mathbf{W}(\mathbf{q}) / \partial \mathbf{q}$",
            ha="center", va="center", fontsize=7.6, color=C_AMBER)
    ax.text(39.2, 4.4, "Tight-Inclusion CCD · Armijo Descent",
            ha="center", va="bottom", fontsize=6.9, color=C_MUTED)

    # ── ZONE 3: Anisotropic C^1-3DGS (Top) & Implicit Adjoint SysID (Bottom) ──
    ax.text(65.4, 28.8, r"Anisotropic $C^1$-3DGS: $\boldsymbol{\Sigma}_k = \mathbf{F}_k \boldsymbol{\Sigma}_0 \mathbf{F}_k^\top$",
            ha="center", va="top", fontsize=7.6, color=C_OURS, fontweight="bold")
    # Curved Brazier-bent tube arc with tangent-aligned emerald anisotropic Gaussians vs bulging crimson isotropic circles!
    s_arc = np.linspace(-0.95, 0.95, 80)
    xa = 65.4 + 8.6 * s_arc
    ya = 21.0 + 3.6 * np.cos(1.35 * s_arc)
    ax.plot(xa, ya, color="#94a3b8", lw=0.9, ls=":")
    ax.plot(xa, ya + 1.15, color=C_DARK, lw=1.1)
    ax.plot(xa, ya - 1.15, color=C_DARK, lw=1.1)
    # 5 Anisotropic tangent-stretched ellipses along upper wall vs 2 bulging isotropic circles
    for sv in (-0.62, -0.31, 0.0, 0.31, 0.62):
        px = 65.4 + 8.6 * sv
        py = 21.0 + 3.6 * np.cos(1.35 * sv) + 1.05
        dy_dx = (-3.6 * 1.35 * np.sin(1.35 * sv)) / 8.6
        ang_deg = float(np.degrees(np.arctan(dy_dx)))
        ell = Ellipse((px, py), width=2.85, height=0.82, angle=ang_deg,
                      facecolor=C_OURS_LT, edgecolor=C_OURS, lw=1.0, alpha=0.85, zorder=4)
        ax.add_patch(ell)
    # Bulging isotropic splat comparison at apex (dashed crimson circle)
    circ_iso = Circle((65.4, 21.0 + 3.6 + 1.05), radius=1.28, facecolor="none", edgecolor=C_BASE, lw=1.0, ls="--", zorder=5)
    ax.add_patch(circ_iso)
    ax.text(59.6, 17.5, r"Anisotropic $\mathbf{F}_k$", fontsize=7.0, color=C_OURS, fontweight="bold", ha="center")
    ax.text(71.5, 17.5, "Isotropic (bloat)", fontsize=7.0, color=C_BASE, ha="center")

    ax.plot([54.8, 76.0], [15.4, 15.4], color="#e2e8f0", lw=0.8)

    # Bottom: Implicit Adjoint System Identification
    ax.text(65.4, 14.2, "Implicit Adjoint Material Identification", ha="center", va="top", fontsize=7.6, color=C_BASE, fontweight="bold")
    adj_box = patches.FancyBboxPatch((55.0, 3.4), 20.8, 8.8, boxstyle="round,pad=0.25,rounding_size=0.6",
                                     facecolor="#ffffff", edgecolor="#e2e8f0", linewidth=0.9)
    ax.add_patch(adj_box)
    ax.text(65.4, 10.6, r"$\mathbf{g}(\mathbf{q}^*, \boldsymbol{\theta}) = \mathbf{0} \;\Rightarrow\; \mathbf{H}\boldsymbol{\lambda} = -\partial\mathcal{L}/\partial\mathbf{q}^*$",
            ha="center", va="center", fontsize=7.9, color=C_DARK)
    ax.text(65.4, 6.7, r"$\nabla_{\boldsymbol{\theta}} \mathcal{L} = \boldsymbol{\lambda}^\top (\partial\mathbf{g}/\partial\boldsymbol{\theta})$",
            ha="center", va="center", fontsize=8.3, color=C_BASE)
    ax.text(65.4, 4.1, "1 Linear Solve · RGB-D / MoCap / Video", ha="center", va="bottom", fontsize=6.7, color=C_MUTED)

    # ── ZONE 4: Embedded Pure-White Miniature Cycles Studio Twins ──
    im_t1 = _crop_center_aspect(pl / "hero6_tog_white_4k.png", 1.38, zoom=1.02)
    im_t2 = _crop_center_aspect(pl / "coltraro_fold_tog_white_4k.png", 1.78, zoom=1.00, shift_y=0.05)

    # Inset axes mapped directly to figure coordinates matching Zone 4!
    ax_t1 = fig.add_axes([0.812, 0.54, 0.170, 0.34])
    ax_t1.imshow(im_t1)
    ax_t1.set_xticks([]); ax_t1.set_yticks([])
    for sp in ax_t1.spines.values():
        sp.set_edgecolor("#e2e8f0"); sp.set_linewidth(0.75)
    ax_t1.set_xlabel("Sim: Zero-Hit Coupled Bench", fontsize=6.9, color=C_DARK, labelpad=2)

    ax_t2 = fig.add_axes([0.812, 0.16, 0.170, 0.31])
    ax_t2.imshow(im_t2)
    ax_t2.set_xticks([]); ax_t2.set_yticks([])
    for sp in ax_t2.spines.values():
        sp.set_edgecolor("#e2e8f0"); sp.set_linewidth(0.75)
    ax_t2.set_xlabel(r"Real: $90^\circ$ MoCap & RGB-D", fontsize=6.9, color=C_DARK, labelpad=2)

    # ── Clean Editorial Flow Arrows Connecting the 4 Stages ──
    akw = dict(arrowstyle="-|>,head_length=0.5,head_width=0.3", lw=1.25, color="#475569")
    ax.annotate("", xy=(27.6, 22.0), xytext=(25.9, 22.0), arrowprops=akw)
    ax.annotate("", xy=(27.6, 9.2), xytext=(25.9, 9.2), arrowprops=akw)
    ax.annotate("", xy=(53.2, 22.0), xytext=(50.7, 22.0), arrowprops=akw)
    ax.annotate("", xy=(53.2, 9.2), xytext=(50.7, 9.2), arrowprops=akw)
    ax.annotate("", xy=(80.0, 22.0), xytext=(77.5, 22.0), arrowprops=akw)
    ax.annotate("", xy=(80.0, 9.2), xytext=(77.5, 9.2), arrowprops=akw)
    # Rendering loss gradient arrow downward inside Zone 3
    ax.annotate("", xy=(65.4, 14.3), xytext=(65.4, 16.5),
                arrowprops=dict(arrowstyle="-|>,head_length=0.45,head_width=0.28", lw=1.15, color=C_BASE, ls="--"))
    ax.text(66.4, 15.5, r"$\partial\mathcal{L}/\partial\mathbf{q}^*$", fontsize=7.3, color=C_BASE, va="center")

    # Graceful bottom feedback loop strictly below all zones!
    ax.plot([65.4, 65.4, 13.3], [1.8, -0.6, -0.6], color=C_BASE, lw=1.15, ls="--")
    ax.annotate("", xy=(13.3, 1.8), xytext=(13.3, -0.6),
                arrowprops=dict(arrowstyle="-|>,head_length=0.5,head_width=0.3", lw=1.15, color=C_BASE, ls="--"))
    ax.text(39.35, -2.25,
            r"Adjoint Parameter Update $\boldsymbol{\theta} = \{EA,\, EI,\, D_{\mathrm{bend}},\, D_{\mathrm{mem}},\, \gamma_c,\, \mu,\, c_d\}$",
            ha="center", va="center", fontsize=8.0, color=C_BASE)

    return _save_fig(fig, out_dir, "fig2_pipeline_overview")


def build_fig3_theory_and_baselines(scratch: Path, out_dir: Path) -> Path:
    """Fig. 3: Brazier Moment-Curvature & 1D/2D Hard Academic Baseline Convergence (Table 1)."""
    m2 = json.loads((scratch / "siga_phase5" / "siga_m2_academic_tables.json").read_text(encoding="utf-8"))
    t1 = m2["table1"]

    fig, axes = plt.subplots(1, 3, figsize=(13.2, 3.45))

    # (a) Brazier Moment-Curvature
    ax = axes[0]
    _despine(ax)
    m_th = t1["brazier_theory_m_crit_mnm"]
    k_th = t1["brazier_theory_kappa_crit"]
    ax.axhline(m_th, color=C_DARK, ls=":", lw=1.15, label=rf"Brazier (1927) $M_{{\mathrm{{crit}}}}={m_th:.2f}$")
    ax.axvline(k_th, color="#94a3b8", ls=":", lw=0.9)
    styles = [
        ("Classic DER (Rigid Section)", C_BASE, "--", "o", 1.55),
        ("Ours v1 (spd_exact, N=20)", C_AMBER, "-.", "s", 1.45),
        ("Ours v2 (kink_exact, N=12)", C_OURS_LT, "-", "^", 1.5),
        ("Ours v2 (kink_exact, N=20)", C_OURS, "-", "D", 1.95),
    ]
    for row in t1["brazier_rows"]:
        for name, col, ls, mk, lw in styles:
            if row["method"] == name:
                short = (
                    name.replace(" (Rigid Section)", "")
                    .replace(" (kink_exact, ", " (")
                    .replace(" (spd_exact, ", " (")
                )
                ax.plot(row["k_curve"], row["m_curve"], color=col, ls=ls, marker=mk, ms=3.2, lw=lw,
                        label=f"{short}: {row['err_vs_brazier_pct']:.1f}%")
    ax.set_xlabel(r"Mean Curvature $\kappa$ ($\mathrm{m}^{-1}$)")
    ax.set_ylabel(r"Bending Moment $M$ ($\mathrm{mN\cdot m}$)")
    ax.set_title("(a) Brazier Tube Collapse & Snap-Back", pad=6)
    ax.grid(True, axis="y", alpha=0.8)
    ax.legend(loc="upper left", frameon=False, fontsize=7.0)
    ax.set_ylim(0, 49)

    # (b) 1D Cantilever Error vs DOFs (log-log)
    ax = axes[1]
    _despine(ax)
    fem_r = [r for r in t1["cantilever_rows"] if "FEM" in r["method"]]
    der_r = [r for r in t1["cantilever_rows"] if "DER" in r["method"]]
    our_r = [r for r in t1["cantilever_rows"] if "Ours" in r["method"]]
    ax.loglog([r["dofs"] for r in fem_r], [r["err_vs_eb_pct"] for r in fem_r], "o-", color=C_FEM, lw=1.7, ms=5.2, label="3D Tet FEM (SNH)")
    ax.loglog([r["dofs"] for r in der_r], [r["err_vs_eb_pct"] for r in der_r], "s--", color=C_BASE, lw=1.6, ms=5.0, label="Classic DER")
    ax.loglog([r["dofs"] for r in our_r], [r["err_vs_eb_pct"] for r in our_r], "D-", color=C_OURS, lw=1.9, ms=5.2, label=r"Ours $C^1$-Brazier")
    ax.annotate(r"$50\;\mathrm{DOFs} \rightarrow 1.29\%$" "\n" r"($211\times$ fewer than FEM)",
                xy=(50, 1.29), xytext=(125, 1.75),
                arrowprops=dict(arrowstyle="->", color=C_OURS, lw=1.0), fontsize=7.4, color=C_OURS)
    ax.set_xlabel("Total Degrees of Freedom (log scale)")
    ax.set_ylabel("Tip Deflection Error vs. Exact EB (%)")
    ax.set_title("(b) 1D Cantilever Convergence", pad=6)
    ax.grid(True, axis="y", which="both", alpha=0.65)
    ax.legend(loc="upper center", bbox_to_anchor=(0.44, 0.96), frameon=False, fontsize=7.2)
    ax.set_ylim(0.8, 70)

    # (c) 2D Shell Bending Error vs DOFs
    ax = axes[2]
    _despine(ax)
    c0_r = [r for r in t1["shell_rows"] if "C-IPC" in r["method"]]
    c1_r = [r for r in t1["shell_rows"] if "Ours" in r["method"]]
    ax.plot([r["dofs"] for r in c0_r], [r["err_vs_kl_pct"] for r in c0_r], "s--", color=C_BASE, lw=1.7, ms=5.2,
            label=r"$C^0$ C-IPC Shell (44.4 s @ 546)")
    ax.plot([r["dofs"] for r in c1_r], [r["err_vs_kl_pct"] for r in c1_r], "D-", color=C_OURS, lw=1.9, ms=5.2,
            label=r"Ours $C^1$-KL Shell (1.05 s @ 588)")
    ax.annotate(r"$12.3\times$ lower error" "\n" r"$42.2\times$ faster",
                xy=(588, 2.23), xytext=(290, 14.5),
                arrowprops=dict(arrowstyle="->", color=C_OURS, lw=1.0), fontsize=7.5, color=C_OURS)
    ax.set_xlabel("Shell Degrees of Freedom")
    ax.set_ylabel("Tip Deflection Error vs. KL Theory (%)")
    ax.set_title(r"(c) 2D Thin-Shell Bending vs. $C^0$ C-IPC", pad=6)
    ax.grid(True, axis="y", alpha=0.8)
    ax.legend(loc="upper right", frameon=False, fontsize=7.1)
    ax.set_ylim(0, 56)

    fig.tight_layout(w_pad=1.8)
    return _save_fig(fig, out_dir, "fig3_theory_and_baselines")


def build_fig4_barb_selflock(scratch: Path, out_dir: Path) -> Path:
    """Fig. 4: 3-Olive Borosilicate Glass Barb Interference Self-Lock & Falsification (Table 2)."""
    m2 = json.loads((scratch / "siga_phase5" / "siga_m2_academic_tables.json").read_text(encoding="utf-8"))
    rows = m2["table2"]["rows"]
    pl = scratch / "siga_phase9_tog" / "plates_4k"
    h4_img = _crop_center_aspect(pl / "hero4_tog_white_4k.png", 1.56, zoom=1.04)

    fig, (ax0, ax1) = plt.subplots(1, 2, figsize=(13.2, 3.65), gridspec_kw={"width_ratios": [1.34, 1.0]})
    ax0.imshow(h4_img)
    ax0.set_xticks([]); ax0.set_yticks([])
    for sp in ax0.spines.values():
        sp.set_edgecolor("#e2e8f0"); sp.set_linewidth(0.75)
    ax0.set_title(r"(a) Coaxial Insertion & Release: $\mu=0.85$ Self-Lock (Top) vs. $\mu=0.0$ Slip-Off (Bottom)", pad=6)
    # Clean borderless inline serif typography directly on pure white studio margins (ZERO dark boxes!)
    ax0.text(0.03, 0.94, r"$\mu = 0.85$: Self-Locked ($+65.4\%$ Hoop, $+0.002\,$mm Bore Clear)",
             transform=ax0.transAxes, fontsize=7.9, color=C_BASE, fontweight="bold", va="top")
    ax0.text(0.03, 0.06, r"$\mu = 0.00$ Counterfactual: Elastic Hoop Recoil Slides Off",
             transform=ax0.transAxes, fontsize=7.9, color=C_FEM, fontweight="bold", va="bottom")

    _despine(ax1, keep_right=True)
    labels = ["Classic DER\n(43 DOFs)", "Ours " r"$C^1$" "\n(110 DOFs)", "3D Tet FEM\n(7,128 DOFs)", "PhysX 5 GPU\n(17,550 DOFs)"]
    order = [0, 3, 2, 1]
    hoop = [rows[i]["hoop_expansion_pct"] for i in order]
    pull = [rows[i]["pull_off_mu085_n"] for i in order]
    x = np.arange(len(labels))
    w = 0.35
    b1 = ax1.bar(x - w / 2, hoop, w, color=[C_BASE, C_OURS, C_FEM, C_VIOLET], alpha=0.90)
    ax1.set_ylabel("Peak Cuff Hoop Expansion (%)", color=C_DARK)
    ax1.set_ylim(0, 92)
    ax1.set_xticks(x); ax1.set_xticklabels(labels, fontsize=7.6)
    ax1.grid(True, axis="y", alpha=0.8)

    ax2 = ax1.twinx()
    ax2.spines["top"].set_visible(False)
    ax2.spines["left"].set_visible(False)
    ax2.spines["right"].set_color(C_AMBER)
    ax2.spines["right"].set_linewidth(0.75)
    b2 = ax2.bar(x + w / 2, pull, w, color="#f6d5b0", alpha=0.92, hatch="///", edgecolor=C_AMBER, linewidth=0.85)
    ax2.set_ylabel("Axial Pull-Off Capacity (N)", color=C_AMBER)
    ax2.tick_params(axis="y", colors=C_AMBER)
    ax2.set_ylim(0, 4.1)

    for rect, v in zip(b1, hoop):
        ax1.text(rect.get_x() + rect.get_width() / 2, v + 1.5, f"{v:.1f}%", ha="center", va="bottom", fontsize=7.1, color=C_DARK)
    for rect, v in zip(b2, pull):
        ax2.text(rect.get_x() + rect.get_width() / 2, v + 0.08, f"{v:.2f} N", ha="center", va="bottom", fontsize=7.1, color=C_AMBER)

    ax1.set_title(r"(b) Interference Locking ($65\times$–$160\times$ Fewer DOFs)", pad=6)
    leg_handles = [
        patches.Patch(facecolor=C_OURS, alpha=0.90, label="Peak Hoop Expansion (%)"),
        patches.Patch(facecolor="#f6d5b0", edgecolor=C_AMBER, hatch="///", label=r"Pull-Off Capacity @ $\mu=0.85$ (N)"),
    ]
    ax1.legend(handles=leg_handles, loc="upper left", fontsize=7.2, frameon=False)
    fig.tight_layout(w_pad=1.8)
    return _save_fig(fig, out_dir, "fig4_barb_selflock")


def build_fig5_unified_contact_heroes(scratch: Path, out_dir: Path) -> Path:
    """Fig. 5: 2x2 Pure-White ACM TOG Cycles Showcase of Coupled 1D-1D, 1D-2D, and Condenser Bench."""
    pl = scratch / "siga_phase9_tog" / "plates_4k"
    m5 = json.loads((scratch / "siga_phase5" / "siga_m3_hero_summary.json").read_text(encoding="utf-8"))
    m6 = json.loads((scratch / "siga_phase6" / "siga_p6_mega_scenes_summary.json").read_text(encoding="utf-8"))

    items = [
        (_crop_center_aspect(pl / "hero2_tog_white_4k.png", 1.62, zoom=1.08),
         rf"(a) Tight Reef Knot (420 DOFs) · Pinch Ovalization {m5['hero2']['max_ovalization_a_pct']:.1f}%, 0 Intersections"),
        (_crop_center_aspect(pl / "hero5_tog_white_4k.png", 1.62, zoom=1.14, shift_y=0.02),
         rf"(b) $10\times 10\; C^1$ Linen + Drawstring + Brass Sphere ({m6['hero5']['total_dofs']:,} DOFs) · $+{m6['hero5']['min_ball_clearance_mm']:.2f}\,$mm Clear"),
        (_crop_center_aspect(pl / "hero6_tog_white_4k.png", 1.62, zoom=1.00),
         rf"(c) Borosilicate Condenser Bench ({m6['hero6']['total_dofs']} DOFs) · Hoop $+{m6['hero6']['peak_hoop_expansion_pct']:.1f}\%$, $+{m6['hero6']['min_bore_clearance_mm']:.3f}\,$mm Clear"),
        (_crop_center_aspect(pl / "hero1_tog_white_4k.png", 1.62, zoom=1.05, shift_y=0.03),
         rf"(d) 3-Way Brazier Kink: DER (Back) vs. 5,328-DOF 3D FEM (Mid) vs. Ours 250-DOF $C^1$ (Front, {m5['hero1']['peak_ovalization_ours_pct']:.1f}%)"),
    ]
    fig, axes = plt.subplots(2, 2, figsize=(13.2, 7.35), facecolor="#ffffff")
    for ax, (im, title) in zip(axes.ravel(), items):
        ax.imshow(im)
        ax.set_xticks([]); ax.set_yticks([])
        for sp in ax.spines.values():
            sp.set_edgecolor("#e2e8f0"); sp.set_linewidth(0.75)
        ax.set_xlabel(title, fontsize=8.3, color=C_DARK, labelpad=4)
    fig.subplots_adjust(left=0.008, right=0.992, top=0.99, bottom=0.06, wspace=0.04, hspace=0.14)
    return _save_fig(fig, out_dir, "fig5_unified_contact_heroes")


def build_fig6_aniso_3dgs_ablation(scratch: Path, out_dir: Path) -> Path:
    """Fig. 6: Deformation-Gradient Anisotropic C1-3DGS vs Isotropic Splat Ablation at Peak Kink."""
    h7 = np.load(scratch / "siga_phase6" / "hero_caches" / "hero7_3dgs_kink_ablation.npz")
    ov_max = np.array([float(o.max()) * 100.0 for o in h7["ov"]])
    peak_i = int(np.argmax(ov_max))
    rgb_ref = h7["rgb_ref"][peak_i]
    rgb_ani = h7["rgb_aniso"][peak_i]
    rgb_iso = h7["rgb_iso"][peak_i]
    psnr_a = h7["psnr_aniso"]
    psnr_i = h7["psnr_iso"]

    err_iso = np.clip(np.mean(np.abs(rgb_iso.astype(np.float32) - rgb_ref.astype(np.float32)), axis=-1) * 5.5, 0, 255).astype(np.uint8)
    err_ani = np.clip(np.mean(np.abs(rgb_ani.astype(np.float32) - rgb_ref.astype(np.float32)), axis=-1) * 5.5, 0, 255).astype(np.uint8)
    hm_iso = cv2.cvtColor(cv2.applyColorMap(err_iso, cv2.COLORMAP_TURBO), cv2.COLOR_BGR2RGB)
    hm_ani = cv2.cvtColor(cv2.applyColorMap(err_ani, cv2.COLORMAP_TURBO), cv2.COLOR_BGR2RGB)
    w_half = hm_iso.shape[1] // 2
    hm_split = np.hstack([hm_iso[:, :w_half], hm_ani[:, w_half:]])

    fig = plt.figure(figsize=(13.2, 4.75))
    gs = fig.add_gridspec(2, 4, height_ratios=[1.22, 1.0], hspace=0.36, wspace=0.06)

    top_items = [
        (rgb_iso, f"(a) Isotropic Splat ({psnr_i[peak_i]:.2f} dB)"),
        (rgb_ani, rf"(b) Ours Anisotropic $C^1$-3DGS ({psnr_a[peak_i]:.2f} dB)"),
        (rgb_ref, "(c) Dense Supersampled Reference"),
        (hm_split, r"(d) $5\times$ Error: Iso (Left) vs. Ours (Right)"),
    ]
    for ci, (im, lbl) in enumerate(top_items):
        ax = fig.add_subplot(gs[0, ci])
        ax.imshow(im)
        if ci == 3:
            ax.axvline(w_half, color="#ffffff", lw=1.2, ls="--")
        ax.set_xticks([]); ax.set_yticks([])
        for sp in ax.spines.values():
            sp.set_edgecolor("#cbd5e1"); sp.set_linewidth(0.75)
        ax.set_title(lbl, fontsize=8.4, pad=4)

    ax_curve = fig.add_subplot(gs[1, :])
    _despine(ax_curve, keep_right=True)
    fr = np.arange(len(psnr_a))
    ax_curve.plot(fr, psnr_a, color=C_OURS, lw=1.95, label=rf"Ours Anisotropic $C^1$-3DGS (Mean {float(np.mean(psnr_a)):.2f} dB)")
    ax_curve.plot(fr, psnr_i, color=C_BASE, lw=1.7, ls="--", label=f"Isotropic Splat Baseline (Mean {float(np.mean(psnr_i)):.2f} dB)")
    ax_curve.fill_between(fr, psnr_i, psnr_a, color=C_OURS_LT, alpha=0.25)
    ax_curve.set_xlabel("Kink-and-Rebound Frame Index")
    ax_curve.set_ylabel("PSNR vs. Reference (dB)")
    ax_curve.set_ylim(25.8, 37.2)
    ax_curve.grid(True, axis="y", alpha=0.8)

    ax_ov = ax_curve.twinx()
    ax_ov.spines["top"].set_visible(False)
    ax_ov.spines["left"].set_visible(False)
    ax_ov.spines["right"].set_color(C_AMBER)
    ax_ov.spines["right"].set_linewidth(0.75)
    ax_ov.plot(fr, ov_max, color=C_AMBER, lw=1.35, ls=":", label=f"Peak Brazier Ovalization (Max {ov_max[peak_i]:.1f}%)")
    ax_ov.set_ylabel("Brazier Ovalization (%)", color=C_AMBER)
    ax_ov.tick_params(axis="y", colors=C_AMBER)
    ax_ov.set_ylim(-14, 75)

    h1, l1 = ax_curve.get_legend_handles_labels()
    h2, l2 = ax_ov.get_legend_handles_labels()
    ax_curve.legend(h1 + h2, l1 + l2, loc="lower center", ncol=3, fontsize=7.5, frameon=False)
    ax_curve.set_title(rf"(e) Per-Frame Photometric Fidelity Across Brazier Kink ($+{float(np.mean(psnr_a - psnr_i)):.2f}\,$dB Mean Gain)", pad=5)
    return _save_fig(fig, out_dir, "fig6_aniso_3dgs_ablation")


def build_fig7_real_phystwin(scratch: Path, out_dir: Path) -> Path:
    """Fig. 7: Real-World Validation I — PhysTwin (ICCV 2025) 3-Camera RealSense RGB-D (Table 3 Part A)."""
    p7 = json.loads((scratch / "siga_phase7" / "siga_p7_real_world_table3.json").read_text(encoding="utf-8"))
    rows = p7["phystwin_iccv2025"]
    vid = scratch / "siga_phase7" / "phystwin_real_rgb_overlay.mp4"

    cap = cv2.VideoCapture(str(vid))
    n_tot = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    sample_fracs = [0.12, 0.44, 0.68, 0.90]
    ep_imgs = []
    for frac in sample_fracs:
        cap.set(cv2.CAP_PROP_POS_FRAMES, min(n_tot - 1, int(frac * n_tot)))
        ok, bgr = cap.read()
        if ok:
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            H, W = rgb.shape[:2]
            ep_imgs.append(rgb[int(0.172 * H) : int(0.838 * H), int(0.02 * W) : int(0.98 * W)])
    cap.release()

    fig = plt.figure(figsize=(13.2, 4.9))
    gs_outer = fig.add_gridspec(2, 1, height_ratios=[0.74, 1.05], hspace=0.28)
    gs_top = gs_outer[0].subgridspec(1, 4, wspace=0.05)
    gs_bot = gs_outer[1].subgridspec(1, 2, wspace=0.22)

    ep_short = [
        r"\texttt{single\_lift\_rope}" "\n" r"($37.6\times$ fewer DOFs)",
        r"\texttt{rope\_double\_hand}" "\n" r"($28.8\times$ fewer DOFs)",
        r"\texttt{double\_lift\_cloth\_1}" "\n" r"($24.2\times$ fewer DOFs)",
        r"\texttt{single\_lift\_cloth\_1}" "\n" r"($28.0\times$ fewer DOFs)",
    ]
    ep_plain = [
        "single_lift_rope\n(37.6× fewer DOFs)",
        "rope_double_hand\n(28.8× fewer DOFs)",
        "double_lift_cloth_1\n(24.2× fewer DOFs)",
        "single_lift_cloth_1\n(28.0× fewer DOFs)",
    ]
    for ci, (im, lbl) in enumerate(zip(ep_imgs, ep_plain)):
        ax = fig.add_subplot(gs_top[0, ci])
        ax.imshow(im)
        ax.set_xticks([]); ax.set_yticks([])
        for sp in ax.spines.values():
            sp.set_edgecolor("#cbd5e1"); sp.set_linewidth(0.75)
        ax.set_title(f"({chr(97 + ci)}) {lbl}", fontsize=8.0, pad=4)
        ax.set_xlabel(r"PhysTwin (L)  |  Ours $C^1$ (R)", fontsize=7.1, color=C_MUTED, labelpad=2)

    # (e) Unseen-Future L2 & Chamfer comparison (ZERO exclamation marks or gaudy stars!)
    ax_err = fig.add_subplot(gs_bot[0, 0])
    _despine(ax_err)
    names = ["Single\nRope", "Double\nRope", "Double\nCloth", "Single\nCloth"]
    x = np.arange(len(names))
    w = 0.20
    ax_err.bar(x - 1.5 * w, [r["phystwin_test_err_mm"] for r in rows], w, color=C_FEM, alpha=0.90, label="PhysTwin Official L2")
    ax_err.bar(x - 0.5 * w, [r["ours_test_err_mm"] for r in rows], w, color=C_OURS, alpha=0.92, label=r"Ours $C^1$ L2 ($24$–$38\times$ fewer DOFs)")
    ax_err.bar(x + 0.5 * w, [r["phystwin_test_chamfer_mm"] for r in rows], w, color="#dce8f4", edgecolor=C_FEM, hatch="///", linewidth=0.7, label="PhysTwin Official Chamfer")
    ax_err.bar(x + 1.5 * w, [r["ours_test_chamfer_mm"] for r in rows], w, color="#d1efe4", edgecolor=C_OURS, hatch="///", linewidth=0.7, label=r"Ours $C^1$ Chamfer ($\dagger$ lower than official)")
    for i, r in enumerate(rows):
        if r["ours_test_chamfer_mm"] < r["phystwin_test_chamfer_mm"]:
            ax_err.text(x[i] + 1.5 * w, r["ours_test_chamfer_mm"] + 1.3, r"$\dagger$", ha="center", va="bottom", color=C_OURS, fontsize=9.5, fontweight="bold")
    ax_err.set_xticks(x); ax_err.set_xticklabels(names)
    ax_err.set_ylabel("Unseen Future 3D Error (mm)")
    ax_err.set_title(r"(e) Unseen-Future Accuracy vs. PhysTwin Official", pad=5)
    ax_err.grid(True, axis="y", alpha=0.8)
    ax_err.legend(loc="upper left", ncol=2, fontsize=6.8, frameon=False)
    ax_err.set_ylim(0, 68)

    # (f) Log-scale DOF Compression
    ax_dof = fig.add_subplot(gs_bot[0, 1])
    _despine(ax_dof)
    pt_d = [r["phystwin_dofs"] for r in rows]
    ou_d = [r["ours_dofs"] for r in rows]
    w2 = 0.34
    ax_dof.bar(x - w2 / 2, pt_d, w2, color=C_FEM, alpha=0.88, label="PhysTwin Particle DOFs")
    ax_dof.bar(x + w2 / 2, ou_d, w2, color=C_OURS, alpha=0.92, label=r"Ours $C^1$ Continuum DOFs")
    ax_dof.set_yscale("log")
    for i, r in enumerate(rows):
        ax_dof.text(x[i] + w2 / 2, r["ours_dofs"] * 1.28, f"{r['dof_compression_x']:.1f}×\nfewer", ha="center", va="bottom", fontsize=7.2, color=C_OURS)
    ax_dof.set_xticks(x); ax_dof.set_xticklabels(names)
    ax_dof.set_ylabel("State Degrees of Freedom (log scale)")
    ax_dof.set_title("(f) 24.2×–37.6× State-Space Compression (Mean 29.7×)", pad=5)
    ax_dof.grid(True, axis="y", which="both", alpha=0.6)
    ax_dof.legend(loc="upper left", fontsize=7.3, frameon=False)
    ax_dof.set_ylim(60, 45000)

    return _save_fig(fig, out_dir, "fig7_real_phystwin")


def build_fig8_real_coltraro_and_lab(scratch: Path, out_dir: Path) -> Path:
    """Fig. 8: Real-World Validation II — Blender Cycles Pure-White Coltraro 90° Fold + Crossover + Real Lab Video."""
    p7 = json.loads((scratch / "siga_phase7" / "siga_p7_real_world_table3.json").read_text(encoding="utf-8"))
    rows = p7["coltraro_ijrr2025"]
    pl = scratch / "siga_phase9_tog" / "plates_4k"

    fig = plt.figure(figsize=(13.2, 5.55), facecolor="#ffffff")
    gs_outer = fig.add_gridspec(2, 1, height_ratios=[0.95, 1.0], hspace=0.30)
    gs_top = gs_outer[0].subgridspec(1, 2, width_ratios=[1.82, 1.0], wspace=0.10)
    gs_bot = gs_outer[1].subgridspec(1, 2, wspace=0.22)

    # (a) Top-Left: Native Blender Cycles Pure-White 3-Way Real MoCap 90-deg Tabletop Fold Comparison!
    ax_c3 = fig.add_subplot(gs_top[0, 0])
    im_cf = _crop_center_aspect(pl / "coltraro_fold_tog_white_4k.png", 2.45, zoom=1.02, shift_y=0.05)
    ax_c3.imshow(im_cf)
    ax_c3.set_xticks([]); ax_c3.set_yticks([])
    for sp in ax_c3.spines.values():
        sp.set_edgecolor("#e2e8f0"); sp.set_linewidth(0.75)
    ax_c3.text(0.18, 0.91, "Real 120 Hz MoCap (GT)", transform=ax_c3.transAxes, ha="center", va="top", fontsize=7.9, color=C_FEM, fontweight="bold")
    ax_c3.text(0.50, 0.91, r"Grinspun $C^0$ (105.6 mm)", transform=ax_c3.transAxes, ha="center", va="top", fontsize=7.9, color=C_BASE, fontweight="bold")
    ax_c3.text(0.83, 0.91, r"Ours $C^1$ Hermite (57.7 mm)", transform=ax_c3.transAxes, ha="center", va="top", fontsize=7.9, color=C_OURS, fontweight="bold")
    ax_c3.set_title(r"(a) Coltraro (IJRR 2025) Zero-Shot $90^\circ$ Tabletop Fold (Polyester, 120 Hz MoCap)", pad=5)

    # (b) Top-Right: Real Chemistry Lab Distillation Video Cross-Hose Zero-Shot
    ax_lab = fig.add_subplot(gs_top[0, 1])
    bv_img = np.asarray(Image.open(scratch / "siga_phase4" / "demo5_real_video_bv17_sysid_zeroshot.png").convert("RGB"))
    H_b, W_b = bv_img.shape[:2]
    crop_lab = bv_img[int(0.240 * H_b) : int(0.955 * H_b), int(0.688 * W_b) : int(0.985 * W_b)]
    ax_lab.imshow(crop_lab)
    ax_lab.set_xticks([]); ax_lab.set_yticks([])
    for sp in ax_lab.spines.values():
        sp.set_edgecolor("#cbd5e1"); sp.set_linewidth(0.75)
    ax_lab.set_title("(b) Real Lab Distillation: Unseen Hose IoU 0.855", pad=5)
    ax_lab.set_xlabel("Train Inlet 0.848 | Unseen Outlet 0.855 (4.23 mm RMSE)", fontsize=7.3, color=C_MUTED, labelpad=3)

    # (c) Bottom-Left: Curvature Crossover across 4 regimes
    ax0 = fig.add_subplot(gs_bot[0, 0])
    _despine(ax0)
    regimes = ["Train\nA3 Slow", "ZS A2\nSway", "ZS ±50°\n3D Twist", "ZS 90°\nTable Fold"]
    c1_means = [
        float(np.mean([r["ours_train_rmse_mm"] for r in rows])),
        float(np.mean([r["ours_zeroshot_a2_size_rmse_mm"] for r in rows])),
        float(np.mean([r["ours_zeroshot_twist_rmse_mm"] for r in rows])),
        float(np.mean([r["ours_zeroshot_tablefold_rmse_mm"] for r in rows])),
    ]
    c0_means = [
        float(np.mean([r["c0_train_rmse_mm"] for r in rows])),
        float(np.mean([r["c0_zeroshot_a2_size_rmse_mm"] for r in rows])),
        float(np.mean([r["c0_zeroshot_twist_rmse_mm"] for r in rows])),
        float(np.mean([r["c0_zeroshot_tablefold_rmse_mm"] for r in rows])),
    ]
    xr = np.arange(len(regimes))
    ax0.axvspan(1.55, 3.35, color="#f0faf6", alpha=0.95, zorder=0)
    ax0.plot(xr, c0_means, "s--", color=C_BASE, lw=1.8, ms=5.8, label=r"Full-Hessian Grinspun $C^0$")
    ax0.plot(xr, c1_means, "D-", color=C_OURS, lw=2.0, ms=5.8, label=r"Ours $C^1$ Hermite Shell")
    ax0.annotate(r"$-23.9\%$ RMSE" "\n(40.2 vs. 52.8 mm)", xy=(3, c1_means[3]), xytext=(1.45, 45.0),
                 arrowprops=dict(arrowstyle="->", color=C_OURS, lw=1.05), fontsize=7.6, color=C_OURS)
    ax0.text(2.45, 17.0, r"High-Curvature $C^1$ Advantage", ha="center", fontsize=7.5, color=C_OURS)
    ax0.set_xticks(xr); ax0.set_xticklabels(regimes)
    ax0.set_ylabel("4-Fabric Mean 3D Marker RMSE (mm)")
    ax0.set_title("(c) Coltraro Curvature Crossover (4 Real Fabrics)", pad=5)
    ax0.grid(True, axis="y", alpha=0.8)
    ax0.legend(loc="upper left", fontsize=7.4, frameon=False)
    ax0.set_ylim(14, 60)

    # (d) Bottom-Right: Per-fabric 90-deg Tabletop Contact Fold breakdown
    ax1 = fig.add_subplot(gs_bot[0, 1])
    _despine(ax1)
    fabs = [r["fabric"].capitalize() for r in rows]
    xf = np.arange(len(fabs))
    w = 0.34
    b0 = ax1.bar(xf - w / 2, [r["c0_zeroshot_tablefold_rmse_mm"] for r in rows], w, color=C_BASE, alpha=0.88, label=r"Grinspun $C^0$ (1$\times$)")
    b1 = ax1.bar(xf + w / 2, [r["ours_zeroshot_tablefold_rmse_mm"] for r in rows], w, color=C_OURS, alpha=0.92, label=r"Ours $C^1$ Hermite")
    for rect in b0:
        v = rect.get_height()
        ax1.text(rect.get_x() + rect.get_width() / 2, v + 1.6, f"{v:.1f}", ha="center", va="bottom", fontsize=7.1, color=C_BASE)
    for rect in b1:
        v = rect.get_height()
        ax1.text(rect.get_x() + rect.get_width() / 2, v + 1.6, f"{v:.1f}", ha="center", va="bottom", fontsize=7.1, color=C_OURS, fontweight="bold")
    ax1.set_xticks(xf); ax1.set_xticklabels(fabs)
    ax1.set_ylabel(r"Zero-Shot $90^\circ$ Fold RMSE (mm)")
    ax1.set_title(r"(d) Per-Fabric Zero-Shot $90^\circ$ Tabletop Fold", pad=5)
    ax1.grid(True, axis="y", alpha=0.8)
    ax1.legend(loc="upper left", fontsize=7.4, frameon=False)
    ax1.set_ylim(0, 120)

    return _save_fig(fig, out_dir, "fig8_real_coltraro_and_lab")


def build_fig9_gpu_scaling(scratch: Path, out_dir: Path) -> Path:
    """Fig. 9: Warp 1.19 CUDA Sparse Shell Assembly & Solver Scaling."""
    m2 = json.loads((scratch / "siga_phase5" / "siga_m2_academic_tables.json").read_text(encoding="utf-8"))
    sc = m2["table4_5"]["shell_gpu_scaling"]

    fig, (ax0, ax1) = plt.subplots(1, 2, figsize=(7.0, 2.75))
    _despine(ax0)
    _despine(ax1)

    dofs = [r["dofs"] for r in sc]
    cpu_ms = [r["cpu_asm_ms"] for r in sc]
    gpu_ms = [r["gpu_sparse_asm_ms"] for r in sc]
    sp = [r["gpu_speedup_x"] for r in sc]

    ax0.plot(dofs, cpu_ms, "s--", color=C_BASE, lw=1.6, ms=5.0, label="CPU Sparse Assembly")
    ax0.plot(dofs, gpu_ms, "D-", color=C_OURS, lw=1.8, ms=5.0, label="Warp 1.19 CUDA Sparse")
    for d, g, s in zip(dofs, gpu_ms, sp):
        ax0.annotate(f"{s:.1f}×", xy=(d, g), xytext=(d, g + 8.5), ha="center", fontsize=7.2, color=C_OURS)
    ax0.set_xlabel(r"$C^1$ Shell DOFs ($4\times 4$ to $16\times 16$)")
    ax0.set_ylabel("Assembly Time (ms)")
    ax0.set_title("(a) Sparse Hessian Assembly", pad=5)
    ax0.grid(True, axis="y", alpha=0.8)
    ax0.legend(loc="upper left", fontsize=7.0, frameon=False)
    ax0.set_ylim(0, 102)

    grids = ["4×4*\n(300)", "8×8\n(972)", "12×12\n(2,028)", "16×16\n(3,468)"]
    x = np.arange(len(grids))
    ax1.bar(x, gpu_ms, 0.50, color=C_OURS, alpha=0.92, label="Warp GPU Assembly")
    ax1.bar(x, [r["warp_cg_ms"] for r in sc], 0.50, bottom=gpu_ms, color=C_FEM, alpha=0.88, label="Warp CG Linear Solve")
    ax1.annotate("*1st-call CUDA\nJIT warm-up", xy=(0, 117), xytext=(0.75, 96),
                 arrowprops=dict(arrowstyle="->", color=C_MUTED, lw=0.85), fontsize=6.8, color=C_MUTED)
    for xi, (gm, cm) in enumerate(zip(gpu_ms, [r["warp_cg_ms"] for r in sc])):
        if xi > 0:
            ax1.text(xi, gm + cm + 2.5, f"{gm+cm:.1f} ms", ha="center", va="bottom", fontsize=6.9, color=C_DARK)
    ax1.set_xticks(x); ax1.set_xticklabels(grids, fontsize=7.2)
    ax1.set_ylabel("Wall Time per Newton Step (ms)")
    ax1.set_title("(b) End-to-End GPU Step Breakdown", pad=5)
    ax1.grid(True, axis="y", alpha=0.8)
    ax1.legend(loc="upper right", fontsize=6.9, frameon=False)
    ax1.set_ylim(0, 134)

    fig.tight_layout(w_pad=1.4)
    return _save_fig(fig, out_dir, "fig9_gpu_scaling")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scratch-root", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()

    out = {}
    for name, fn in [
        ("fig1_teaser", lambda: build_fig1_teaser(args.scratch_root, args.out_dir)),
        ("fig2_pipeline_overview", lambda: build_fig2_pipeline_overview(args.scratch_root, args.out_dir)),
        ("fig3_theory_and_baselines", lambda: build_fig3_theory_and_baselines(args.scratch_root, args.out_dir)),
        ("fig4_barb_selflock", lambda: build_fig4_barb_selflock(args.scratch_root, args.out_dir)),
        ("fig5_unified_contact_heroes", lambda: build_fig5_unified_contact_heroes(args.scratch_root, args.out_dir)),
        ("fig6_aniso_3dgs_ablation", lambda: build_fig6_aniso_3dgs_ablation(args.scratch_root, args.out_dir)),
        ("fig7_real_phystwin", lambda: build_fig7_real_phystwin(args.scratch_root, args.out_dir)),
        ("fig8_real_coltraro_and_lab", lambda: build_fig8_real_coltraro_and_lab(args.scratch_root, args.out_dir)),
        ("fig9_gpu_scaling", lambda: build_fig9_gpu_scaling(args.scratch_root, args.out_dir)),
    ]:
        p = fn()
        out[name] = str(p)
        print(f"[ACM TOG Figure] Generated {p}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
