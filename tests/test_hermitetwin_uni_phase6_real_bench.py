"""Phase 6B GPU & Hardware-in-the-Loop Tests for the Low-Cost Desktop Multi-View + Force-Gauge Real-to-Sim Bench."""

from __future__ import annotations

from pathlib import Path
import cv2
import numpy as np
import pytest

from convert_asset.hermitetwin_uni.real_capture_bench import (
    CharucoBoardSpec,
    ForceGaugeSample,
    align_force_to_video_contact,
    calibrate_multiview_charuco,
    detect_flash_sync_frames,
    generate_printable_charuco_mat,
    load_force_csv,
    parse_force_ascii_line,
    save_force_csv,
    save_rig_calibration,
    load_rig_calibration,
)


def test_charuco_board_gen_and_synthetic_multiview_calibration_subpixel(tmp_path: Path) -> None:
    """Printable A4 300-DPI ChArUco mat generates cleanly & calibrates 2 cameras to <0.5 px RMSE."""
    spec = CharucoBoardSpec(squares_x=8, squares_y=6, square_length_m=0.032, marker_length_m=0.024)
    paths = generate_printable_charuco_mat(tmp_path, spec)
    assert paths["a4_png"].is_file() and paths["a4_pdf"].is_file() and paths["board_texture_png"].is_file()

    # Project the generated ChArUco board texture onto 2 synthetic perspective cameras via exact homography!
    tex = cv2.imread(str(paths["board_texture_png"]), cv2.IMREAD_COLOR)
    th, tw = tex.shape[:2]
    bw, bh = spec.board_width_m, spec.board_height_m
    src_px = np.array([[0, 0], [tw - 1, 0], [tw - 1, th - 1], [0, th - 1]], dtype=np.float32)
    world_corners = np.array(
        [[-0.5 * bw, 0.5 * bh, 0.0], [0.5 * bw, 0.5 * bh, 0.0], [0.5 * bw, -0.5 * bh, 0.0], [-0.5 * bw, -0.5 * bh, 0.0]],
        dtype=np.float64,
    )

    W, H = 960, 540
    K_gt = np.array([[920.0, 0.0, 480.0], [0.0, 920.0, 270.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    cam_imgs = {}
    true_eyes = {
        "cam0": np.array([0.0, -0.42, 0.28]),
        "cam1": np.array([0.28, -0.34, 0.30]),
    }
    for cid, eye in true_eyes.items():
        tgt = np.array([0.0, 0.0, 0.0])
        fwd = (tgt - eye) / np.linalg.norm(tgt - eye)
        right = np.cross(fwd, np.array([0.0, 0.0, 1.0]))
        right /= np.linalg.norm(right)
        cam_y = -np.cross(right, fwd)
        R_wc = np.vstack([right, cam_y, fwd])
        t_wc = -R_wc @ eye
        rvec, _ = cv2.Rodrigues(R_wc)
        proj, _ = cv2.projectPoints(world_corners, rvec, t_wc, K_gt, np.zeros(5))
        H_mat = cv2.getPerspectiveTransform(src_px, proj.reshape(4, 2).astype(np.float32))
        warped = cv2.warpPerspective(tex, H_mat, (W, H), borderValue=(22, 26, 34))
        cam_imgs[cid] = [warped]

    rig = calibrate_multiview_charuco(cam_imgs, spec)
    assert rig.mean_reproj_rmse_px < 0.50, f"Calibration RMSE too high: {rig.mean_reproj_rmse_px}"
    for cid, eye in true_eyes.items():
        pos_err_mm = float(np.linalg.norm(rig.cameras[cid].camera_center_world - eye)) * 1000.0
        assert pos_err_mm < 8.0, f"Camera {cid} pose error {pos_err_mm:.2f} mm > 8 mm"

    rig_json = save_rig_calibration(rig, tmp_path / "rig.json")
    rig_reloaded = load_rig_calibration(rig_json)
    assert set(rig_reloaded.cameras.keys()) == {"cam0", "cam1"}


def test_force_gauge_parser_csv_tare_and_flash_sync(tmp_path: Path) -> None:
    """Force gauge ASCII parser (N/kgf/lbf), zero-tare denoising, and flash temporal sync work accurately."""
    assert abs(parse_force_ascii_line("+12.45 N") - 12.45) < 1e-6
    assert abs(parse_force_ascii_line("  1.00 kgf ") - 9.80665) < 1e-4
    assert abs(parse_force_ascii_line("-2.00 lbf") - (-8.8964432)) < 1e-4
    assert parse_force_ascii_line("ERR") is None

    rng = np.random.default_rng(7)
    ts = np.linspace(0.0, 2.0, 100)
    f_true = np.where(ts < 0.40, 0.0, 2.8 * np.sin(np.pi * np.clip((ts - 0.40) / 1.4, 0.0, 1.0)))
    f_noisy = f_true + 0.15 + rng.normal(0.0, 0.015, size=len(ts))  # +0.15N tare drift + noise
    csv_p = save_force_csv([ForceGaugeSample(float(t), float(f), float(max(0, t - 0.4) * 20)) for t, f in zip(ts, f_noisy)], tmp_path / "f.csv")
    series = load_force_csv(csv_p, tare_window_s=0.35, savgol_window=9, contact_threshold_n=0.10)
    assert abs(series.tare_offset_n - 0.15) < 0.03
    assert abs(series.peak_force_n - 2.8) < 0.12
    assert 0.35 <= series.contact_start_s <= 0.50

    aligned = align_force_to_video_contact(series, video_contact_time_s=1.0, query_video_times_s=np.array([0.8, 1.7]))
    assert abs(aligned[0]) < 0.10 and aligned[1] > 2.4

    # Flash temporal sync test (+2 frames @ 30fps = +0.06667 s)
    s0 = [np.full((16, 16, 3), 20, dtype=np.uint8) for _ in range(10)]
    s1 = [np.full((16, 16, 3), 20, dtype=np.uint8) for _ in range(10)]
    s0[3][:] = 240
    s1[5][:] = 240
    offs = detect_flash_sync_frames({"cam0": s0, "cam1": s1}, fps=30.0)
    assert abs(offs["cam0"] - 0.0) < 1e-6
    assert abs(offs["cam1"] - (2.0 / 30.0)) < 1e-4

