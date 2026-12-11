"""Rigid transforms for assemblies (right-handed, millimetres, radians).

A pose is a position (mm) and a proper rotation matrix (orthonormal, det +1). Nothing here mirrors: a matrix with det -1 is rejected, never "fixed".
SolidWorks stores a component transform as 16 doubles (9 rotation, 3 translation in METERS, scale, 3 spare); the conversion functions below are the only place
the two conventions meet (the layout is checked against the live API by pipeline.assembly.probe, not assumed).
"""
from __future__ import annotations

import math
from typing import Iterable, Optional, Sequence

import numpy as np

ROT_TOL = 1e-6


class TransformError(ValueError):
    pass


def identity() -> np.ndarray:
    return np.eye(3)


def is_proper_rotation(R: Sequence[Sequence[float]], tol: float = ROT_TOL) -> bool:
    M = np.asarray(R, dtype=float)
    if M.shape != (3, 3) or not np.all(np.isfinite(M)):
        return False
    return bool(np.allclose(M @ M.T, np.eye(3), atol=tol * 10) and abs(np.linalg.det(M) - 1.0) <= tol * 10)


def check_rotation(R: Sequence[Sequence[float]]) -> np.ndarray:
    M = np.asarray(R, dtype=float)
    if not is_proper_rotation(M):
        raise TransformError("not a proper rotation (orthonormal with determinant +1); mirrors are never applied implicitly")
    return M


def normalize_rotation(R: Sequence[Sequence[float]], tol: float = 1e-3) -> np.ndarray:
    """Snap a nearly-orthonormal matrix (a rounding artefact, e.g. read back from CAD) onto the nearest proper rotation; a real mirror or shear still raises."""
    M = np.asarray(R, dtype=float)
    if M.shape != (3, 3) or not np.all(np.isfinite(M)):
        raise TransformError("rotation must be a finite 3x3 matrix")
    if not (np.allclose(M @ M.T, np.eye(3), atol=tol) and abs(np.linalg.det(M) - 1.0) <= tol):
        raise TransformError("matrix is not within tolerance of a proper rotation")
    U, _, Vt = np.linalg.svd(M)
    out = U @ Vt
    if np.linalg.det(out) < 0:
        raise TransformError("matrix is a reflection")
    return out


def skew(w: Sequence[float]) -> np.ndarray:
    x, y, z = w
    return np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]], dtype=float)


def exp_rotvec(w: Sequence[float]) -> np.ndarray:
    """Rotation matrix of a rotation vector (axis * angle), Rodrigues."""
    w = np.asarray(w, dtype=float)
    th = float(np.linalg.norm(w))
    if th < 1e-12:
        return np.eye(3) + skew(w)
    K = skew(w / th)
    return np.eye(3) + math.sin(th) * K + (1 - math.cos(th)) * (K @ K)


def log_rotvec(R: Sequence[Sequence[float]]) -> np.ndarray:
    M = np.asarray(R, dtype=float)
    c = max(-1.0, min(1.0, (np.trace(M) - 1.0) / 2.0))
    th = math.acos(c)
    if th < 1e-12:
        return np.zeros(3)
    if abs(th - math.pi) < 1e-6:
        # axis from the symmetric part
        A = (M + np.eye(3)) / 2.0
        k = int(np.argmax(np.diag(A)))
        v = A[:, k] / math.sqrt(max(A[k, k], 1e-18))
        return v / np.linalg.norm(v) * th
    v = np.array([M[2, 1] - M[1, 2], M[0, 2] - M[2, 0], M[1, 0] - M[0, 1]]) / (2 * math.sin(th))
    return v * th


def rot_x(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], dtype=float)


def rot_y(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], dtype=float)


def rot_z(a: float) -> np.ndarray:
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], dtype=float)


def rot_axis_angle(axis: Sequence[float], angle: float) -> np.ndarray:
    a = np.asarray(axis, dtype=float)
    n = float(np.linalg.norm(a))
    if n < 1e-12:
        raise TransformError("rotation axis has zero length")
    return exp_rotvec(a / n * angle)


class Pose:
    """position (mm) + rotation (3x3). ``p_world = R @ p_local + position``."""

    __slots__ = ("position", "R")

    def __init__(self, position: Iterable[float] = (0.0, 0.0, 0.0), R: Optional[Sequence[Sequence[float]]] = None):
        self.position = np.asarray(list(position), dtype=float)
        if self.position.shape != (3,) or not np.all(np.isfinite(self.position)):
            raise TransformError("position must be three finite numbers")
        self.R = np.eye(3) if R is None else check_rotation(R)

    @classmethod
    def unchecked(cls, position: np.ndarray, R: np.ndarray) -> "Pose":
        """For the solver's inner loop only: ``R`` is a product of rotations the solver itself built (exp map x a validated rotation), so the proper-rotation check
        is skipped. Never use it for input data: a mirror from a plan is rejected by the normal constructor."""
        o = cls.__new__(cls)
        o.position, o.R = position, R
        return o

    def apply_point(self, p: Sequence[float]) -> np.ndarray:
        return self.R @ np.asarray(p, dtype=float) + self.position

    def apply_dir(self, d: Sequence[float]) -> np.ndarray:
        return self.R @ np.asarray(d, dtype=float)

    def compose(self, other: "Pose") -> "Pose":
        """``self`` applied after ``other``: x -> self(other(x))."""
        return Pose(self.R @ other.position + self.position, self.R @ other.R)

    def inverse(self) -> "Pose":
        Rt = self.R.T
        return Pose(-(Rt @ self.position), Rt)

    def as_dict(self) -> dict:
        return {"position": [float(x) for x in self.position], "rotation": [[float(x) for x in row] for row in self.R]}

    @staticmethod
    def from_dict(d: dict) -> "Pose":
        return Pose(d.get("position", (0, 0, 0)), d.get("rotation"))

    def matrix4(self) -> np.ndarray:
        M = np.eye(4)
        M[:3, :3] = self.R
        M[:3, 3] = self.position
        return M

    def close_to(self, other: "Pose", pos_tol: float = 1e-6, rot_tol: float = 1e-6) -> bool:
        return bool(np.linalg.norm(self.position - other.position) <= pos_tol and np.linalg.norm(self.R - other.R) <= rot_tol)

    def __repr__(self) -> str:
        return f"Pose(position={self.position.round(6).tolist()}, R={self.R.round(6).tolist()})"


# ---------------------------------------------------------------- SOLIDWORKS array <-> Pose
def pose_to_sw_array(pose: Pose, scale: float = 1.0) -> list[float]:
    """16 doubles in the order SOLIDWORKS' ``IMathTransform.ArrayData`` uses (METERS): 9 rotation, 3 translation, scale, 3 spare. Which matrix layout (row- or
    column-major) the 9 numbers follow is decided once, by the live probe (``SW_ROTATION_ROW_MAJOR``)."""
    R = pose.R if SW_ROTATION_ROW_MAJOR else pose.R.T
    flat = [float(x) for x in R.reshape(9)]
    t = [float(x) / 1000.0 for x in pose.position]
    return flat + t + [float(scale), 0.0, 0.0, 0.0]


def pose_from_sw_array(arr: Sequence[float]) -> Pose:
    if len(arr) < 13:
        raise TransformError("a SOLIDWORKS transform array has 16 values")
    R = np.asarray(arr[:9], dtype=float).reshape(3, 3)
    if not SW_ROTATION_ROW_MAJOR:
        R = R.T
    scale = float(arr[12]) if arr[12] else 1.0
    return Pose([float(arr[9]) * 1000.0 / scale, float(arr[10]) * 1000.0 / scale, float(arr[11]) * 1000.0 / scale], normalize_rotation(R))


# UNVERIFIED default until ``pipeline.assembly.probe`` has run against the installed SOLIDWORKS: the probe places a component rotated +90 deg about Z and reads
# ``ArrayData`` back, then records the layout it saw in docs/assembly/RESEARCH_LOG.md. The worker refuses to build when the probe has not confirmed this flag.
SW_ROTATION_ROW_MAJOR = True
