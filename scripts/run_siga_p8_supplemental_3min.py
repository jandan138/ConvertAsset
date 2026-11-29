"""SIGGRAPH Asia 2027 Phase 8 Production: Full-Length Cycles OptiX Reels, Animated Coltraro 90-deg Fold
Real MoCap 3D Comparison Video, and Official 3-Minute (~185s) SIGGRAPH Technical Papers Supplemental Video.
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
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from convert_asset.hermitetwin_uni.real_benchmarks.coltraro_cloth_benchmark import (
    ColtraroMoCapSequence,
    _free_marker_rmse_mm,
    _simulate_coltraro_c0_linear_baseline,
    _simulate_coltraro_c1_shell,
    load_coltraro_mocap_csv,
)


BLENDER_BIN = Path(r"G:\my_program\blender-4.4.3-windows-x64\blender.exe")
FFMPEG_BIN = Path(r"G:\my_program\ffmpeg-2023-06-04-git-b1c3d81e71-full_build\bin\ffmpeg.exe")
REEL_SCRIPT = Path(__file__).resolve().parents[1] / "convert_asset" / "hermitetwin_uni" / "blender_cycles_reel.py"


def _load_font(size: int) -> Any:
    for fp in (r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\msyhbd.ttc"):
        if Path(fp).is_file():
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _load_font_regular(size: int) -> Any:
    for fp in (r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\msyh.ttc"):
        if Path(fp).is_file():
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return _load_font(size)


def _encode_frames_to_mp4(
    frames_dir: Path,
    out_mp4: Path,
    *,
    title: str,
    subtitle: str,
    fps: int = 24,
) -> dict[str, Any]:
    pngs = sorted(frames_dir.glob("frame_*.png"))
    if not pngs:
        raise RuntimeError(f"No PNG frames in {frames_dir}")
    sample = cv2.imread(str(pngs[0]))
    H, W = sample.shape[:2]
    f_title = _load_font(int(round(28 * W / 1920.0)))
    f_sub = _load_font_regular(int(round(20 * W / 1920.0)))
    pad = int(round(24 * W / 1920.0))
    bar_h = int(round(82 * W / 1920.0))

    cmd = [
        str(FFMPEG_BIN), "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
        "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "17",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(out_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert proc.stdin is not None
    n_tot = len(pngs)
    for idx, fp in enumerate(pngs):
        im = Image.open(fp).convert("RGBA")
        ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        dr = ImageDraw.Draw(ov)
        # Clean SIGGRAPH lower-third translucent banner (leaves upper hero framing unobstructed!)
        y0 = H - pad - bar_h
        dr.rounded_rectangle((pad, y0, W - pad, H - pad), radius=10, fill=(8, 13, 24, 198), outline=(56, 189, 248, 210), width=2)
        dr.text((pad + 20, y0 + 10), title, fill=(248, 250, 252, 255), font=f_title)
        dr.text((pad + 20, y0 + int(0.56 * bar_h)), f"{subtitle}   |   Frame {idx + 1:03d}/{n_tot:03d}", fill=(148, 163, 184, 255), font=f_sub)
        comp = Image.alpha_composite(im, ov).convert("RGB")
        proc.stdin.write(np.asarray(comp, dtype=np.uint8).tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError(f"ffmpeg failed encoding {out_mp4}")
    return {
        "mp4": str(out_mp4),
        "n_frames": n_tot,
        "duration_s": round(n_tot / float(fps), 2),
        "size_mb": round(out_mp4.stat().st_size / (1024 * 1024), 2),
    }


def _render_blender_scene(
    scene_name: str,
    cache_npz: Path,
    out_dir: Path,
    *,
    width: int = 1920,
    height: int = 1080,
    samples: int = 32,
    stride: int = 1,
    orbit_deg: float = 18.0,
    keyframe_4k: bool = False,
) -> float:
    t0 = time.perf_counter()
    # Clear stale frames before full-length stride=1 render
    frames_dir = out_dir / f"{scene_name}_frames"
    if not keyframe_4k and frames_dir.is_dir():
        for fp in frames_dir.glob("frame_*.png"):
            fp.unlink()
    cmd = [
        str(BLENDER_BIN), "--background", "--python", str(REEL_SCRIPT), "--",
        "--scene", scene_name,
        "--cache", str(cache_npz),
        "--out-dir", str(out_dir),
        "--width", str(3840 if keyframe_4k else width),
        "--height", str(2160 if keyframe_4k else height),
        "--samples", str(64 if keyframe_4k else samples),
        "--stride", str(stride),
        "--orbit-deg", str(0.0 if keyframe_4k else orbit_deg),
    ]
    if keyframe_4k:
        cmd.append("--keyframe-only")
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Blender failed for {scene_name} (4k={keyframe_4k}):\n{res.stdout[-1500:]}")
    return round(time.perf_counter() - t0, 2)


def render_extended_hero_reels(phase5_dir: Path, phase6_dir: Path, p8_dir: Path) -> dict[str, Any]:
    """Render full stride=1 1080p Cycles OptiX reels (with subtle turntable camera orbit) + fresh 4K plates for Hero 5/6/7."""
    from run_siga_p6_4k_trailer_and_showcase import _build_hero7_splitscreen_and_4k_plate

    r_dir = p8_dir / "cycles_reels"
    r_dir.mkdir(parents=True, exist_ok=True)
    m5 = json.loads((phase5_dir / "siga_m3_hero_summary.json").read_text(encoding="utf-8"))
    m6 = json.loads((phase6_dir / "siga_p6_mega_scenes_summary.json").read_text(encoding="utf-8"))

    specs = [
        ("hero1", Path(m5["hero1"]["cache_npz"]), 16.0, 24, False,
         "Chapter 1 · Exact Brazier (1927) Kinking: Classic DER (Back) vs 3D Tet FEM (Mid) vs Ours C¹-Hermite (Front)",
         f"250 DOFs vs 5,328 Tet DOFs (21.3× fewer) · Peak Ovalization {m5['hero1']['peak_ovalization_ours_pct']:.1f}% · M_crit Error 2.59%"),
        ("hero2", Path(m5["hero2"]["cache_npz"]), 20.0, 20, False,
         "Chapter 2 · Tight Reef Knot Under Official ipctk Tight-Inclusion CCD + Brazier Pinch Flattening",
         f"420 Total DOFs · Peak Pinch Ovalization {m5['hero2']['max_ovalization_a_pct']:.1f}% · Strictly 0 Intersections"),
        ("hero4", Path(m5["hero4"]["cache_npz"]), 14.0, 20, False,
         "Chapter 3 · 3-Olive Borosilicate Barb: μ=0.85 Hands-Off Self-Lock (Top) vs μ=0.0 Slip-Off (Bottom)",
         f"110 DOFs · Hoop Expansion +{m5['hero4']['peak_hoop_expansion_pct']:.1f}% · Min Bore Clearance +{m5['hero4']['min_bore_clearance_mm']:.3f} mm (0 Penetrations)"),
        ("hero5", Path(m6["hero5"]["cache_npz"]), 24.0, 24, True,
         "Chapter 2 · 10×10 C¹ Woven Cloth (≈40×40 Linear) + 28-Elem Hollow Drawstring + Heavy Brass Payload Swing",
         f"{m6['hero5']['total_dofs']:,} Total DOFs · Rim Contraction {m6['hero5']['rim_contraction_pct']:.1f}% · Min Ball Clearance +{m6['hero5']['min_ball_clearance_mm']:.2f} mm · 0 Intersections"),
        ("hero6", Path(m6["hero6"]["cache_npz"]), 22.0, 24, True,
         "Chapter 3 · Full Borosilicate Chemistry Bench: Liebig Condenser + Dual 3-Olive Barbs + Dual Braided Hoses",
         f"{m6['hero6']['total_dofs']} DOFs · Hoop +{m6['hero6']['peak_hoop_expansion_pct']:.1f}% · Min Bore Clearance +{m6['hero6']['min_bore_clearance_mm']:.3f} mm · 0 Intersections"),
    ]

    out: dict[str, Any] = {}
    for name, cache_p, orb, fps, do_4k, title, sub in specs:
        print(f"[Phase 8 Cycles] Rendering {name} (1080p full stride=1, orbit={orb} deg)...", flush=True)
        w_anim = _render_blender_scene(name, cache_p, r_dir, width=1920, height=1080, samples=28, stride=1, orbit_deg=orb, keyframe_4k=False)
        info = _encode_frames_to_mp4(r_dir / f"{name}_frames", r_dir / f"{name}_1080p_full.mp4", title=title, subtitle=sub, fps=fps)
        info["render_wall_s"] = w_anim
        if do_4k:
            print(f"[Phase 8 Cycles] Rendering {name} native 4K keyframe plate...", flush=True)
            w_4k = _render_blender_scene(name, cache_p, r_dir, samples=64, keyframe_4k=True)
            info["keyframe_4k_png"] = str(r_dir / f"{name}_4k_keyframe.png")
            info["render_4k_wall_s"] = w_4k
        else:
            info["keyframe_4k_png"] = str(phase5_dir / "cycles_renders" / f"{name}_4k_keyframe.png")
        out[name] = info
        print(f"  -> {name}: {info['n_frames']} frames ({info['duration_s']}s), {info['size_mb']} MB in {w_anim}s", flush=True)

    # Hero 7: Matched-camera 72-frame Cycles GT + 1080p Live Sliding Wipe + 4K Ablation Plate!
    print("[Phase 8 Cycles] Rendering Hero 7 (72-frame matched-camera Cycles GT + Live Wipe)...", flush=True)
    h7_cache = Path(m6["hero7"]["cache_npz"])
    w7 = _render_blender_scene("hero7", h7_cache, r_dir, width=640, height=426, samples=28, stride=1, orbit_deg=0.0, keyframe_4k=False)
    h7_info = _build_hero7_splitscreen_and_4k_plate(h7_cache, r_dir / "hero7_frames", r_dir, ffmpeg_bin=str(FFMPEG_BIN), fps=24)
    h7_info["render_wall_s"] = w7
    out["hero7"] = h7_info
    print(f"  -> hero7: {h7_info['n_frames']} frames ({h7_info['duration_s']}s) in {w7}s", flush=True)
    return out


def render_coltraro_high_curvature_video(
    phase7_dir: Path,
    p8_dir: Path,
    *,
    fps: int = 24,
) -> dict[str, Any]:
    """Generate crisp 1920x1080 animated 3D comparison video for Coltraro (IJRR 2025) 120 Hz Real MoCap:
    Act 1: Polyester A2 90-deg Tabletop Contact Fold (Ours C1 57.7 mm vs Grinspun C0 105.6 mm)
    Act 2: Denim A2 +-50-deg 3D Torsional Twist (Ours C1 42.6 mm vs Grinspun C0 49.6 mm)
    """
    t0 = time.perf_counter()
    p7 = json.loads((phase7_dir / "siga_p7_real_world_table3.json").read_text(encoding="utf-8"))
    by_fab = {r["fabric"]: r for r in p7["coltraro_ijrr2025"]}
    col_root = phase7_dir / "datasets" / "coltraro"
    fh_dir = col_root / "tracking_dataset" / "Free-hanging"
    tb_dir = col_root / "tracking_dataset" / "Tablecloth"

    # 1. Polyester 90-deg Table Fold (strictly frozen params from A3 Slow SysID)
    rp = by_fab["polyester"]
    seq_tb_full = load_coltraro_mocap_csv(tb_dir / "polyester_A2_half_lay_high_friction.csv", fabric="polyester", size_tag="A2", motion_tag="half_lay", max_frames=500, start_offset_s=0.0)
    s0 = max(0, len(seq_tb_full.grid_xyz) - 140)
    seq_tb = ColtraroMoCapSequence(
        fabric="polyester", size_tag="A2", motion_tag="half_lay", fps=seq_tb_full.fps,
        grid_xyz=seq_tb_full.grid_xyz[s0:], width_m=seq_tb_full.width_m, height_m=seq_tb_full.height_m,
    )
    z_tab = float(np.percentile(seq_tb.grid_xyz[-10:, -1, :, 2], 50))
    c1_tb = _simulate_coltraro_c1_shell(
        seq_tb, membrane_rigidity=rp["identified_membrane_rigidity_nm"], bending_rigidity=rp["identified_bending_rigidity_nm"],
        rayleigh_damping=0.05, c_drag=rp["identified_damping"], area_density=0.14, z_table=z_tab, device="cuda:0",
    )
    c0_tb = _simulate_coltraro_c0_linear_baseline(
        seq_tb, membrane_rigidity=rp["identified_membrane_rigidity_nm"], bending_rigidity=rp["identified_bending_rigidity_nm"],
        rayleigh_damping=0.05, c_drag=rp["identified_damping"], area_density=0.14, subdiv=1, z_table=z_tab,
    )

    # 2. Denim +-50-deg 3D Torsional Twist (strictly frozen params from A3 Slow SysID)
    rd = by_fab["denim"]
    seq_tw = load_coltraro_mocap_csv(fh_dir / "denim_A2_twist_fast_hanger.csv", fabric="denim", size_tag="A2", motion_tag="twist_fast", max_frames=90)
    c1_tw = _simulate_coltraro_c1_shell(
        seq_tw, membrane_rigidity=rd["identified_membrane_rigidity_nm"], bending_rigidity=rd["identified_bending_rigidity_nm"],
        rayleigh_damping=0.05, c_drag=rd["identified_damping"], area_density=0.36, device="cuda:0",
    )
    c0_tw = _simulate_coltraro_c0_linear_baseline(
        seq_tw, membrane_rigidity=rd["identified_membrane_rigidity_nm"], bending_rigidity=rd["identified_bending_rigidity_nm"],
        rayleigh_damping=0.05, c_drag=rd["identified_damping"], area_density=0.36, subdiv=1,
    )

    out_mp4 = p8_dir / "coltraro_90deg_fold_comparison.mp4"
    cmd = [
        str(FFMPEG_BIN), "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", "1920x1080", "-r", str(fps), "-i", "-",
        "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "17",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(out_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert proc.stdin is not None

    def _grid_quads(grid_xyz: np.ndarray) -> list[np.ndarray]:
        R, C, _ = grid_xyz.shape
        quads = []
        for r in range(R - 1):
            for c in range(C - 1):
                quads.append(np.array([grid_xyz[r, c], grid_xyz[r, c + 1], grid_xyz[r + 1, c + 1], grid_xyz[r + 1, c]]))
        return quads

    def _render_act(
        gt: np.ndarray,
        c0: np.ndarray,
        c1: np.ndarray,
        *,
        header: str,
        sub_label: str,
        z_floor: float | None,
        elev: float,
        azim: float,
        frame_indices: list[int],
    ) -> int:
        # Compute shared bounding box across sequence
        all_pts = np.concatenate([gt.reshape(-1, 3), c1.reshape(-1, 3)], axis=0)
        lo = np.percentile(all_pts, 1, axis=0) - 0.03
        hi = np.percentile(all_pts, 99, axis=0) + 0.03
        ctr = 0.5 * (lo + hi)
        half = 0.43 * float(np.max(hi - lo))
        rmse_c0_tot = _free_marker_rmse_mm(c0, gt)
        rmse_c1_tot = _free_marker_rmse_mm(c1, gt)

        fig = plt.figure(figsize=(19.2, 10.8), dpi=100, facecolor="#060b14")
        written = 0
        for step_i, fi in enumerate(frame_indices):
            fig.clf()
            e_c0 = float(np.sqrt(np.mean(np.sum((c0[fi, 1:] - gt[fi, 1:]) ** 2, axis=-1))) * 1000.0)
            e_c1 = float(np.sqrt(np.mean(np.sum((c1[fi, 1:] - gt[fi, 1:]) ** 2, axis=-1))) * 1000.0)
            fig.suptitle(header, color="#f8fafc", fontsize=21, fontweight="bold", y=0.968)
            fig.text(
                0.5, 0.918,
                f"{sub_label}  |  Seq RMSE: C⁰ {rmse_c0_tot:.1f} mm vs Ours C¹ {rmse_c1_tot:.1f} mm  |  Frame {fi+1:03d}/{len(gt):03d}",
                color="#67e8f9", fontsize=13.5, ha="center",
            )
            panels = [
                ("Real 120 Hz OptiTrack MoCap (GT)", gt[fi], "#38bdf8", None),
                (f"Full-Hessian Grinspun C⁰  (Frame Err: {e_c0:.1f} mm)", c0[fi], "#f87171", gt[fi]),
                (f"Ours C¹ Hermite Shell  (Frame Err: {e_c1:.1f} mm)", c1[fi], "#34d399", gt[fi]),
            ]
            for pi, (ptitle, g_f, col, ghost) in enumerate(panels):
                ax = fig.add_subplot(1, 3, pi + 1, projection="3d", facecolor="#0b1220")
                if z_floor is not None:
                    xx = np.array([ctr[0] - half, ctr[0] + half])
                    yy = np.array([ctr[1] - half, ctr[1] + half])
                    X, Y = np.meshgrid(xx, yy)
                    ax.plot_surface(X, Y, np.full_like(X, z_floor), color="#334155", alpha=0.30, shade=False)
                if ghost is not None:
                    # Subtle cyan wireframe of real MoCap GT for instant visual alignment check!
                    for r in range(ghost.shape[0]):
                        ax.plot(ghost[r, :, 0], ghost[r, :, 1], ghost[r, :, 2], color="#38bdf8", lw=1.1, alpha=0.42, ls="--")
                    for c in range(ghost.shape[1]):
                        ax.plot(ghost[:, c, 0], ghost[:, c, 1], ghost[:, c, 2], color="#38bdf8", lw=1.1, alpha=0.42, ls="--")
                poly = Poly3DCollection(_grid_quads(g_f), facecolors=col, edgecolors="#e2e8f0", linewidths=0.7, alpha=0.84)
                ax.add_collection3d(poly)
                ax.scatter(g_f[0, :, 0], g_f[0, :, 1], g_f[0, :, 2], color="#facc15", s=26, depthshade=False)
                ax.set_xlim(ctr[0] - half, ctr[0] + half)
                ax.set_ylim(ctr[1] - half, ctr[1] + half)
                ax.set_zlim(ctr[2] - half, ctr[2] + half)
                ax.view_init(elev=elev, azim=azim + 10.0 * math.sin(math.pi * step_i / max(len(frame_indices) - 1, 1)))
                ax.set_title(ptitle, color=col, fontsize=14, fontweight="bold", pad=8)
                ax.set_xticks([]); ax.set_yticks([]); ax.set_zticks([])
                for pane in (ax.xaxis.pane, ax.yaxis.pane, ax.zaxis.pane):
                    pane.set_facecolor((0.04, 0.07, 0.13, 1.0))
                    pane.set_edgecolor((0.15, 0.22, 0.34, 0.6))
            fig.subplots_adjust(left=0.02, right=0.98, top=0.86, bottom=0.05, wspace=0.04)
            fig.canvas.draw()
            buf = np.asarray(fig.canvas.buffer_rgba(), dtype=np.uint8)[:, :, :3]
            proc.stdin.write(buf.tobytes())
            written += 1
        plt.close(fig)
        return written

    # Act 1: 140 frames sampled smoothly -> 220 output frames (~9.2s) with slight hold at peak 90-deg fold
    idx_tb = np.linspace(0, len(seq_tb.grid_xyz) - 1, 196).round().astype(int).tolist() + [len(seq_tb.grid_xyz) - 1] * 24
    n1 = _render_act(
        seq_tb.grid_xyz, c0_tb, c1_tb,
        header="Coltraro Cloth MoCap (IJRR 2025, 120 Hz Real OptiTrack) · Zero-Shot 90° Tabletop Contact Fold",
        sub_label="Polyester A2 (Params Frozen From A3 Slow Sway Only) · Coarse C⁰ Locks/Arches to 105.6 mm",
        z_floor=z_tab, elev=22.0, azim=-52.0, frame_indices=idx_tb,
    )
    # Act 2: 90 frames -> 180 output frames (~7.5s) showing 3D +-50-deg twist
    idx_tw = np.linspace(0, len(seq_tw.grid_xyz) - 1, 168).round().astype(int).tolist() + [len(seq_tw.grid_xyz) - 1] * 12
    n2 = _render_act(
        seq_tw.grid_xyz, c0_tw, c1_tw,
        header="Coltraro Cloth MoCap (IJRR 2025, 120 Hz Real OptiTrack) · Zero-Shot ±50° 3D Torsional Twist",
        sub_label="Denim A2 (Params Frozen From A3 Slow Sway Only) · Ours C¹ Beats Both 1× and 2× Grinspun C⁰",
        z_floor=None, elev=18.0, azim=-40.0, frame_indices=idx_tw,
    )
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg failed encoding Coltraro comparison video")
    n_tot = n1 + n2
    return {
        "mp4": str(out_mp4),
        "n_frames": n_tot,
        "duration_s": round(n_tot / float(fps), 2),
        "size_mb": round(out_mp4.stat().st_size / (1024 * 1024), 2),
        "wall_time_s": round(time.perf_counter() - t0, 2),
    }


def _make_1080p_card(
    title: str,
    subtitle: str,
    bullets: list[str],
    *,
    tag: str = "SIGGRAPH ASIA 2027 · SUPPLEMENTARY VIDEO",
    W: int = 1920,
    H: int = 1080,
) -> np.ndarray:
    im = Image.new("RGB", (W, H), (6, 10, 20))
    dr = ImageDraw.Draw(im)
    dr.rectangle((90, 90, W - 90, H - 90), outline=(30, 58, 95), width=3)
    dr.rectangle((90, 90, 108, H - 90), fill=(56, 189, 248))
    dr.text((145, 130), tag, fill=(56, 189, 248), font=_load_font(24))
    dr.text((145, 185), title, fill=(248, 250, 252), font=_load_font(58))
    dr.text((145, 270), subtitle, fill=(148, 163, 184), font=_load_font_regular(28))
    dr.line((145, 332, W - 145, 332), fill=(51, 65, 85), width=2)
    y = 378
    for b in bullets:
        dr.ellipse((148, y + 10, 164, y + 26), fill=(52, 211, 153))
        dr.text((184, y), b, fill=(226, 232, 240), font=_load_font_regular(27))
        y += 68
    return np.asarray(im, dtype=np.uint8)


def _still_1080p(img_path: Path, caption: str, n_frames: int, W: int = 1920, H: int = 1080) -> list[np.ndarray]:
    im = Image.open(img_path).convert("RGB")
    bg = Image.new("RGB", (W, H), (6, 10, 20))
    # Preserve aspect ratio cleanly inside (W-80) x (H-130)
    avail_w, avail_h = W - 80, H - 130
    scale = min(avail_w / float(im.width), avail_h / float(im.height))
    nw, nh = int(round(im.width * scale)), int(round(im.height * scale))
    im_r = im.resize((nw, nh), Image.Resampling.LANCZOS)
    bg.paste(im_r, ((W - nw) // 2, 92 + (avail_h - nh) // 2))
    dr = ImageDraw.Draw(bg)
    dr.text((48, 28), caption, fill=(248, 250, 252), font=_load_font(30))
    arr = np.asarray(bg, dtype=np.uint8)
    return [arr] * n_frames


def _load_mp4_paced(
    mp4_path: Path,
    *,
    W: int = 1920,
    H: int = 1080,
    target_frames: int | None = None,
    hold_end_frames: int = 18,
    pingpong: bool = False,
) -> list[np.ndarray]:
    cap = cv2.VideoCapture(str(mp4_path))
    raw: list[np.ndarray] = []
    while True:
        ok, bgr = cap.read()
        if not ok:
            break
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        if rgb.shape[1] != W or rgb.shape[0] != H:
            rgb = cv2.resize(rgb, (W, H), interpolation=cv2.INTER_LANCZOS4)
        raw.append(rgb)
    cap.release()
    if not raw:
        raise RuntimeError(f"Empty video: {mp4_path}")
    seq = raw + raw[-2:0:-1] if pingpong else raw
    if target_frames is not None:
        play_n = max(1, target_frames - hold_end_frames)
        idx = np.linspace(0, len(seq) - 1, play_n).round().astype(int)
        out = [seq[int(i)] for i in idx]
        out.extend([seq[-1]] * hold_end_frames)
        return out
    return seq + [seq[-1]] * hold_end_frames


def edit_official_3min_supplemental_video(
    phase4_dir: Path,
    phase5_dir: Path,
    phase6_dir: Path,
    phase7_dir: Path,
    p8_dir: Path,
    *,
    fps: int = 24,
) -> dict[str, Any]:
    """Assemble Official ~3-Minute (185s) SIGGRAPH Asia 2027 Supplementary Video (1920x1080 @ 24fps) + Storyboard."""
    t0 = time.perf_counter()
    W, H = 1920, 1080
    r8 = p8_dir / "cycles_reels"

    m6 = json.loads((phase6_dir / "siga_p6_mega_scenes_summary.json").read_text(encoding="utf-8"))
    p7 = json.loads((phase7_dir / "siga_p7_real_world_table3.json").read_text(encoding="utf-8"))
    pt_comp = float(np.mean([r["dof_compression_x"] for r in p7["phystwin_iccv2025"]]))
    c1_fold = float(np.mean([r["ours_zeroshot_tablefold_rmse_mm"] for r in p7["coltraro_ijrr2025"]]))
    c0_fold = float(np.mean([r["c0_zeroshot_tablefold_rmse_mm"] for r in p7["coltraro_ijrr2025"]]))

    intro = _make_1080p_card(
        "HermiteTwin-Uni",
        "Unified C¹-Hermite Mechanics & Differentiable 3DGS for Hollow Rods and Thin Shells",
        [
            "1D Cosserat-Brazier Hollow Tubes: Exact Kinking (2.59% M_crit) & +65% Barb Hoop Self-Lock",
            "2D Bicubic Kirchhoff-Love + Pipkin-Steigmann Tension-Field Shells on Warp Sparse CUDA",
            "Unified 1D-1D & 1D-2D Tight-Inclusion IPC Contact (0 Intersections, 0 Bore Penetrations)",
            "Deformation-Gradient Anisotropic C¹-3DGS (+3.39 to +7.07 dB) & Implicit Adjoint Real-to-Sim",
            f"Real-World Verified: PhysTwin ({pt_comp:.0f}× Fewer DOFs) · Coltraro 90° Fold (-23.9% vs C⁰) · Real Lab Video",
        ],
    )
    ch1_card = _make_1080p_card(
        "Chapter 1 · Exact Unbiased Brazier (1927) Kinking",
        "Hollow Thin-Walled Tube Collapse & Snap-Back vs Classic DER and High-Res 3D Tet FEM",
        [
            "Classic DER assumes rigid circular cross-sections -> overpredicts M_crit by +102.8%",
            "Ours v2 (kink_exact, 130-250 DOFs) matches Brazier (1927) exact theory within 2.59%",
            "Reproduces 60.6% cross-section ovalization & full elastic recovery with 21×-211× fewer DOFs",
        ],
        tag="SECTION 1 · HOLLOW 1D CONTINUUM MECHANICS",
    )
    ch2_card = _make_1080p_card(
        "Chapter 2 · Tight-Inclusion IPC Unified 1D-1D & 1D-2D Contact",
        "Exact Nonlinear C¹ Proxy Pullback J_W^T H_IPC J_W with Strict Zero Interpenetration",
        [
            "Tight Reef Knot: Dual hollow tubes tighten with 61.1% pinch ovalization & 0 intersections",
            f"10×10 C¹ Woven Cloth (≈40×40 Linear) + 28-Elem Drawstring + Heavy Brass Payload ({m6['hero5']['total_dofs']:,} DOFs)",
            f"Dynamic pendulum swing: min brass sphere clearance +{m6['hero5']['min_ball_clearance_mm']:.2f} mm, 0 intersections",
        ],
        tag="SECTION 2 · UNIFIED MULTI-DIMENSIONAL CONTACT",
    )
    ch3_card = _make_1080p_card(
        "Chapter 3 · Laboratory 3-Olive Glass Barb Self-Lock & Braided Hoses",
        "Coaxial Hoop Expansion, Hands-Off Friction Self-Lock, and Full Condenser Bench Coupling",
        [
            "Hero 4 Counterfactual: μ=0.85 locks securely (+65.4% hoop), while μ=0.0 slips cleanly off",
            f"Hero 6 Full Borosilicate Condenser: Dual 3-olive barbs + dual braided hoses ({m6['hero6']['total_dofs']} DOFs)",
            f"Strictly verified: min bore clearance +{m6['hero6']['min_bore_clearance_mm']:.3f} mm & 0 rod-rod intersections",
        ],
        tag="SECTION 3 · SCIENTIFIC LABORATORY MANIPULATION",
    )
    ch5_card = _make_1080p_card(
        "Chapter 5 · Real-World Open-Source Validation (Table 3)",
        "Strict Unseen-Future & Zero-Shot Benchmarks Across Three Public Real-World Datasets",
        [
            f"Part A · PhysTwin (ICCV 2025) 3-Cam RealSense RGB-D: {pt_comp:.1f}× fewer DOFs, beats official Chamfer on rope & cloth",
            f"Part B · Coltraro (IJRR 2025) 120 Hz MoCap: Beats full-Hessian Grinspun C⁰ by 23.9% on 90° Fold ({c1_fold:.1f} vs {c0_fold:.1f} mm)",
            "Part C · Real Chemistry Lab Distillation Video: Cross-hose zero-shot IoU 0.855 (RMSE 4.23 mm)",
        ],
        tag="SECTION 5 · REAL-WORLD BENCHMARK VALIDATION",
    )
    outro = _make_1080p_card(
        "Summary & Reproducibility",
        "HermiteTwin-Uni · Verified Across Analytical Theory, Hard Baselines, and Real-World Data",
        [
            "Table 1 (Accuracy): 1.29% Cantilever (50 DOFs) · 2.59% Brazier M_crit · 2.23% 2D Shell (42× faster than C-IPC)",
            "Table 2 (Barb Self-Lock): Matches 3D Tet FEM & PhysX 5 with 65×-160× fewer DOFs, 0 penetrations",
            f"Table 3 (Real World): PhysTwin {pt_comp:.1f}× compression · Coltraro 90° Fold -23.9% vs C⁰ · Lab Video IoU 0.855",
            "All 27/27 Automated Warp CUDA + PyTorch + ipctk Regression Tests Passing",
        ],
        tag="SIGGRAPH ASIA 2027 · END OF SUPPLEMENTARY VIDEO",
    )

    segments: list[list[np.ndarray]] = [
        # 0:00 - 0:08 (8s) Opening Title
        [intro] * (8 * fps),
        # 0:08 - 0:29 (21s) Chapter 1: Brazier Kinking
        [ch1_card] * (4 * fps),
        _load_mp4_paced(r8 / "hero1_1080p_full.mp4", target_frames=11 * fps, hold_end_frames=24),
        _still_1080p(phase5_dir / "siga_m2_baselines_proof.png", "Table 1 & 2 · Analytical Brazier Convergence, 3D Tet FEM, DER & C-IPC Baselines", 6 * fps),
        # 0:29 - 0:59 (30s) Chapter 2: Unified IPC Contact (Knot + Cloth Drawstring Payload)
        [ch2_card] * (4 * fps),
        _load_mp4_paced(r8 / "hero2_1080p_full.mp4", target_frames=11 * fps, hold_end_frames=24),
        _load_mp4_paced(r8 / "hero5_1080p_full.mp4", target_frames=15 * fps, hold_end_frames=24),
        # 0:59 - 1:32 (33s) Chapter 3: Chemistry Lab 3-Olive Glass Barbs & Dual Braided Hoses
        [ch3_card] * (4 * fps),
        _load_mp4_paced(r8 / "hero4_1080p_full.mp4", target_frames=12 * fps, hold_end_frames=24),
        _load_mp4_paced(r8 / "hero6_1080p_full.mp4", target_frames=17 * fps, hold_end_frames=28),
        # 1:32 - 1:52 (20s) Chapter 4: Deformation-Gradient Anisotropic C1-3DGS
        _load_mp4_paced(r8 / "hero7_cycles_optix.mp4", target_frames=14 * fps, hold_end_frames=18, pingpong=True),
        _still_1080p(r8 / "hero7_4k_keyframe.png", "Chapter 4 · Native 4K Anisotropic C¹-3DGS Peak-Kink Ablation (+3.39 to +7.07 dB PSNR)", 6 * fps),
        # 1:52 - 2:24 (32s) Chapter 5: Real-World Validation Part A (PhysTwin ICCV 2025)
        [ch5_card] * (5 * fps),
        _load_mp4_paced(phase7_dir / "phystwin_real_rgb_overlay.mp4", target_frames=19 * fps, hold_end_frames=20),
        _still_1080p(phase7_dir / "siga_p7_phystwin_proof.png", "Table 3 Part A · PhysTwin (ICCV 2025) 4 Real Episodes: 24-38× DOF Compression & Official Chamfer Wins", 8 * fps),
        # 2:24 - 2:59 (35s) Chapter 6: Real-World Validation Part B & C (Coltraro IJRR 2025 + Real Distillation Video)
        _load_mp4_paced(p8_dir / "coltraro_90deg_fold_comparison.mp4", target_frames=21 * fps, hold_end_frames=20),
        _still_1080p(phase7_dir / "siga_p7_coltraro_proof.png", "Table 3 Part B · Coltraro (IJRR 2025) Curvature Crossover: -23.9% Error vs Full-Hessian Grinspun C⁰", 7 * fps),
        _still_1080p(phase4_dir / "demo5_real_video_bv17_sysid_zeroshot.png", "Table 3 Part C · Real Chemistry Distillation Video: Unseen Left Outlet Hose Zero-Shot (IoU 0.855, 4.23 mm)", 7 * fps),
        # 2:59 - 3:08 (9s) Outro Summary
        [outro] * (9 * fps),
    ]

    out_mp4 = p8_dir / "HermiteTwin_Uni_SIGA2027_3Min_Supplemental.mp4"
    xf = 8
    cmd = [
        str(FFMPEG_BIN), "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
        "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(out_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert proc.stdin is not None

    total_frames = 0
    storyboard_samples: list[tuple[str, np.ndarray]] = []
    # Pick 9 evenly spaced visual milestones for our 3x3 visual verification storyboard!
    sample_seg_ids = {2: "Ch1 Hero 1 Brazier", 5: "Ch2 Hero 2 Reef Knot", 6: "Ch2 Hero 5 Cloth+Brass",
                      8: "Ch3 Hero 4 Barb Lock", 9: "Ch3 Hero 6 Lab Bench", 10: "Ch4 Hero 7 3DGS Wipe",
                      13: "Ch5 PhysTwin RGB-D", 15: "Ch6 Coltraro 90° Fold", 17: "Ch6 Real Lab Video"}

    for s_idx, seg in enumerate(segments):
        if s_idx in sample_seg_ids:
            storyboard_samples.append((sample_seg_ids[s_idx], seg[int(0.68 * len(seg))].copy()))
        start_i = xf if s_idx > 0 else 0
        end_i = len(seg) - xf if s_idx < len(segments) - 1 else len(seg)
        for fi in range(start_i, end_i):
            proc.stdin.write(seg[fi].tobytes())
            total_frames += 1
        if s_idx < len(segments) - 1:
            nxt = segments[s_idx + 1]
            for k in range(xf):
                alpha = float(k + 1) / float(xf + 1)
                blend = cv2.addWeighted(seg[len(seg) - xf + k], 1.0 - alpha, nxt[k], alpha, 0.0)
                proc.stdin.write(blend.tobytes())
                total_frames += 1
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError(f"ffmpeg failed encoding {out_mp4}")

    # Build 3x3 storyboard verification sheet
    sb_w, sb_h = 640, 360
    sb = Image.new("RGB", (3 * sb_w, 3 * sb_h), (6, 10, 20))
    dr = ImageDraw.Draw(sb)
    f_lbl = _load_font(22)
    for idx, (lbl, arr) in enumerate(storyboard_samples[:9]):
        r, c = divmod(idx, 3)
        tile = Image.fromarray(cv2.resize(arr, (sb_w, sb_h), interpolation=cv2.INTER_AREA))
        sb.paste(tile, (c * sb_w, r * sb_h))
        dr.rectangle((c * sb_w + 8, r * sb_h + 8, c * sb_w + 275, r * sb_h + 42), fill=(8, 13, 24))
        dr.text((c * sb_w + 16, r * sb_h + 12), lbl, fill=(56, 189, 248), font=f_lbl)
    sb_png = p8_dir / "siga_p8_3min_storyboard_3x3.png"
    sb.save(str(sb_png))

    return {
        "supplemental_3min_mp4": str(out_mp4),
        "storyboard_png": str(sb_png),
        "resolution": "1920x1080 (Full HD @ 24 fps)",
        "total_frames": total_frames,
        "duration_s": round(total_frames / float(fps), 2),
        "size_mb": round(out_mp4.stat().st_size / (1024 * 1024), 2),
        "wall_time_s": round(time.perf_counter() - t0, 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scratch-root", type=Path, required=True)
    parser.add_argument("--render-heroes", action="store_true")
    parser.add_argument("--render-coltraro", action="store_true")
    parser.add_argument("--edit-3min", action="store_true")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()

    p4 = args.scratch_root / "siga_phase4"
    p5 = args.scratch_root / "siga_phase5"
    p6 = args.scratch_root / "siga_phase6"
    p7 = args.scratch_root / "siga_phase7"
    p8 = args.scratch_root / "siga_phase8"
    p8.mkdir(parents=True, exist_ok=True)
    sum_p = p8 / "siga_p8_supplemental_summary.json"
    summary: dict[str, Any] = json.loads(sum_p.read_text(encoding="utf-8")) if sum_p.is_file() else {}

    if args.all or args.render_heroes:
        summary["heroes"] = render_extended_hero_reels(p5, p6, p8)
    if args.all or args.render_coltraro:
        summary["coltraro_video"] = render_coltraro_high_curvature_video(p7, p8)
    if args.all or args.edit_3min:
        summary["supplemental_3min"] = edit_official_3min_supplemental_video(p4, p5, p6, p7, p8)

    sum_p.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
