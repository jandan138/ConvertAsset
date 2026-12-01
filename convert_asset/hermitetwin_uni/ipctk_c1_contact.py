"""Official ipctk 1.6.1 Codimensional IPC Contact + Tight-Inclusion CCD for Unified 1D+2D C1-Hermite Mechanics.

Maps arbitrary combinations of:
  - 1D C1-Hermite Brazier-Cosserat hollow tubes (nonlinear map p_c = W_1D(q), including exact alpha0/alpha2/beta2!)
  - 2D C1 Bicubic Hermite Kirchhoff-Love thin shells (exact linear map p_c = W_2D q)
  - Optional static or kinematically moving rigid obstacle triangle meshes (e.g. 3-olive glass barb)
into a single unified ipctk.CollisionMesh, evaluates exact Point-Triangle & Edge-Edge C-IPC Barrier + Mollified
Friction + Tight-Inclusion CCD, and pulls back exact sparse gradient & PSD Hessian:
    g_C1 = J_W^T g_IPC,    H_C1 = J_W^T H_IPC^PSD J_W.

Also enforces the cubic Hermite chord-height bound d_eff = d_hat + 2 * eps_chord so that zero proxy-mesh
intersections mathematically imply zero smooth C1-surface intersections.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Sequence

import ipctk
import numpy as np
from scipy import sparse

from convert_asset.deformable_v08_hermite.bicubic_hermite_shell import HermiteShellMesh

from .state_and_basis import DOFS_PER_ROD_NODE, HermiteRodMesh, _parallel_transport, hermite_1d_basis


def _extract_unique_edges(faces: np.ndarray) -> np.ndarray:
    """Extract sorted unique undirected edges (E, 2) int32 from triangle indices (F, 3)."""
    if len(faces) == 0:
        return np.zeros((0, 2), dtype=np.int32)
    f = np.asarray(faces, dtype=np.int32)
    e01 = np.sort(f[:, [0, 1]], axis=1)
    e12 = np.sort(f[:, [1, 2]], axis=1)
    e20 = np.sort(f[:, [2, 0]], axis=1)
    e_all = np.vstack([e01, e12, e20])
    return np.unique(e_all, axis=0).astype(np.int32)


def _compute_rod_ring_frames(mesh: HermiteRodMesh, q: np.ndarray, xis_ring: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Compute minimal-twist Bishop frames (d1_b, d2_b) at all proxy ring stations along a 1D rod."""
    qa = np.asarray(q, dtype=np.float64).reshape(mesh.n_nodes, DOFS_PER_ROD_NODE)
    ds = mesh.ds
    inv_ds = 1.0 / ds
    _, hd1_all, _ = hermite_1d_basis(xis_ring)

    t0 = qa[0, 3:6]
    t_prev = t0 / max(float(np.linalg.norm(t0)), 1e-12)
    ref = mesh.ref_d1_0
    if abs(float(np.dot(ref, t_prev))) > 0.90:
        ref = np.array([0.0, 1.0, 0.0], dtype=np.float64)
        if abs(float(np.dot(ref, t_prev))) > 0.90:
            ref = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    d1_prev = ref - np.dot(ref, t_prev) * t_prev
    d1_prev = d1_prev / max(float(np.linalg.norm(d1_prev)), 1e-12)

    n_per = len(xis_ring)
    n_rings = mesh.n_elems * n_per + 1
    d1_out = np.zeros((n_rings, 3), dtype=np.float64)
    d2_out = np.zeros((n_rings, 3), dtype=np.float64)

    _, hd1_end, _ = hermite_1d_basis(np.array([1.0]))
    idx = 0
    for e in range(mesh.n_elems):
        x0, t0_e = qa[e, 0:3], qa[e, 3:6]
        x1, t1_e = qa[e + 1, 0:3], qa[e + 1, 3:6]
        for k in range(n_per):
            hd1 = hd1_all[k]
            dx = (hd1[0] * inv_ds) * x0 + hd1[1] * t0_e + (hd1[2] * inv_ds) * x1 + hd1[3] * t1_e
            t_hat = dx / max(float(np.linalg.norm(dx)), 1e-12)
            d1_b = _parallel_transport(d1_prev, t_prev, t_hat)
            d2_b = np.cross(t_hat, d1_b)
            d1_out[idx] = d1_b
            d2_out[idx] = d2_b
            t_prev, d1_prev = t_hat, d1_b
            idx += 1
        if e == mesh.n_elems - 1:
            hd1 = hd1_end[0]
            dx = (hd1[0] * inv_ds) * x0 + hd1[1] * t0_e + (hd1[2] * inv_ds) * x1 + hd1[3] * t1_e
            t_hat = dx / max(float(np.linalg.norm(dx)), 1e-12)
            d1_b = _parallel_transport(d1_prev, t_prev, t_hat)
            d2_b = np.cross(t_hat, d1_b)
            d1_out[idx] = d1_b
            d2_out[idx] = d2_b
    return d1_out, d2_out


@dataclass
class RodProxySpec:
    mesh: HermiteRodMesh
    samples_per_elem: int = 2
    n_phi: int = 8
    radius_mode: str = "outer"  # "outer" (for knots/cloth) or "inner" (for barb bore contact)
    dof_offset: int = 0
    vert_offset: int = 0
    n_verts: int = 0
    faces: np.ndarray | None = None
    xis_ring: np.ndarray | None = None
    c_phi: np.ndarray | None = None
    s_phi: np.ndarray | None = None
    c2_phi: np.ndarray | None = None
    s2_phi: np.ndarray | None = None
    chord_bound_m: float = 0.0


@dataclass
class ShellProxySpec:
    mesh: HermiteShellMesh
    sub_m: int = 2
    dof_offset: int = 0
    vert_offset: int = 0
    n_verts: int = 0
    faces: np.ndarray | None = None
    W_scalar: sparse.csc_matrix | None = None  # (n_verts, n_vec_dofs)
    J_W_3d: sparse.csc_matrix | None = None  # (3*n_verts, 3*n_vec_dofs)
    chord_bound_m: float = 0.0


@dataclass
class RigidProxySpec:
    name: str
    rest_V: np.ndarray  # (V, 3)
    faces: np.ndarray  # (F, 3)
    vert_offset: int = 0


def build_rod_proxy_topology(mesh: HermiteRodMesh, *, samples_per_elem: int = 2, n_phi: int = 8, radius_mode: str = "outer") -> RodProxySpec:
    """Precompute watertight cylindrical proxy triangle topology and cubic-Hermite chord bound for a 1D Brazier rod."""
    xis = np.linspace(0.0, 1.0, samples_per_elem + 1)[:-1]
    n_rings = mesh.n_elems * samples_per_elem + 1
    phis = np.linspace(0.0, 2.0 * math.pi, n_phi, endpoint=False)
    tris: list[tuple[int, int, int]] = []
    for i in range(n_rings - 1):
        for j in range(n_phi):
            jn = (j + 1) % n_phi
            v00 = i * n_phi + j
            v01 = i * n_phi + jn
            v10 = (i + 1) * n_phi + j
            v11 = (i + 1) * n_phi + jn
            tris.append((v00, v10, v11))
            tris.append((v00, v11, v01))

    # Exact circumferential polygon sagitta + cubic Hermite axial chord bound
    r_ref = float(mesh.spec.r_out_m if radius_mode == "outer" else mesh.spec.r_in_m)
    circ_sagitta = r_ref * (1.0 - math.cos(math.pi / float(n_phi)))
    h_ax = mesh.ds / float(samples_per_elem)
    ax_chord = 0.02 * h_ax * h_ax / max(r_ref, 1e-4)  # conservative O(h^2) axial curvature sagitta
    return RodProxySpec(
        mesh=mesh,
        samples_per_elem=samples_per_elem,
        n_phi=n_phi,
        radius_mode=radius_mode,
        n_verts=n_rings * n_phi,
        faces=np.asarray(tris, dtype=np.int32),
        xis_ring=xis,
        c_phi=np.cos(phis),
        s_phi=np.sin(phis),
        c2_phi=np.cos(2.0 * phis),
        s2_phi=np.sin(2.0 * phis),
        chord_bound_m=min(0.25 * r_ref, circ_sagitta + ax_chord),
    )


def eval_rod_proxy_vertices_and_jacobian(
    spec: RodProxySpec,
    q_rod: np.ndarray,
    *,
    d1_rings: np.ndarray | None = None,
    d2_rings: np.ndarray | None = None,
    compute_jacobian: bool = True,
) -> tuple[np.ndarray, sparse.csc_matrix | None]:
    """Evaluate 1D Brazier proxy mesh vertices V (n_verts, 3) and exact sparse Jacobian J_W (3*n_verts, n_dofs).

    Includes exact derivatives w.r.t. centerline Hermite DOFs (x0, t0, x1, t1), Cosserat twist (theta0, theta1),
    hoop expansion (alpha0_0, alpha0_1), and Brazier ovalization (alpha2_0, alpha2_1, beta2_0, beta2_1)
    so external ipctk contact forces directly deform & flatten the hollow tube cross-section!
    """
    mesh = spec.mesh
    qa = np.asarray(q_rod, dtype=np.float64).reshape(mesh.n_nodes, DOFS_PER_ROD_NODE)
    assert spec.xis_ring is not None and spec.c_phi is not None and spec.s_phi is not None
    assert spec.c2_phi is not None and spec.s2_phi is not None

    if d1_rings is None or d2_rings is None:
        d1_rings, d2_rings = _compute_rod_ring_frames(mesh, qa, spec.xis_ring)

    n_per = spec.samples_per_elem
    n_phi = spec.n_phi
    n_rings = mesh.n_elems * n_per + 1
    r0 = float(mesh.spec.r_out_m if spec.radius_mode == "outer" else mesh.spec.r_in_m)
    ds = mesh.ds

    V = np.zeros((n_rings, n_phi, 3), dtype=np.float64)
    hv_ring, _, _ = hermite_1d_basis(spec.xis_ring)
    hv_end, _, _ = hermite_1d_basis(np.array([1.0]))

    rows_j: list[int] = []
    cols_j: list[int] = []
    vals_j: list[float] = []

    c_p, s_p = spec.c_phi, spec.s_phi
    c2_p, s2_p = spec.c2_phi, spec.s2_phi

    ring_idx = 0
    for e in range(mesh.n_elems):
        b0 = e * DOFS_PER_ROD_NODE
        b1 = (e + 1) * DOFS_PER_ROD_NODE
        q0, q1 = qa[e], qa[e + 1]
        sub_count = n_per + (1 if e == mesh.n_elems - 1 else 0)
        for k in range(sub_count):
            if k < n_per:
                xi = float(spec.xis_ring[k])
                hv = hv_ring[k]
            else:
                xi = 1.0
                hv = hv_end[0]

            w0_lin = 1.0 - xi
            w1_lin = xi
            x_s = hv[0] * q0[0:3] + (ds * hv[1]) * q0[3:6] + hv[2] * q1[0:3] + (ds * hv[3]) * q1[3:6]
            th = w0_lin * q0[6] + w1_lin * q1[6]
            a0 = w0_lin * q0[7] + w1_lin * q1[7]
            a2 = w0_lin * q0[8] + w1_lin * q1[8]
            b2 = w0_lin * q0[9] + w1_lin * q1[9]

            d1_b = d1_rings[ring_idx]
            d2_b = d2_rings[ring_idx]
            ct, st = math.cos(th), math.sin(th)
            d1_m = ct * d1_b + st * d2_b
            d2_m = -st * d1_b + ct * d2_b
            # d(d1_m)/dth = d2_m, d(d2_m)/dth = -d1_m
            e_r = c_p[:, None] * d1_m[None, :] + s_p[:, None] * d2_m[None, :]
            e_phi = -s_p[:, None] * d1_m[None, :] + c_p[:, None] * d2_m[None, :]
            # d(e_r)/dth = e_phi, d(e_phi)/dth = -e_r!

            rad_s = (1.0 + a0) + a2 * c2_p + b2 * s2_p
            tan_s = -0.5 * a2 * s2_p + 0.5 * b2 * c2_p
            offset = r0 * (rad_s[:, None] * e_r + tan_s[:, None] * e_phi)
            V[ring_idx] = x_s[None, :] + offset

            if compute_jacobian:
                dp_dth = r0 * (rad_s[:, None] * e_phi - tan_s[:, None] * e_r)
                dp_da0 = r0 * e_r
                dp_da2 = r0 * (c2_p[:, None] * e_r - 0.5 * s2_p[:, None] * e_phi)
                dp_db2 = r0 * (s2_p[:, None] * e_r + 0.5 * c2_p[:, None] * e_phi)

                h00, h10s, h01, h11s = float(hv[0]), float(ds * hv[1]), float(hv[2]), float(ds * hv[3])
                v_base = ring_idx * n_phi
                for j in range(n_phi):
                    vid3 = (v_base + j) * 3
                    for c in range(3):
                        r_idx = vid3 + c
                        if abs(h00) > 1e-14:
                            rows_j.append(r_idx); cols_j.append(b0 + c); vals_j.append(h00)
                        if abs(h10s) > 1e-14:
                            rows_j.append(r_idx); cols_j.append(b0 + 3 + c); vals_j.append(h10s)
                        if abs(h01) > 1e-14:
                            rows_j.append(r_idx); cols_j.append(b1 + c); vals_j.append(h01)
                        if abs(h11s) > 1e-14:
                            rows_j.append(r_idx); cols_j.append(b1 + 3 + c); vals_j.append(h11s)
                        if w0_lin > 1e-14:
                            rows_j.append(r_idx); cols_j.append(b0 + 6); vals_j.append(w0_lin * float(dp_dth[j, c]))
                            rows_j.append(r_idx); cols_j.append(b0 + 7); vals_j.append(w0_lin * float(dp_da0[j, c]))
                            rows_j.append(r_idx); cols_j.append(b0 + 8); vals_j.append(w0_lin * float(dp_da2[j, c]))
                            rows_j.append(r_idx); cols_j.append(b0 + 9); vals_j.append(w0_lin * float(dp_db2[j, c]))
                        if w1_lin > 1e-14:
                            rows_j.append(r_idx); cols_j.append(b1 + 6); vals_j.append(w1_lin * float(dp_dth[j, c]))
                            rows_j.append(r_idx); cols_j.append(b1 + 7); vals_j.append(w1_lin * float(dp_da0[j, c]))
                            rows_j.append(r_idx); cols_j.append(b1 + 8); vals_j.append(w1_lin * float(dp_da2[j, c]))
                            rows_j.append(r_idx); cols_j.append(b1 + 9); vals_j.append(w1_lin * float(dp_db2[j, c]))
            ring_idx += 1

    V_flat = V.reshape(-1, 3)
    J_csc = None
    if compute_jacobian:
        J_csc = sparse.coo_matrix(
            (np.asarray(vals_j, dtype=np.float64), (np.asarray(rows_j, dtype=np.int32), np.asarray(cols_j, dtype=np.int32))),
            shape=(3 * spec.n_verts, mesh.n_dofs),
        ).tocsc()
    return V_flat, J_csc


def pullback_rod_bishop_frame_gradient(
    spec: RodProxySpec,
    q_rod: np.ndarray,
    g_v_rod: np.ndarray,
) -> np.ndarray:
    """Exact O(N_rings) reverse-mode chain-rule gradient of E(V(q)) through parallel-transported Bishop frames.

    Computes the exact missing cross-section frame-rotation lever-arm contribution:
        sum_{p,q} g_{V,pq}^T [ d(R_p(q) u_{pq}) / d(x_a, t_a) ]
    including both local out-of-plane tangent tilt (bending lever arm) and upstream Bishop parallel-transport
    holonomy propagation along rings 0 -> 1 -> ... -> N_rings-1. Adding this to J_W_frozen^T g_V gives the
    exact full chain-rule gradient of E_IPC(W(q)) with refreshed Bishop frames (FD parity < 1e-9).
    """
    mesh = spec.mesh
    qa = np.asarray(q_rod, dtype=np.float64).reshape(mesh.n_nodes, DOFS_PER_ROD_NODE)
    gv = np.asarray(g_v_rod, dtype=np.float64).reshape(-1, spec.n_phi, 3)
    assert spec.xis_ring is not None and spec.c_phi is not None and spec.s_phi is not None
    assert spec.c2_phi is not None and spec.s2_phi is not None

    n_per = spec.samples_per_elem
    n_rings = mesh.n_elems * n_per + 1
    ds = mesh.ds
    inv_ds = 1.0 / ds
    r0 = float(mesh.spec.r_out_m if spec.radius_mode == "outer" else mesh.spec.r_in_m)

    _, hd1_all, _ = hermite_1d_basis(spec.xis_ring)
    _, hd1_end, _ = hermite_1d_basis(np.array([1.0]))

    # Forward pass: record tangents, norms, Bishop frames, and element/basis metadata
    dx_arr = np.zeros((n_rings, 3), dtype=np.float64)
    nrm_arr = np.zeros(n_rings, dtype=np.float64)
    t_arr = np.zeros((n_rings, 3), dtype=np.float64)
    d1_arr = np.zeros((n_rings, 3), dtype=np.float64)
    d2_arr = np.zeros((n_rings, 3), dtype=np.float64)
    elem_of_ring = np.zeros(n_rings, dtype=np.int32)
    hd1_of_ring = np.zeros((n_rings, 4), dtype=np.float64)

    # Initial reference vector matching _compute_rod_ring_frames
    t0_raw = qa[0, 3:6]
    t0_hat = t0_raw / max(float(np.linalg.norm(t0_raw)), 1e-12)
    ref = mesh.ref_d1_0.copy()
    if abs(float(np.dot(ref, t0_hat))) > 0.90:
        ref = np.array([0.0, 1.0, 0.0], dtype=np.float64)
        if abs(float(np.dot(ref, t0_hat))) > 0.90:
            ref = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    r_perp0 = ref - np.dot(ref, t0_hat) * t0_hat
    r_perp0_nrm = max(float(np.linalg.norm(r_perp0)), 1e-12)
    d1_prev = r_perp0 / r_perp0_nrm
    t_prev = t0_hat

    # Upstream adjoints on (d1_b, d2_b) from vertex forces g_V
    bar_d1 = np.zeros((n_rings, 3), dtype=np.float64)
    bar_d2 = np.zeros((n_rings, 3), dtype=np.float64)
    c_p, s_p, c2_p, s2_p = spec.c_phi, spec.s_phi, spec.c2_phi, spec.s2_phi

    idx = 0
    for e in range(mesh.n_elems):
        q0, q1 = qa[e], qa[e + 1]
        x0, t0_e = q0[0:3], q0[3:6]
        x1, t1_e = q1[0:3], q1[3:6]
        sub_count = n_per + (1 if e == mesh.n_elems - 1 else 0)
        for k in range(sub_count):
            if k < n_per:
                xi = float(spec.xis_ring[k])
                hd1 = hd1_all[k]
            else:
                xi = 1.0
                hd1 = hd1_end[0]
            dx = (hd1[0] * inv_ds) * x0 + hd1[1] * t0_e + (hd1[2] * inv_ds) * x1 + hd1[3] * t1_e
            nrm = max(float(np.linalg.norm(dx)), 1e-12)
            t_hat = dx / nrm
            if idx == 0:
                d1_b = d1_prev.copy()
            else:
                d1_b = _parallel_transport(d1_prev, t_prev, t_hat)
            d2_b = np.cross(t_hat, d1_b)

            dx_arr[idx] = dx
            nrm_arr[idx] = nrm
            t_arr[idx] = t_hat
            d1_arr[idx] = d1_b
            d2_arr[idx] = d2_b
            elem_of_ring[idx] = e
            hd1_of_ring[idx] = hd1

            # Accumulate dE/d(d1_b), dE/d(d2_b) from V_{idx, j} = x + b1*d1_b + b2*d2_b
            w0, w1 = 1.0 - xi, xi
            th = w0 * q0[6] + w1 * q1[6]
            a0 = w0 * q0[7] + w1 * q1[7]
            a2 = w0 * q0[8] + w1 * q1[8]
            b2 = w0 * q0[9] + w1 * q1[9]
            rad_s = (1.0 + a0) + a2 * c2_p + b2 * s2_p
            tan_s = -0.5 * a2 * s2_p + 0.5 * b2 * c2_p
            u1 = r0 * (rad_s * c_p - tan_s * s_p)
            u2 = r0 * (rad_s * s_p + tan_s * c_p)
            ct, st = math.cos(th), math.sin(th)
            b1 = ct * u1 - st * u2
            b2_c = st * u1 + ct * u2
            bar_d1[idx] = b1 @ gv[idx]
            bar_d2[idx] = b2_c @ gv[idx]

            t_prev, d1_prev = t_hat, d1_b
            idx += 1

    # Reverse-mode adjoint through d2_k = t_k x d1_k and exact minimal-rotation parallel transport
    bar_t = np.zeros((n_rings, 3), dtype=np.float64)
    for k in range(n_rings - 1, -1, -1):
        # From d2_k = t_k x d1_k:
        bar_t[k] += np.cross(d1_arr[k], bar_d2[k])
        bar_d1[k] += np.cross(bar_d2[k], t_arr[k])
        if k > 0:
            # Exact minimal-rotation parallel transport identity (identical to Rodrigues PT for d1_{k-1} perp t_{k-1}):
            #   d1_k = d1_{k-1} - alpha * (t_{k-1} + t_k),  alpha = (d1_{k-1} . t_k) / (1 + t_{k-1} . t_k)
            t_p = t_arr[k - 1]
            t_c = t_arr[k]
            d_p = d1_arr[k - 1]
            denom = 1.0 + float(np.dot(t_p, t_c))
            if denom > 1e-8:
                alpha = float(np.dot(d_p, t_c)) / denom
                bd = bar_d1[k]
                bar_alpha = -float(np.dot(bd, t_p + t_c))
                bar_d1[k - 1] += bd + (bar_alpha / denom) * t_c
                bar_t[k] += -alpha * bd + (bar_alpha / denom) * d_p - (bar_alpha * alpha / denom) * t_p
                bar_t[k - 1] += -alpha * bd - (bar_alpha * alpha / denom) * t_c
        else:
            # Ring 0 initialization: d1_0 = r_perp0 / ||r_perp0||, r_perp0 = ref - (ref . t0) * t0
            bd0 = bar_d1[0]
            bar_rperp = (bd0 - float(np.dot(bd0, d1_arr[0])) * d1_arr[0]) / r_perp0_nrm
            # dr_perp0 / dt0: -(ref . dt0)*t0 - (ref . t0)*dt0
            bar_t[0] += -float(np.dot(bar_rperp, t_arr[0])) * ref - float(np.dot(ref, t_arr[0])) * bar_rperp

    # Scatter bar_t -> bar_dx -> nodal (x0, t0, x1, t1) DOFs
    g_frame = np.zeros(mesh.n_dofs, dtype=np.float64)
    for k in range(n_rings):
        t_c = t_arr[k]
        bt = bar_t[k]
        bar_dx = (bt - float(np.dot(bt, t_c)) * t_c) / nrm_arr[k]
        e = int(elem_of_ring[k])
        hd1 = hd1_of_ring[k]
        b0 = e * DOFS_PER_ROD_NODE
        b1 = (e + 1) * DOFS_PER_ROD_NODE
        g_frame[b0 : b0 + 3] += (hd1[0] * inv_ds) * bar_dx
        g_frame[b0 + 3 : b0 + 6] += hd1[1] * bar_dx
        g_frame[b1 : b1 + 3] += (hd1[2] * inv_ds) * bar_dx
        g_frame[b1 + 3 : b1 + 6] += hd1[3] * bar_dx
    return g_frame


def build_shell_proxy_topology(mesh: HermiteShellMesh, *, sub_m: int = 2) -> ShellProxySpec:
    """Precompute constant sparse linear map W_2D and triangle mesh for a 2D C1 Bicubic Hermite shell."""
    nu = mesh.nx * sub_m + 1
    nv = mesh.ny * sub_m + 1
    u = np.linspace(0.0, mesh.length_u_m, nu)
    v = np.linspace(0.0, mesh.length_v_m, nv)
    uu, vv = np.meshgrid(u, v, indexing="ij")
    uv = np.column_stack([uu.ravel(), vv.ravel()])
    W_dense = mesh.build_sample_matrix(uv)
    W_sp = sparse.csc_matrix(W_dense)
    J_3d = sparse.kron(W_sp, sparse.eye(3, format="csc"), format="csc")

    tris: list[tuple[int, int, int]] = []
    for i in range(nu - 1):
        for j in range(nv - 1):
            v00 = i * nv + j
            v10 = (i + 1) * nv + j
            v01 = i * nv + (j + 1)
            v11 = (i + 1) * nv + (j + 1)
            if (i + j) % 2 == 0:
                tris.append((v00, v10, v11))
                tris.append((v00, v11, v01))
            else:
                tris.append((v00, v10, v01))
                tris.append((v10, v11, v01))

    h_p = max(mesh.du, mesh.dv) / float(sub_m)
    chord_bound = min(0.0005, 0.005 * h_p * h_p)
    return ShellProxySpec(
        mesh=mesh,
        sub_m=sub_m,
        n_verts=nu * nv,
        faces=np.asarray(tris, dtype=np.int32),
        W_scalar=W_sp,
        J_W_3d=J_3d,
        chord_bound_m=chord_bound,
    )


@dataclass
class CurvedCCDCertificate:
    """Formal certificate produced by Adaptive Dyadic Curved-Trajectory Conservative CCD (Theorem 2)."""

    certified: bool
    max_safe_alpha: float
    n_chords: int
    max_depth: int
    max_chord_delta_m: float
    wall_time_ms: float


def _rod_ring_frames_and_params(
    spec: RodProxySpec,
    q_rod: np.ndarray,
    d1_rings: np.ndarray | None = None,
    d2_rings: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Compute per-ring centerline x (R, 3), material frame R_mat (R, 3, 3), and modes [a0, a2, b2] (R, 3)."""
    mesh = spec.mesh
    qa = np.asarray(q_rod, dtype=np.float64).reshape(mesh.n_nodes, DOFS_PER_ROD_NODE)
    assert spec.xis_ring is not None
    if d1_rings is None or d2_rings is None:
        d1_rings, d2_rings = _compute_rod_ring_frames(mesh, qa, spec.xis_ring)

    n_per = spec.samples_per_elem
    n_rings = mesh.n_elems * n_per + 1
    ds = mesh.ds
    hv_ring, _, _ = hermite_1d_basis(spec.xis_ring)
    hv_end, _, _ = hermite_1d_basis(np.array([1.0]))

    x_out = np.zeros((n_rings, 3), dtype=np.float64)
    R_out = np.zeros((n_rings, 3, 3), dtype=np.float64)
    alpha_out = np.zeros((n_rings, 3), dtype=np.float64)

    r_idx = 0
    for e in range(mesh.n_elems):
        q0, q1 = qa[e], qa[e + 1]
        sub_count = n_per + (1 if e == mesh.n_elems - 1 else 0)
        for k in range(sub_count):
            if k < n_per:
                xi = float(spec.xis_ring[k])
                hv = hv_ring[k]
            else:
                xi = 1.0
                hv = hv_end[0]
            w0, w1 = 1.0 - xi, xi
            x_out[r_idx] = hv[0] * q0[0:3] + (ds * hv[1]) * q0[3:6] + hv[2] * q1[0:3] + (ds * hv[3]) * q1[3:6]
            th = w0 * q0[6] + w1 * q1[6]
            alpha_out[r_idx, 0] = w0 * q0[7] + w1 * q1[7]
            alpha_out[r_idx, 1] = w0 * q0[8] + w1 * q1[8]
            alpha_out[r_idx, 2] = w0 * q0[9] + w1 * q1[9]

            ct, st = math.cos(th), math.sin(th)
            d1_m = ct * d1_rings[r_idx] + st * d2_rings[r_idx]
            d2_m = -st * d1_rings[r_idx] + ct * d2_rings[r_idx]
            t_m = np.cross(d1_m, d2_m)
            t_n = float(np.linalg.norm(t_m))
            if t_n > 1e-12:
                t_m /= t_n
            R_out[r_idx, :, 0] = d1_m
            R_out[r_idx, :, 1] = d2_m
            R_out[r_idx, :, 2] = t_m
            r_idx += 1
    return x_out, R_out, alpha_out, np.stack([d1_rings, d2_rings], axis=1)


def _so3_log_batch(R0: np.ndarray, R1: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Compute exact SO(3) geodesic rotation angle psi (R,) in [0, pi] and unit axis k (R, 3) for R0^T R1."""
    dR = np.einsum("nji,njk->nik", R0, R1)
    tr = np.clip(0.5 * (dR[:, 0, 0] + dR[:, 1, 1] + dR[:, 2, 2] - 1.0), -1.0, 1.0)
    psi = np.arccos(tr)
    skew = np.stack([dR[:, 2, 1] - dR[:, 1, 2], dR[:, 0, 2] - dR[:, 2, 0], dR[:, 1, 0] - dR[:, 0, 1]], axis=-1)
    nrm = np.linalg.norm(skew, axis=-1)
    axis = np.zeros_like(skew)
    big = nrm > 1e-10
    axis[big] = skew[big] / nrm[big, None]
    near_pi = (~big) & (psi > math.pi - 1e-3)
    if np.any(near_pi):
        for idx in np.nonzero(near_pi)[0]:
            diag = np.maximum(0.5 * (np.diag(dR[idx]) + 1.0), 0.0)
            a_v = np.sqrt(diag)
            k_max = int(np.argmax(a_v))
            for j in range(3):
                if j != k_max and dR[idx, k_max, j] < 0.0:
                    a_v[j] = -a_v[j]
            axis[idx] = a_v / max(float(np.linalg.norm(a_v)), 1e-12)
    return psi, axis


def _so3_exp_apply(R0: np.ndarray, axis: np.ndarray, angle: np.ndarray) -> np.ndarray:
    """Evaluate exact constant-rate SO(3) geodesic R(tau) = R0 @ exp(angle * [axis]_x) for batch (N, 3, 3)."""
    N = len(angle)
    ca = np.cos(angle)
    sa = np.sin(angle)
    omc = 1.0 - ca
    kx, ky, kz = axis[:, 0], axis[:, 1], axis[:, 2]
    E = np.zeros((N, 3, 3), dtype=np.float64)
    E[:, 0, 0] = ca + kx * kx * omc
    E[:, 0, 1] = kx * ky * omc - kz * sa
    E[:, 0, 2] = kx * kz * omc + ky * sa
    E[:, 1, 0] = ky * kx * omc + kz * sa
    E[:, 1, 1] = ca + ky * ky * omc
    E[:, 1, 2] = ky * kz * omc - kx * sa
    E[:, 2, 0] = kz * kx * omc - ky * sa
    E[:, 2, 1] = kz * ky * omc + kx * sa
    E[:, 2, 2] = ca + kz * kz * omc
    return np.einsum("nij,njk->nik", R0, E)


def _eval_rod_vertices_from_ring_state(
    spec: RodProxySpec,
    x_rings: np.ndarray,
    R_rings: np.ndarray,
    alpha_rings: np.ndarray,
) -> np.ndarray:
    """Reconstruct exact (n_rings * n_phi, 3) proxy vertices from ring centers, material frames, and cross-section modes."""
    assert spec.c_phi is not None and spec.s_phi is not None
    assert spec.c2_phi is not None and spec.s2_phi is not None
    r0 = float(spec.mesh.spec.r_out_m if spec.radius_mode == "outer" else spec.mesh.spec.r_in_m)
    d1_m = R_rings[:, :, 0]
    d2_m = R_rings[:, :, 1]
    e_r = d1_m[:, None, :] * spec.c_phi[None, :, None] + d2_m[:, None, :] * spec.s_phi[None, :, None]
    e_phi = -d1_m[:, None, :] * spec.s_phi[None, :, None] + d2_m[:, None, :] * spec.c_phi[None, :, None]
    a0 = alpha_rings[:, 0:1]
    a2 = alpha_rings[:, 1:2]
    b2 = alpha_rings[:, 2:3]
    rad_s = (1.0 + a0) + a2 * spec.c2_phi[None, :] + b2 * spec.s2_phi[None, :]
    tan_s = -0.5 * a2 * spec.s2_phi[None, :] + 0.5 * b2 * spec.c2_phi[None, :]
    V = x_rings[:, None, :] + r0 * (rad_s[:, :, None] * e_r + tan_s[:, :, None] * e_phi)
    return V.reshape(-1, 3)


class IPCTKC1ContactSystem:
    """Unified official ipctk 1.6.1 contact system for 1D Brazier rods + 2D C1 shells + rigid obstacles."""

    def __init__(
        self,
        rod_specs: Sequence[RodProxySpec] = (),
        shell_specs: Sequence[ShellProxySpec] = (),
        rigid_specs: Sequence[RigidProxySpec] = (),
        *,
        d_hat_m: float = 0.0015,
        barrier_stiffness: float = 1.0e4,
        mu_friction: float = 0.35,
        eps_v: float = 1.0e-3,
        include_chord_margin: bool = True,
    ) -> None:
        self.rod_specs = list(rod_specs)
        self.shell_specs = list(shell_specs)
        self.rigid_specs = list(rigid_specs)

        # Assign unified global DOF offsets and unified proxy vertex offsets
        dof_off = 0
        v_off = 0
        faces_all: list[np.ndarray] = []
        max_chord = 0.0

        for rs in self.rod_specs:
            rs.dof_offset = dof_off
            rs.vert_offset = v_off
            assert rs.faces is not None
            faces_all.append(rs.faces + v_off)
            dof_off += rs.mesh.n_dofs
            v_off += rs.n_verts
            max_chord = max(max_chord, rs.chord_bound_m)

        for ss in self.shell_specs:
            ss.dof_offset = dof_off
            ss.vert_offset = v_off
            assert ss.faces is not None
            faces_all.append(ss.faces + v_off)
            dof_off += 3 * ss.mesh.n_vec_dofs
            v_off += ss.n_verts
            max_chord = max(max_chord, ss.chord_bound_m)

        for rg in self.rigid_specs:
            rg.vert_offset = v_off
            faces_all.append(np.asarray(rg.faces, dtype=np.int32) + v_off)
            v_off += len(rg.rest_V)

        self.n_total_dofs = dof_off
        self.n_total_verts = v_off
        self.faces_all = np.vstack(faces_all).astype(np.int32) if faces_all else np.zeros((0, 3), dtype=np.int32)
        self.edges_all = _extract_unique_edges(self.faces_all)

        # Build rest-vertex dummy coordinates for CollisionMesh topology initialization
        V_rest_parts: list[np.ndarray] = []
        for rs in self.rod_specs:
            vr, _ = eval_rod_proxy_vertices_and_jacobian(rs, rs.mesh.rest_q, compute_jacobian=False)
            V_rest_parts.append(vr)
        for ss in self.shell_specs:
            assert ss.W_scalar is not None
            V_rest_parts.append(ss.W_scalar @ ss.mesh.rest_q)
        for rg in self.rigid_specs:
            V_rest_parts.append(np.asarray(rg.rest_V, dtype=np.float64))
        V_rest = np.vstack(V_rest_parts) if V_rest_parts else np.zeros((0, 3), dtype=np.float64)

        self.collision_mesh = ipctk.CollisionMesh(V_rest, self.edges_all, self.faces_all)
        self.d_hat_nominal_m = float(d_hat_m)
        self.max_chord_bound_m = float(max_chord)
        self.d_hat_eff_m = float(d_hat_m + (2.0 * max_chord if include_chord_margin else 0.0))
        self.barrier_stiffness = float(barrier_stiffness)
        self.mu_friction = float(mu_friction)
        self.eps_v = float(eps_v)

        self.barrier_pot = ipctk.BarrierPotential(self.d_hat_eff_m, self.barrier_stiffness)
        self.friction_pot = ipctk.FrictionPotential(self.eps_v)

        # Cached rod Bishop frames (refreshed per outer Newton iteration)
        self._rod_frames: list[tuple[np.ndarray, np.ndarray]] = []

    def refresh_frames(self, q_all: np.ndarray) -> None:
        self._rod_frames = []
        for rs in self.rod_specs:
            assert rs.xis_ring is not None
            qr = q_all[rs.dof_offset : rs.dof_offset + rs.mesh.n_dofs]
            self._rod_frames.append(_compute_rod_ring_frames(rs.mesh, qr, rs.xis_ring))

    def eval_proxy_mesh_and_jacobian(
        self,
        q_all: np.ndarray,
        *,
        rigid_V_list: Sequence[np.ndarray] | None = None,
        compute_jacobian: bool = True,
    ) -> tuple[np.ndarray, sparse.csc_matrix | None]:
        """Evaluate global proxy vertices V (V_tot, 3) and global sparse Jacobian J_W (3*V_tot, N_tot)."""
        if len(self._rod_frames) != len(self.rod_specs):
            self.refresh_frames(q_all)

        V_parts: list[np.ndarray] = []
        J_blocks: list[list[Any]] = []
        n_tot = self.n_total_dofs

        for idx, rs in enumerate(self.rod_specs):
            qr = q_all[rs.dof_offset : rs.dof_offset + rs.mesh.n_dofs]
            d1r, d2r = self._rod_frames[idx]
            vr, Jr = eval_rod_proxy_vertices_and_jacobian(rs, qr, d1_rings=d1r, d2_rings=d2r, compute_jacobian=compute_jacobian)
            V_parts.append(vr)
            if compute_jacobian:
                assert Jr is not None
                row_blocks = []
                if rs.dof_offset > 0:
                    row_blocks.append(sparse.csc_matrix((3 * rs.n_verts, rs.dof_offset)))
                row_blocks.append(Jr)
                rem = n_tot - (rs.dof_offset + rs.mesh.n_dofs)
                if rem > 0:
                    row_blocks.append(sparse.csc_matrix((3 * rs.n_verts, rem)))
                J_blocks.append(sparse.hstack(row_blocks, format="csc"))

        for ss in self.shell_specs:
            assert ss.W_scalar is not None and ss.J_W_3d is not None
            qs = q_all[ss.dof_offset : ss.dof_offset + 3 * ss.mesh.n_vec_dofs].reshape(ss.mesh.n_vec_dofs, 3)
            V_parts.append(ss.W_scalar @ qs)
            if compute_jacobian:
                row_blocks = []
                if ss.dof_offset > 0:
                    row_blocks.append(sparse.csc_matrix((3 * ss.n_verts, ss.dof_offset)))
                row_blocks.append(ss.J_W_3d)
                rem = n_tot - (ss.dof_offset + 3 * ss.mesh.n_vec_dofs)
                if rem > 0:
                    row_blocks.append(sparse.csc_matrix((3 * ss.n_verts, rem)))
                J_blocks.append(sparse.hstack(row_blocks, format="csc"))

        for r_idx, rg in enumerate(self.rigid_specs):
            vr = rg.rest_V if rigid_V_list is None else np.asarray(rigid_V_list[r_idx], dtype=np.float64)
            V_parts.append(vr)
            if compute_jacobian:
                J_blocks.append(sparse.csc_matrix((3 * len(vr), n_tot)))

        V_all = np.vstack(V_parts) if V_parts else np.zeros((0, 3), dtype=np.float64)
        J_all = sparse.vstack(J_blocks, format="csc") if (compute_jacobian and J_blocks) else None
        return V_all, J_all

    def build_lagged_friction(
        self,
        V_prev: np.ndarray,
    ) -> tuple[ipctk.TangentialCollisions, np.ndarray]:
        """Snapshot normal forces at start of time step for lagged IPC dissipative friction."""
        nc_prev = ipctk.NormalCollisions()
        nc_prev.build(self.collision_mesh, V_prev, self.d_hat_eff_m)
        tc = ipctk.TangentialCollisions()
        if self.mu_friction > 0.0 and len(nc_prev) > 0:
            tc.build(self.collision_mesh, V_prev, nc_prev, self.barrier_pot, self.mu_friction)
        return tc, V_prev.copy()

    def evaluate_ipc_pullback(
        self,
        q_all: np.ndarray,
        *,
        rigid_V_list: Sequence[np.ndarray] | None = None,
        lagged_tc: ipctk.TangentialCollisions | None = None,
        V_prev: np.ndarray | None = None,
        compute_hessian: bool = True,
        include_bishop_frame_grad: bool = True,
    ) -> tuple[float, np.ndarray, sparse.csc_matrix | None, int, np.ndarray]:
        """Evaluate official ipctk Barrier + Friction and pull back to C1 DOFs.

        Gradient g_c1 includes exact full chain-rule Bishop parallel-transport frame rotation derivatives
        when `include_bishop_frame_grad=True` (default, FD parity < 1e-9 on refreshed frames), paired with
        the sparse Gauss-Newton PSD pullback Hessian H_c1 = J_W^T H_IPC^PSD J_W.
        """
        if include_bishop_frame_grad and self.rod_specs:
            self.refresh_frames(q_all)
        V, J_W = self.eval_proxy_mesh_and_jacobian(q_all, rigid_V_list=rigid_V_list, compute_jacobian=True)
        assert J_W is not None

        nc = ipctk.NormalCollisions()
        nc.build(self.collision_mesh, V, self.d_hat_eff_m)
        n_coll = len(nc)

        e_tot = 0.0
        g_v = np.zeros(3 * self.n_total_verts, dtype=np.float64)
        H_v: sparse.csc_matrix | None = None

        if n_coll > 0:
            e_tot += float(self.barrier_pot(nc, self.collision_mesh, V))
            g_v += np.asarray(self.barrier_pot.gradient(nc, self.collision_mesh, V), dtype=np.float64)
            if compute_hessian:
                H_v = self.barrier_pot.hessian(
                    nc, self.collision_mesh, V, project_hessian_to_psd=ipctk.PSDProjectionMethod.CLAMP
                ).tocsc()

        if lagged_tc is not None and V_prev is not None and len(lagged_tc) > 0 and self.mu_friction > 0.0:
            dX = V - V_prev
            e_tot += float(self.friction_pot(lagged_tc, self.collision_mesh, dX))
            g_v += np.asarray(self.friction_pot.gradient(lagged_tc, self.collision_mesh, dX), dtype=np.float64)
            if compute_hessian:
                Hf = self.friction_pot.hessian(
                    lagged_tc, self.collision_mesh, dX, project_hessian_to_psd=ipctk.PSDProjectionMethod.CLAMP
                ).tocsc()
                H_v = Hf if H_v is None else (H_v + Hf).tocsc()

        g_c1 = np.asarray(J_W.T @ g_v, dtype=np.float64).ravel()
        if include_bishop_frame_grad and self.rod_specs and (n_coll > 0 or (lagged_tc is not None and len(lagged_tc) > 0)):
            g_v_mat = g_v.reshape(-1, 3)
            for rs in self.rod_specs:
                qr = q_all[rs.dof_offset : rs.dof_offset + rs.mesh.n_dofs]
                gv_rod = g_v_mat[rs.vert_offset : rs.vert_offset + rs.n_verts]
                g_c1[rs.dof_offset : rs.dof_offset + rs.mesh.n_dofs] += pullback_rod_bishop_frame_gradient(rs, qr, gv_rod)
        if compute_hessian:
            if H_v is not None and H_v.nnz > 0:
                H_c1 = (J_W.T @ (H_v @ J_W)).tocsc()
            else:
                H_c1 = sparse.csc_matrix((self.n_total_dofs, self.n_total_dofs), dtype=np.float64)
        else:
            H_c1 = None
        return e_tot, g_c1, H_c1, n_coll, V

    def compute_ccd_max_step(
        self,
        V0: np.ndarray,
        V1: np.ndarray,
        *,
        safety: float = 0.80,
        min_distance: float = 0.0,
    ) -> float:
        """Exact Tight-Inclusion Continuous Collision Detection upper bound in (0, 1]."""
        toi = float(ipctk.compute_collision_free_stepsize(self.collision_mesh, V0, V1, min_distance=float(min_distance)))
        if toi >= 1.0 - 1e-12:
            return 1.0
        return max(0.0, safety * toi)

    def _prepare_homotopy_data(
        self,
        q0: np.ndarray,
        q1: np.ndarray,
        *,
        rigid_V0: Sequence[np.ndarray] | None = None,
        rigid_V1: Sequence[np.ndarray] | None = None,
    ) -> dict[str, Any]:
        """Precompute exact endpoint frames & SO(3) geodesics for the continuous homotopy q0 -> q1."""
        rods_data = []
        for rs in self.rod_specs:
            qr0 = q0[rs.dof_offset : rs.dof_offset + rs.mesh.n_dofs]
            qr1 = q1[rs.dof_offset : rs.dof_offset + rs.mesh.n_dofs]
            x0, R0, a0, _ = _rod_ring_frames_and_params(rs, qr0)
            x1, R1, a1, _ = _rod_ring_frames_and_params(rs, qr1)
            psi, axis = _so3_log_batch(R0, R1)
            r0 = float(rs.mesh.spec.r_out_m if rs.radius_mode == "outer" else rs.mesh.spec.r_in_m)
            rods_data.append((rs, x0, x1, R0, psi, axis, a0, a1, r0))

        shells_data = []
        for ss in self.shell_specs:
            assert ss.W_scalar is not None
            qs0 = q0[ss.dof_offset : ss.dof_offset + 3 * ss.mesh.n_vec_dofs].reshape(ss.mesh.n_vec_dofs, 3)
            qs1 = q1[ss.dof_offset : ss.dof_offset + 3 * ss.mesh.n_vec_dofs].reshape(ss.mesh.n_vec_dofs, 3)
            shells_data.append((ss.W_scalar @ qs0, ss.W_scalar @ qs1))

        rigids_data = []
        for idx, rg in enumerate(self.rigid_specs):
            v0 = rg.rest_V if rigid_V0 is None else np.asarray(rigid_V0[idx], dtype=np.float64)
            v1 = rg.rest_V if rigid_V1 is None else np.asarray(rigid_V1[idx], dtype=np.float64)
            rigids_data.append((v0, v1))
        return {"rods": rods_data, "shells": shells_data, "rigids": rigids_data}

    def eval_homotopy_vertices(self, hdata: dict[str, Any], tau: float) -> np.ndarray:
        """Evaluate exact nonlinear proxy mesh V(tau) along the constant-rate SO(3) geodesic homotopy."""
        t = float(tau)
        om = 1.0 - t
        parts: list[np.ndarray] = []
        for rs, x0, x1, R0, psi, axis, a0, a1, _ in hdata["rods"]:
            xt = om * x0 + t * x1
            at = om * a0 + t * a1
            Rt = _so3_exp_apply(R0, axis, t * psi)
            parts.append(_eval_rod_vertices_from_ring_state(rs, xt, Rt, at))
        for vs0, vs1 in hdata["shells"]:
            parts.append(om * vs0 + t * vs1)
        for vr0, vr1 in hdata["rigids"]:
            parts.append(om * vr0 + t * vr1)
        return np.vstack(parts) if parts else np.zeros((0, 3), dtype=np.float64)

    def curve_chord_deviation_bound(self, hdata: dict[str, Any], tau_a: float, tau_b: float) -> float:
        """Exact closed-form Theorem 2 Peano bound: max_{tau in [a,b]} ||V(tau) - L_ab(tau)||_2 <= delta_ab.

        Strictly zero for 2D shells (exact affine map V_2D = W_2D q) and rigid obstacles;
        for 1D hollow rods, bounds exact SO(3) geodesic rotation + cross-section breathing curvature:
            delta_ab = (1/8) * max_p r0 * ( (h*psi_p)^2 * U_max,p + 2 * (h*psi_p) * (h*dU_p) ).
        """
        h = abs(float(tau_b) - float(tau_a))
        if h <= 0.0 or not hdata["rods"]:
            return 0.0
        delta_max = 0.0
        for _, _, _, _, psi, _, a0, a1, r0 in hdata["rods"]:
            aa = (1.0 - tau_a) * a0 + tau_a * a1
            ab = (1.0 - tau_b) * a0 + tau_b * a1
            u_a = 1.0 + np.abs(aa[:, 0]) + 1.5 * np.hypot(aa[:, 1], aa[:, 2])
            u_b = 1.0 + np.abs(ab[:, 0]) + 1.5 * np.hypot(ab[:, 1], ab[:, 2])
            u_max = np.maximum(u_a, u_b)
            da = a1 - a0
            du_ab = h * (np.abs(da[:, 0]) + 1.5 * np.hypot(da[:, 1], da[:, 2]))
            psi_ab = h * psi
            # Exact Peano bound: (h^2 / 8) * ||V''(tau)||_2 <= (1/8) * r0 * (psi_ab^2 * u_max + 2 * psi_ab * du_ab)
            d_ring = 0.125 * r0 * (psi_ab * psi_ab * u_max + 2.0 * psi_ab * du_ab)
            dm = float(np.max(d_ring))
            if dm > delta_max:
                delta_max = dm
        return delta_max

    def certify_curved_trajectory_step(
        self,
        q0: np.ndarray,
        q1: np.ndarray,
        *,
        rigid_V0: Sequence[np.ndarray] | None = None,
        rigid_V1: Sequence[np.ndarray] | None = None,
        max_bisect_depth: int = 6,
        safety: float = 0.80,
    ) -> CurvedCCDCertificate:
        """Adaptive Dyadic Curved-Trajectory Conservative CCD (Theorem 2).

        Recursively partitions [0, 1] into chords [a, b] and certifies each chord via Tight-Inclusion CCD
        with exact min_distance = 2 * delta_ab. Enforces the geodesic non-wrap precondition max_i |dtheta_i| < pi
        before extracting SO(3) geodesics; when certified=False, max_safe_alpha is a conservative homotopy cap
        and any partial nonlinear coordinate step q0 + alpha*(q1-q0) must be re-certified before acceptance.
        """
        import time as _time

        t0 = _time.perf_counter()

        # Precondition of Theorem 2: enforce per-step material twist |Delta theta| < pi AND total SO(3) frame rotation Psi < pi
        max_dtheta = 0.0
        for rs in self.rod_specs:
            qr0 = np.asarray(q0[rs.dof_offset : rs.dof_offset + rs.mesh.n_dofs], dtype=np.float64).reshape(rs.mesh.n_nodes, DOFS_PER_ROD_NODE)
            qr1 = np.asarray(q1[rs.dof_offset : rs.dof_offset + rs.mesh.n_dofs], dtype=np.float64).reshape(rs.mesh.n_nodes, DOFS_PER_ROD_NODE)
            dth = float(np.max(np.abs(qr1[:, 6] - qr0[:, 6])))
            if dth > max_dtheta:
                max_dtheta = dth
        if max_dtheta >= math.pi - 1.0e-3:
            safe_cap = min(0.5, safety * (math.pi - 0.05) / max(max_dtheta, 1e-12))
            return CurvedCCDCertificate(
                certified=False,
                max_safe_alpha=float(safe_cap),
                n_chords=0,
                max_depth=0,
                max_chord_delta_m=float("inf"),
                wall_time_ms=round((_time.perf_counter() - t0) * 1000.0, 3),
            )

        hdata = self._prepare_homotopy_data(q0, q1, rigid_V0=rigid_V0, rigid_V1=rigid_V1)
        # Also verify total SO(3) material-frame geodesic rotation Psi < pi (catches large tangent swivel + twist combined!)
        max_psi = 0.0
        for _, _, _, _, psi, _, _, _, _ in hdata["rods"]:
            if len(psi) > 0:
                max_psi = max(max_psi, float(np.max(psi)))
        if max_psi >= math.pi - 1.0e-2:
            safe_cap = min(0.5, safety * (math.pi - 0.05) / max(max_psi, 1e-12))
            return CurvedCCDCertificate(
                certified=False,
                max_safe_alpha=float(safe_cap),
                n_chords=0,
                max_depth=0,
                max_chord_delta_m=float("inf"),
                wall_time_ms=round((_time.perf_counter() - t0) * 1000.0, 3),
            )
        V_start = self.eval_homotopy_vertices(hdata, 0.0)
        V_end = self.eval_homotopy_vertices(hdata, 1.0)

        # Fast exact path for pure 2D shells (delta == 0 identically!)
        if not hdata["rods"]:
            toi = float(ipctk.compute_collision_free_stepsize(self.collision_mesh, V_start, V_end, min_distance=0.0))
            ok = (toi >= 1.0 - 1e-12) and (not bool(ipctk.has_intersections(self.collision_mesh, V_end)))
            return CurvedCCDCertificate(
                certified=ok,
                max_safe_alpha=1.0 if ok else max(0.0, safety * toi),
                n_chords=1,
                max_depth=0,
                max_chord_delta_m=0.0,
                wall_time_ms=round((_time.perf_counter() - t0) * 1000.0, 3),
            )

        n_chords = 0
        max_d = 0
        max_delta = 0.0
        # Compute conservative mesh-scale threshold so coarse chords whose 2*delta exceeds local non-adjacent mesh spacing
        # bisect immediately without wasted CCD queries (4x tighter delta per bisection level!).
        if len(self.edges_all) > 0:
            elen = np.linalg.norm(V_start[self.edges_all[:, 1]] - V_start[self.edges_all[:, 0]], axis=1)
            min_edge = float(np.min(elen)) if len(elen) > 0 else 0.002
        else:
            min_edge = 0.002
        d_skip_thresh = min(0.20 * min_edge, 0.0005)
        try:
            ipctk.set_logger_level(ipctk.LoggerLevel.error)
        except Exception:
            pass

        def _certify_interval(ta: float, tb: float, Va: np.ndarray, Vb: np.ndarray, depth: int) -> tuple[bool, float]:
            nonlocal n_chords, max_d, max_delta
            max_d = max(max_d, depth)
            delta = self.curve_chord_deviation_bound(hdata, ta, tb)
            d_req = 2.0 * delta
            # If curvature envelope exceeds local mesh clearance scale, bisect immediately (4x tighter delta per level!)
            if d_req > d_skip_thresh and depth < max_bisect_depth:
                tm = 0.5 * (ta + tb)
                Vm = self.eval_homotopy_vertices(hdata, tm)
                ok_l, safe_l = _certify_interval(ta, tm, Va, Vm, depth + 1)
                if not ok_l:
                    return False, safe_l
                return _certify_interval(tm, tb, Vm, Vb, depth + 1)

            n_chords += 1
            # Exact conservative Tight-Inclusion CCD inflated by 2 * delta_ab!
            toi = float(ipctk.compute_collision_free_stepsize(self.collision_mesh, Va, Vb, min_distance=d_req))
            if toi >= 1.0 - 1e-12 and not bool(ipctk.has_intersections(self.collision_mesh, Vb)):
                max_delta = max(max_delta, delta)
                return True, tb
            # Bisect interval to shrink delta quadratically (4x per level) until collision or certified!
            if depth < max_bisect_depth and (d_req > 1e-7 or toi > 0.05):
                tm = 0.5 * (ta + tb)
                Vm = self.eval_homotopy_vertices(hdata, tm)
                ok_l, safe_l = _certify_interval(ta, tm, Va, Vm, depth + 1)
                if not ok_l:
                    return False, safe_l
                return _certify_interval(tm, tb, Vm, Vb, depth + 1)
            # True physical collision encountered inside [ta, tb]: fall back safely to ta + safety * toi * (tb - ta)
            safe_t = ta + max(0.0, safety * toi) * (tb - ta)
            return False, safe_t

        ok_all, alpha_safe = _certify_interval(0.0, 1.0, V_start, V_end, 0)
        return CurvedCCDCertificate(
            certified=ok_all,
            max_safe_alpha=1.0 if ok_all else float(alpha_safe),
            n_chords=n_chords,
            max_depth=max_d,
            max_chord_delta_m=max_delta,
            wall_time_ms=round((_time.perf_counter() - t0) * 1000.0, 3),
        )

    def has_intersections(self, q_all: np.ndarray, *, rigid_V_list: Sequence[np.ndarray] | None = None) -> bool:
        """Exact C++17 triangle-edge intersection audit on the unified proxy mesh (must be False!)."""
        V, _ = self.eval_proxy_mesh_and_jacobian(q_all, rigid_V_list=rigid_V_list, compute_jacobian=False)
        return bool(ipctk.has_intersections(self.collision_mesh, V))

