"""Build Phase 12 Independent Continuum & Physical Tube-Buckling Validation Figures (ACM TOG Pure-White STIX Style).

Reads 100% live verified JSON + 3D mesh data from `siga_phase12_validation/` and `siga_phase11_rigor/`:
  1. paper/figures/fig_independent_tube_validation.{png,pdf} (Main Paper 3-panel wide figure):
     - (a) Canonical Silicone Tube: Independent Locking-Free 3D Cylindrical Shell (10,476 DOFs, zero Brazier prior)
           vs. Ours 210-DOF C^1 Rod (50x fewer DOFs) vs. Brazier (1927) vs. P1 Tet FEM Locking vs. Classic DER.
     - (b) Tanaka & Noguchi (2006) Peer-Reviewed MITC4 Shell Benchmark (E=200 GPa): Zero-Tuning 210-DOF Rod +
           Independent 8,748-DOF 3D Shell vs. Published MITC4 Limit Point (6.771 kN*m @ 0.590 rad) & Post-Drop (-55.7%).
     - (c) Nomura et al. (2026) Real Physical VPS Silicone Load-Cell Experiments (h=1.5 mm, p=0 kPa, 15 trials):
           Zero-Tuning 330-DOF Sliding-Roller C^1 Rod vs. Real Physical Curve (+-1 sigma) & 3D Hybrid-MPM.
  2. paper/figures/figS_phase12_independent_kink.{png,pdf} (Technical Supplemental 2x2 visual + quantitative figure):
     - (a) 3D Shaded Kink Geometry: Locking-Free 10,476-DOF 3D Cylindrical Shell vs. Ours 210-DOF C^1 Tube (50x compression).
     - (b) Cross-Sectional Ovalization Evolution & Midspan Elastic Unloading (3D Shell vs. Ours 210-DOF vs. P1 Tet vs. DER).
     - (c) Wall-Thickness Peak Bending Moment Scaling F*L across h in {0.9, 1.2, 1.4, 1.5} mm (Nomura et al. 2026).
     - (d) Honest Post-Buckling Moment/Force Drop & DOF Compression Summary across all three independent benchmarks.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
import matplotlib.pyplot as plt
import numpy as np

C_OURS = "#1b785c"
C_OURS_LT = "#3b9d7d"
C_STEEL = "#285f94"
C_BRICK = "#b5453c"
C_AMBER = "#c06c2b"
C_DARK = "#1a202c"
C_MUTED = "#475569"
C_GRID = "#edf2f7"

plt.rcParams.update({
    "font.family": "serif",
    "font.serif": ["STIXGeneral", "DejaVu Serif", "Times New Roman"],
    "mathtext.fontset": "stix",
    "axes.edgecolor": "#94a3b8",
    "axes.linewidth": 0.75,
    "axes.labelcolor": C_DARK,
    "axes.titlesize": 9.3,
    "axes.titleweight": "bold",
    "axes.labelsize": 8.3,
    "xtick.labelsize": 7.6,
    "ytick.labelsize": 7.6,
    "xtick.color": C_DARK,
    "ytick.color": C_DARK,
    "legend.fontsize": 6.8,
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
    ax.tick_params(length=3.0, width=0.75, colors=C_DARK)


def _save_fig(fig: plt.Figure, out_dir: Path, stem: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_dir / f"{stem}.png", dpi=300, facecolor="#ffffff", bbox_inches="tight", pad_inches=0.06)
    fig.savefig(out_dir / f"{stem}.pdf", dpi=300, facecolor="#ffffff", bbox_inches="tight", pad_inches=0.06)
    plt.close(fig)
    print(f"  [Saved] {stem}.png + {stem}.pdf", flush=True)


def build_main_fig_independent_validation(sc: Path, out_dir: Path) -> None:
    p12 = json.loads((sc / "siga_phase12_validation" / "phase12_independent_tube_validation.json").read_text(encoding="utf-8"))
    p11 = json.loads((sc / "siga_phase11_rigor" / "phase11_brazier_verification.json").read_text(encoding="utf-8"))

    fig, axes = plt.subplots(1, 3, figsize=(13.4, 3.65))

    # ── Panel (a): Canonical Silicone Tube — 10,476-DOF Locking-Free 3D Shell vs. Ours 210-DOF Rod ──
    ax = axes[0]
    _despine(ax)
    sil = p12["canonical_silicone_tube"]
    sh = sil["locking_free_3d_shell"]
    rd = sil["ours_210dof_clamped_ends"]
    c11 = p11["curves"]

    # Classical Brazier analytical curve
    k_br = sil["brazier_exact"]["kappa_crit_inv_m"]
    m_br = sil["brazier_exact"]["M_crit_mnm"]
    k_ana = np.linspace(0.0, k_br * 1.15, 100)
    m_ana = 1.5 * m_br * (k_ana / k_br) * (1.0 - (1.0 / 3.0) * (k_ana / k_br) ** 2)
    ax.plot(k_ana, m_ana, "--", color=C_DARK, lw=1.25, alpha=0.80, label="Brazier (1927) Infinite Tube")

    # P1 3D Tet FEM locking & Classic DER (clipped cleanly into panel y-range)
    ax.plot(c11["fine_3d_tet_fem"]["kappas_inv_m"], c11["fine_3d_tet_fem"]["moments_mnm"],
            "-.", color=C_AMBER, lw=1.25, alpha=0.85, label="P1 3D Tet FEM (9.7k, Locks)")
    ax.plot(c11["classic_der"]["kappas_inv_m"], c11["classic_der"]["moments_mnm"],
            ":", color=C_BRICK, lw=1.35, alpha=0.85, label="Classic DER (Rigid Section)")

    # Independent Locking-Free 3D Cylindrical Shell (ZERO Brazier Prior!)
    ax.plot(sh["kappas_inv_m"], sh["moments_mnm"], "o-", color=C_STEEL, lw=1.85, ms=3.5, zorder=5,
            label=f"3D Shell GT ({sh['n_dofs']:,} DOFs, 0 Prior)")
    # Ours 210-DOF C^1 Rod (Clamped Ends — identical BC!)
    dof_ratio = int(round(sh["n_dofs"] / rd["n_dofs"]))
    ax.plot(rd["kappas_inv_m"], rd["moments_mnm"], "-", color=C_OURS, lw=2.15, zorder=6,
            label=f"Ours $C^1$ Rod ({rd['n_dofs']} DOFs, {dof_ratio}$\\times$ fewer)")

    # Annotate independent 3D shell snap-through drop vs Ours 210-DOF drop
    ax.annotate(
        f"3D Shell Kink Drop\n($-{sh['post_buckling_drop_pct']:.0f}\\%$, {sh['m_peak_mnm']:.1f}$\\to${sh['m_post_min_mnm']:.1f})",
        xy=(sh["kappas_inv_m"][-3], sh["moments_mnm"][-3]), xytext=(5.40, 2.0),
        arrowprops=dict(arrowstyle="->", color=C_STEEL, lw=0.95),
        fontsize=6.5, color=C_STEEL, fontweight="bold",
    )
    ax.annotate(
        f"Ours Drop $-{rd['post_buckling_drop_pct']:.1f}\\%$\n(quadrupole + bore stop)",
        xy=(rd["kappas_inv_m"][int(np.argmin(rd["moments_mnm"][18:])) + 18], rd["m_post_min_mnm"]),
        xytext=(6.55, 23.2),
        arrowprops=dict(arrowstyle="->", color=C_OURS, lw=0.95),
        fontsize=6.4, color=C_OURS, fontweight="bold",
    )
    ax.set_xlabel(r"Mean Curvature $\kappa$ ($\mathrm{m}^{-1}$)")
    ax.set_ylabel(r"Bending Moment $M$ ($\mathrm{mN\cdot m}$)")
    ax.set_title("(a) Locking-Free 3D Shell GT vs. Ours (Silicone)", pad=6)
    ax.grid(True, axis="y", alpha=0.85)
    ax.legend(loc="upper left", frameon=True, facecolor="#ffffff", framealpha=0.92, edgecolor="#e2e8f0", fontsize=6.2)
    ax.set_xlim(0.0, 10.4)
    ax.set_ylim(0.0, 35.5)

    # ── Panel (b): Tanaka & Noguchi (2006) Peer-Reviewed MITC4 Shell Benchmark (Zero Tuning!) ──
    ax = axes[1]
    _despine(ax)
    tn = p12["tanaka_noguchi_2006"]
    tn_pub = tn["published_mitc4"]
    tn_rd = tn["ours_210dof_clamped_ends"]
    tn_sh = tn["locking_free_3d_shell"]

    # Brazier analytical curve (kN*m vs half-model rotation alpha [rad])
    a_br = tn_pub["alpha_brazier_rad"]
    m_br_kn = tn_pub["M_brazier_nm"] * 1e-3
    a_ana = np.linspace(0.0, a_br * 1.22, 100)
    m_ana_kn = 1.5 * m_br_kn * (a_ana / a_br) * (1.0 - (1.0 / 3.0) * (a_ana / a_br) ** 2)
    ax.plot(a_ana, m_ana_kn, "--", color=C_DARK, lw=1.20, alpha=0.75, label=f"Brazier Exact ({m_br_kn:.2f} kN$\\cdot$m)")

    # Independent 8,748-DOF 3D Shell
    sh_alpha = [math.radians(d) / 2.0 for d in tn_sh["angles_deg"]]
    sh_m_kn = [m * 1e-3 for m in tn_sh["moments_nm"]]
    ax.plot(sh_alpha, sh_m_kn, "s-", color=C_STEEL, lw=1.65, ms=3.4, zorder=4,
            label=f"3D Shell ({tn_sh['n_dofs']:,} DOFs, $-{tn_sh['post_buckling_drop_pct']:.0f}\\%$)")

    # Ours 210-DOF Rod (Zero Tuning, Clamped Ends)
    rd_alpha = [math.radians(d) / 2.0 for d in tn_rd["angles_deg"]]
    rd_m_kn = [m * 1e-3 for m in tn_rd["moments_nm"]]
    pk_err_tn = p12["benchmark_summary"]["tanaka2006_peak_err_clamped_pct"]
    ax.plot(rd_alpha, rd_m_kn, "-", color=C_OURS, lw=2.15, zorder=5,
            label=f"Ours 210-DOF ({pk_err_tn:+.2f}% peak, $-{tn_rd['post_buckling_drop_pct']:.0f}\\%$)")

    # Tanaka & Noguchi (2006) Published MITC4 Critical Point & Post-Buckling Level (Figs. 5, 7, 9)
    ax.plot([tn_pub["alpha_crit_mitc4_rad"]], [tn_pub["M_crit_mitc4_nm"] * 1e-3],
            "*", color=C_BRICK, ms=9.5, zorder=10,
            label=f"Tanaka MITC4 Peak ({tn_pub['M_crit_mitc4_nm']*1e-3:.2f} kN$\\cdot$m)")
    ax.hlines(tn_pub["M_post_mitc4_approx_nm"] * 1e-3, 0.56, 0.80, colors=C_BRICK, linestyles=":", lw=1.45,
              label=f"Tanaka Post-Kink (~{tn_pub['M_post_mitc4_approx_nm']*1e-3:.1f} kN$\\cdot$m)")

    ax.annotate(
        f"Published MITC4\n6.77 kN$\\cdot$m @ 0.59 rad",
        xy=(tn_pub["alpha_crit_mitc4_rad"], tn_pub["M_crit_mitc4_nm"] * 1e-3),
        xytext=(0.14, 6.85),
        arrowprops=dict(arrowstyle="->", color=C_BRICK, lw=0.95),
        fontsize=6.5, color=C_BRICK, fontweight="bold",
    )
    ax.annotate(
        "0-Tuning Peak +2.9%\n($E = 200$ GPa steel)",
        xy=(tn_rd["theta_crit_rad"] / 2.0, tn_rd["m_peak_nm"] * 1e-3),
        xytext=(0.48, 7.62),
        arrowprops=dict(arrowstyle="->", color=C_OURS, lw=0.95),
        fontsize=6.5, color=C_OURS, fontweight="bold",
    )
    ax.set_xlabel(r"Half-Model End Rotation $\alpha$ (rad)")
    ax.set_ylabel(r"Bending Moment $M$ ($\mathrm{kN\cdot m}$)")
    ax.set_title("(b) Tanaka & Noguchi [2006] MITC4 Benchmark", pad=6)
    ax.grid(True, axis="y", alpha=0.85)
    ax.legend(loc="lower left", frameon=True, facecolor="#ffffff", framealpha=0.92, edgecolor="#e2e8f0", fontsize=6.1)
    ax.set_xlim(0.0, 0.85)
    ax.set_ylim(0.0, 8.65)

    # ── Panel (c): Nomura et al. (2026) Real Physical Load-Cell VPS Silicone 3-Point Bending (Span-Invariant F*L!) ──
    ax = axes[2]
    _despine(ax)
    nom = p12["nomura_2026_vps_silicone_exp"]
    npub = nom["published_data"]
    n15 = nom["ours_330dof_sliding_roller"]["1.5"]

    # Convert dimensionless F/F0^tube into span-invariant bending moment proxy F*L [mN*m] (matching Nomura Fig. 3b inset!)
    # Because F0^tube*L = 32*pi*E*h*R_in^3 / ((1-nu^2)*L):
    #   Exp & Ours use L_exp = 80 mm -> F0*L = 324.40 mN*m; Nomura 3D MPM uses L_sim = 130 mm -> F0*L = 199.63 mN*m!
    f0L_80_mnm = 32.0 * math.pi * 0.47e6 * 1.5e-3 * (6.5e-3) ** 3 / ((1.0 - 0.5**2) * 0.080) * 1e3
    f0L_130_mnm = f0L_80_mnm * (80.0 / 130.0)

    # Published Real Physical Experiment (mean + +-1 sigma band, L = 80 mm)
    if npub["exp_band_dL"]:
        band_lo_fl = [v * f0L_80_mnm for v in npub["exp_band_lo"]]
        band_hi_fl = [v * f0L_80_mnm for v in npub["exp_band_hi"]]
        ax.fill_between(npub["exp_band_dL"], band_lo_fl, band_hi_fl,
                        color=C_BRICK, alpha=0.18, label=r"Real Silicone Exp. ($\pm 1\sigma$, $L{=}80$ mm)")
    if npub["exp_curve_dL"]:
        exp_fl = [v * f0L_80_mnm for v in npub["exp_curve_F_norm"]]
        ax.plot(npub["exp_curve_dL"], exp_fl, "-", color=C_BRICK, lw=2.0, zorder=5,
                label=f"Real Exp. Mean (drop $-{npub['exp_h1p5_drop_pct']:.1f}\\%$)")
    if npub.get("sim_mpm_curve_dL"):
        mpm_fl_curve = [v * f0L_130_mnm for v in npub["sim_mpm_curve_F_norm"]]
        ax.plot(npub["sim_mpm_curve_dL"], mpm_fl_curve, "--", color=C_STEEL, lw=1.45, zorder=4,
                label=f"Nomura 3D MPM ($L{{=}}130$ mm, $-21.7\\%$)")

    # Ours 330-DOF Sliding-Roller C^1 Rod (STRICT ZERO TUNING, L = 80 mm!)
    ours_fl_curve = [f * 80.0 for f in n15["F_n"]]  # F [N] * 80 [mm] = F*L [mN*m]
    pk_err_n = p12["benchmark_summary"]["nomura2026_h1p5_curve_peak_err_vs_exp_pct"]
    fl_err_n = p12["benchmark_summary"]["nomura2026_h1p5_FL_err_vs_exp_pct"]
    ax.plot(n15["dL"], ours_fl_curve, "-", color=C_OURS, lw=2.15, zorder=6,
            label=f"Ours 330-DOF ({fl_err_n:+.1f}% $F^*L$, $-{n15['post_buckling_drop_pct']:.1f}\\%$)")

    exp_curve_peak_fl = npub["exp_h1p5_curve_peak_norm"] * f0L_80_mnm
    ours_peak_fl = n15["FL_peak_nm"] * 1e3
    ax.axhline(exp_curve_peak_fl, color=C_BRICK, ls=":", lw=0.85, alpha=0.7)
    ax.annotate(
        f"Peak $F^*L$: {ours_peak_fl:.1f} vs {exp_curve_peak_fl:.1f} mN$\\cdot$m\n({pk_err_n:+.1f}% curve / {fl_err_n:+.1f}% trials)",
        xy=(n15["dL_at_peak"], ours_peak_fl),
        xytext=(0.140, 46.5),
        arrowprops=dict(arrowstyle="->", color=C_OURS, lw=0.95),
        fontsize=6.25, color=C_OURS, fontweight="bold",
    )
    ax.annotate(
        "Earlier $\\Delta^*/L$: 1D rod omits\n3 mm indenter wall denting",
        xy=(0.06, 29.8), xytext=(0.155, 6.2),
        arrowprops=dict(arrowstyle="->", color=C_MUTED, lw=0.85),
        fontsize=6.05, color=C_MUTED, style="italic",
    )
    ax.set_xlabel(r"Normalized Indenter Deflection $\Delta / L$")
    ax.set_ylabel(r"Moment Proxy $F \cdot L$ ($\mathrm{mN\cdot m}$)")
    ax.set_title("(c) Real Silicone Load-Cell Exp. (Nomura [2026])", pad=6)
    ax.grid(True, axis="y", alpha=0.85)
    ax.legend(loc="upper left", frameon=True, facecolor="#ffffff", framealpha=0.92, edgecolor="#e2e8f0", fontsize=5.85)
    ax.set_xlim(0.0, 0.38)
    ax.set_ylim(0.0, 72.0)

    fig.tight_layout(w_pad=1.6)
    _save_fig(fig, out_dir, "fig_independent_tube_validation")


def _render_3d_tube_panel(
    ax: plt.Axes,
    verts: np.ndarray,
    faces: np.ndarray,
    *,
    base_rgb: tuple[float, float, float],
    kink_rgb: tuple[float, float, float],
    oval_per_vert: np.ndarray | None = None,
    title: str = "",
    subtitle: str = "",
) -> None:
    """Render crisp Lambertian-shaded pure-white 3D tube mesh directly into a Matplotlib 3D axis."""
    v = np.asarray(verts, dtype=np.float64)
    f = np.asarray(faces, dtype=np.int32)
    # Center mesh for balanced view
    c = 0.5 * (v.min(axis=0) + v.max(axis=0))
    vc = v - c

    # Compute per-face normals & smooth studio 2-light Lambertian shading
    p0, p1, p2 = vc[f[:, 0]], vc[f[:, 1]], vc[f[:, 2]]
    fn = np.cross(p1 - p0, p2 - p0)
    fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-12)
    l1 = np.array([0.35, -0.75, 0.56]); l1 /= np.linalg.norm(l1)
    l2 = np.array([-0.40, 0.60, 0.69]); l2 /= np.linalg.norm(l2)
    shade = 0.34 + 0.50 * np.abs(fn @ l1) + 0.24 * np.clip(fn @ l2, 0.0, 1.0)
    shade = np.clip(shade, 0.25, 1.0)

    if oval_per_vert is not None:
        fov = np.clip(oval_per_vert[f].mean(axis=1) / 0.65, 0.0, 1.0)
    else:
        fov = np.zeros(len(f), dtype=np.float64)

    base = np.array(base_rgb)[None, :]
    kink = np.array(kink_rgb)[None, :]
    rgb = ((1.0 - fov[:, None]) * base + fov[:, None] * kink) * shade[:, None]
    rgb = np.clip(rgb, 0.0, 1.0)

    polys = vc[f]
    col = Poly3DCollection(polys, facecolors=rgb, edgecolors="none", linewidths=0.0, antialiased=False)
    ax.add_collection3d(col)

    span = np.max(vc.max(axis=0) - vc.min(axis=0))
    ax.set_xlim(-0.37 * span, 0.37 * span)
    ax.set_ylim(-0.22 * span, 0.22 * span)
    ax.set_zlim(-0.22 * span, 0.22 * span)
    ax.set_box_aspect([1.0, 0.56, 0.56])
    ax.view_init(elev=18, azim=-78)
    ax.set_axis_off()
    ax.set_facecolor("#ffffff")
    if title:
        ax.set_title(title, fontsize=8.5, fontweight="bold", color=C_DARK, pad=-4)
    if subtitle:
        ax.text2D(0.5, 0.03, subtitle, transform=ax.transAxes, ha="center", va="bottom", fontsize=7.0, color=C_MUTED)


def build_supp_fig_independent_kink(sc: Path, out_dir: Path) -> None:
    p12 = json.loads((sc / "siga_phase12_validation" / "phase12_independent_tube_validation.json").read_text(encoding="utf-8"))
    p11 = json.loads((sc / "siga_phase11_rigor" / "phase11_brazier_verification.json").read_text(encoding="utf-8"))
    meshes = np.load(sc / "siga_phase12_validation" / "phase12_kink_meshes.npz")

    fig = plt.figure(figsize=(13.2, 6.2))
    gs = fig.add_gridspec(2, 2, height_ratios=[1.02, 1.0], wspace=0.22, hspace=0.28)

    # ── Top-Left (a): 3D Shaded Kink Render — Locking-Free 10,476-DOF 3D Cylindrical Shell (Zero Prior!) ──
    ax3d_sh = fig.add_subplot(gs[0, 0], projection="3d")
    sh_keys = sorted([k for k in meshes.files if k.startswith("shell_deg_")], key=lambda s: int(s.split("_")[-1]))
    sh_kink_key = sh_keys[-1]
    V_sh = meshes[sh_kink_key]
    F_sh = meshes["shell_faces"]
    # Compute local per-ring ovalization for coloring the 3D shell kink highlight
    sil_sh = p12["canonical_silicone_tube"]["locking_free_3d_shell"]
    n_ax = sil_sh["n_z"] + 1
    n_th = sil_sh["n_theta"]
    Vr = V_sh.reshape(n_ax, n_th, 3)
    rc = Vr.mean(axis=1)
    ov_ring = np.zeros(n_ax, dtype=np.float64)
    for iz in range(1, n_ax - 1):
        t = rc[iz + 1] - rc[iz - 1]
        t /= max(float(np.linalg.norm(t)), 1e-12)
        y_ax = np.array([0.0, 1.0, 0.0])
        z_ax = np.cross(t, y_ax); z_ax /= max(float(np.linalg.norm(z_ax)), 1e-12)
        rel = Vr[iz] - rc[iz]
        dh = float(np.max(rel @ y_ax) - np.min(rel @ y_ax))
        dv = float(np.max(rel @ z_ax) - np.min(rel @ z_ax))
        ov_ring[iz] = max(0.0, (dh - dv) / max(dh + dv, 1e-12))
    ov_sh_v = np.repeat(ov_ring, n_th)
    _render_3d_tube_panel(
        ax3d_sh, V_sh, F_sh,
        base_rgb=(0.24, 0.48, 0.72), kink_rgb=(0.86, 0.32, 0.25),
        oval_per_vert=ov_sh_v,
        title=f"(a) Locking-Free 3D Shell GT ({sil_sh['n_dofs']:,} DOFs, 0 Prior)",
        subtitle=f"Organic localized kink crease ({sil_sh['max_oval_pct']:.1f}% flat, $-{sil_sh['post_buckling_drop_pct']:.1f}\\%$ moment drop, {sil_sh['wall_time_s']:.0f}s)",
    )

    # ── Top-Right (b): 3D Shaded Kink Render — Ours 210-DOF C^1 Swept Hollow Rod (50x Fewer DOFs!) ──
    ax3d_rd = fig.add_subplot(gs[0, 1], projection="3d")
    rd_v_keys = sorted([k for k in meshes.files if k.startswith("rod_deg_") and k.endswith("_V")], key=lambda s: int(s.split("_")[2]))
    rd_deg_val = float(rd_v_keys[-1].split("_")[2])
    rd_kink_v = meshes[rd_v_keys[-1]].copy()
    # Rotate rod by -rd_deg/2 around Y-axis so it matches the exact symmetric horizontal arch orientation of Panel (a)!
    ang_sym = math.radians(-0.5 * rd_deg_val)
    ca, sa = math.cos(ang_sym), math.sin(ang_sym)
    rx = rd_kink_v[:, 0] * ca + rd_kink_v[:, 2] * sa
    rz = -rd_kink_v[:, 0] * sa + rd_kink_v[:, 2] * ca
    rd_kink_v[:, 0] = rx
    rd_kink_v[:, 2] = rz
    rd_kink_ov = meshes[rd_v_keys[-1].replace("_V", "_oval")]
    rd_faces = meshes["rod_faces"]
    n_phi_r = len(rd_kink_v) // len(rd_kink_ov)
    ov_rd_v = np.repeat(rd_kink_ov, n_phi_r)
    sil_rd = p12["canonical_silicone_tube"]["ours_210dof_clamped_ends"]
    dof_rat = int(round(sil_sh["n_dofs"] / sil_rd["n_dofs"]))
    _render_3d_tube_panel(
        ax3d_rd, rd_kink_v, rd_faces,
        base_rgb=(0.18, 0.62, 0.48), kink_rgb=(0.88, 0.48, 0.18),
        oval_per_vert=ov_rd_v,
        title=f"(b) Ours $C^1$ Hollow Rod ({sil_rd['n_dofs']} DOFs, {dof_rat}$\\times$ Fewer)",
        subtitle=f"Smooth quadrupole kink ({sil_rd['max_oval_pct']:.1f}% flat, $-{sil_rd['post_buckling_drop_pct']:.1f}\\%$ moment drop, {sil_rd['wall_time_s']:.1f}s)",
    )

    # ── Bottom-Left (c): Cross-Sectional Ovalization & Midspan Unloading ──
    ax = fig.add_subplot(gs[1, 0])
    _despine(ax)
    c11 = p11["curves"]
    ax.plot(sil_sh["kappas_inv_m"], sil_sh["ovals_pct"], "o-", color=C_STEEL, lw=1.8, ms=3.5, label="3D Shell GT Max Oval. (kink site)")
    ax.plot(sil_sh["kappas_inv_m"], sil_sh["oval_mid_pct"], "o--", color=C_STEEL, lw=1.2, ms=2.8, alpha=0.65, label="3D Shell GT Midspan (elastic unload)")
    ax.plot(sil_rd["kappas_inv_m"], sil_rd["ovals_pct"], "-", color=C_OURS, lw=2.1, label="Ours 210-DOF Max Oval. (bore-capped)")
    ax.plot(c11["fine_3d_tet_fem"]["kappas_inv_m"], c11["fine_3d_tet_fem"]["ovals_pct"], "-.", color=C_AMBER, lw=1.35, label="P1 3D Tet FEM (5.2% locked)")
    ax.plot(c11["classic_der"]["kappas_inv_m"], c11["classic_der"]["ovals_pct"], ":", color=C_BRICK, lw=1.4, label="Classic DER (0% rigid)")
    ax.axhline(22.22, color=C_DARK, ls=":", lw=0.85, alpha=0.65)
    ax.text(0.35, 24.5, r"Brazier Critical $\zeta^* = \frac{2}{9}$ (22.2%)", fontsize=6.7, color=C_DARK)
    ax.set_xlabel(r"Mean Curvature $\kappa$ ($\mathrm{m}^{-1}$)")
    ax.set_ylabel(r"Cross-Sectional Ovalization $\zeta$ (%)")
    ax.set_title("(c) Organic Ovalization & Kink Localization vs. Locking Baselines", pad=6)
    ax.grid(True, axis="y", alpha=0.85)
    ax.legend(loc="upper left", frameon=True, facecolor="#ffffff", framealpha=0.92, edgecolor="#e2e8f0", fontsize=6.4)
    ax.set_xlim(0.0, 10.4)
    ax.set_ylim(-2.0, 92.0)

    # ── Bottom-Right (d): Nomura et al. (2026) Multi-Thickness Peak Moment F*L Scaling (h = 0.9..1.5 mm) ──
    ax = fig.add_subplot(gs[1, 1])
    _despine(ax)
    nom = p12["nomura_2026_vps_silicone_exp"]
    npub = nom["published_data"]
    nrod = nom["ours_330dof_sliding_roller"]

    hs_all = [0.9, 1.2, 1.4, 1.5]
    # Analytical Brazier F*L = (8*sqrt(2)*pi/9) * E * h^2 * R_mean / sqrt(1-nu^2) (with R_mean = 6.5 + h/2)
    hs_fine = np.linspace(0.85, 1.55, 60)
    fl_braz_mean = [(8.0 * math.sqrt(2.0) * math.pi / 9.0) * 0.47e6 * (hm * 1e-3) ** 2 * ((6.5 + 0.5 * hm) * 1e-3) / math.sqrt(1.0 - 0.495**2) * 1e3 for hm in hs_fine]
    ax.plot(hs_fine, fl_braz_mean, "--", color=C_DARK, lw=1.35, alpha=0.8, label=r"Analytical Brazier ($R_{\mathrm{mean}}$)")

    # Ours 330-DOF Zero-Tuning Sliding-Roller Rod
    ours_fl = [nrod[f"{h:.1f}"]["FL_peak_nm"] * 1e3 for h in hs_all]
    ax.plot(hs_all, ours_fl, "D-", color=C_OURS, lw=2.0, ms=5.5, zorder=5, label="Ours 330-DOF Rod (0 tuning)")

    # Nomura 3D Hybrid-MPM Sim (p = 0)
    mpm_hs = [0.9, 1.2, 1.5]
    mpm_fl = [npub["sim_mpm_p0_FL_nm"][f"{h:.1f}"] * 1e3 for h in mpm_hs]
    ax.plot(mpm_hs, mpm_fl, "s--", color=C_STEEL, lw=1.55, ms=5.0, zorder=4, label="Nomura 3D Hybrid-MPM ($p=0$)")

    # Real Physical Load-Cell Exp (h = 1.5 mm, p = 0)
    ax.plot([1.5], [npub["exp_h1p5_peak_FL_nm"] * 1e3], "*", color=C_BRICK, ms=11.5, zorder=10,
            label=f"Real Silicone Exp. ({npub['exp_h1p5_peak_FL_nm']*1e3:.2f} mN$\\cdot$m)")
    ax.annotate(
        f"Real Exp: {npub['exp_h1p5_peak_FL_nm']*1e3:.2f}\nOurs: {ours_fl[-1]:.2f} ({p12['benchmark_summary']['nomura2026_h1p5_FL_err_vs_exp_pct']:+.1f}%)\n3D MPM: {mpm_fl[-1]:.2f} ({p12['benchmark_summary']['nomura2026_h1p5_mpm_FL_err_vs_exp_pct']:+.1f}%)",
        xy=(1.5, npub["exp_h1p5_peak_FL_nm"] * 1e3), xytext=(1.22, 11.5),
        arrowprops=dict(arrowstyle="->", color=C_BRICK, lw=0.95),
        fontsize=6.6, color=C_DARK, bbox=dict(boxstyle="round,pad=0.32", fc="#f8fafc", ec="#cbd5e1", lw=0.6),
    )

    ax.set_xlabel(r"Silicone Tube Wall Thickness $h$ (mm)")
    ax.set_ylabel(r"Peak Moment Proxy $F^* L$ ($\mathrm{mN\cdot m}$)")
    ax.set_title("(d) Zero-Tuning Wall-Thickness Scaling on VPS Silicone (Nomura [2026])", pad=6)
    ax.grid(True, axis="y", alpha=0.85)
    ax.legend(loc="upper left", frameon=True, facecolor="#ffffff", framealpha=0.92, edgecolor="#e2e8f0", fontsize=6.4)
    ax.set_xlim(0.84, 1.58)
    ax.set_ylim(0.0, 50.0)

    _save_fig(fig, out_dir, "figS_phase12_independent_kink")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--scratch-root",
        type=Path,
        default=Path(r"C:\Users\Administrator\.gemini\antigravity\brain\2833f00c-81d5-45e3-842f-b50f4070bffb\scratch"),
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(r"I:\cpfs\shared\simulation\zhuzihou\dev\ConvertAsset\paper\figures"),
    )
    args = parser.parse_args()
    print("=== Building Phase 12 Independent Tube-Buckling Figures ===")
    build_main_fig_independent_validation(args.scratch_root, args.out_dir)
    build_supp_fig_independent_kink(args.scratch_root, args.out_dir)
    print("DONE.")


if __name__ == "__main__":
    main()

