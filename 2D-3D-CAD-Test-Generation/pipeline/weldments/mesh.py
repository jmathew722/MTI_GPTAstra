"""STL reading and independent mesh checks (no CAD, no trimesh dependency).

The exported STL is parsed here, not trusted: triangle count, finite coordinates, bounds,
degenerate triangles, signed volume and disconnected components. STL is unitless, so the unit is
*inferred by comparing against the native bounding box* and recorded (never assumed).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

import numpy as np

KNOWN_UNITS = {"m": 1.0, "mm": 1000.0, "cm": 100.0, "inch": 1 / 0.0254}   # per meter


class MeshError(Exception):
    pass


def read_stl(path: Path) -> np.ndarray:
    """Triangles as an (n, 3, 3) float64 array. Binary and ASCII."""
    data = Path(path).read_bytes()
    if len(data) < 15:
        raise MeshError("STL is empty or truncated")
    if len(data) >= 84:
        (n,) = struct.unpack("<I", data[80:84])
        if 84 + 50 * n == len(data):
            rec = np.frombuffer(data, dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]),
                                count=n, offset=84)
            return rec["v"].astype(np.float64)
    text = data.decode("ascii", errors="replace")
    if not text.lstrip().startswith("solid"):
        raise MeshError("not an STL (neither binary size match nor ASCII 'solid')")
    verts = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("vertex"):
            verts.append([float(x) for x in s.split()[1:4]])
    if not verts or len(verts) % 3:
        raise MeshError("ASCII STL has no complete triangles")
    return np.array(verts, dtype=np.float64).reshape(-1, 3, 3)


@dataclass
class MeshStats:
    triangles: int = 0
    finite: bool = True
    degenerate: int = 0
    bounds_min: list[float] = field(default_factory=list)
    bounds_max: list[float] = field(default_factory=list)
    extents: list[float] = field(default_factory=list)
    volume: float = 0.0              # |signed volume| in mesh units^3
    components: int = 0
    closed: Optional[bool] = None    # every edge shared by exactly two triangles

    def to_dict(self) -> dict:
        return asdict(self)


def stats(tri: np.ndarray, *, tol: float = 1e-9) -> MeshStats:
    s = MeshStats(triangles=int(len(tri)))
    if len(tri) == 0:
        s.finite = False
        return s
    s.finite = bool(np.isfinite(tri).all())
    if not s.finite:
        return s
    flat = tri.reshape(-1, 3)
    s.bounds_min, s.bounds_max = flat.min(0).tolist(), flat.max(0).tolist()
    s.extents = (flat.max(0) - flat.min(0)).tolist()
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    area2 = np.linalg.norm(cross, axis=1)
    scale = max(max(s.extents), 1e-12)
    s.degenerate = int((area2 <= tol * scale * scale).sum())
    s.volume = float(abs(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6.0))
    # connectivity by welded vertices (rounded to a fraction of the model size)
    q = max(scale * 1e-7, 1e-12)
    key = np.round(flat / q).astype(np.int64)
    _, inv = np.unique(key, axis=0, return_inverse=True)
    inv = inv.reshape(-1, 3)
    parent = list(range(int(inv.max()) + 1))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for a, b, c in inv:
        ra, rb, rc = find(int(a)), find(int(b)), find(int(c))
        parent[rb] = ra
        parent[find(rc)] = ra
    s.components = len({find(int(v)) for v in inv.ravel()})
    edges = np.sort(np.concatenate([inv[:, [0, 1]], inv[:, [1, 2]], inv[:, [2, 0]]]), axis=1)
    _, counts = np.unique(edges, axis=0, return_counts=True)
    s.closed = bool((counts == 2).all())
    return s


def infer_units(mesh_extents: list[float], native_extents_m: list[float], rel_tol: float = 2e-3) -> Optional[str]:
    """The unit whose scale maps the native box (meters) onto the mesh extents, or None."""
    a = sorted(mesh_extents)
    b = sorted(native_extents_m)
    for name, per_m in KNOWN_UNITS.items():
        if all(abs(x - y * per_m) <= rel_tol * max(1e-9, abs(x)) + 1e-6 for x, y in zip(a, b)):
            return name
    return None


def write_binary_stl(path: Path, tri: np.ndarray, header: str = "SolidFlow weldment") -> None:
    tri = np.asarray(tri, dtype=np.float32).reshape(-1, 3, 3)
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    n = np.divide(n, ln, out=np.zeros_like(n), where=ln > 0)
    rec = np.zeros(len(tri), dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
    rec["n"], rec["v"] = n, tri
    with open(path, "wb") as f:
        f.write(header.encode("ascii", "replace")[:80].ljust(80, b" "))
        f.write(struct.pack("<I", len(tri)))
        f.write(rec.tobytes())
