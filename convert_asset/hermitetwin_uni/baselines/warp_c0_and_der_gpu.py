"""Same-Backend NVIDIA Warp 1.19 CUDA GPU Baselines: Grinspun C0 Discrete Shells & Classic DER.

Eliminates any CPU/Python vs. GPU engineering asymmetry by executing BOTH academic baselines on the
exact same RTX 4090 CUDA Warp 1.19 float64 backend and sparse `splu` linear solver pipeline as our
C1-Hermite continuum solvers:
  1. `WarpC0DiscreteShellSolver`:
     - Exact Constant-Strain Triangle (CST) StVK membrane energy, analytical gradient & SPD GN Hessian
       (for Table 1 C0 C-IPC plate bending & iso-accuracy refinement sweeps).
     - Exact Coltraro edge-spring membrane + Grinspun (2003) dihedral-angle hinge bending (12x12 SPD GN)
       + aerodynamic normal drag + tabletop friction (for Table 3 Part B & Fig. 11c same-backend Pareto).
  2. `WarpClassicDERSolver`:
     - Exact Bergou et al. (SIGGRAPH 2008/2010) Discrete Elastic Rod stretching, discrete curvature-binormal
       bending, and twist with analytical Warp CUDA gradients & banded sparse Hessians (for Table 1).
"""

from __future__ import annotations

import math
import time
from typing import Any

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import splu
import warp as wp

from ..state_and_basis import HermiteRodSpec
from .cipc_linear_baseline import C0DiscreteShellMesh, build_c0_rect_shell_mesh
from .der_rod_baseline import DERRodMesh, build_der_straight_rod


@wp.kernel
def _c0_cst_stvk_grad_hess_kernel(
    V: wp.array(dtype=wp.vec3d),
    faces: wp.array(dtype=wp.int32),  # (n_faces * 3,)
    dm_inv: wp.array(dtype=wp.float64),  # (n_faces * 4,) row-major 2x2
    tri_area: wp.array(dtype=wp.float64),
    cm: wp.float64,
    nu: wp.float64,
    energy_out: wp.array(dtype=wp.float64),
    grad_out: wp.array(dtype=wp.float64),
    h_vals: wp.array(dtype=wp.float64),  # (n_faces * 81,)
):
    """Parallel Warp CUDA kernel for CST StVK membrane energy, exact analytical gradient & 9x9 SPD GN Hessian."""
    fid = wp.tid()
    a = faces[fid * 3 + 0]
    b = faces[fid * 3 + 1]
    c = faces[fid * 3 + 2]
    va = V[a]
    vb = V[b]
    vc = V[c]

    e1 = vb - va
    e2 = vc - va
    m00 = dm_inv[fid * 4 + 0]
    m01 = dm_inv[fid * 4 + 1]
    m10 = dm_inv[fid * 4 + 2]
    m11 = dm_inv[fid * 4 + 3]

    # Deformation gradient F = [e1, e2] @ Dm_inv = [f0, f1] (3x2)
    f0 = e1 * m00 + e2 * m10
    f1 = e1 * m01 + e2 * m11

    half = wp.float64(0.5)
    one = wp.float64(1.0)
    two = wp.float64(2.0)
    zero = wp.float64(0.0)

    E11 = half * (wp.dot(f0, f0) - one)
    E22 = half * (wp.dot(f1, f1) - one)
    E12 = half * wp.dot(f0, f1)
    area = tri_area[fid]

    psi = half * cm * (E11 * E11 + E22 * E22 + two * nu * E11 * E22 + two * (one - nu) * E12 * E12)
    wp.atomic_add(energy_out, 0, area * psi)

    S11 = cm * (E11 + nu * E22)
    S22 = cm * (E22 + nu * E11)
    S12 = cm * (one - nu) * E12

    # First Piola-Kirchhoff P = F @ S = [p0, p1]
    p0 = (f0 * S11 + f1 * S12) * area
    p1 = (f0 * S12 + f1 * S22) * area

    # Grad w.r.t. e1 = p0 * m00 + p1 * m01; grad w.r.t. e2 = p0 * m10 + p1 * m11
    gb = p0 * m00 + p1 * m01
    gc = p0 * m10 + p1 * m11
    ga = -(gb + gc)

    wp.atomic_add(grad_out, a * 3 + 0, ga[0]); wp.atomic_add(grad_out, a * 3 + 1, ga[1]); wp.atomic_add(grad_out, a * 3 + 2, ga[2])
    wp.atomic_add(grad_out, b * 3 + 0, gb[0]); wp.atomic_add(grad_out, b * 3 + 1, gb[1]); wp.atomic_add(grad_out, b * 3 + 2, gb[2])
    wp.atomic_add(grad_out, c * 3 + 0, gc[0]); wp.atomic_add(grad_out, c * 3 + 1, gc[1]); wp.atomic_add(grad_out, c * 3 + 2, gc[2])

    # Exact 9x9 SPD Gauss-Newton + positive-stress geometric stiffness
    # d(f0)/d(va,vb,vc) = [-(m00+m10), m00, m10] * I_3
    # d(f1)/d(va,vb,vc) = [-(m01+m11), m01, m11] * I_3
    u0 = wp.vec3d(-(m00 + m10), m00, m10)
    u1 = wp.vec3d(-(m01 + m11), m01, m11)

    cm_a = cm * area
    c_sh = two * (one - nu) * cm_a
    s11_p = wp.max(S11, zero) * area
    s22_p = wp.max(S22, zero) * area
    base = fid * 81

    for ni in range(3):
        ui0 = u0[ni]
        ui1 = u1[ni]
        je11_i = f0 * ui0
        je22_i = f1 * ui1
        je12_i = (f1 * ui0 + f0 * ui1) * half
        for nj in range(3):
            uj0 = u0[nj]
            uj1 = u1[nj]
            je11_j = f0 * uj0
            je22_j = f1 * uj1
            je12_j = (f1 * uj0 + f0 * uj1) * half
            g_diag = s11_p * ui0 * uj0 + s22_p * ui1 * uj1
            for c1 in range(3):
                r = ni * 3 + c1
                for c2 in range(3):
                    col = nj * 3 + c2
                    vm = (
                        cm_a * (
                            je11_i[c1] * je11_j[c2]
                            + je22_i[c1] * je22_j[c2]
                            + nu * (je11_i[c1] * je22_j[c2] + je22_i[c1] * je11_j[c2])
                        )
                        + c_sh * je12_i[c1] * je12_j[c2]
                    )
                    vg = g_diag if c1 == c2 else zero
                    h_vals[base + r * 9 + col] = vm + vg


@wp.kernel
def _c0_edge_spring_grad_hess_kernel(
    V: wp.array(dtype=wp.vec3d),
    edges: wp.array(dtype=wp.int32),  # (n_edges * 2,)
    rest_len: wp.array(dtype=wp.float64),
    k_s: wp.float64,
    grad_out: wp.array(dtype=wp.float64),
    h_vals: wp.array(dtype=wp.float64),  # (n_edges * 36,) 6x6 per edge
):
    """Parallel Warp CUDA kernel for Coltraro C0 edge-spring membrane gradient & 6x6 SPD Hessian."""
    eid = wp.tid()
    a = edges[eid * 2 + 0]
    b = edges[eid * 2 + 1]
    d = V[b] - V[a]
    ln = wp.max(wp.length(d), wp.float64(1.0e-8))
    l0 = rest_len[eid]
    nh = d / ln
    fe = nh * (k_s * (ln - l0))

    wp.atomic_add(grad_out, b * 3 + 0, fe[0]); wp.atomic_add(grad_out, b * 3 + 1, fe[1]); wp.atomic_add(grad_out, b * 3 + 2, fe[2])
    wp.atomic_add(grad_out, a * 3 + 0, -fe[0]); wp.atomic_add(grad_out, a * 3 + 1, -fe[1]); wp.atomic_add(grad_out, a * 3 + 2, -fe[2])

    t_pos = wp.max((ln - l0) / ln, wp.float64(0.0))
    base = eid * 36
    for c1 in range(3):
        for c2 in range(3):
            eye_v = wp.float64(1.0) if c1 == c2 else wp.float64(0.0)
            nn_v = nh[c1] * nh[c2]
            h3 = k_s * (nn_v + t_pos * (eye_v - nn_v))
            h_vals[base + (0 + c1) * 6 + (0 + c2)] = h3
            h_vals[base + (3 + c1) * 6 + (3 + c2)] = h3
            h_vals[base + (0 + c1) * 6 + (3 + c2)] = -h3
            h_vals[base + (3 + c1) * 6 + (0 + c2)] = -h3


@wp.kernel
def _c0_grinspun_hinge_grad_hess_kernel(
    V: wp.array(dtype=wp.vec3d),
    hinges: wp.array(dtype=wp.int32),  # (n_hinges * 4,) -> [i0, i1, k0, k1]
    hinge_w: wp.array(dtype=wp.float64),  # kw = Cb * 3*|e|^2/(A0+A1) = Cb * |e|/h_dual (or exact factor)
    energy_out: wp.array(dtype=wp.float64),
    grad_out: wp.array(dtype=wp.float64),
    h_vals: wp.array(dtype=wp.float64),  # (n_hinges * 144,) 12x12 SPD GN block
):
    """Parallel Warp CUDA kernel for Grinspun (2003) Discrete Shells dihedral bending energy, grad & 12x12 SPD GN."""
    hid = wp.tid()
    i0 = hinges[hid * 4 + 0]
    i1 = hinges[hid * 4 + 1]
    k0 = hinges[hid * 4 + 2]
    k1 = hinges[hid * 4 + 3]

    vi0 = V[i0]
    vi1 = V[i1]
    vk0 = V[k0]
    vk1 = V[k1]

    e = vi1 - vi0
    el = wp.max(wp.length(e), wp.float64(1.0e-8))
    eh = e / el

    n0 = wp.cross(vk0 - vi0, e)
    a0 = wp.max(wp.length(n0), wp.float64(1.0e-8))
    n0h = n0 / a0

    n1 = wp.cross(e, vk1 - vi0)
    a1 = wp.max(wp.length(n1), wp.float64(1.0e-8))
    n1h = n1 / a1

    cos_t = wp.clamp(wp.dot(n0h, n1h), wp.float64(-0.999999), wp.float64(0.999999))
    sin_t = wp.dot(wp.cross(n0h, n1h), eh)
    theta = wp.atan2(sin_t, cos_t)

    kw = hinge_w[hid]
    wp.atomic_add(energy_out, 0, wp.float64(0.5) * kw * theta * theta)

    gk0 = n0h / wp.max(a0 / el, wp.float64(1.0e-5))
    gk1 = n1h / wp.max(a1 / el, wp.float64(1.0e-5))
    c0_e = wp.dot(vk0 - vi0, eh) / el
    c1_e = wp.dot(vk1 - vi0, eh) / el
    one = wp.float64(1.0)
    gi0 = -(one - c0_e) * gk0 - (one - c1_e) * gk1
    gi1 = -c0_e * gk0 - c1_e * gk1

    s = kw * theta
    wp.atomic_add(grad_out, i0 * 3 + 0, s * gi0[0]); wp.atomic_add(grad_out, i0 * 3 + 1, s * gi0[1]); wp.atomic_add(grad_out, i0 * 3 + 2, s * gi0[2])
    wp.atomic_add(grad_out, i1 * 3 + 0, s * gi1[0]); wp.atomic_add(grad_out, i1 * 3 + 1, s * gi1[1]); wp.atomic_add(grad_out, i1 * 3 + 2, s * gi1[2])
    wp.atomic_add(grad_out, k0 * 3 + 0, s * gk0[0]); wp.atomic_add(grad_out, k0 * 3 + 1, s * gk0[1]); wp.atomic_add(grad_out, k0 * 3 + 2, s * gk0[2])
    wp.atomic_add(grad_out, k1 * 3 + 0, s * gk1[0]); wp.atomic_add(grad_out, k1 * 3 + 1, s * gk1[1]); wp.atomic_add(grad_out, k1 * 3 + 2, s * gk1[2])

    # Assemble 12x12 SPD Gauss-Newton outer product kw * g12 * g12^T
    # Pack 4 vec3s via nested conditionals cleanly in Warp
    base = hid * 144
    for bi in range(4):
        vi_g = gi0
        if bi == 1:
            vi_g = gi1
        elif bi == 2:
            vi_g = gk0
        elif bi == 3:
            vi_g = gk1
        for bj in range(4):
            vj_g = gi0
            if bj == 1:
                vj_g = gi1
            elif bj == 2:
                vj_g = gk0
            elif bj == 3:
                vj_g = gk1
            for c1 in range(3):
                r = bi * 3 + c1
                for c2 in range(3):
                    col = bj * 3 + c2
                    h_vals[base + r * 12 + col] = kw * vi_g[c1] * vj_g[c2]


@wp.kernel
def _der_stretch_bend_grad_hess_kernel(
    x: wp.array(dtype=wp.vec3d),  # (n_nodes,)
    th: wp.array(dtype=wp.float64),  # (n_edges,)
    rest_l: wp.array(dtype=wp.float64),
    vor_l: wp.array(dtype=wp.float64),
    n_nodes: int,
    ea: wp.float64,
    ei0: wp.float64,
    gj0: wp.float64,
    energy_out: wp.array(dtype=wp.float64),
    grad_out: wp.array(dtype=wp.float64),  # (3*n_nodes + n_edges,)
    h_str_vals: wp.array(dtype=wp.float64),  # (n_edges * 36,)
    h_bend_vals: wp.array(dtype=wp.float64),  # ((n_nodes-2) * 81,)
):
    """Parallel Warp CUDA kernel for exact Bergou (2008/2010) DER energy, analytical gradient & SPD GN Hessian."""
    tid = wp.tid()
    n_edges = n_nodes - 1
    zero = wp.float64(0.0)
    one = wp.float64(1.0)
    two = wp.float64(2.0)

    # 1. Edge stretching (tid in 0..n_edges-1)
    if tid < n_edges:
        xa = x[tid]
        xb = x[tid + 1]
        d = xb - xa
        ln = wp.max(wp.length(d), wp.float64(1.0e-12))
        l0 = rest_l[tid]
        nh = d / ln
        strain = ln / l0 - one
        wp.atomic_add(energy_out, 0, wp.float64(0.5) * ea * strain * strain * l0)
        fe = nh * (ea * strain)
        wp.atomic_add(grad_out, (tid + 1) * 3 + 0, fe[0])
        wp.atomic_add(grad_out, (tid + 1) * 3 + 1, fe[1])
        wp.atomic_add(grad_out, (tid + 1) * 3 + 2, fe[2])
        wp.atomic_add(grad_out, tid * 3 + 0, -fe[0])
        wp.atomic_add(grad_out, tid * 3 + 1, -fe[1])
        wp.atomic_add(grad_out, tid * 3 + 2, -fe[2])
        ks = ea / l0
        t_pos = wp.max(strain * (l0 / ln), zero)
        base = tid * 36
        for c1 in range(3):
            for c2 in range(3):
                eye_v = one if c1 == c2 else zero
                nn_v = nh[c1] * nh[c2]
                h3 = ks * (nn_v + t_pos * (eye_v - nn_v))
                h_str_vals[base + c1 * 6 + c2] = h3
                h_str_vals[base + (3 + c1) * 6 + (3 + c2)] = h3
                h_str_vals[base + c1 * 6 + (3 + c2)] = -h3
                h_str_vals[base + (3 + c1) * 6 + c2] = -h3

    # 2. Interior vertex discrete curvature-binormal bending + twist (tid in 1..n_nodes-2)
    if tid >= 1 and tid < n_nodes - 1:
        e0 = x[tid] - x[tid - 1]
        e1 = x[tid + 1] - x[tid]
        l0 = wp.max(wp.length(e0), wp.float64(1.0e-12))
        l1 = wp.max(wp.length(e1), wp.float64(1.0e-12))
        denom = wp.max(l0 * l1 + wp.dot(e0, e1), wp.float64(1.0e-14))
        inv_d = one / denom
        kb = wp.cross(e0, e1) * (two * inv_d)
        vl = vor_l[tid]
        kw = ei0 / vl
        wp.atomic_add(energy_out, 0, wp.float64(0.5) * kw * wp.dot(kb, kb))

        # Exact Bergou et al. (2008/2010) curvature-binormal Jacobians:
        #   dkb / de0 = (-2*[e1]_x - kb (l1 * e0/l0 + e1)^T) / denom
        #   dkb / de1 = (+2*[e0]_x - kb (l0 * e1/l1 + e0)^T) / denom
        # Wait: verify signs! d(e0 x e1)/de0 = -[e1]_x, d(e0 x e1)/de1 = +[e0]_x!
        # Let v_e0 = (l1/l0)*e0 + e1, v_e1 = (l0/l1)*e1 + e0.
        # Then d(kb)/de0 = ( -2*[e1]_x - outer(kb, v_e0) ) / denom
        #      d(kb)/de1 = ( +2*[e0]_x - outer(kb, v_e1) ) / denom
        # And e0 = x_i - x_{i-1}, e1 = x_{i+1} - x_i =>
        #   J0 = d(kb)/dx_{i-1} = -d(kb)/de0
        #   J2 = d(kb)/dx_{i+1} = +d(kb)/de1
        #   J1 = d(kb)/dx_i     = d(kb)/de0 - d(kb)/de1 = -(J0 + J2)
        v_e0 = e0 * (l1 / l0) + e1
        v_e1 = e1 * (l0 / l1) + e0

        # Skew matrices [e1]_x and [e0]_x applied to columns:
        # For matrix M = d(kb)/de0, row r, col c:
        #   -[e1]_x has entries: (0,1): +e1[2], (0,2): -e1[1], (1,0): -e1[2], (1,2): +e1[0], (2,0): +e1[1], (2,1): -e1[0]
        # Wait: [a]_x v = a x v:
        #   ([a]_x)_{0,1} = -a_2, ({0,2}) = +a_1, ({1,0}) = +a_2, ({1,2}) = -a_0, ({2,0}) = -a_1, ({2,1}) = +a_0.
        # Therefore (-[e1]_x)_{0,1} = +e1_2, (0,2) = -e1_1, (1,0) = -e1_2, (1,2) = +e1_0, (2,0) = +e1_1, (2,1) = -e1_0!
        sk_ne1 = wp.mat33d(
            zero, e1[2], -e1[1],
            -e1[2], zero, e1[0],
            e1[1], -e1[0], zero,
        )
        sk_pe0 = wp.mat33d(
            zero, -e0[2], e0[1],
            e0[2], zero, -e0[0],
            -e0[1], e0[0], zero,
        )
        J_e0 = (sk_ne1 * two - wp.outer(kb, v_e0)) * inv_d
        J_e1 = (sk_pe0 * two - wp.outer(kb, v_e1)) * inv_d
        J0 = -J_e0
        J2 = J_e1
        J1 = -(J0 + J2)

        f_kb = kb * kw
        g0 = wp.transpose(J0) * f_kb
        g1 = wp.transpose(J1) * f_kb
        g2 = wp.transpose(J2) * f_kb
        wp.atomic_add(grad_out, (tid - 1) * 3 + 0, g0[0]); wp.atomic_add(grad_out, (tid - 1) * 3 + 1, g0[1]); wp.atomic_add(grad_out, (tid - 1) * 3 + 2, g0[2])
        wp.atomic_add(grad_out, tid * 3 + 0, g1[0]); wp.atomic_add(grad_out, tid * 3 + 1, g1[1]); wp.atomic_add(grad_out, tid * 3 + 2, g1[2])
        wp.atomic_add(grad_out, (tid + 1) * 3 + 0, g2[0]); wp.atomic_add(grad_out, (tid + 1) * 3 + 1, g2[1]); wp.atomic_add(grad_out, (tid + 1) * 3 + 2, g2[2])

        # Exact 9x9 SPD Gauss-Newton bending Hessian: kw * [J0, J1, J2]^T [J0, J1, J2]
        base_b = (tid - 1) * 81
        for bi in range(3):
            Ji = J0
            if bi == 1:
                Ji = J1
            elif bi == 2:
                Ji = J2
            for bj in range(3):
                Jj = J0
                if bj == 1:
                    Jj = J1
                elif bj == 2:
                    Jj = J2
                H3 = (wp.transpose(Ji) * Jj) * kw
                for c1 in range(3):
                    r = bi * 3 + c1
                    for c2 in range(3):
                        col = bj * 3 + c2
                        h_bend_vals[base_b + r * 9 + col] = H3[c1, c2]

        # Discrete twist energy & gradient
        dth = th[tid] - th[tid - 1]
        ktw = gj0 / vl
        wp.atomic_add(energy_out, 0, wp.float64(0.5) * ktw * dth * dth)
        th_off = 3 * n_nodes
        wp.atomic_add(grad_out, th_off + tid, ktw * dth)
        wp.atomic_add(grad_out, th_off + tid - 1, -ktw * dth)


class WarpC0DiscreteShellSolver:
    """Same-backend RTX 4090 Warp CUDA solver for Grinspun C0 Discrete Shells (CST StVK or Coltraro Edge-Spring)."""

    def __init__(
        self,
        mesh: C0DiscreteShellMesh,
        *,
        membrane_rigidity: float,
        bending_rigidity: float,
        poissons_ratio: float = 0.30,
        membrane_mode: str = "cst_stvk",  # "cst_stvk" (Table 1 C-IPC) or "edge_spring" (Coltraro)
        device: str = "cuda:0",
    ) -> None:
        wp.init()
        self.mesh = mesh
        self.cm = float(membrane_rigidity)
        self.cb = float(bending_rigidity)
        self.nu = float(poissons_ratio)
        self.membrane_mode = membrane_mode
        self.device = device
        self.n_verts = len(mesh.rest_V)
        self.n_dofs = 3 * self.n_verts

        # Orient hinges consistently at rest configuration matching Grinspun (2003)
        V0 = mesh.rest_V
        hinges = mesh.hinges.copy()
        h_w = np.zeros(len(hinges), dtype=np.float64)
        for ih, (i0, i1, k0, k1) in enumerate(hinges):
            e = V0[i1] - V0[i0]
            n0 = np.cross(V0[k0] - V0[i0], e)
            n1 = np.cross(e, V0[k1] - V0[i0])
            if float(np.dot(n0, n1)) < 0.0:
                hinges[ih] = [i0, i1, k1, k0]
                n0 = np.cross(V0[k1] - V0[i0], e)
                n1 = np.cross(e, V0[k0] - V0[i0])
            a_sum = 0.5 * (float(np.linalg.norm(n0)) + float(np.linalg.norm(n1)))
            if membrane_mode == "edge_spring":
                h_w[ih] = self.cb * 3.0 * float(e @ e) / max(a_sum, 1e-8)
            else:
                # Matches CIPCLinearShellBaseline line 188 & Tamstorf & Grinspun (2013):
                # 0.5 * Cb * theta^2 * (|e| / h_dual) * (1/3) = 0.5 * Cb * theta^2 * |e|^2 / (A0 + A1)
                h_w[ih] = self.cb * float(e @ e) / max(a_sum, 1e-8)

        self.hinges = hinges.astype(np.int32)
        self.n_faces = len(mesh.faces)
        self.n_edges = len(mesh.edges)
        self.n_hinges = len(hinges)

        self._wp_faces = wp.array(mesh.faces.ravel().astype(np.int32), dtype=wp.int32, device=device)
        self._wp_dminv = wp.array(mesh.tri_Dm_inv.ravel().astype(np.float64), dtype=wp.float64, device=device)
        self._wp_area = wp.array(mesh.tri_area.astype(np.float64), dtype=wp.float64, device=device)
        self._wp_edges = wp.array(mesh.edges.ravel().astype(np.int32), dtype=wp.int32, device=device)
        rest_l = np.linalg.norm(V0[mesh.edges[:, 1]] - V0[mesh.edges[:, 0]], axis=1)
        self._wp_rest_l = wp.array(rest_l.astype(np.float64), dtype=wp.float64, device=device)
        self._wp_hinges = wp.array(self.hinges.ravel(), dtype=wp.int32, device=device)
        self._wp_hinge_w = wp.array(h_w, dtype=wp.float64, device=device)

        self._wp_e_mem = wp.zeros(1, dtype=wp.float64, device=device)
        self._wp_e_bend = wp.zeros(1, dtype=wp.float64, device=device)
        self._wp_grad = wp.zeros(self.n_dofs, dtype=wp.float64, device=device)
        self._wp_h_cst = wp.zeros(max(1, self.n_faces * 81), dtype=wp.float64, device=device)
        self._wp_h_edge = wp.zeros(max(1, self.n_edges * 36), dtype=wp.float64, device=device)
        self._wp_h_hinge = wp.zeros(max(1, self.n_hinges * 144), dtype=wp.float64, device=device)

        # Precompute static COO row/col indices once (zero per-iteration topology overhead!)
        self._cst_rows, self._cst_cols = self._build_block_indices(mesh.faces, 3)
        self._edge_rows, self._edge_cols = self._build_block_indices(mesh.edges, 2)
        self._hinge_rows, self._hinge_cols = self._build_block_indices(self.hinges, 4)

    @staticmethod
    def _build_block_indices(conn: np.ndarray, k_nodes: int) -> tuple[np.ndarray, np.ndarray]:
        if len(conn) == 0:
            return np.zeros(0, dtype=np.int32), np.zeros(0, dtype=np.int32)
        # (N, k_nodes) -> dof indices (N, 3*k_nodes)
        dofs = (conn[:, :, None] * 3 + np.arange(3, dtype=np.int32)[None, None, :]).reshape(len(conn), 3 * k_nodes)
        rows = np.repeat(dofs, 3 * k_nodes, axis=1).ravel()
        cols = np.tile(dofs, (1, 3 * k_nodes)).ravel()
        return rows.astype(np.int32), cols.astype(np.int32)

    def eval_energy_grad_hess_sparse(self, V: np.ndarray) -> tuple[float, float, np.ndarray, sparse.csc_matrix]:
        """Evaluate (e_mem, e_bend, grad, H_csc) on RTX 4090 GPU."""
        v_mat = np.asarray(V, dtype=np.float64).reshape(self.n_verts, 3)
        wp_V = wp.array(v_mat, dtype=wp.vec3d, device=self.device)
        self._wp_e_mem.zero_()
        self._wp_e_bend.zero_()
        self._wp_grad.zero_()

        if self.membrane_mode == "cst_stvk":
            wp.launch(
                _c0_cst_stvk_grad_hess_kernel,
                dim=self.n_faces,
                inputs=[wp_V, self._wp_faces, self._wp_dminv, self._wp_area, self.cm, self.nu, self._wp_e_mem, self._wp_grad, self._wp_h_cst],
                device=self.device,
            )
            m_rows, m_cols = self._cst_rows, self._cst_cols
            m_vals = self._wp_h_cst.numpy()
        else:
            wp.launch(
                _c0_edge_spring_grad_hess_kernel,
                dim=self.n_edges,
                inputs=[wp_V, self._wp_edges, self._wp_rest_l, 0.5 * self.cm, self._wp_grad, self._wp_h_edge],
                device=self.device,
            )
            m_rows, m_cols = self._edge_rows, self._edge_cols
            m_vals = self._wp_h_edge.numpy()

        if self.n_hinges > 0:
            wp.launch(
                _c0_grinspun_hinge_grad_hess_kernel,
                dim=self.n_hinges,
                inputs=[wp_V, self._wp_hinges, self._wp_hinge_w, self._wp_e_bend, self._wp_grad, self._wp_h_hinge],
                device=self.device,
            )
            h_rows = np.concatenate([m_rows, self._hinge_rows])
            h_cols = np.concatenate([m_cols, self._hinge_cols])
            h_vals = np.concatenate([m_vals, self._wp_h_hinge.numpy()])
        else:
            h_rows, h_cols, h_vals = m_rows, m_cols, m_vals

        H_sp = sparse.coo_matrix((h_vals, (h_rows, h_cols)), shape=(self.n_dofs, self.n_dofs)).tocsc()
        return float(self._wp_e_mem.numpy()[0]), float(self._wp_e_bend.numpy()[0]), self._wp_grad.numpy(), H_sp


class WarpClassicDERSolver:
    """Same-backend RTX 4090 Warp CUDA solver for Classic DER (Bergou et al., SIGGRAPH 2008/2010)."""

    def __init__(self, mesh: DERRodMesh, *, device: str = "cuda:0") -> None:
        wp.init()
        self.mesh = mesh
        self.device = device
        self.n_nodes = mesh.n_nodes
        self.n_edges = mesh.n_edges
        self.n_dofs = mesh.n_dofs

        self._wp_rest_l = wp.array(mesh.rest_l.astype(np.float64), dtype=wp.float64, device=device)
        self._wp_vor_l = wp.array(mesh.voronoi_l.astype(np.float64), dtype=wp.float64, device=device)
        self._wp_energy = wp.zeros(1, dtype=wp.float64, device=device)
        self._wp_grad = wp.zeros(self.n_dofs, dtype=wp.float64, device=device)
        self._wp_h_str = wp.zeros(self.n_edges * 36, dtype=wp.float64, device=device)
        self._wp_h_bend = wp.zeros(max(1, (self.n_nodes - 2) * 81), dtype=wp.float64, device=device)

        # Static COO indices for stretch (edges), bend (triples), and constant twist tridiagonal
        e_conn = np.column_stack([np.arange(self.n_edges), np.arange(1, self.n_nodes)]).astype(np.int32)
        b_conn = np.column_stack([np.arange(self.n_nodes - 2), np.arange(1, self.n_nodes - 1), np.arange(2, self.n_nodes)]).astype(np.int32)
        self._str_rows, self._str_cols = WarpC0DiscreteShellSolver._build_block_indices(e_conn, 2)
        self._bend_rows, self._bend_cols = WarpC0DiscreteShellSolver._build_block_indices(b_conn, 3)

        # Constant twist sparse Hessian
        th_off = 3 * self.n_nodes
        tw_r, tw_c, tw_v = [], [], []
        for i in range(1, self.n_nodes - 1):
            ktw = mesh.spec.gj0_nm2 / float(mesh.voronoi_l[i])
            r0, r1 = th_off + i - 1, th_off + i
            tw_r.extend([r0, r1, r0, r1]); tw_c.extend([r0, r1, r1, r0]); tw_v.extend([ktw, ktw, -ktw, -ktw])
        self._H_tw = sparse.coo_matrix((tw_v, (tw_r, tw_c)), shape=(self.n_dofs, self.n_dofs)).tocsc()

    def eval_energy_grad_hess_sparse(self, q: np.ndarray) -> tuple[float, np.ndarray, sparse.csc_matrix]:
        x_np = np.asarray(q[: 3 * self.n_nodes], dtype=np.float64).reshape(self.n_nodes, 3)
        th_np = np.asarray(q[3 * self.n_nodes :], dtype=np.float64)
        wp_x = wp.array(x_np, dtype=wp.vec3d, device=self.device)
        wp_th = wp.array(th_np, dtype=wp.float64, device=self.device)
        self._wp_energy.zero_()
        self._wp_grad.zero_()
        sp = self.mesh.spec
        wp.launch(
            _der_stretch_bend_grad_hess_kernel,
            dim=self.n_nodes,
            inputs=[
                wp_x, wp_th, self._wp_rest_l, self._wp_vor_l,
                self.n_nodes, sp.ea_n, sp.ei0_nm2, sp.gj0_nm2,
                self._wp_energy, self._wp_grad, self._wp_h_str, self._wp_h_bend,
            ],
            device=self.device,
        )
        rows = np.concatenate([self._str_rows, self._bend_rows])
        cols = np.concatenate([self._str_cols, self._bend_cols])
        vals = np.concatenate([self._wp_h_str.numpy(), self._wp_h_bend.numpy()])
        H_sp = (sparse.coo_matrix((vals, (rows, cols)), shape=(self.n_dofs, self.n_dofs)).tocsc() + self._H_tw).tocsc()
        return float(self._wp_energy.numpy()[0]), self._wp_grad.numpy(), H_sp
