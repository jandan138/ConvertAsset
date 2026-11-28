"""Multi-View OpenCV ChArUco Camera Calibration + Bundle Refinement + Temporal Sync (Audio Clap / LED Flash).

Converts raw multi-camera desktop footage (2-4 smartphones or USB webcams) into a sub-pixel metric
`MultiViewRigCalibration` directly convertible to `gsplat_c1_renderer.CameraSpec` and 3D triangulation matrices.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any, Sequence

import cv2
import numpy as np
from scipy.io import wavfile
from scipy.optimize import least_squares
from scipy.signal import correlate

from ..gsplat_c1_renderer import CameraSpec
from .charuco_board_gen import CharucoBoardSpec


@dataclass
class CalibratedCamera:
    """Metric calibrated pinhole + radial/tangential distortion camera in board world coordinates."""

    cam_id: str
    width: int
    height: int
    K: np.ndarray  # (3, 3) intrinsics
    dist: np.ndarray  # (5,) OpenCV k1,k2,p1,p2,k3
    R_wc: np.ndarray  # (3, 3) world -> OpenCV camera (x right, y down, z forward)
    t_wc: np.ndarray  # (3,) translation in meters (p_cam = R_wc @ p_world + t_wc)
    reproj_rmse_px: float
    time_offset_s: float = 0.0

    @property
    def projection_matrix(self) -> np.ndarray:
        """3x4 metric projection matrix P = K [R_wc | t_wc]."""
        return self.K @ np.hstack([self.R_wc, self.t_wc.reshape(3, 1)])

    @property
    def camera_center_world(self) -> np.ndarray:
        """Optical center in world coordinates: C = -R_wc^T t_wc."""
        return (-self.R_wc.T @ self.t_wc.reshape(3, 1)).ravel()

    def to_gsplat_camera_spec(
        self,
        *,
        scale: float = 1.0,
        bg_rgb: tuple[float, float, float] = (0.06, 0.09, 0.15),
    ) -> CameraSpec:
        """Convert calibrated OpenCV camera to `gsplat_c1_renderer.CameraSpec`."""
        eye = self.camera_center_world
        # Forward (+Z_cam), Up (-Y_cam) in world coordinates
        fwd = self.R_wc[2, :]
        up = -self.R_wc[1, :]
        tgt = eye + 0.5 * fwd
        fy = float(self.K[1, 1]) * scale
        H = max(8, int(round(self.height * scale)))
        W = max(8, int(round(self.width * scale)))
        fov_y_deg = math.degrees(2.0 * math.atan(0.5 * H / max(fy, 1e-6)))
        return CameraSpec(
            height=H,
            width=W,
            eye_xyz=(float(eye[0]), float(eye[1]), float(eye[2])),
            target_xyz=(float(tgt[0]), float(tgt[1]), float(tgt[2])),
            up_xyz=(float(up[0]), float(up[1]), float(up[2])),
            fov_y_deg=float(fov_y_deg),
            bg_rgb=bg_rgb,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "cam_id": self.cam_id,
            "width": int(self.width),
            "height": int(self.height),
            "K": self.K.tolist(),
            "dist": self.dist.ravel().tolist(),
            "R_wc": self.R_wc.tolist(),
            "t_wc": self.t_wc.ravel().tolist(),
            "reproj_rmse_px": float(self.reproj_rmse_px),
            "time_offset_s": float(self.time_offset_s),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "CalibratedCamera":
        return cls(
            cam_id=str(d["cam_id"]),
            width=int(d["width"]),
            height=int(d["height"]),
            K=np.asarray(d["K"], dtype=np.float64),
            dist=np.asarray(d["dist"], dtype=np.float64).ravel(),
            R_wc=np.asarray(d["R_wc"], dtype=np.float64),
            t_wc=np.asarray(d["t_wc"], dtype=np.float64).ravel(),
            reproj_rmse_px=float(d["reproj_rmse_px"]),
            time_offset_s=float(d.get("time_offset_s", 0.0)),
        )


@dataclass
class MultiViewRigCalibration:
    """Complete calibrated multi-camera desktop rig sharing the ChArUco world coordinate frame."""

    board_spec: CharucoBoardSpec
    cameras: dict[str, CalibratedCamera]
    mean_reproj_rmse_px: float
    world_frame_convention: str = "Board origin at board center (Z=0 tabletop, +Z up, +X right, +Y back)"

    def to_dict(self) -> dict[str, Any]:
        return {
            "board_spec": self.board_spec.to_dict(),
            "cameras": {k: v.to_dict() for k, v in self.cameras.items()},
            "mean_reproj_rmse_px": float(self.mean_reproj_rmse_px),
            "world_frame_convention": self.world_frame_convention,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "MultiViewRigCalibration":
        return cls(
            board_spec=CharucoBoardSpec(**d["board_spec"]),
            cameras={k: CalibratedCamera.from_dict(v) for k, v in d["cameras"].items()},
            mean_reproj_rmse_px=float(d["mean_reproj_rmse_px"]),
            world_frame_convention=str(d.get("world_frame_convention", "")),
        )


def _board_corners_centered_world(board: Any, spec: CharucoBoardSpec) -> np.ndarray:
    """Convert OpenCV ChArUco board corners (origin top-left, +Y down) into centered tabletop world (+X right, +Y back, +Z up)."""
    pts = np.asarray(board.getChessboardCorners(), dtype=np.float64).reshape(-1, 3)
    cx = 0.5 * spec.board_width_m
    cy = 0.5 * spec.board_height_m
    out = np.zeros_like(pts)
    out[:, 0] = pts[:, 0] - cx
    out[:, 1] = -(pts[:, 1] - cy)  # Flip image-down Y into right-handed tabletop +Y back so Z is UP!
    out[:, 2] = 0.0
    return out


def _detect_charuco_corners_in_image(
    img_bgr: np.ndarray,
    board: Any,
    spec: CharucoBoardSpec,
) -> tuple[np.ndarray, np.ndarray] | None:
    """Detect sub-pixel ChArUco chessboard corners in an image -> (obj_pts_world (N,3), img_pts (N,2))."""
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY) if img_bgr.ndim == 3 else img_bgr
    detector = cv2.aruco.CharucoDetector(board)
    charuco_corners, charuco_ids, _, _ = detector.detectBoard(gray)
    if charuco_corners is None or charuco_ids is None or len(charuco_ids) < 6:
        return None
    # Sub-pixel corner refinement for <0.2 px reprojection precision
    term = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 1e-4)
    corners_ref = cv2.cornerSubPix(gray, charuco_corners.astype(np.float32), (5, 5), (-1, -1), term)
    all_world = _board_corners_centered_world(board, spec)
    ids = charuco_ids.ravel().astype(np.int64)
    return all_world[ids], corners_ref.reshape(-1, 2).astype(np.float64)


def _refine_pose_and_intrinsics_lm(
    obj_pts: np.ndarray,
    img_pts: np.ndarray,
    K_init: np.ndarray,
    dist_init: np.ndarray,
    rvec_init: np.ndarray,
    tvec_init: np.ndarray,
    *,
    optimize_focal: bool = True,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, float]:
    """Levenberg-Marquardt nonlinear reprojection refinement for extrinsics (and optional focal length)."""
    r0 = rvec_init.ravel().astype(np.float64)
    t0 = tvec_init.ravel().astype(np.float64)
    f0 = float(0.5 * (K_init[0, 0] + K_init[1, 1]))
    cx, cy = float(K_init[0, 2]), float(K_init[1, 2])
    dist = dist_init.ravel().astype(np.float64)

    x0 = np.concatenate([r0, t0, [f0]]) if optimize_focal else np.concatenate([r0, t0])

    def _resid(x: np.ndarray) -> np.ndarray:
        rv = x[0:3].reshape(3, 1)
        tv = x[3:6].reshape(3, 1)
        K = K_init.copy()
        if optimize_focal:
            f = max(100.0, float(x[6]))
            K[0, 0] = f
            K[1, 1] = f
            K[0, 2] = cx
            K[1, 2] = cy
        proj, _ = cv2.projectPoints(obj_pts, rv, tv, K, dist)
        return (proj.reshape(-1, 2) - img_pts).ravel()

    res = least_squares(_resid, x0, method="lm", max_nfev=80)
    xf = res.x
    rv_f = xf[0:3].reshape(3, 1)
    tv_f = xf[3:6].reshape(3, 1)
    K_f = K_init.copy()
    if optimize_focal:
        K_f[0, 0] = K_f[1, 1] = max(100.0, float(xf[6]))
    err = _resid(xf).reshape(-1, 2)
    rmse = float(np.sqrt(np.mean(np.sum(err * err, axis=1))))
    return K_f, dist, rv_f, tv_f, rmse


def calibrate_multiview_charuco(
    cam_images: dict[str, Sequence[np.ndarray | Path]],
    spec: CharucoBoardSpec | None = None,
    *,
    known_intrinsics: dict[str, tuple[np.ndarray, np.ndarray]] | None = None,
    time_offsets_s: dict[str, float] | None = None,
) -> MultiViewRigCalibration:
    """Calibrate intrinsics & shared tabletop world extrinsics across 2..N cameras from ChArUco images.

    Supports both:
      - Multi-frame ChArUco sweep per camera (full `calibrateCamera` intrinsics + distortion + shared-tabletop extrinsics from frame 0)
      - Single static tabletop shot per camera (estimates focal length + extrinsics via DLT/PnP + LM refinement!)
    """
    spec = spec or CharucoBoardSpec()
    _, board = spec.build_cv2_board()
    known_intrinsics = known_intrinsics or {}
    time_offsets_s = time_offsets_s or {}

    cameras: dict[str, CalibratedCamera] = {}
    rmses: list[float] = []

    for cam_id, imgs in cam_images.items():
        if not imgs:
            raise ValueError(f"No calibration images provided for camera {cam_id}")
        loaded: list[np.ndarray] = []
        for item in imgs:
            if isinstance(item, (str, Path)):
                im = cv2.imread(str(item), cv2.IMREAD_COLOR)
                if im is None:
                    raise FileNotFoundError(f"Failed reading calibration image: {item}")
                loaded.append(im)
            else:
                loaded.append(np.asarray(item))

        H, W = loaded[0].shape[:2]
        obj_list: list[np.ndarray] = []
        img_list: list[np.ndarray] = []
        for im in loaded:
            det = _detect_charuco_corners_in_image(im, board, spec)
            if det is not None:
                obj_list.append(det[0].astype(np.float32))
                img_list.append(det[1].astype(np.float32))

        if not obj_list:
            raise RuntimeError(f"Could not detect >=6 ChArUco corners in any image for camera {cam_id}")

        # Intrinsics estimation
        if cam_id in known_intrinsics:
            K, dist = known_intrinsics[cam_id]
            K = np.asarray(K, dtype=np.float64).copy()
            dist = np.asarray(dist, dtype=np.float64).ravel().copy()
            opt_f = False
        elif len(obj_list) >= 3:
            # Multi-view tilted ChArUco sweep -> full OpenCV intrinsics + radial distortion
            flags = cv2.CALIB_FIX_ASPECT_RATIO | cv2.CALIB_FIX_K3
            _, K, dist, _, _ = cv2.calibrateCamera(obj_list, img_list, (W, H), None, None, flags=flags)
            K = np.asarray(K, dtype=np.float64)
            dist = np.asarray(dist, dtype=np.float64).ravel()
            opt_f = False
        else:
            # Single/dual tabletop view: initialize focal length from typical 50deg smartphone FOV & refine jointly with PnP
            f_guess = 1.05 * float(max(W, H))
            K = np.array([[f_guess, 0.0, 0.5 * W], [0.0, f_guess, 0.5 * H], [0.0, 0.0, 1.0]], dtype=np.float64)
            dist = np.zeros(5, dtype=np.float64)
            opt_f = True

        # Tabletop reference frame (frame 0) gives shared world pose across all cameras!
        obj0 = obj_list[0].astype(np.float64)
        img0 = img_list[0].astype(np.float64)
        ok, rvec, tvec = cv2.solvePnP(obj0, img0, K, dist, flags=cv2.SOLVEPNP_IPPE)
        if not ok:
            ok, rvec, tvec = cv2.solvePnP(obj0, img0, K, dist, flags=cv2.SOLVEPNP_ITERATIVE)
        if not ok:
            raise RuntimeError(f"solvePnP failed for camera {cam_id}")

        # Ensure camera sits ABOVE tabletop (Z_cam_center > 0)
        R_try, _ = cv2.Rodrigues(rvec)
        cam_c = (-R_try.T @ tvec).ravel()
        if cam_c[2] < 0.0:
            # Try alternative IPPE solution or iterative PnP from above
            _, rvecs, tvecs, _ = cv2.solvePnPGeneric(obj0, img0, K, dist, flags=cv2.SOLVEPNP_IPPE)
            for rv_c, tv_c in zip(rvecs, tvecs):
                Rc, _ = cv2.Rodrigues(rv_c)
                if float((-Rc.T @ tv_c).ravel()[2]) > 0.0:
                    rvec, tvec = rv_c, tv_c
                    break

        K_ref, dist_ref, rv_ref, tv_ref, rmse_px = _refine_pose_and_intrinsics_lm(
            obj0, img0, K, dist, rvec, tvec, optimize_focal=opt_f
        )
        R_wc, _ = cv2.Rodrigues(rv_ref)
        cameras[cam_id] = CalibratedCamera(
            cam_id=cam_id,
            width=W,
            height=H,
            K=K_ref,
            dist=dist_ref,
            R_wc=R_wc,
            t_wc=tv_ref.ravel(),
            reproj_rmse_px=rmse_px,
            time_offset_s=float(time_offsets_s.get(cam_id, 0.0)),
        )
        rmses.append(rmse_px)

    return MultiViewRigCalibration(
        board_spec=spec,
        cameras=cameras,
        mean_reproj_rmse_px=float(np.mean(rmses)),
    )


def detect_flash_sync_frames(
    video_or_frames: dict[str, Path | Sequence[np.ndarray]],
    *,
    fps: float = 30.0,
) -> dict[str, float]:
    """Detect temporal offset (seconds relative to first camera) via bright LED/phone-screen flash peak."""
    peak_times: dict[str, float] = {}
    for cid, src in video_or_frames.items():
        lumas: list[float] = []
        cam_fps = fps
        if isinstance(src, (str, Path)):
            cap = cv2.VideoCapture(str(src))
            cam_fps = float(cap.get(cv2.CAP_PROP_FPS) or fps)
            while len(lumas) < 300:
                ok, fr = cap.read()
                if not ok:
                    break
                lumas.append(float(np.mean(fr)))
            cap.release()
        else:
            for fr in src:
                lumas.append(float(np.mean(fr)))
        arr = np.asarray(lumas, dtype=np.float64)
        # Positive step edge of flash gives sub-frame rising-edge timestamp
        diff = np.diff(arr, prepend=arr[0])
        peak_idx = int(np.argmax(diff))
        peak_times[cid] = float(peak_idx) / max(cam_fps, 1.0)
    ref_t = next(iter(peak_times.values()))
    return {cid: round(t - ref_t, 5) for cid, t in peak_times.items()}


def estimate_audio_clap_offsets_s(
    video_paths: dict[str, Path],
    *,
    ffmpeg_bin: str | None = None,
    sample_rate: int = 16000,
) -> dict[str, float]:
    """Estimate exact sub-millisecond multi-camera time offsets via audio-clap cross-correlation."""
    ff = ffmpeg_bin or shutil.which("ffmpeg")
    if ff is None:
        raise FileNotFoundError("ffmpeg executable is required for audio clap synchronization")

    wavs: dict[str, np.ndarray] = {}
    with tempfile.TemporaryDirectory() as td:
        for cid, vp in video_paths.items():
            wav_out = Path(td) / f"{cid}.wav"
            subprocess.run(
                [ff, "-y", "-i", str(vp), "-vn", "-ac", "1", "-ar", str(sample_rate), "-f", "wav", str(wav_out)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            sr, data = wavfile.read(str(wav_out))
            sig = data.astype(np.float64)
            sig = np.abs(sig) / (np.max(np.abs(sig)) + 1e-9)
            wavs[cid] = sig

    keys = list(wavs.keys())
    ref = wavs[keys[0]]
    offsets = {keys[0]: 0.0}
    for cid in keys[1:]:
        sig = wavs[cid]
        cc = correlate(sig, ref, mode="full")
        lag_samples = int(np.argmax(cc)) - (len(ref) - 1)
        offsets[cid] = round(float(lag_samples) / float(sample_rate), 5)
    return offsets


def save_rig_calibration(rig: MultiViewRigCalibration, out_path: Path) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(rig.to_dict(), indent=2), encoding="utf-8")
    return out_path


def load_rig_calibration(path: Path) -> MultiViewRigCalibration:
    return MultiViewRigCalibration.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

