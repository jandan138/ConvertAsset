"""Turnkey CLI for the Low-Cost (<$200) Desktop Multi-View + Digital Force-Gauge Real-to-Sim Capture Bench.

Usage modes:
  1. Generate printable A4 300-DPI ChArUco mat:
       python scripts/run_real_bench_pipeline.py --generate-board --out-dir ./bench_out
  2. Record live USB/RS232 digital push-pull force gauge:
       python scripts/run_real_bench_pipeline.py --record-force --port COM3 --duration 15 --out-csv ./force.csv
  3. Full multi-view calibration + 3D tube/ovalization triangulation + Joint Vision/Force SysID & Zero-Shot:
       python scripts/run_real_bench_pipeline.py --calib-dir ./calib --trial-dir ./trial --force-csv ./force.csv --out-dir ./results
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from convert_asset.hermitetwin_uni.real_capture_bench import (
    CharucoBoardSpec,
    calibrate_multiview_charuco,
    generate_printable_charuco_mat,
    load_force_csv,
    record_force_gauge_serial,
    run_joint_vision_force_sysid_and_zeroshot,
    save_rig_calibration,
    triangulate_multiview_tube_and_ovalization,
)
from convert_asset.hermitetwin_uni.state_and_basis import HermiteRodSpec


def _collect_cam_images(folder: Path) -> dict[str, list[Path]]:
    """Collect images grouped by camera subfolder (`cam0/*.png`) or filename prefix (`cam0_*.png`)."""
    out: dict[str, list[Path]] = {}
    subdirs = sorted([p for p in folder.iterdir() if p.is_dir()])
    if subdirs:
        for sd in subdirs:
            imgs = sorted(list(sd.glob("*.png")) + list(sd.glob("*.jpg")))
            if imgs:
                out[sd.name] = imgs
    else:
        for fp in sorted(list(folder.glob("*.png")) + list(folder.glob("*.jpg"))):
            cid = fp.stem.split("_")[0]
            out.setdefault(cid, []).append(fp)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="HermiteTwin-Uni Desktop Multi-View & Force-Gauge Real-to-Sim CLI")
    parser.add_argument("--generate-board", action="store_true", help="Generate printable A4 300-DPI ChArUco calibration mat")
    parser.add_argument("--record-force", action="store_true", help="Record live USB/RS232 digital force gauge to CSV")
    parser.add_argument("--port", type=str, default="COM3")
    parser.add_argument("--baudrate", type=int, default=9600)
    parser.add_argument("--duration", type=float, default=15.0)
    parser.add_argument("--out-csv", type=Path, default=Path("force_recording.csv"))
    parser.add_argument("--calib-dir", type=Path, default=None, help="Directory with per-camera ChArUco calibration images")
    parser.add_argument("--trial-dir", type=Path, default=None, help="Directory with synchronized per-camera trial images")
    parser.add_argument("--force-csv", type=Path, default=None, help="Training 3-olive barb pull-off force CSV")
    parser.add_argument("--zeroshot-force-csv", type=Path, default=None, help="Held-out unseen-wall pull-off force CSV")
    parser.add_argument("--rod-length-m", type=float, default=0.18)
    parser.add_argument("--r-in-mm", type=float, default=3.0)
    parser.add_argument("--r-out-mm", type=float, default=4.2)
    parser.add_argument("--tip-load-n", type=float, default=-0.12)
    parser.add_argument("--out-dir", type=Path, default=Path("real_bench_results"))
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    if args.generate_board:
        paths = generate_printable_charuco_mat(args.out_dir, CharucoBoardSpec())
        print(json.dumps({k: str(v) for k, v in paths.items()}, indent=2))
        return 0

    if args.record_force:
        samples = record_force_gauge_serial(args.port, args.out_csv, duration_s=args.duration, baudrate=args.baudrate)
        print(f"Recorded {len(samples)} force samples to {args.out_csv}")
        return 0

    if not (args.calib_dir and args.trial_dir and args.force_csv):
        parser.error("Provide either --generate-board, --record-force, or all of --calib-dir, --trial-dir, --force-csv")

    calib_imgs = _collect_cam_images(args.calib_dir)
    rig = calibrate_multiview_charuco(calib_imgs, CharucoBoardSpec())
    rig_path = save_rig_calibration(rig, args.out_dir / "calibration_rig.json")

    trial_files = _collect_cam_images(args.trial_dir)
    trial_bgr = {cid: cv2.imread(str(fps[0]), cv2.IMREAD_COLOR) for cid, fps in trial_files.items()}
    meas = triangulate_multiview_tube_and_ovalization(rig, trial_bgr, n_samples=28)

    f_train = load_force_csv(args.force_csv)
    zs_peak = load_force_csv(args.zeroshot_force_csv).peak_force_n if args.zeroshot_force_csv else None

    rod_spec = HermiteRodSpec(
        length_m=args.rod_length_m,
        n_elems=10,
        r_in_m=args.r_in_mm * 1e-3,
        r_out_m=args.r_out_mm * 1e-3,
        youngs_modulus_pa=2.0e6,
        poissons_ratio=0.45,
        brazier_model="kink_exact",
    )
    res = run_joint_vision_force_sysid_and_zeroshot(
        rig,
        meas,
        f_train,
        rod_base_spec=rod_spec,
        anchor_xyz=meas.centerline_3d_m[0],
        train_tip_load_z_n=args.tip_load_n,
        zeroshot_measured_force_n=zs_peak,
    )
    out_summary = {
        "rig_json": str(rig_path),
        "rig_mean_reproj_rmse_px": res.rig_reproj_rmse_px,
        "e_identified_mpa": res.e_identified_mpa,
        "mu_identified": res.mu_identified,
        "train_multiview_iou_init": res.train_multiview_iou_init,
        "train_multiview_iou_opt": res.train_multiview_iou_opt,
        "train_centerline_rmse_mm": res.train_centerline_rmse_mm,
        "train_peak_oval_meas_pct": res.train_peak_oval_meas_pct,
        "train_peak_oval_sim_pct": res.train_peak_oval_sim_pct,
        "train_force_peak_meas_n": res.train_force_peak_meas_n,
        "train_force_peak_sim_n": res.train_force_peak_sim_n,
        "zeroshot_force_err_pct": res.zeroshot_force_err_pct,
        "wall_time_s": res.wall_time_s,
    }
    (args.out_dir / "real2sim_sysid_report.json").write_text(json.dumps(out_summary, indent=2), encoding="utf-8")
    print(json.dumps(out_summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

