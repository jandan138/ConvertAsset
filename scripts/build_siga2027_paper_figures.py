"""Publication-Grade ACM TOG / SIGGRAPH Asia 2027 Figure Generator (Teaser + Figs. 2-9).

Reads verified Phase 4, Phase 5 (M2/M3), Phase 6, Phase 7 v2, and Phase 8 Cycles renders & JSON tables,
producing 300-DPI PNG + print-ready PDF figures styled for two-column ACM Transactions on Graphics.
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


plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 8.5,
    "axes.titlesize": 9.5,
    "axes.labelsize": 8.5,
    "xtick.labelsize": 7.8,
    "ytick.labelsize": 7.8,
    "legend.fontsize": 7.6,
    "axes.edgecolor": "#334155",
    "axes.linewidth": 0.8,
    "grid.color": "#cbd5e1",
    "grid.linewidth": 0.5,
    "grid.linestyle": "--",
    "figure.facecolor": "#ffffff",
    "axes.facecolor": "#ffffff",
    "savefig.facecolor": "#ffffff",
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
})

C_OURS = "#059669"
C_BASE = "#dc2626"
C_FEM = "#0284c7"
C_AMBER = "#d97706"
C_DARK = "#0f172a"
C_MUTED = "#64748b"


def _save_fig(fig: plt.Figure, out_dir: Path, stem: str, dpi: int = 300) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    png_p = out_dir / f"{stem}.png"
    pdf_p = out_dir / f"{stem}.pdf"
    fig.savefig(str(png_p), dpi=dpi, bbox_inches="tight", pad_inches=0.05)
    fig.savefig(str(pdf_p), dpi=dpi, bbox_inches="tight", pad_inches=0.05)
    plt.close(fig)
    return png_p


def _crop_center_aspect(img_path: Path, aspect_w_over_h: float, *, zoom: float = 1.0, shift_x: float = 0.0, shift_y: float = 0.0) -> np.ndarray:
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


def build_fig1_teaser(scratch: Path, out_dir: Path) -> Path:
    """Fig. 1: Full 2-Column ACM TOG Teaser (4 identical-height edge-to-edge hero panels)."""
    p5_r = scratch / "siga_phase5" / "cycles_renders"
    p8_r = scratch / "siga_phase8" / "cycles_reels"
    p6_r = scratch / "siga_phase6" / "cycles_renders"
    m6 = json.loads((scratch / "siga_phase6" / "siga_p6_mega_scenes_summary.json").read_text(encoding="utf-8"))
    h5_img = p8_r / "hero5_4k_keyframe.png" if (p8_r / "hero5_4k_keyframe.png").is_file() else p6_r / "hero5_4k_keyframe.png"
    h6_img = p8_r / "hero6_4k_keyframe.png" if (p8_r / "hero6_4k_keyframe.png").is_file() else p6_r / "hero6_4k_keyframe.png"

    # Build Panel (d) at exact 1.25 aspect ratio by vertically stacking:
    #   Top half: PhysTwin Real RGB-D camera overlay (clean Ours C1 right view)
    #   Bottom half: Coltraro 120 Hz MoCap 90-deg Fold (Grinspun C0 red vs Ours C1 emerald)
    p7_vid = scratch / "siga_phase7" / "phystwin_real_rgb_overlay.mp4"
    cap = cv2.VideoCapture(str(p7_vid))
    cap.set(cv2.CAP_PROP_POS_FRAMES, 205)  # single_lift_cloth_1 conical collapse!
    ok, bgr = cap.read()
    cap.release()
    pt_rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    H_pt, W_pt = pt_rgb.shape[:2]
    pt_clean = pt_rgb[int(0.15 * H_pt) : int(0.83 * H_pt), int(0.02 * W_pt) : int(0.98 * W_pt)]

    col_v2 = scratch / "siga_phase8" / "coltraro_vid_fold_check_v2.png"
    col_im = np.asarray(Image.open(col_v2).convert("RGB"))
    Hc, Wc = col_im.shape[:2]
    # Middle + Right panes (Grinspun C0 locking vs Ours C1 90-deg fold)
    col_clean = col_im[int(0.22 * Hc) : int(0.84 * Hc), int(0.34 * Wc) : int(0.98 * Wc)]

    tw, th = 1000, 800  # Exact 1.25 aspect ratio matching panels (a), (b), (c)!
    top_h, bot_h = 396, 396
    gap_bar = np.full((8, tw, 3), 255, dtype=np.uint8)
    d_panel = np.vstack([
        cv2.resize(pt_clean, (tw, top_h), interpolation=cv2.INTER_AREA),
        gap_bar,
        cv2.resize(col_clean, (tw, bot_h), interpolation=cv2.INTER_AREA),
    ])

    h6_dofs = m6["hero6"]["total_dofs"]
    h6_hoop = m6["hero6"]["peak_hoop_expansion_pct"]
    h6_clr = m6["hero6"]["min_bore_clearance_mm"]
    panels = [
        (_crop_center_aspect(p5_r / "hero1_4k_keyframe.png", 1.25, zoom=1.18, shift_y=0.04),
         "(a) Brazier Kinking (250 vs. 5,328 DOFs)\n2.59% M_crit error vs. +102.8% DER"),
        (_crop_center_aspect(h6_img, 1.25, zoom=1.12, shift_y=-0.02),
         f"(b) Dual-Barb Lab Hoses ({h6_dofs} DOFs)\n+{h6_hoop:.0f}% hoop, +{h6_clr:.3f} mm clear, 0 hits"),
        (_crop_center_aspect(h5_img, 1.25, zoom=1.18, shift_y=0.02),
         "(c) 10×10 C¹ Cloth + Brass Sphere (1,742 DOFs)\nTight-Inclusion IPC, 0 intersections"),
        (d_panel,
         "(d) Real-World RGB-D & 120 Hz MoCap\n30× fewer DOFs (PhysTwin) · -23.9% vs. C⁰ (Fold)"),
    ]

    fig, axes = plt.subplots(1, 4, figsize=(13.6, 3.15))
    for ax, (im, cap_txt) in zip(axes, panels):
        ax.imshow(im)
        ax.set_xticks([]); ax.set_yticks([])
        for sp in ax.spines.values():
            sp.set_edgecolor("#cbd5e1")
            sp.set_linewidth(0.9)
        ax.set_xlabel(cap_txt, fontsize=8.3, color=C_DARK, labelpad=5)
    fig.subplots_adjust(left=0.005, right=0.995, top=0.98, bottom=0.19, wspace=0.04)
    return _save_fig(fig, out_dir, "fig1_teaser")


def build_fig2_pipeline_overview(out_dir: Path) -> Path:
    """Fig. 2: Unified C1-Hermite Mechanics, Tight-Inclusion IPC & Differentiable 3DGS Architecture Diagram."""
    fig, ax = plt.subplots(figsize=(13.2, 4.25))
    ax.set_xlim(0, 100); ax.set_ylim(-3.2, 31.8)
    ax.axis("off")

    def _box(x, y, w, h, title, lines, fc, ec, title_c=C_DARK):
        p = patches.FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.35,rounding_size=0.9", facecolor=fc, edgecolor=ec, linewidth=1.4)
        ax.add_patch(p)
        ax.text(x + w / 2, y + h - 1.25, title, ha="center", va="top", fontsize=8.8, fontweight="bold", color=title_c)
        ax.plot([x + 0.8, x + w - 0.8], [y + h - 3.3, y + h - 3.3], color=ec, lw=0.8, alpha=0.55)
        yy = y + h - 4.35
        for ln in lines:
            ax.text(x + 1.0, yy, ln, ha="left", va="top", fontsize=7.5, color="#1e293b")
            yy -= 2.20

    _box(1.0, 17.5, 22.0, 13.0, "1A. 1D Cosserat-Brazier Rod", [
        "• C¹ Hermite centerline x(s), t(s)",
        "• Bishop twist θ(s) + 3 shell modes:",
        "   hoop α₀(s), oval (α₂(s), β₂(s))",
        "• 10 DOFs/node · Exact M_crit kink",
    ], "#ecfdf5", C_OURS, "#065f46")

    _box(1.0, 2.2, 22.0, 13.0, "1B. 2D Kirchhoff-Love Shell", [
        "• C¹ Bicubic Bogner-Fox-Schmit",
        "• 12 DOFs/node (x, x_u, x_v, x_uv)",
        "• Pipkin-Steigmann Tension-Field E₊",
        "• Warp 1.19 CUDA sparse assembly",
    ], "#eff6ff", C_FEM, "#075985")

    _box(27.0, 6.2, 23.0, 20.4, "2. Monolithic Sparse IPC + CCD", [
        "• Unified state q = [q_1D; q_2D]",
        "• Nonlinear proxy map V = W(q)",
        "• Exact pullback J_W^T H_IPC J_W",
        "• ipctk Tight-Inclusion CCD",
        "• 1D-1D pinch + 1D-2D + 3-olive",
        "   inner-bore hoop barrier (d > 0)",
        "• LM + Armijo monotone descent",
    ], "#fefce8", C_AMBER, "#92400e")

    _box(54.0, 17.5, 21.0, 13.0, "3. Anisotropic C¹-3DGS", [
        "• Local Jacobian F_k(q) on tube/shell",
        "• Exact covariance Σ_k = F_k Σ₀ F_k^T",
        "• Tracks Brazier flattening +60%",
        "• Differentiable PyTorch splatting",
    ], "#f0fdf4", "#16a34a", "#166534")

    _box(54.0, 2.2, 21.0, 13.0, "4. Implicit Adjoint SysID", [
        "• Equilibrium residual g(q*, θ) = 0",
        "• Solve H λ = -∂L/∂q* (1 linear solve)",
        "• Exact grad ∂L/∂θ = λ^T (∂g/∂θ)",
        "• CMA-ES/Nelder + Adjoint refine",
    ], "#fef2f2", C_BASE, "#991b1b")

    _box(79.0, 6.2, 20.0, 20.4, "5. Verified Real & Sim Twins", [
        "• Exact Brazier kink (2.59% M_crit)",
        "• Barb self-lock (65-160× < FEM)",
        "• Zero-penetration knots & cloth",
        "• PhysTwin RGB-D (30× < DOFs)",
        "• Coltraro 90° fold (-23.9% vs C⁰)",
        "• Real lab video zero-shot (0.855)",
    ], "#f8fafc", "#334155", C_DARK)

    kw = dict(arrowstyle="-|>,head_length=0.55,head_width=0.35", lw=1.4, color="#334155")
    ax.annotate("", xy=(26.8, 21.8), xytext=(23.3, 23.2), arrowprops=kw)
    ax.annotate("", xy=(26.8, 10.6), xytext=(23.3, 9.2), arrowprops=kw)
    ax.annotate("", xy=(53.8, 22.8), xytext=(50.3, 19.6), arrowprops=kw)
    ax.annotate("", xy=(53.8, 9.8), xytext=(50.3, 13.0), arrowprops=kw)
    ax.annotate("", xy=(64.5, 15.5), xytext=(64.5, 17.2), arrowprops=dict(arrowstyle="-|>,head_length=0.45,head_width=0.28", lw=1.3, color=C_BASE, ls="--"))
    ax.text(65.6, 16.35, "∂L/∂q*", fontsize=7.6, color=C_BASE, va="center", fontweight="bold")
    ax.annotate("", xy=(78.8, 19.8), xytext=(75.3, 22.8), arrowprops=kw)
    ax.annotate("", xy=(78.8, 12.6), xytext=(75.3, 9.8), arrowprops=kw)
    # Orthogonal U-shaped feedback arrow strictly below ALL boxes (zero overlap!)
    ax.plot([64.5, 64.5, 12.0], [1.85, -0.35, -0.35], color=C_BASE, lw=1.3, ls="--")
    ax.annotate("", xy=(12.0, 1.85), xytext=(12.0, -0.35),
                arrowprops=dict(arrowstyle="-|>,head_length=0.55,head_width=0.35", lw=1.3, color=C_BASE, ls="--"))
    ax.text(38.25, -2.15, "Updated Continuum Material Parameters θ = {EA, EI, D_bend, D_mem, γ_c, μ, c_d}",
            ha="center", va="center", fontsize=7.8, color=C_BASE, fontweight="bold")

    return _save_fig(fig, out_dir, "fig2_pipeline_overview")


def build_fig3_theory_and_baselines(scratch: Path, out_dir: Path) -> Path:
    """Fig. 3: Brazier Moment-Curvature & 1D/2D Hard Academic Baseline Convergence Plots (Table 1)."""
    m2 = json.loads((scratch / "siga_phase5" / "siga_m2_academic_tables.json").read_text(encoding="utf-8"))
    t1 = m2["table1"]

    fig, axes = plt.subplots(1, 3, figsize=(13.2, 3.65))

    # (a) Brazier Moment-Curvature
    ax = axes[0]
    m_th = t1["brazier_theory_m_crit_mnm"]
    k_th = t1["brazier_theory_kappa_crit"]
    ax.axhline(m_th, color=C_DARK, ls=":", lw=1.3, label=f"Brazier (1927) M_crit = {m_th:.2f}")
    ax.axvline(k_th, color=C_MUTED, ls=":", lw=1.0)
    styles = [
        ("Classic DER (Rigid Section)", C_BASE, "--", "o", 1.8),
        ("Ours v1 (spd_exact, N=20)", C_AMBER, "-.", "s", 1.5),
        ("Ours v2 (kink_exact, N=12)", "#10b981", "-", "^", 1.6),
        ("Ours v2 (kink_exact, N=20)", C_OURS, "-", "D", 2.0),
    ]
    for row in t1["brazier_rows"]:
        for name, col, ls, mk, lw in styles:
            if row["method"] == name:
                short = name.replace(" (Rigid Section)", "").replace(" (kink_exact, ", " (").replace(" (spd_exact, ", " (")
                ax.plot(row["k_curve"], row["m_curve"], color=col, ls=ls, marker=mk, ms=3.5, lw=lw, label=f"{short}: {row['err_vs_brazier_pct']:.1f}%")
    ax.set_xlabel(r"Mean Curvature $\kappa$ ($\mathrm{m}^{-1}$)")
    ax.set_ylabel(r"Bending Moment $M$ ($\mathrm{mN\cdot m}$)")
    ax.set_title("(a) Brazier Tube Collapse & Snap-Back", fontweight="bold")
    ax.grid(True, alpha=0.55)
    ax.legend(loc="upper left", frameon=True, framealpha=0.92, fontsize=6.9)
    ax.set_ylim(0, 49)

    # (b) 1D Cantilever Error vs DOFs (log-log)
    ax = axes[1]
    fem_r = [r for r in t1["cantilever_rows"] if "FEM" in r["method"]]
    der_r = [r for r in t1["cantilever_rows"] if "DER" in r["method"]]
    our_r = [r for r in t1["cantilever_rows"] if "Ours" in r["method"]]
    ax.loglog([r["dofs"] for r in fem_r], [r["err_vs_eb_pct"] for r in fem_r], "o-", color=C_FEM, lw=1.8, ms=6, label="3D Tet FEM (SNH)")
    ax.loglog([r["dofs"] for r in der_r], [r["err_vs_eb_pct"] for r in der_r], "s--", color=C_BASE, lw=1.8, ms=6, label="Classic DER")
    ax.loglog([r["dofs"] for r in our_r], [r["err_vs_eb_pct"] for r in our_r], "D-", color=C_OURS, lw=2.0, ms=6, label="Ours C¹-Brazier")
    ax.annotate("50 DOFs -> 1.29%\n(211× < 3D FEM)", xy=(50, 1.29), xytext=(120, 1.65),
                arrowprops=dict(arrowstyle="->", color=C_OURS, lw=1.1), fontsize=7.5, color="#065f46", fontweight="bold")
    ax.set_xlabel("Total Degrees of Freedom (DOFs, log)")
    ax.set_ylabel("Tip Deflection Error vs. Exact EB (%)")
    ax.set_title("(b) 1D Cantilever Convergence", fontweight="bold")
    ax.grid(True, which="both", alpha=0.45)
    ax.legend(loc="lower left", bbox_to_anchor=(0.01, 0.34), frameon=True, framealpha=0.94)
    ax.set_ylim(0.8, 70)

    # (c) 2D Shell Bending Error vs DOFs + Speedup annotation
    ax = axes[2]
    c0_r = [r for r in t1["shell_rows"] if "C-IPC" in r["method"]]
    c1_r = [r for r in t1["shell_rows"] if "Ours" in r["method"]]
    ax.plot([r["dofs"] for r in c0_r], [r["err_vs_kl_pct"] for r in c0_r], "s--", color=C_BASE, lw=1.8, ms=6, label="C⁰ C-IPC Shell (44.4 s @ 546)")
    ax.plot([r["dofs"] for r in c1_r], [r["err_vs_kl_pct"] for r in c1_r], "D-", color=C_OURS, lw=2.0, ms=6, label="Ours C¹-KL Shell (1.05 s @ 588)")
    ax.annotate("12.3× more accurate\n& 42.2× faster", xy=(588, 2.23), xytext=(290, 13.0),
                arrowprops=dict(arrowstyle="->", color=C_OURS, lw=1.1), fontsize=7.5, color="#065f46", fontweight="bold")
    ax.set_xlabel("Shell Degrees of Freedom (DOFs)")
    ax.set_ylabel("Tip Deflection Error vs. KL Theory (%)")
    ax.set_title("(c) 2D Thin-Shell Bending vs. C⁰ C-IPC", fontweight="bold")
    ax.grid(True, alpha=0.55)
    ax.legend(loc="upper right", frameon=True, framealpha=0.92, fontsize=7.1)
    ax.set_ylim(0, 56)

    fig.tight_layout(w_pad=1.6)
    return _save_fig(fig, out_dir, "fig3_theory_and_baselines")


def build_fig4_barb_selflock(scratch: Path, out_dir: Path) -> Path:
    """Fig. 4: 3-Olive Borosilicate Glass Barb Interference Self-Lock & Falsification (Table 2)."""
    m2 = json.loads((scratch / "siga_phase5" / "siga_m2_academic_tables.json").read_text(encoding="utf-8"))
    rows = m2["table2"]["rows"]
    h4_img = _crop_center_aspect(scratch / "siga_phase5" / "cycles_renders" / "hero4_4k_keyframe.png", 1.55, zoom=1.12)

    fig, (ax0, ax1) = plt.subplots(1, 2, figsize=(13.2, 3.85), gridspec_kw={"width_ratios": [1.35, 1.0]})
    ax0.imshow(h4_img)
    ax0.set_xticks([]); ax0.set_yticks([])
    ax0.set_title("(a) Dynamic Coaxial Insertion & Release: μ=0.85 Self-Lock (Top) vs. μ=0.0 Slip-Off (Bottom)", fontweight="bold")
    ax0.text(0.03, 0.92, "μ = 0.85: Self-Locked (+65.4% Hoop, +0.002 mm Clear)", transform=ax0.transAxes,
             fontsize=7.8, fontweight="bold", color="#fde68a", bbox=dict(boxstyle="round,pad=0.25", fc="#0f172a", ec="#f59e0b", alpha=0.88))
    ax0.text(0.03, 0.06, "μ = 0.00 Counterfactual: Elastic Hoop Recoil Slides Off", transform=ax0.transAxes,
             fontsize=7.8, fontweight="bold", color="#bae6fd", bbox=dict(boxstyle="round,pad=0.25", fc="#0f172a", ec="#38bdf8", alpha=0.88))

    labels = ["Classic DER\n(43 DOFs)", "Ours C¹\n(110 DOFs)", "3D Tet FEM\n(7,128 DOFs)", "PhysX 5 GPU\n(17,550 DOFs)"]
    order = [0, 3, 2, 1]
    hoop = [rows[i]["hoop_expansion_pct"] for i in order]
    pull = [rows[i]["pull_off_mu085_n"] for i in order]
    x = np.arange(len(labels))
    w = 0.36
    b1 = ax1.bar(x - w / 2, hoop, w, color=[C_BASE, C_OURS, C_FEM, "#6366f1"], alpha=0.88)
    ax1.set_ylabel("Peak Cuff Hoop Expansion (%)", color=C_DARK)
    ax1.set_ylim(0, 92)
    ax1.set_xticks(x); ax1.set_xticklabels(labels, fontsize=7.6)
    ax1.grid(True, axis="y", alpha=0.5)
    ax2 = ax1.twinx()
    b2 = ax2.bar(x + w / 2, pull, w, color="#f59e0b", alpha=0.82, hatch="//", edgecolor="#92400e")
    ax2.set_ylabel("Axial Pull-Off Capacity (N)", color="#92400e")
    ax2.set_ylim(0, 4.1)
    for rect, v in zip(b1, hoop):
        ax1.text(rect.get_x() + rect.get_width() / 2, v + 1.5, f"{v:.1f}%", ha="center", va="bottom", fontsize=7.0, fontweight="bold")
    for rect, v in zip(b2, pull):
        ax2.text(rect.get_x() + rect.get_width() / 2, v + 0.08, f"{v:.2f}N", ha="center", va="bottom", fontsize=7.0, color="#92400e", fontweight="bold")
    ax1.set_title("(b) Barb Self-Lock vs. Baselines (65×-160× Fewer DOFs)", fontweight="bold")
    leg_handles = [
        patches.Patch(facecolor=C_OURS, alpha=0.88, label="Peak Hoop Expansion (%)"),
        patches.Patch(facecolor="#f59e0b", edgecolor="#92400e", hatch="//", alpha=0.82, label="Pull-Off Force @ μ=0.85 (N)"),
    ]
    ax1.legend(handles=leg_handles, loc="upper left", fontsize=7.2, frameon=True, framealpha=0.92)
    fig.tight_layout(w_pad=1.6)
    return _save_fig(fig, out_dir, "fig4_barb_selflock")


def build_fig5_unified_contact_heroes(scratch: Path, out_dir: Path) -> Path:
    """Fig. 5: 2x2 Cycles OptiX Showcase of Unified 1D-1D, 1D-2D, and Chemistry Bench Coupling."""
    p5_r = scratch / "siga_phase5" / "cycles_renders"
    p8_r = scratch / "siga_phase8" / "cycles_reels"
    p6_r = scratch / "siga_phase6" / "cycles_renders"
    m5 = json.loads((scratch / "siga_phase5" / "siga_m3_hero_summary.json").read_text(encoding="utf-8"))
    m6 = json.loads((scratch / "siga_phase6" / "siga_p6_mega_scenes_summary.json").read_text(encoding="utf-8"))

    h5_p = p8_r / "hero5_4k_keyframe.png" if (p8_r / "hero5_4k_keyframe.png").is_file() else p6_r / "hero5_4k_keyframe.png"
    h6_p = p8_r / "hero6_4k_keyframe.png" if (p8_r / "hero6_4k_keyframe.png").is_file() else p6_r / "hero6_4k_keyframe.png"

    items = [
        (_crop_center_aspect(p5_r / "hero2_4k_keyframe.png", 1.65, zoom=1.15),
         f"(a) Tight Reef Knot (420 DOFs) · Peak Pinch Ovalization {m5['hero2']['max_ovalization_a_pct']:.1f}%, 0 Intersections"),
        (_crop_center_aspect(h5_p, 1.65, zoom=1.15),
         f"(b) 10×10 C¹ Cloth + 28-Elem Drawstring + Brass Sphere ({m6['hero5']['total_dofs']:,} DOFs) · +{m6['hero5']['min_ball_clearance_mm']:.2f} mm Clear"),
        (_crop_center_aspect(h6_p, 1.65, zoom=1.08),
         f"(c) Borosilicate Lab Bench ({m6['hero6']['total_dofs']} DOFs) · Hoop +{m6['hero6']['peak_hoop_expansion_pct']:.1f}%, +{m6['hero6']['min_bore_clearance_mm']:.3f} mm Bore Clear, 0 Hits"),
        (_crop_center_aspect(p5_r / "hero1_4k_keyframe.png", 1.65, zoom=1.12),
         f"(d) 3-Way Brazier Kink: DER (Back) vs. 5,328-DOF 3D FEM (Mid) vs. Ours 250-DOF C¹ (Front, {m5['hero1']['peak_ovalization_ours_pct']:.1f}% Oval)"),
    ]
    fig, axes = plt.subplots(2, 2, figsize=(13.2, 7.6))
    for ax, (im, title) in zip(axes.ravel(), items):
        ax.imshow(im)
        ax.set_xticks([]); ax.set_yticks([])
        ax.set_xlabel(title, fontsize=8.3, fontweight="medium", color=C_DARK, labelpad=4)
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

    # 5x amplified error maps
    err_iso = np.clip(np.mean(np.abs(rgb_iso.astype(np.float32) - rgb_ref.astype(np.float32)), axis=-1) * 5.5, 0, 255).astype(np.uint8)
    err_ani = np.clip(np.mean(np.abs(rgb_ani.astype(np.float32) - rgb_ref.astype(np.float32)), axis=-1) * 5.5, 0, 255).astype(np.uint8)
    hm_iso = cv2.cvtColor(cv2.applyColorMap(err_iso, cv2.COLORMAP_TURBO), cv2.COLOR_BGR2RGB)
    hm_ani = cv2.cvtColor(cv2.applyColorMap(err_ani, cv2.COLORMAP_TURBO), cv2.COLOR_BGR2RGB)
    w_half = hm_iso.shape[1] // 2
    hm_split = np.hstack([hm_iso[:, :w_half], hm_ani[:, w_half:]])

    fig = plt.figure(figsize=(13.2, 4.9))
    gs = fig.add_gridspec(2, 4, height_ratios=[1.25, 1.0], hspace=0.34, wspace=0.06)

    top_items = [
        (rgb_iso, f"(a) Isotropic Splat ({psnr_i[peak_i]:.2f} dB)"),
        (rgb_ani, f"(b) Ours Anisotropic C¹-3DGS ({psnr_a[peak_i]:.2f} dB)"),
        (rgb_ref, "(c) Dense Supersampled Reference"),
        (hm_split, "(d) 5× Error: Iso (Left) vs. Ours (Right)"),
    ]
    for ci, (im, lbl) in enumerate(top_items):
        ax = fig.add_subplot(gs[0, ci])
        ax.imshow(im)
        if ci == 3:
            ax.axvline(w_half, color="#ffffff", lw=1.3, ls="--")
        ax.set_xticks([]); ax.set_yticks([])
        ax.set_title(lbl, fontsize=8.4, fontweight="bold")

    ax_curve = fig.add_subplot(gs[1, :])
    fr = np.arange(len(psnr_a))
    ax_curve.plot(fr, psnr_a, color=C_OURS, lw=2.0, label=f"Ours Anisotropic C¹-3DGS (Mean {float(np.mean(psnr_a)):.2f} dB)")
    ax_curve.plot(fr, psnr_i, color=C_BASE, lw=1.8, ls="--", label=f"Isotropic Splat Baseline (Mean {float(np.mean(psnr_i)):.2f} dB)")
    ax_curve.fill_between(fr, psnr_i, psnr_a, color=C_OURS, alpha=0.14)
    ax_curve.set_xlabel("Kink-and-Rebound Frame Index")
    ax_curve.set_ylabel("PSNR vs. Reference (dB)")
    ax_curve.set_ylim(25.8, 37.2)
    ax_curve.grid(True, alpha=0.5)
    ax_ov = ax_curve.twinx()
    ax_ov.plot(fr, ov_max, color=C_AMBER, lw=1.4, ls=":", label=f"Peak Brazier Ovalization (Max {ov_max[peak_i]:.1f}%)")
    ax_ov.set_ylabel("Brazier Ovalization (%)", color="#92400e")
    ax_ov.set_ylim(-14, 75)
    h1, l1 = ax_curve.get_legend_handles_labels()
    h2, l2 = ax_ov.get_legend_handles_labels()
    ax_curve.legend(h1 + h2, l1 + l2, loc="lower center", ncol=3, fontsize=7.6, frameon=True, framealpha=0.95)
    ax_curve.set_title(f"(e) Per-Frame Photometric Fidelity Across Sharp Brazier Kink (+{float(np.mean(psnr_a - psnr_i)):.2f} dB Mean Gain)", fontweight="bold")
    return _save_fig(fig, out_dir, "fig6_aniso_3dgs_ablation")


def build_fig7_real_phystwin(scratch: Path, out_dir: Path) -> Path:
    """Fig. 7: Real-World Validation I — PhysTwin (ICCV 2025) 3-Camera RealSense RGB-D (Table 3 Part A)."""
    p7 = json.loads((scratch / "siga_phase7" / "siga_p7_real_world_table3.json").read_text(encoding="utf-8"))
    rows = p7["phystwin_iccv2025"]
    vid = scratch / "siga_phase7" / "phystwin_real_rgb_overlay.mp4"

    # Extract 4 clean representative episode frames from the real RGB projection video (229 frames across 4 episodes)
    cap = cv2.VideoCapture(str(vid))
    n_tot = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    # Approximate mid-test frames of each of the 4 episodes concatenated in phystwin_real_rgb_overlay.mp4
    sample_fracs = [0.12, 0.44, 0.68, 0.90]
    ep_imgs = []
    for frac in sample_fracs:
        cap.set(cv2.CAP_PROP_POS_FRAMES, min(n_tot - 1, int(frac * n_tot)))
        ok, bgr = cap.read()
        if ok:
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            H, W = rgb.shape[:2]
            # Clean crop of the side-by-side real camera overlay (PhysTwin Left | Ours Right), stripping HUD text bars
            ep_imgs.append(rgb[int(0.14 * H) : int(0.84 * H), int(0.02 * W) : int(0.98 * W)])
    cap.release()

    fig = plt.figure(figsize=(13.2, 4.95))
    gs_outer = fig.add_gridspec(2, 1, height_ratios=[0.74, 1.05], hspace=0.26)
    gs_top = gs_outer[0].subgridspec(1, 4, wspace=0.05)
    gs_bot = gs_outer[1].subgridspec(1, 2, wspace=0.22)

    ep_short = ["single_lift_rope\n(37.6× fewer DOFs)", "rope_double_hand\n(28.8× fewer DOFs)",
                "double_lift_cloth_1\n(24.2× fewer DOFs)", "single_lift_cloth_1\n(28.0× fewer DOFs)"]
    for ci, (im, lbl) in enumerate(zip(ep_imgs, ep_short)):
        ax = fig.add_subplot(gs_top[0, ci])
        ax.imshow(im)
        ax.set_xticks([]); ax.set_yticks([])
        ax.set_title(f"({chr(97 + ci)}) {lbl}", fontsize=8.1, fontweight="bold")
        ax.set_xlabel("PhysTwin (L)  |  Ours C¹ (R)", fontsize=7.0, color=C_MUTED, labelpad=2)

    # Bottom-left: Unseen-Future Test L2 & Chamfer comparison
    ax_err = fig.add_subplot(gs_bot[0, 0])
    names = ["Single\nRope", "Double\nRope", "Double\nCloth", "Single\nCloth"]
    x = np.arange(len(names))
    w = 0.20
    ax_err.bar(x - 1.5 * w, [r["phystwin_test_err_mm"] for r in rows], w, color=C_FEM, alpha=0.88, label="PhysTwin Official L2")
    ax_err.bar(x - 0.5 * w, [r["ours_test_err_mm"] for r in rows], w, color=C_OURS, alpha=0.92, label="Ours C¹ L2 (24-38× < DOFs)")
    ax_err.bar(x + 0.5 * w, [r["phystwin_test_chamfer_mm"] for r in rows], w, color="#93c5fd", edgecolor=C_FEM, hatch="//", label="PhysTwin Chamfer")
    ax_err.bar(x + 1.5 * w, [r["ours_test_chamfer_mm"] for r in rows], w, color="#6ee7b7", edgecolor=C_OURS, hatch="//", label="Ours C¹ Chamfer (2 Wins!)")
    for i, r in enumerate(rows):
        if r["ours_test_chamfer_mm"] < r["phystwin_test_chamfer_mm"]:
            ax_err.text(x[i] + 1.5 * w, r["ours_test_chamfer_mm"] + 1.2, "★", ha="center", va="bottom", color="#065f46", fontsize=9.5, fontweight="bold")
    ax_err.set_xticks(x); ax_err.set_xticklabels(names)
    ax_err.set_ylabel("Unseen Future 3D Error (mm)")
    ax_err.set_title("(e) Unseen-Future Accuracy vs. PhysTwin Official (★ = Beats Official Chamfer)", fontweight="bold")
    ax_err.grid(True, axis="y", alpha=0.5)
    ax_err.legend(loc="upper left", ncol=2, fontsize=6.9, frameon=True, framealpha=0.92)
    ax_err.set_ylim(0, 68)

    # Bottom-right: Log-scale DOF Compression Pareto
    ax_dof = fig.add_subplot(gs_bot[0, 1])
    pt_d = [r["phystwin_dofs"] for r in rows]
    ou_d = [r["ours_dofs"] for r in rows]
    w2 = 0.34
    ax_dof.bar(x - w2 / 2, pt_d, w2, color=C_FEM, alpha=0.85, label="PhysTwin Particle DOFs")
    ax_dof.bar(x + w2 / 2, ou_d, w2, color=C_OURS, alpha=0.92, label="Ours C¹ Continuum DOFs")
    ax_dof.set_yscale("log")
    for i, r in enumerate(rows):
        ax_dof.text(x[i] + w2 / 2, r["ours_dofs"] * 1.25, f"{r['dof_compression_x']:.1f}×\nless", ha="center", va="bottom", fontsize=7.2, color="#065f46", fontweight="bold")
    ax_dof.set_xticks(x); ax_dof.set_xticklabels(names)
    ax_dof.set_ylabel("State Degrees of Freedom (log)")
    ax_dof.set_title("(f) 24.2×–37.6× State-Space Compression (Mean 29.7×)", fontweight="bold")
    ax_dof.grid(True, axis="y", which="both", alpha=0.45)
    ax_dof.legend(loc="upper left", fontsize=7.4, frameon=True, framealpha=0.92)
    ax_dof.set_ylim(60, 45000)

    return _save_fig(fig, out_dir, "fig7_real_phystwin")


def build_fig8_real_coltraro_and_lab(scratch: Path, out_dir: Path) -> Path:
    """Fig. 8: Real-World Validation II — Coltraro (IJRR 2025) Curvature Crossover & Real Lab Distillation Video."""
    p7 = json.loads((scratch / "siga_phase7" / "siga_p7_real_world_table3.json").read_text(encoding="utf-8"))
    rows = p7["coltraro_ijrr2025"]

    fig = plt.figure(figsize=(13.2, 4.15))
    gs = fig.add_gridspec(1, 3, width_ratios=[1.15, 1.15, 1.05], wspace=0.26)

    # (a) Curvature Crossover across 4 regimes (4-fabric mean RMSE)
    ax0 = fig.add_subplot(gs[0, 0])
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
    ax0.axvspan(1.6, 3.4, color="#ecfdf5", alpha=0.85, zorder=0)
    ax0.plot(xr, c0_means, "s--", color=C_BASE, lw=2.0, ms=6.5, label="Full-Hessian Grinspun C⁰")
    ax0.plot(xr, c1_means, "D-", color=C_OURS, lw=2.2, ms=6.5, label="Ours C¹ Hermite Shell")
    ax0.annotate("-23.9% error\n(40.2 vs 52.8 mm)", xy=(3, c1_means[3]), xytext=(1.35, 44.5),
                 arrowprops=dict(arrowstyle="->", color=C_OURS, lw=1.2), fontsize=7.6, color="#065f46", fontweight="bold")
    ax0.text(2.5, 17.0, "High-Curvature\nC¹ Win Regime", ha="center", fontsize=7.5, color="#047857", fontweight="bold")
    ax0.set_xticks(xr); ax0.set_xticklabels(regimes)
    ax0.set_ylabel("4-Fabric Mean 3D Marker RMSE (mm)")
    ax0.set_title("(a) Coltraro IJRR'25: Curvature Crossover", fontweight="bold")
    ax0.grid(True, alpha=0.5)
    ax0.legend(loc="upper left", fontsize=7.3, frameon=True, framealpha=0.92)
    ax0.set_ylim(14, 60)

    # (b) Per-fabric 90-deg Tabletop Contact Fold breakdown
    ax1 = fig.add_subplot(gs[0, 1])
    fabs = [r["fabric"].capitalize() for r in rows]
    xf = np.arange(len(fabs))
    w = 0.34
    b0 = ax1.bar(xf - w / 2, [r["c0_zeroshot_tablefold_rmse_mm"] for r in rows], w, color=C_BASE, alpha=0.86, label="Grinspun C⁰ (1×)")
    b1 = ax1.bar(xf + w / 2, [r["ours_zeroshot_tablefold_rmse_mm"] for r in rows], w, color=C_OURS, alpha=0.92, label="Ours C¹ Hermite")
    for rect in b0:
        v = rect.get_height()
        ax1.text(rect.get_x() + rect.get_width() / 2, v + 1.5, f"{v:.1f}", ha="center", va="bottom", fontsize=6.9, color="#991b1b")
    for rect in b1:
        v = rect.get_height()
        ax1.text(rect.get_x() + rect.get_width() / 2, v + 1.5, f"{v:.1f}", ha="center", va="bottom", fontsize=6.9, color="#065f46", fontweight="bold")
    ax1.set_xticks(xf); ax1.set_xticklabels(fabs)
    ax1.set_ylabel("Zero-Shot 90° Fold RMSE (mm)")
    ax1.set_title("(b) Zero-Shot 90° Table Fold (4 Fabrics)", fontweight="bold")
    ax1.grid(True, axis="y", alpha=0.5)
    ax1.legend(loc="upper left", fontsize=7.3, frameon=True, framealpha=0.92)
    ax1.set_ylim(0, 118)

    # (c) Real Chemistry Distillation Video Cross-Hose Zero-Shot (zoomed right panel = full-height aspect!)
    ax2 = fig.add_subplot(gs[0, 2])
    bv_img = np.asarray(Image.open(scratch / "siga_phase4" / "demo5_real_video_bv17_sysid_zeroshot.png").convert("RGB"))
    H_b, W_b = bv_img.shape[:2]
    # Crop off baked single-frame header bar so only crisp real laboratory condenser + green/cyan overlay remains!
    ax2.imshow(bv_img[int(0.235 * H_b) : int(0.955 * H_b), int(0.672 * W_b) : int(0.985 * W_b)])
    ax2.set_xticks([]); ax2.set_yticks([])
    ax2.set_title("(c) Real Lab Video: Unseen Hose IoU 0.855", fontweight="bold")
    ax2.set_xlabel("Train Inlet IoU 0.848 | Unseen Outlet 0.855 (4.2 mm)", fontsize=7.2, color=C_DARK, labelpad=4)

    return _save_fig(fig, out_dir, "fig8_real_coltraro_and_lab")


def build_fig9_gpu_scaling(scratch: Path, out_dir: Path) -> Path:
    """Fig. 9: Warp 1.19 CUDA Sparse Shell Assembly & Solver Scaling."""
    m2 = json.loads((scratch / "siga_phase5" / "siga_m2_academic_tables.json").read_text(encoding="utf-8"))
    sc = m2["table4_5"]["shell_gpu_scaling"]

    fig, (ax0, ax1) = plt.subplots(1, 2, figsize=(7.0, 2.85))
    dofs = [r["dofs"] for r in sc]
    cpu_ms = [r["cpu_asm_ms"] for r in sc]
    gpu_ms = [r["gpu_sparse_asm_ms"] for r in sc]
    sp = [r["gpu_speedup_x"] for r in sc]

    ax0.plot(dofs, cpu_ms, "s--", color=C_BASE, lw=1.7, ms=5.5, label="CPU Sparse Assembly")
    ax0.plot(dofs, gpu_ms, "D-", color=C_OURS, lw=1.9, ms=5.5, label="Warp 1.19 CUDA Sparse")
    for d, g, s in zip(dofs, gpu_ms, sp):
        ax0.annotate(f"{s:.1f}×", xy=(d, g), xytext=(d, g + 8.5), ha="center", fontsize=7.2, color="#065f46", fontweight="bold")
    ax0.set_xlabel("C¹ Shell DOFs (4×4 to 16×16)")
    ax0.set_ylabel("Assembly Time (ms)")
    ax0.set_title("(a) Sparse Hessian Assembly", fontweight="bold")
    ax0.grid(True, alpha=0.5)
    ax0.legend(loc="upper left", fontsize=7.0)
    ax0.set_ylim(0, 102)

    grids = ["4×4*\n(300)", "8×8\n(972)", "12×12\n(2,028)", "16×16\n(3,468)"]
    x = np.arange(len(grids))
    ax1.bar(x, gpu_ms, 0.52, color=C_OURS, label="Warp GPU Assembly")
    ax1.bar(x, [r["warp_cg_ms"] for r in sc], 0.52, bottom=gpu_ms, color=C_FEM, alpha=0.85, label="Warp CG Linear Solve")
    ax1.annotate("*1st-call CUDA\nJIT warm-up", xy=(0, 117), xytext=(0.75, 96),
                 arrowprops=dict(arrowstyle="->", color="#475569", lw=0.9), fontsize=6.8, color="#334155")
    for xi, (gm, cm) in enumerate(zip(gpu_ms, [r["warp_cg_ms"] for r in sc])):
        if xi > 0:
            ax1.text(xi, gm + cm + 2.5, f"{gm+cm:.1f} ms", ha="center", va="bottom", fontsize=6.8, fontweight="bold", color=C_DARK)
    ax1.set_xticks(x); ax1.set_xticklabels(grids, fontsize=7.1)
    ax1.set_ylabel("Wall Time per Newton Step (ms)")
    ax1.set_title("(b) End-to-End GPU Step Breakdown", fontweight="bold")
    ax1.grid(True, axis="y", alpha=0.5)
    ax1.legend(loc="upper right", fontsize=6.8)
    ax1.set_ylim(0, 134)
    fig.tight_layout(w_pad=1.2)
    return _save_fig(fig, out_dir, "fig9_gpu_scaling")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scratch-root", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()

    out = {}
    for name, fn in [
        ("fig1_teaser", lambda: build_fig1_teaser(args.scratch_root, args.out_dir)),
        ("fig2_pipeline_overview", lambda: build_fig2_pipeline_overview(args.out_dir)),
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
        print(f"[Figure] Generated {p}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

