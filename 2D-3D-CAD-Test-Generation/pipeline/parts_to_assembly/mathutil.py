"""Rigid-body helpers (4x4 homogeneous, column vectors, millimetres)."""
from __future__ import annotations
import math
import numpy as np


def unit(v) -> np.ndarray:
    v = np.asarray(v, float); n = np.linalg.norm(v)
    return v / n if n > 0 else v


def rot_axis_angle(axis, ang: float) -> np.ndarray:
    a = unit(axis); c, s = math.cos(ang), math.sin(ang); x, y, z = a
    return np.array([[c + x * x * (1 - c), x * y * (1 - c) - z * s, x * z * (1 - c) + y * s],
                     [y * x * (1 - c) + z * s, c + y * y * (1 - c), y * z * (1 - c) - x * s],
                     [z * x * (1 - c) - y * s, z * y * (1 - c) + x * s, c + z * z * (1 - c)]])


def rot_between(a, b) -> np.ndarray:
    """Smallest proper rotation taking unit a to unit b."""
    a, b = unit(a), unit(b); c = float(np.dot(a, b))
    if c > 1 - 1e-12: return np.eye(3)
    if c < -1 + 1e-12:
        t = np.array([1.0, 0, 0]) if abs(a[0]) < 0.9 else np.array([0, 1.0, 0])
        return rot_axis_angle(unit(np.cross(a, t)), math.pi)
    v = np.cross(a, b); s = np.linalg.norm(v); k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k * ((1 - c) / (s * s))


def T_from(R, t) -> np.ndarray:
    T = np.eye(4); T[:3, :3] = R; T[:3, 3] = t; return T


def apply_pt(T, p) -> np.ndarray:
    return T[:3, :3] @ np.asarray(p, float) + T[:3, 3]


def apply_dir(T, d) -> np.ndarray:
    return T[:3, :3] @ np.asarray(d, float)


def inv(T) -> np.ndarray:
    R = T[:3, :3]; t = T[:3, 3]; return T_from(R.T, -R.T @ t)


def is_rotation(R, tol=1e-6) -> bool:
    return np.allclose(R @ R.T, np.eye(3), atol=tol) and abs(np.linalg.det(R) - 1) < tol


def line_distance(p1, u1, p2, u2) -> float:
    """distance between two parallel lines (assumes parallel)."""
    d = np.asarray(p2, float) - np.asarray(p1, float); u = unit(u1)
    return float(np.linalg.norm(d - np.dot(d, u) * u))


def angle_deg(a, b) -> float:
    return math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(unit(a), unit(b)))))))
