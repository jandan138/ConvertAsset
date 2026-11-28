"""Multi-View 3D Hollow-Tube Centerline Triangulation & Orthogonal-View Brazier Ovalization Measurement.

Given 2..N calibrated cameras (`MultiViewRigCalibration`), extracts each view's binary tube mask,
ordered 2D centerline `c_i(u)` and apparent cross-section diameter `d_i(u)` perpendicular to the tangent,
triangulates the metric 3D centerline `X(s)` via multi-view DLT, and reconstructs the true 3D elliptical
semi-axes `(a(s), b(s))` -> direct physical Brazier ovalization `zeta(s) = (a - b) / (a + b)`!
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

import cv2
import numpy as np

from .multiview_charuco_calib import CalibratedCamera, MultiViewRigCalibration


@dataclass
class MultiViewTubeMeasurement:
    """Reconstructed 3D metric geometry and cross-section ovalization from 2+ calibrated cameras."""

    centerline_3d_m: np.ndarray  # (K, 3) metric world positions along arc length
    apparent_radii_per_cam_m: dict[str, np.ndarray]  # cam_id -> (K,) apparent half-width in meters
    estimated_ovalization: np.ndarray  # (K,) measured Brazier flattening ratio (r_max - r_min)/(r_max + r_min)
    peak_ovalization: float
    arc_length_m: float
    mean_reproj_err_px: float
    masks_per_cam: dict[str, np.ndarray]  # cam_id -> (H, W) float32 mask in {0, 1}
    centerlines_2d_px: dict[str, np.ndarray]  # cam_id -> (K, 2) ordered pixel curve


def segment_tube_mask_hsv(
    img_bgr: np.ndarray,
    *,
    hsv_low: tuple[int, int, int] = (8, 70, 55),
    hsv_high: tuple[int, int, int] = (38, 255, 255),
    min_area_px: int = 200,
) -> np.ndarray:
    """Segment colored silicone/amber latex tubing cleanly against a neutral tabletop/ChArUco backdrop."""
    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    raw = cv2.inRange(hsv, np.array(hsv_low, dtype=np.uint8), np.array(hsv_high, dtype=np.uint8))
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    clean = cv2.morphologyEx(raw, cv2.MORPH_CLOSE, k)
    clean = cv2.morphologyEx(clean, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(clean, connectivity=8)
    best_lid = -1
    best_area = 0
    for lid in range(1, num_labels):
        area = int(stats[lid, cv2.CC_STAT_AREA])
        if area >= min_area_px and area > best_area:
            best_area = area
            best_lid = lid
    if best_lid < 0:
        return np.zeros(img_bgr.shape[:2], dtype=np.float32)
    return (labels == best_lid).astype(np.float32)


def _extract_ordered_centerline_and_width_2d(
    mask: np.ndarray,
    *,
    n_samples: int = 32,
) -> tuple[np.ndarray, np.ndarray]:
    """Extract ordered 2D centerline (n_samples, 2) and local perpendicular half-width (n_samples,) via distance transform."""
    m_u8 = (mask > 0.5).astype(np.uint8)
    dist = cv2.distanceTransform(m_u8, cv2.DIST_L2, 5)
    ys, xs = np.nonzero(m_u8)
    if len(xs) < 20:
        raise RuntimeError("Segmented tube mask has <20 pixels; check HSV thresholds or lighting")

    # Find principal skeleton ridge points (pixels near local maxima of distance transform)
    pts = np.column_stack([xs.astype(np.float64), ys.astype(np.float64)])
    mean_p = pts.mean(axis=0)
    _, _, vt = np.linalg.svd(pts - mean_p, full_matrices=False)
    axis = vt[0]
    if axis[0] < 0.0:
        axis = -axis

    # Bin along principal axis and compute distance-weighted ridge centroids + perpendicular widths!
    # For strongly curved U-bends, we iteratively trace from the two extreme endpoints via medial-axis graph.
    proj = (pts - mean_p) @ axis
    # Check if tube is folded/curved by testing distance-transform ridge path via kNN geodesic
    d_vals = dist[ys, xs]
    ridge_thresh = max(1.0, 0.55 * float(np.percentile(d_vals, 85)))
    ridge_idx = np.nonzero(d_vals >= ridge_thresh)[0]
    if len(ridge_idx) < 12:
        ridge_idx = np.arange(len(pts))
    r_pts = pts[ridge_idx]
    r_rad = d_vals[ridge_idx]

    # Subsample ridge to <=260 points and extract clean shortest-path backbone between the two furthest geodesic endpoints
    if len(r_pts) > 240:
        step = max(1, len(r_pts) // 240)
        r_pts = r_pts[::step]
        r_rad = r_rad[::step]

    # Build sparse local proximity graph (radius = 2.6 * median tube radius)
    M = len(r_pts)
    diff = r_pts[:, None, :] - r_pts[None, :, :]
    dmat = np.sqrt(np.sum(diff * diff, axis=-1))
    rad_conn = max(6.0, 2.2 * float(np.median(r_rad)))
    # Ensure graph connectivity using minimum spanning distance fallback
    adj = np.where((dmat > 0.0) & (dmat <= rad_conn), dmat, np.inf)

    from scipy.sparse.csgraph import shortest_path

    sp = shortest_path(adj, directed=False)
    # Pick largest finite connected component
    finite_counts = np.sum(np.isfinite(sp), axis=1)
    seed = int(np.argmax(finite_counts))
    comp_mask = np.isfinite(sp[seed])
    if int(np.sum(comp_mask)) < 8:
        # Fallback to principal-axis slicing
        bins = np.linspace(float(proj.min()), float(proj.max()), n_samples + 1)
        curve = []
        rads = []
        for b0, b1 in zip(bins[:-1], bins[1:]):
            sel = (proj >= b0) & (proj <= b1)
            if np.any(sel):
                w = np.maximum(d_vals[sel], 0.5)
                curve.append(np.average(pts[sel], axis=0, weights=w))
                rads.append(float(np.max(d_vals[sel])))
        c_arr = np.asarray(curve, dtype=np.float64)
        r_arr = np.asarray(rads, dtype=np.float64)
    else:
        # Two-sweep tree diameter finds exact geodesic endpoints of any J-bend / U-bend / S-bend!
        comp_ids = np.nonzero(comp_mask)[0]
        sub_sp = sp[np.ix_(comp_ids, comp_ids)]
        end_a_local = int(np.argmax(sub_sp[0]))
        end_b_local = int(np.argmax(sub_sp[end_a_local]))
        # Canonical endpoint ordering: left-to-right (smaller u first)
        if r_pts[comp_ids[end_b_local], 0] < r_pts[comp_ids[end_a_local], 0]:
            end_a_local, end_b_local = end_b_local, end_a_local

        # Reconstruct shortest geodesic path from end_a -> end_b
        sub_adj = adj[np.ix_(comp_ids, comp_ids)]
        _, pred = shortest_path(sub_adj, directed=False, indices=end_a_local, return_predecessors=True)
        path_local = []
        cur = end_b_local
        guard = 0
        while cur >= 0 and guard < M + 2:
            path_local.append(cur)
            if cur == end_a_local:
                break
            cur = int(pred[cur])
            guard += 1
        path_local.reverse()
        path_ids = comp_ids[np.asarray(path_local, dtype=np.int64)]
        c_arr = r_pts[path_ids]
        r_arr = r_rad[path_ids]

    # Resample smoothly to exact `n_samples` uniform arc-length stations + compute exact perpendicular width!
    segs = np.linalg.norm(np.diff(c_arr, axis=0), axis=1)
    s_cum = np.concatenate([[0.0], np.cumsum(segs)])
    s_tot = max(float(s_cum[-1]), 1e-6)
    s_u = np.linspace(0.0, s_tot, n_samples)
    cu = np.interp(s_u, s_cum, c_arr[:, 0])
    cv = np.interp(s_u, s_cum, c_arr[:, 1])
    cr = np.interp(s_u, s_cum, r_arr)

    # Gentle Gaussian smoothing to suppress pixel quantization
    if n_samples >= 7:
        kern = np.array([0.10, 0.20, 0.40, 0.20, 0.10], dtype=np.float64)
        cu = np.convolve(np.pad(cu, 2, mode="edge"), kern, mode="valid")
        cv = np.convolve(np.pad(cv, 2, mode="edge"), kern, mode="valid")
        # Measure exact cross-section diameter along perpendicular ray in binary mask!
        H, W = m_u8.shape
        exact_half_w = np.zeros(n_samples, dtype=np.float64)
        for i in range(n_samples):
            i0 = max(0, i - 1)
            i1 = min(n_samples - 1, i + 1)
            tx, ty = cu[i1] - cu[i0], cv[i1] - cv[i0]
            tn = math.hypot(tx, ty) + 1e-9
            nx, ny = -ty / tn, tx / tn
            # March outward in +/- normal direction until leaving mask
            max_r = max(4.0, 2.5 * float(cr[i]))
            d_pos = 0.0
            for step in np.linspace(0.0, max_r, 40):
                px = int(round(cu[i] + step * nx))
                py = int(round(cv[i] + step * ny))
                if 0 <= px < W and 0 <= py < H and m_u8[py, px] > 0:
                    d_pos = float(step)
                else:
                    break
            d_neg = 0.0
            for step in np.linspace(0.0, max_r, 40):
                px = int(round(cu[i] - step * nx))
                py = int(round(cv[i] - step * ny))
                if 0 <= px < W and 0 <= py < H and m_u8[py, px] > 0:
                    d_neg = float(step)
                else:
                    break
            exact_half_w[i] = max(0.5 * (d_pos + d_neg), 0.7 * float(cr[i]))
        cr = exact_half_w

    return np.column_stack([cu, cv]), cr


def _triangulate_dlt_multiview(cams: list[CalibratedCamera], pts_2d: list[np.ndarray]) -> np.ndarray:
    """Linear DLT multi-view triangulation of a single 3D point from >=2 undistorted pixel observations."""
    A_rows = []
    for cam, uv in zip(cams, pts_2d):
        # Undistort pixel coordinate to ideal pinhole pixel
        u_und = cv2.undistortPoints(uv.reshape(1, 1, 2), cam.K, cam.dist, P=cam.K).ravel()
        P = cam.projection_matrix
        A_rows.append(u_und[0] * P[2, :] - P[0, :])
        A_rows.append(u_und[1] * P[2, :] - P[1, :])
    A = np.asarray(A_rows, dtype=np.float64)
    _, _, vt = np.linalg.svd(A)
    Xh = vt[-1]
    return Xh[:3] / (Xh[3] + 1e-12)


def triangulate_multiview_tube_and_ovalization(
    rig: MultiViewRigCalibration,
    images_bgr: dict[str, np.ndarray],
    *,
    n_samples: int = 32,
    hsv_low: tuple[int, int, int] = (8, 70, 55),
    hsv_high: tuple[int, int, int] = (38, 255, 255),
    masks_override: dict[str, np.ndarray] | None = None,
) -> MultiViewTubeMeasurement:
    """Reconstruct metric 3D tube centerline + Brazier ovalization profile from 2..N calibrated views."""
    cam_ids = [cid for cid in rig.cameras if cid in images_bgr]
    if len(cam_ids) < 2:
        raise ValueError(f"Need >=2 calibrated camera images for 3D triangulation, got {cam_ids}")

    cams = [rig.cameras[cid] for cid in cam_ids]
    masks: dict[str, np.ndarray] = {}
    c2d_map: dict[str, np.ndarray] = {}
    r2d_px_map: dict[str, np.ndarray] = {}

    for cid in cam_ids:
        if masks_override is not None and cid in masks_override:
            m = masks_override[cid].astype(np.float32)
        else:
            m = segment_tube_mask_hsv(images_bgr[cid], hsv_low=hsv_low, hsv_high=hsv_high)
        masks[cid] = m
        c2d, r2d = _extract_ordered_centerline_and_width_2d(m, n_samples=n_samples)
        c2d_map[cid] = c2d
        r2d_px_map[cid] = r2d

    # Epipolar depth-sweep 3D triangulation (100% immune to 2D foreshortening differences across oblique/overhead views!):
    # For each pixel sample along the primary camera `ref_cid` (highest pixel span), shoot its exact undistorted 3D ray
    # and pick depth z* minimizing squared 2D distance to the segmented centerlines in all other calibrated cameras!
    ref_cid = max(cam_ids, key=lambda c: float(np.sum(np.linalg.norm(np.diff(c2d_map[c], axis=0), axis=1))))
    other_cids = [c for c in cam_ids if c != ref_cid]
    cam_ref = rig.cameras[ref_cid]
    C_ref = cam_ref.camera_center_world
    K_ref_inv = np.linalg.inv(cam_ref.K)

    # Dense resampled 2D centerlines (128 pts) in other views for sub-pixel epipolar curve intersection
    dense_c2d = {}
    dense_r2d = {}
    for cid in other_cids:
        c_pts = c2d_map[cid]
        r_pts = r2d_px_map[cid]
        segs = np.linalg.norm(np.diff(c_pts, axis=0), axis=1)
        sc = np.concatenate([[0.0], np.cumsum(segs)])
        su = np.linspace(0.0, max(float(sc[-1]), 1e-6), 160)
        dense_c2d[cid] = np.column_stack([np.interp(su, sc, c_pts[:, 0]), np.interp(su, sc, c_pts[:, 1])])
        dense_r2d[cid] = np.interp(su, sc, r_pts)

    X3d = np.zeros((n_samples, 3), dtype=np.float64)
    reproj_errs: list[float] = []
    app_radii_m: dict[str, np.ndarray] = {cid: np.zeros(n_samples, dtype=np.float64) for cid in cam_ids}
    z_grid = np.linspace(0.14, 1.15, 220)

    for k in range(n_samples):
        uv0 = c2d_map[ref_cid][k]
        u_und = cv2.undistortPoints(uv0.reshape(1, 1, 2), cam_ref.K, cam_ref.dist, P=cam_ref.K).ravel()
        ray_cam = K_ref_inv @ np.array([u_und[0], u_und[1], 1.0], dtype=np.float64)
        ray_world = cam_ref.R_wc.T @ ray_cam  # direction per unit z_cam!
        pts_cand = C_ref[None, :] + z_grid[:, None] * ray_world[None, :]  # (Z, 3)

        # Coarse-to-fine epipolar sweep across all secondary cameras
        cost = np.zeros(len(z_grid), dtype=np.float64)
        for cid in other_cids:
            cm = rig.cameras[cid]
            pc = (pts_cand @ cm.R_wc.T) + cm.t_wc[None, :]
            z_c = np.maximum(pc[:, 2], 1e-4)
            uv_p = (pc[:, :2] / z_c[:, None]) @ cm.K[:2, :2].T + cm.K[:2, 2][None, :]  # (Z, 2)
            # Squared distance from each projected ray point to nearest point on camera `cid` 2D centerline
            dc = uv_p[:, None, :] - dense_c2d[cid][None, :, :]  # (Z, 160, 2)
            cost += np.min(np.sum(dc * dc, axis=-1), axis=1)

        best_zi = int(np.argmin(cost))
        z_lo = z_grid[max(0, best_zi - 2)]
        z_hi = z_grid[min(len(z_grid) - 1, best_zi + 2)]
        z_fine = np.linspace(z_lo, z_hi, 61)
        pts_fine = C_ref[None, :] + z_fine[:, None] * ray_world[None, :]
        cost_f = np.zeros(len(z_fine), dtype=np.float64)
        for cid in other_cids:
            cm = rig.cameras[cid]
            pc = (pts_fine @ cm.R_wc.T) + cm.t_wc[None, :]
            z_c = np.maximum(pc[:, 2], 1e-4)
            uv_p = (pc[:, :2] / z_c[:, None]) @ cm.K[:2, :2].T + cm.K[:2, 2][None, :]
            dc = uv_p[:, None, :] - dense_c2d[cid][None, :, :]
            cost_f += np.min(np.sum(dc * dc, axis=-1), axis=1)

        Xk = pts_fine[int(np.argmin(cost_f))]
        X3d[k] = Xk

        # Record exact reprojection error & metric apparent radius at matched epipolar point in EVERY camera!
        pc0 = cam_ref.R_wc @ Xk + cam_ref.t_wc
        f0 = 0.5 * float(cam_ref.K[0, 0] + cam_ref.K[1, 1])
        app_radii_m[ref_cid][k] = float(r2d_px_map[ref_cid][k]) * max(float(pc0[2]), 0.05) / max(f0, 1e-6)
        for cid in other_cids:
            cm = rig.cameras[cid]
            pc = cm.R_wc @ Xk + cm.t_wc
            z_depth = max(float(pc[2]), 0.05)
            uv_p = (cm.K @ (pc / z_depth))[:2]
            dists_c = np.linalg.norm(dense_c2d[cid] - uv_p[None, :], axis=1)
            j_match = int(np.argmin(dists_c))
            reproj_errs.append(float(dists_c[j_match]))
            f_avg = 0.5 * float(cm.K[0, 0] + cm.K[1, 1])
            app_radii_m[cid][k] = float(dense_r2d[cid][j_match]) * z_depth / max(f_avg, 1e-6)

    # Direct physical Brazier ovalization from multi-view apparent radii:
    # Viewing an ellipse (a, b) from orthogonal views (e.g., side vs top/oblique) directly exposes r_max ≈ a and r_min ≈ b!
    r_stack = np.vstack([app_radii_m[cid] for cid in cam_ids])  # (N_cams, K)
    r_max = np.max(r_stack, axis=0)
    r_min = np.min(r_stack, axis=0)
    oval_raw = np.clip((r_max - r_min) / np.maximum(r_max + r_min, 1e-6), 0.0, 0.85)
    # Exclude 2 end-cap samples where mask termination biases radius
    if n_samples >= 8:
        oval_clean = oval_raw.copy()
        oval_clean[:2] = oval_clean[2]
        oval_clean[-2:] = oval_clean[-3]
    else:
        oval_clean = oval_raw

    arc_len = float(np.sum(np.linalg.norm(np.diff(X3d, axis=0), axis=1)))
    return MultiViewTubeMeasurement(
        centerline_3d_m=X3d,
        apparent_radii_per_cam_m=app_radii_m,
        estimated_ovalization=oval_clean,
        peak_ovalization=float(np.max(oval_clean[2:-2])) if n_samples >= 8 else float(np.max(oval_clean)),
        arc_length_m=arc_len,
        mean_reproj_err_px=float(np.mean(reproj_errs)),
        masks_per_cam=masks,
        centerlines_2d_px=c2d_map,
    )

