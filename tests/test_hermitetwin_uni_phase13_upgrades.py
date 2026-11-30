"""Phase 13 Verification Tests: Eq. (2) Outer-Wall Contact, 3D Shell 3-Point Indentation, and Dual 1D/2D EWA 3DGS Adjoints."""

from __future__ import annotations

import math

import numpy as np
from scipy import sparse
from scipy.sparse.linalg import splu
import torch

from convert_asset.deformable_v08_hermite.bicubic_hermite_shell import build_hermite_shell_mesh
from convert_asset.hermitetwin_uni import (
    HermiteRodSpec,
    WarpBrazierRodSolver,
    WarpKirchhoffLoveShellSolver,
    build_straight_rod_mesh,
)
from convert_asset.hermitetwin_uni.baselines.cylindrical_shell3d_reference import (
    LockingFreeCylindricalShell3DSolver,
    build_cylindrical_shell_mesh,
)
from convert_asset.hermitetwin_uni.gsplat_c1_renderer import (
    HermiteRodGaussianRenderer,
    HermiteShellGaussianRenderer,
)
from convert_asset.hermitetwin_uni.state_and_basis import DOFS_PER_ROD_NODE


def _render_calibrated_ewa(
    means_3d: torch.Tensor,
    cov_3d: torch.Tensor,
    colors: torch.Tensor,
    opacities: torch.Tensor,
    K: torch.Tensor,
    w2c: torch.Tensor,
    H: int,
    W: int,
) -> torch.Tensor:
    """Minimal self-contained differentiable calibrated-camera EWA 3DGS renderer."""
    dev, dt = means_3d.device, means_3d.dtype
    R_wc, t_wc = w2c[:3, :3], w2c[:3, 3]
    fx, fy, cx, cy = K[0, 0], K[1, 1], K[0, 2], K[1, 2]
    p_cam = means_3d @ R_wc.T + t_wc[None, :]
    z = torch.clamp(p_cam[:, 2], min=0.05)
    inv_z = 1.0 / z
    inv_z2 = inv_z * inv_z
    mu_2d = torch.stack([fx * p_cam[:, 0] * inv_z + cx, fy * p_cam[:, 1] * inv_z + cy], dim=-1)
    G = means_3d.shape[0]
    zeros = torch.zeros(G, device=dev, dtype=dt)
    J = torch.stack(
        [
            torch.stack([fx * inv_z, zeros, -fx * p_cam[:, 0] * inv_z2], dim=-1),
            torch.stack([zeros, fy * inv_z, -fy * p_cam[:, 1] * inv_z2], dim=-1),
        ],
        dim=1,
    )
    JW = torch.matmul(J, R_wc.unsqueeze(0))
    cov_2d = torch.matmul(torch.matmul(JW, cov_3d), JW.transpose(1, 2)) + 0.35 * torch.eye(2, device=dev, dtype=dt).unsqueeze(0)
    order = torch.argsort(z, descending=False)
    mu_s, cov_s, col_s, opa_s = mu_2d[order], cov_2d[order], colors[order], opacities[order]
    a, b, c = cov_s[:, 0, 0], cov_s[:, 0, 1], cov_s[:, 1, 1]
    det = torch.clamp(a * c - b * b, min=1e-6)
    inv_a, inv_b, inv_c = c / det, -b / det, a / det
    ys = torch.arange(H, device=dev, dtype=dt) + 0.5
    xs = torch.arange(W, device=dev, dtype=dt) + 0.5
    gy, gx = torch.meshgrid(ys, xs, indexing="ij")
    rgb_acc = torch.zeros((H, W, 3), device=dev, dtype=dt)
    trans_acc = torch.ones((H, W), device=dev, dtype=dt)
    for start in range(0, G, 128):
        end = min(G, start + 128)
        dx = gx.unsqueeze(0) - mu_s[start:end, 0].view(-1, 1, 1)
        dy = gy.unsqueeze(0) - mu_s[start:end, 1].view(-1, 1, 1)
        maha = inv_a[start:end].view(-1, 1, 1) * dx * dx + 2.0 * inv_b[start:end].view(-1, 1, 1) * dx * dy + inv_c[start:end].view(-1, 1, 1) * dy * dy
        alpha = torch.clamp(opa_s[start:end].view(-1, 1, 1) * torch.exp(-0.5 * torch.clamp(maha, max=30.0)), max=0.99)
        om = torch.clamp(1.0 - alpha, min=1e-4)
        t_loc = torch.cumprod(torch.cat([torch.ones((1, H, W), device=dev, dtype=dt), om[:-1]], dim=0), dim=0)
        w = trans_acc.unsqueeze(0) * t_loc * alpha
        rgb_acc = rgb_acc + torch.einsum("chw,cd->hwd", w, col_s[start:end])
        trans_acc = trans_acc * torch.prod(om, dim=0)
    return torch.clamp(rgb_acc + trans_acc.unsqueeze(-1), 0.0, 1.0)


def test_phase13_outer_wall_contact_gradient_and_shell3d_indentation() -> None:
    """Verify Eq. (2) deformable outer-wall contact gradient (<1e-6 FD) and locking-free 3D shell indentation."""
    r_in, h_m, L_tube, L_span = 0.0065, 0.0015, 0.200, 0.080
    r_out = r_in + h_m
    x_mid = 0.5 * L_tube
    spec = HermiteRodSpec(
        length_m=L_tube, n_elems=16, r_in_m=r_in, r_out_m=r_out,
        youngs_modulus_pa=0.47e6, poissons_ratio=0.495, enable_brazier=True, brazier_model="kink_exact",
    )
    mesh = build_straight_rod_mesh(spec)
    sub_xis = np.linspace(0.125, 0.875, 4)
    h00 = 2.0 * sub_xis**3 - 3.0 * sub_xis**2 + 1.0
    h10 = (sub_xis**3 - 2.0 * sub_xis**2 + sub_xis) * mesh.ds
    h01 = -2.0 * sub_xis**3 + 3.0 * sub_xis**2
    h11 = (sub_xis**3 - sub_xis**2) * mesh.ds
    dh00 = (6.0 * sub_xis**2 - 6.0 * sub_xis) / mesh.ds
    dh10 = 3.0 * sub_xis**2 - 4.0 * sub_xis + 1.0
    dh01 = (-6.0 * sub_xis**2 + 6.0 * sub_xis) / mesh.ds
    dh11 = 3.0 * sub_xis**2 - 2.0 * sub_xis
    k_ind = 2.0e4

    def _eval_top_wall_indenter(q_vec: np.ndarray, z_ind: float) -> tuple[float, np.ndarray]:
        qa = q_vec.reshape(mesh.n_nodes, DOFS_PER_ROD_NODE)
        e_c = 0.0
        g_c = np.zeros(mesh.n_dofs, dtype=np.float64)
        for el in range(mesh.n_elems):
            b0, b1 = el * DOFS_PER_ROD_NODE, (el + 1) * DOFS_PER_ROD_NODE
            x0, t0 = qa[el, 0:3], qa[el, 3:6]
            x1, t1 = qa[el + 1, 0:3], qa[el + 1, 3:6]
            a0_0, a2_0 = qa[el, 7], qa[el, 8]
            a0_1, a2_1 = qa[el + 1, 7], qa[el + 1, 8]
            idxs = [b0 + 0, b0 + 2, b0 + 3, b0 + 5, b0 + 7, b0 + 8, b1 + 0, b1 + 2, b1 + 3, b1 + 5, b1 + 7, b1 + 8]
            for si, xi in enumerate(sub_xis):
                s_q = (el + xi) * mesh.ds
                if abs(s_q - x_mid) >= 0.008:
                    continue
                l0, l1 = 1.0 - xi, xi
                pz = h00[si] * x0[2] + h10[si] * t0[2] + h01[si] * x1[2] + h11[si] * t1[2]
                tx = dh00[si] * x0[0] + dh10[si] * t0[0] + dh01[si] * x1[0] + dh11[si] * t1[0]
                tz = dh00[si] * x0[2] + dh10[si] * t0[2] + dh01[si] * x1[2] + dh11[si] * t1[2]
                nt = math.hypot(tx, tz)
                inv_nt3 = 1.0 / (nt**3)
                d1z = tx / nt
                r_eff = r_out * (1.0 + l0 * a0_0 + l1 * a0_1 + l0 * a2_0 + l1 * a2_1)
                tz_top = pz + r_eff * d1z
                pen = tz_top - z_ind
                if pen > 0.0:
                    dwz_dtx = r_eff * (tz * tz) * inv_nt3
                    dwz_dtz = -r_eff * (tx * tz) * inv_nt3
                    jz = np.array([
                        dwz_dtx * dh00[si], h00[si] + dwz_dtz * dh00[si],
                        dwz_dtx * dh10[si], h10[si] + dwz_dtz * dh10[si],
                        r_out * d1z * l0, r_out * d1z * l0,
                        dwz_dtx * dh01[si], h01[si] + dwz_dtz * dh01[si],
                        dwz_dtx * dh11[si], h11[si] + dwz_dtz * dh11[si],
                        r_out * d1z * l1, r_out * d1z * l1,
                    ], dtype=np.float64)
                    e_c += 0.5 * k_ind * pen * pen
                    g_c[idxs] += (k_ind * pen) * jz
        return e_c, g_c

    q_t = mesh.rest_q.copy()
    qa_t = q_t.reshape(mesh.n_nodes, DOFS_PER_ROD_NODE)
    qa_t[:, 2] -= 0.002 * np.sin(math.pi * np.linspace(0, 1, mesh.n_nodes))
    qa_t[:, 5] += 0.08 * np.cos(math.pi * np.linspace(0, 1, mesh.n_nodes))
    qa_t[:, 8] = -0.15
    _, g_an = _eval_top_wall_indenter(q_t, r_out - 0.004)
    nz = np.flatnonzero(np.abs(g_an) > 1e-12)
    assert len(nz) >= 12
    g_fd = np.zeros_like(g_an)
    eps = 1e-7
    for idx in nz:
        qp = q_t.copy(); qp[idx] += eps
        qm = q_t.copy(); qm[idx] -= eps
        ep, _ = _eval_top_wall_indenter(qp, r_out - 0.004)
        em, _ = _eval_top_wall_indenter(qm, r_out - 0.004)
        g_fd[idx] = (ep - em) / (2.0 * eps)
    rel_err = float(np.linalg.norm(g_an[nz] - g_fd[nz]) / np.linalg.norm(g_fd[nz]))
    assert rel_err < 1e-6, f"Outer-wall contact gradient FD error too large: {rel_err}"

    # Verify independent locking-free 3D cylindrical shell produces clean finite elastic energy & gradient at nu=0.495
    sh_mesh = build_cylindrical_shell_mesh(length_m=L_tube, mean_radius_m=0.5 * (r_in + r_out), thickness_m=h_m, n_z=24, n_theta=16)
    sh_sol = LockingFreeCylindricalShell3DSolver(sh_mesh, youngs_modulus_pa=0.47e6, poissons_ratio=0.495, enable_wall_contact=True)
    V_def = sh_mesh.rest_V.copy()
    mid_mask = np.abs(V_def[:, 0] - x_mid) < 0.015
    V_def[mid_mask & (V_def[:, 2] > 0.0), 2] -= 0.0012
    em, eb, ec, g_s, H_s = sh_sol.eval_energy_grad_hess(V_def, need_hess=True)
    assert math.isfinite(em + eb + ec) and (em + eb) > 0.0
    assert np.all(np.isfinite(g_s)) and H_s is not None and H_s.shape == (sh_mesh.n_dofs, sh_mesh.n_dofs)


def test_phase13_dual_1d_2d_calibrated_ewa_3dgs_photometric_adjoint() -> None:
    """Verify one-solve implicit adjoint dL_RGB / d(theta) against central FD (<0.5%) on BOTH 1D rod and 2D shell."""
    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    K_cam = torch.tensor([[260.0, 0.0, 80.0], [0.0, 260.0, 60.0], [0.0, 0.0, 1.0]], device=device, dtype=torch.float64)

    # 1. 1D Hollow Rod EWA RGB Implicit Adjoint
    spec_r = HermiteRodSpec(length_m=0.20, n_elems=8, r_in_m=0.006, r_out_m=0.008, youngs_modulus_pa=1.5e6, poissons_ratio=0.45, brazier_model="kink_exact")
    mesh_r = build_straight_rod_mesh(spec_r)
    sol_r = WarpBrazierRodSolver(mesh_r, device="cuda:0")
    dir_r = list(range(10))
    free_r = np.array([i for i in range(mesh_r.n_dofs) if i >= 10], dtype=np.int64)
    f_ext = np.zeros(mesh_r.n_dofs, dtype=np.float64); f_ext[-10 + 2] = -0.18
    w2c_r = torch.tensor([[1.0, 0.0, 0.0, -0.10], [0.0, 0.0, -1.0, -0.01], [0.0, 1.0, 0.0, 0.34], [0.0, 0.0, 0.0, 1.0]], device=device, dtype=torch.float64)
    ren_r = HermiteRodGaussianRenderer(mesh_r, samples_per_elem=2, n_phi=10, device="cuda:0", dtype=torch.float64)

    def _solve_r(es: float) -> np.ndarray:
        return sol_r.solve_equilibrium(
            mesh_r.rest_q, ext_force=f_ext, dirichlet_dofs=dir_r, dirichlet_vals=mesh_r.rest_q[dir_r],
            param_overrides={"E_scale": es}, max_iters=30, tol=1e-10,
        ).q_final

    q_gt = _solve_r(1.35)
    with torch.no_grad():
        img_gt = _render_calibrated_ewa(*ren_r.build_gaussians(torch.tensor(q_gt, device=device, dtype=torch.float64)), K_cam, w2c_r, 100, 140)
    q_c = _solve_r(1.0)
    q_t = torch.tensor(q_c, device=device, dtype=torch.float64, requires_grad=True)
    img_c = _render_calibrated_ewa(*ren_r.build_gaussians(q_t), K_cam, w2c_r, 100, 140)
    dL_dq = torch.autograd.grad(0.5 * torch.mean((img_c - img_gt) ** 2), q_t)[0].detach().cpu().numpy()
    H_r = sol_r.eval_hessian_fd_banded(q_c, param_overrides={"E_scale": 1.0})
    lam_r = np.linalg.solve(H_r[np.ix_(free_r, free_r)], -dL_dq[free_r])
    _, gp = sol_r.eval_energy_and_grad(q_c, param_overrides={"E_scale": 1.0001}, refresh_frames=True)
    _, gm = sol_r.eval_energy_and_grad(q_c, param_overrides={"E_scale": 0.9999}, refresh_frames=True)
    adj_r = float(np.dot(lam_r, ((gp - gm) / 2e-4)[free_r]))
    with torch.no_grad():
        lp = float(0.5 * torch.mean((_render_calibrated_ewa(*ren_r.build_gaussians(torch.tensor(_solve_r(1.005), device=device, dtype=torch.float64)), K_cam, w2c_r, 100, 140) - img_gt) ** 2).item())
        lm = float(0.5 * torch.mean((_render_calibrated_ewa(*ren_r.build_gaussians(torch.tensor(_solve_r(0.995), device=device, dtype=torch.float64)), K_cam, w2c_r, 100, 140) - img_gt) ** 2).item())
    fd_r = (lp - lm) / 0.01
    assert abs(adj_r - fd_r) / max(abs(fd_r), 1e-12) < 0.005

    # 2. 2D Kirchhoff-Love Tension-Field Shell EWA RGB Implicit Adjoint
    sh_m = build_hermite_shell_mesh(nx=2, ny=2, length_u_m=0.20, length_v_m=0.20, area_density_kg_m2=1.80)
    ren_s = HermiteShellGaussianRenderer(sh_m, gs_nu=10, gs_nv=10, device="cuda:0", dtype=torch.float64)
    pin_s = sorted(set((4 * (iy) + loc) * 3 + c for iy in range(sh_m.ny + 1) for loc in range(4) for c in range(3)))
    free_s = np.array([i for i in range(sh_m.n_vec_dofs * 3) if i not in set(pin_s)], dtype=np.int64)
    eye_s = np.array([0.12, -0.34, 0.24]); tgt_s = np.array([0.10, 0.10, -0.02])
    fwd_s = (tgt_s - eye_s) / np.linalg.norm(tgt_s - eye_s)
    rgt_s = np.cross(fwd_s, np.array([0.0, 0.0, 1.0])); rgt_s /= np.linalg.norm(rgt_s)
    R_wcs = np.vstack([rgt_s, np.cross(fwd_s, rgt_s), fwd_s])
    w2c_np = np.eye(4); w2c_np[:3, :3] = R_wcs; w2c_np[:3, 3] = -R_wcs @ eye_s
    w2c_s = torch.tensor(w2c_np, device=device, dtype=torch.float64)

    def _solve_s(db_v: float) -> np.ndarray:
        ss = WarpKirchhoffLoveShellSolver(sh_m, membrane_rigidity=120.0, bending_rigidity=db_v, poissons_ratio=0.30, compression_scale=0.15, device="cuda:0")
        gu = np.zeros(ss.n_sdof); gu[2::12] = -9.81
        fg = ss.mass_3d_sparse @ gu
        q = sh_m.rest_q.ravel().copy()
        for _ in range(50):
            _, _, g_el, K_el = ss.eval_energy_grad_stiffness_sparse(q.reshape(sh_m.n_vec_dofs, 3), compute_stiffness=True)
            res = (g_el - fg)[free_s]
            if float(np.linalg.norm(res)) < 1e-12:
                break
            q[free_s] += splu((K_el[free_s, :][:, free_s] + 1e-9 * sparse.eye(len(free_s), format="csc")).tocsc()).solve(-res)
        return q

    q_gts = _solve_s(0.0040)
    with torch.no_grad():
        img_gts = _render_calibrated_ewa(*ren_s.build_gaussians(torch.tensor(q_gts, device=device, dtype=torch.float64)), K_cam, w2c_s, 100, 140)
    q_cs = _solve_s(0.0022)
    qs_t = torch.tensor(q_cs, device=device, dtype=torch.float64, requires_grad=True)
    img_cs = _render_calibrated_ewa(*ren_s.build_gaussians(qs_t), K_cam, w2c_s, 100, 140)
    dL_dqs = torch.autograd.grad(0.5 * torch.mean((img_cs - img_gts) ** 2), qs_t)[0].detach().cpu().numpy()
    ss_c = WarpKirchhoffLoveShellSolver(sh_m, membrane_rigidity=120.0, bending_rigidity=0.0022, poissons_ratio=0.30, compression_scale=0.15, device="cuda:0")
    H_s = np.zeros((len(free_s), len(free_s)), dtype=np.float64)
    for k, gi in enumerate(free_s):
        qp = q_cs.copy(); qp[gi] += 1e-6; qm = q_cs.copy(); qm[gi] -= 1e-6
        _, _, gp_q, _ = ss_c.eval_energy_grad_stiffness_sparse(qp.reshape(sh_m.n_vec_dofs, 3), compute_stiffness=False)
        _, _, gm_q, _ = ss_c.eval_energy_grad_stiffness_sparse(qm.reshape(sh_m.n_vec_dofs, 3), compute_stiffness=False)
        H_s[:, k] = (gp_q[free_s] - gm_q[free_s]) / 2e-6
    lam_s = np.linalg.solve(0.5 * (H_s + H_s.T), -dL_dqs[free_s])
    ss_p = WarpKirchhoffLoveShellSolver(sh_m, membrane_rigidity=120.0, bending_rigidity=0.002201, poissons_ratio=0.30, compression_scale=0.15, device="cuda:0")
    ss_m = WarpKirchhoffLoveShellSolver(sh_m, membrane_rigidity=120.0, bending_rigidity=0.002199, poissons_ratio=0.30, compression_scale=0.15, device="cuda:0")
    _, _, gp_d, _ = ss_p.eval_energy_grad_stiffness_sparse(q_cs.reshape(sh_m.n_vec_dofs, 3), compute_stiffness=False)
    _, _, gm_d, _ = ss_m.eval_energy_grad_stiffness_sparse(q_cs.reshape(sh_m.n_vec_dofs, 3), compute_stiffness=False)
    adj_s = float(np.dot(lam_s, ((gp_d - gm_d) / 2e-6)[free_s]))
    with torch.no_grad():
        lps = float(0.5 * torch.mean((_render_calibrated_ewa(*ren_s.build_gaussians(torch.tensor(_solve_s(0.002205), device=device, dtype=torch.float64)), K_cam, w2c_s, 100, 140) - img_gts) ** 2).item())
        lms = float(0.5 * torch.mean((_render_calibrated_ewa(*ren_s.build_gaussians(torch.tensor(_solve_s(0.002195), device=device, dtype=torch.float64)), K_cam, w2c_s, 100, 140) - img_gts) ** 2).item())
    fd_s = (lps - lms) / 1e-5
    assert abs(adj_s - fd_s) / max(abs(fd_s), 1e-12) < 0.005

