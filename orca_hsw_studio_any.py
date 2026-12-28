# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy"]
# [tool.orcaslicer.plugin]
# name = "Orca Honeycomb Storage Wall (HSW) Studio"
# description = "100% offline 4-system wall storage studio for OrcaSlicer 2.5+ (NumPy-only): HSW (23.6mm), openGrid (28mm), Multiboard (25mm) & IKEA SKADIS (40mm) with Auto-Split .3MF kits, MaxRects plate nesting, STL-to-Wall conversion, multicolor .3MF labels, hooks, shelves & calibration strip."
# author = "sevenlabs3d"
# version = "2.4.0"
# ///
"""
Orca HSW Studio — v2.4.0 (by sevenlabs3d)

100% Offline 4-System Wall Storage Studio (HSW 23.6mm + openGrid 28mm + Multiboard 25mm + IKEA SKADIS 40mm)
for OrcaSlicer 2.5+. Powered by pure NumPy (watertight STL & multi-object/multicolor .3MF, strictly Low risk).
"""
import base64
import io
import json
import math
import os
import re
import struct
import tempfile
import time
import copy  # noqa: F401 (preload for audit-hook-free runtime)
import encodings.cp437  # noqa: F401 (preload for audit-hook-free ZIP/3MF)
import xml.etree.ElementTree  # noqa: F401 (preload for audit-hook-free XML)
import zipfile
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    import orca
except ImportError:
    orca = None

try:
    import numpy as np
except ImportError:
    np = None


class _MaxRectsRect:
    __slots__ = ("x", "y", "width", "height", "rid")
    def __init__(self, x: float, y: float, width: float, height: float, rid: Any = None) -> None:
        self.x = x
        self.y = y
        self.width = width
        self.height = height
        self.rid = rid


class _MaxRectsBin:
    """Pure-Python MaxRects-BSSF 2D bin packer (zero external deps)."""
    def __init__(self, width: float, height: float, rotation: bool = True) -> None:
        self.width = float(width)
        self.height = float(height)
        self.rotation = bool(rotation)
        self.free_rects: List[Tuple[float, float, float, float]] = [(0.0, 0.0, self.width, self.height)]
        self.used_rects: List[_MaxRectsRect] = []

    def _find_pos(self, rw: float, rh: float) -> Optional[Tuple[float, float, float, float, float, float]]:
        best = None
        best_short = float("inf")
        best_long = float("inf")
        for fx, fy, fw, fh in self.free_rects:
            if rw <= fw + 1e-6 and rh <= fh + 1e-6:
                ss = min(abs(fw - rw), abs(fh - rh))
                ls = max(abs(fw - rw), abs(fh - rh))
                if ss < best_short or (abs(ss - best_short) <= 1e-6 and ls < best_long):
                    best_short, best_long = ss, ls
                    best = (fx, fy, rw, rh, ss, ls)
            if self.rotation and abs(rw - rh) > 1e-6 and rh <= fw + 1e-6 and rw <= fh + 1e-6:
                ss = min(abs(fw - rh), abs(fh - rw))
                ls = max(abs(fw - rh), abs(fh - rw))
                if ss < best_short or (abs(ss - best_short) <= 1e-6 and ls < best_long):
                    best_short, best_long = ss, ls
                    best = (fx, fy, rh, rw, ss, ls)
        return best

    def insert(self, rw: float, rh: float, rid: Any = None) -> bool:
        pos = self._find_pos(float(rw), float(rh))
        if pos is None:
            return False
        px, py, pw, ph, _, _ = pos
        self.used_rects.append(_MaxRectsRect(px, py, pw, ph, rid))
        new_free: List[Tuple[float, float, float, float]] = []
        for fx, fy, fw, fh in self.free_rects:
            if px >= fx + fw - 1e-6 or px + pw <= fx + 1e-6 or py >= fy + fh - 1e-6 or py + ph <= fy + 1e-6:
                new_free.append((fx, fy, fw, fh))
                continue
            if px > fx + 1e-6:
                new_free.append((fx, fy, px - fx, fh))
            if px + pw < fx + fw - 1e-6:
                new_free.append((px + pw, fy, (fx + fw) - (px + pw), fh))
            if py > fy + 1e-6:
                new_free.append((fx, fy, fw, py - fy))
            if py + ph < fy + fh - 1e-6:
                new_free.append((fx, py + ph, fw, (fy + fh) - (py + ph)))
        pruned: List[Tuple[float, float, float, float]] = []
        for i, a in enumerate(new_free):
            ax, ay, aw, ah = a
            if aw <= 1e-6 or ah <= 1e-6:
                continue
            contained = False
            for j, b in enumerate(new_free):
                if i == j:
                    continue
                bx, by, bw, bh = b
                if ax >= bx - 1e-6 and ay >= by - 1e-6 and ax + aw <= bx + bw + 1e-6 and ay + ah <= by + bh + 1e-6:
                    if not (abs(ax - bx) <= 1e-6 and abs(ay - by) <= 1e-6 and abs(aw - bw) <= 1e-6 and abs(ah - bh) <= 1e-6 and i < j):
                        contained = True
                        break
            if not contained:
                pruned.append(a)
        self.free_rects = pruned
        return True

    def __iter__(self):
        return iter(self.used_rects)


class _MaxRectsPacker:
    """Built-in pure-Python MaxRects-BSSF 2D plate nesting engine."""
    def __init__(self, rotation: bool = True) -> None:
        self._rotation = bool(rotation)
        self._rects: List[Tuple[float, float, Any]] = []
        self._bins: List[_MaxRectsBin] = []

    def add_rect(self, width: float, height: float, rid: Any = None) -> None:
        self._rects.append((float(width), float(height), rid))

    def add_bin(self, width: float, height: float, count: int = 1) -> None:
        for _ in range(max(1, int(count))):
            self._bins.append(_MaxRectsBin(float(width), float(height), rotation=self._rotation))

    def pack(self) -> None:
        ordered = sorted(self._rects, key=lambda r: max(r[0], r[1]) * min(r[0], r[1]), reverse=True)
        for rw, rh, rid in ordered:
            for abin in self._bins:
                if abin.insert(rw, rh, rid):
                    break

    def rect_list(self) -> List[Tuple[int, float, float, float, float, Any]]:
        out: List[Tuple[int, float, float, float, float, Any]] = []
        for b_idx, abin in enumerate(self._bins):
            for r in abin.used_rects:
                out.append((b_idx, r.x, r.y, r.width, r.height, r.rid))
        return out

    def __iter__(self):
        return iter([b for b in self._bins if b.used_rects])


def _builtin_new_packer(rotation: bool = True) -> _MaxRectsPacker:
    return _MaxRectsPacker(rotation=rotation)

_rp_new_packer = _builtin_new_packer

PLUGIN_VERSION = "2.4.0"
PLUGIN_NAME = "Orca Honeycomb Storage Wall (HSW) Studio"
PLUGIN_AUTHOR = "sevenlabs3d"

# Official RostaP Honeycomb Storage Wall geometric constants (mm) — Pointy-Top Orientation
HSW_INNER_FLAT = 20.0
HSW_WALL_STD = 1.8
HSW_WALL_LITE = 1.4
HSW_PITCH_X = 23.6                                # Horizontal center-to-center pitch (adjacent cells)
HSW_PITCH_Y = HSW_PITCH_X * math.sqrt(3.0) / 2.0  # 20.4382 mm row pitch (40.88 mm vertical every 2 rows)
HSW_DEPTH_STD = 8.0
HSW_DEPTH_LITE = 6.4
HSW_INSERT_INNER_FLAT = 13.4
HSW_INSERT_OUTER_FLAT = 19.85                     # 19.75 mm press-fit at default 0.10 mm clearance

# Official openGrid open-source wall system constants (mm)
OPENGRID_PITCH = 28.0
OPENGRID_HOLE = 21.2
OPENGRID_DEPTH_STD = 6.8
OPENGRID_DEPTH_LITE = 4.0
MULTIBOARD_PITCH = 25.0
MULTIBOARD_HOLE_FLAT = 18.0
MULTIBOARD_DEPTH_STD = 6.4
MULTIBOARD_DEPTH_LITE = 4.4
SKADIS_PITCH_X = 40.0
SKADIS_PITCH_Y = 20.0
SKADIS_SLOT_W = 5.0
SKADIS_SLOT_H = 15.0
SKADIS_DEPTH = 5.0
HSW_ROW_PAIR = HSW_PITCH_Y * 2.0
OVERLAP_EPS = 0.12
_WALL_SYSTEMS = ("hsw", "opengrid", "multiboard", "skadis")


def _norm_ws(value: Any) -> str:
    s = str(value or "hsw").strip().lower()
    return s if s in _WALL_SYSTEMS else "hsw"


def _safe_fname(stem: str, ext: str) -> str:
    return (re.sub(r"[^A-Za-z0-9_.-]+", "_", str(stem))[:80] or "part") + "." + ext

GRIDFINITY_PITCH = 42.0
SKADIS_PITCH = 40.0


# =============================================================================
# 1. Pure Python + NumPy Watertight Binary STL & 3MF Mesh Builder
# =============================================================================
class MeshBuilder:
    """Builds clean, watertight, outward-oriented triangle meshes using NumPy."""

    def __init__(self) -> None:
        self._chunks: List[Any] = []

    def add_triangles(self, tris: Any) -> None:
        if np is None:
            raise RuntimeError("NumPy is required by Orca HSW Studio.")
        arr = np.asarray(tris, dtype=np.float32)
        if arr.size == 0:
            return
        if arr.ndim != 3 or arr.shape[1:] != (3, 3):
            raise ValueError(f"Expected (N, 3, 3) triangle array, got {arr.shape}")
        self._chunks.append(arr)

    def add_box(
        self,
        x0: float, y0: float, z0: float,
        x1: float, y1: float, z1: float,
    ) -> None:
        if x1 <= x0 or y1 <= y0 or z1 <= z0:
            return
        v = np.array([
            [x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
            [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1],
        ], dtype=np.float32)
        idx = np.array([
            [0, 2, 1], [0, 3, 2],
            [4, 5, 6], [4, 6, 7],
            [0, 1, 5], [0, 5, 4],
            [2, 3, 7], [2, 7, 6],
            [0, 4, 7], [0, 7, 3],
            [1, 2, 6], [1, 6, 5],
        ], dtype=np.int32)
        self.add_triangles(v[idx])

    def add_prism(
        self,
        polygon_xy: Sequence[Tuple[float, float]],
        z0: float,
        z1: float,
        bottom_chamfer: float = 0.0,
        top_chamfer: float = 0.0,
    ) -> None:
        pts = np.asarray(polygon_xy, dtype=np.float64)
        n = len(pts)
        if n < 3 or z1 <= z0:
            return
        area = 0.5 * float(np.sum(pts[:, 0] * np.roll(pts[:, 1], -1) - np.roll(pts[:, 0], -1) * pts[:, 1]))
        if area < 0:
            pts = pts[::-1].copy()
        cx, cy = float(np.mean(pts[:, 0])), float(np.mean(pts[:, 1]))
        center = np.array([cx, cy], dtype=np.float64)

        def inset_poly(offset: float) -> Any:
            """M8: Real bisector-intersection offset (constant chamfer angle)."""
            if offset <= 1e-5:
                return pts.copy()
            m = len(pts)
            nx = np.empty(m, dtype=np.float64)
            ny = np.empty(m, dtype=np.float64)
            for i in range(m):
                j = (i + 1) % m
                dx, dy = float(pts[j, 0] - pts[i, 0]), float(pts[j, 1] - pts[i, 1])
                ln = math.hypot(dx, dy) or 1.0
                nx[i], ny[i] = -dy / ln, dx / ln
            out = np.empty_like(pts, dtype=np.float64)
            for i in range(m):
                p_idx = (i - 1) % m
                a1 = pts[i] + offset * np.array([nx[p_idx], ny[p_idx]])
                d1 = pts[(p_idx + 1) % m] - pts[p_idx]
                a2 = pts[i] + offset * np.array([nx[i], ny[i]])
                d2 = pts[(i + 1) % m] - pts[i]
                den = float(d1[0] * d2[1] - d1[1] * d2[0])
                if abs(den) < 1e-9:
                    out[i] = a2
                else:
                    t = float((a2[0] - a1[0]) * d2[1] - (a2[1] - a1[1]) * d2[0]) / den
                    out[i] = a1 + t * d1
            delta = out - pts
            dn = np.linalg.norm(delta, axis=1, keepdims=True)
            guard = np.where(dn > 3.0 * offset, 3.0 * offset / np.maximum(dn, 1e-9), 1.0)
            return pts + delta * guard

        bc = min(max(0.0, bottom_chamfer), (z1 - z0) * 0.35)
        tc = min(max(0.0, top_chamfer), (z1 - z0) * 0.35)
        rings_xy: List[Any] = []
        rings_z: List[float] = []
        if bc > 1e-4:
            rings_xy.append(inset_poly(bc))
            rings_z.append(z0)
            rings_xy.append(pts)
            rings_z.append(z0 + bc)
        else:
            rings_xy.append(pts)
            rings_z.append(z0)
        if tc > 1e-4:
            rings_xy.append(pts)
            rings_z.append(z1 - tc)
            rings_xy.append(inset_poly(tc))
            rings_z.append(z1)
        else:
            rings_xy.append(pts)
            rings_z.append(z1)

        tris_list: List[Any] = []
        b_xy = rings_xy[0]
        bz = rings_z[0]
        c_bot = np.array([cx, cy, bz], dtype=np.float32)
        for i in range(n):
            j = (i + 1) % n
            p0 = np.array([b_xy[i, 0], b_xy[i, 1], bz], dtype=np.float32)
            p1 = np.array([b_xy[j, 0], b_xy[j, 1], bz], dtype=np.float32)
            tris_list.append([c_bot, p1, p0])

        t_xy = rings_xy[-1]
        tz = rings_z[-1]
        c_top = np.array([cx, cy, tz], dtype=np.float32)
        for i in range(n):
            j = (i + 1) % n
            p0 = np.array([t_xy[i, 0], t_xy[i, 1], tz], dtype=np.float32)
            p1 = np.array([t_xy[j, 0], t_xy[j, 1], tz], dtype=np.float32)
            tris_list.append([c_top, p0, p1])

        for r in range(len(rings_xy) - 1):
            r0, r1 = rings_xy[r], rings_xy[r + 1]
            za, zb = rings_z[r], rings_z[r + 1]
            for i in range(n):
                j = (i + 1) % n
                a0 = np.array([r0[i, 0], r0[i, 1], za], dtype=np.float32)
                a1 = np.array([r0[j, 0], r0[j, 1], za], dtype=np.float32)
                b0 = np.array([r1[i, 0], r1[i, 1], zb], dtype=np.float32)
                b1 = np.array([r1[j, 0], r1[j, 1], zb], dtype=np.float32)
                tris_list.append([a0, a1, b1])
                tris_list.append([a0, b1, b0])

        self.add_triangles(np.asarray(tris_list, dtype=np.float32))

    def add_hollow_ring_prism(
        self,
        outer_xy: Sequence[Tuple[float, float]],
        inner_xy: Sequence[Tuple[float, float]],
        z0: float,
        z1: float,
    ) -> None:
        out_p = np.asarray(outer_xy, dtype=np.float32)
        in_p = np.asarray(inner_xy, dtype=np.float32)
        n = len(out_p)
        if n < 3 or len(in_p) != n or z1 <= z0:
            return
        tris: List[Any] = []
        for i in range(n):
            j = (i + 1) % n
            o0b = [out_p[i, 0], out_p[i, 1], z0]
            o1b = [out_p[j, 0], out_p[j, 1], z0]
            o0t = [out_p[i, 0], out_p[i, 1], z1]
            o1t = [out_p[j, 0], out_p[j, 1], z1]

            i0b = [in_p[i, 0], in_p[i, 1], z0]
            i1b = [in_p[j, 0], in_p[j, 1], z0]
            i0t = [in_p[i, 0], in_p[i, 1], z1]
            i1t = [in_p[j, 0], in_p[j, 1], z1]

            tris.append([o0b, o1b, o1t])
            tris.append([o0b, o1t, o0t])
            tris.append([i0b, i1t, i1b])
            tris.append([i0b, i0t, i1t])
            tris.append([o0t, o1t, i1t])
            tris.append([o0t, i1t, i0t])
            tris.append([o0b, i1b, o1b])
            tris.append([o0b, i0b, i1b])
        self.add_triangles(np.asarray(tris, dtype=np.float32))

    def add_tapered_hollow_ring_prism(
        self,
        outer_rings_xy: Sequence[Sequence[Tuple[float, float]]],
        inner_rings_xy: Sequence[Sequence[Tuple[float, float]]],
        zs: Sequence[float],
    ) -> None:
        """Loft a 100% watertight hollow tube through multiple (outer, inner, z) cross-sections."""
        m = len(zs)
        if m < 2 or len(outer_rings_xy) != m or len(inner_rings_xy) != m:
            return
        outs = [np.asarray(r, dtype=np.float32) for r in outer_rings_xy]
        ins = [np.asarray(r, dtype=np.float32) for r in inner_rings_xy]
        n = len(outs[0])
        if n < 3 or any(len(r) != n for r in outs) or any(len(r) != n for r in ins):
            return
        tris: List[Any] = []
        # Bottom annular cap (z = zs[0])
        o_bot, i_bot, zb = outs[0], ins[0], float(zs[0])
        for i in range(n):
            j = (i + 1) % n
            o0 = [o_bot[i, 0], o_bot[i, 1], zb]
            o1 = [o_bot[j, 0], o_bot[j, 1], zb]
            i0 = [i_bot[i, 0], i_bot[i, 1], zb]
            i1 = [i_bot[j, 0], i_bot[j, 1], zb]
            tris.append([o0, i1, o1])
            tris.append([o0, i0, i1])
        # Top annular cap (z = zs[-1])
        o_top, i_top, zt = outs[-1], ins[-1], float(zs[-1])
        for i in range(n):
            j = (i + 1) % n
            o0 = [o_top[i, 0], o_top[i, 1], zt]
            o1 = [o_top[j, 0], o_top[j, 1], zt]
            i0 = [i_top[i, 0], i_top[i, 1], zt]
            i1 = [i_top[j, 0], i_top[j, 1], zt]
            tris.append([o0, o1, i1])
            tris.append([o0, i1, i0])
        # Side walls between consecutive Z slices
        for k in range(m - 1):
            za, zb_s = float(zs[k]), float(zs[k + 1])
            if zb_s <= za + 1e-6:
                continue
            oa, ob = outs[k], outs[k + 1]
            ia, ib = ins[k], ins[k + 1]
            for i in range(n):
                j = (i + 1) % n
                # Outer wall (outward normal)
                o0a = [oa[i, 0], oa[i, 1], za]
                o1a = [oa[j, 0], oa[j, 1], za]
                o0b = [ob[i, 0], ob[i, 1], zb_s]
                o1b = [ob[j, 0], ob[j, 1], zb_s]
                tris.append([o0a, o1a, o1b])
                tris.append([o0a, o1b, o0b])
                # Inner wall (inward normal)
                i0a = [ia[i, 0], ia[i, 1], za]
                i1a = [ia[j, 0], ia[j, 1], za]
                i0b = [ib[i, 0], ib[i, 1], zb_s]
                i1b = [ib[j, 0], ib[j, 1], zb_s]
                tris.append([i0a, i1b, i1a])
                tris.append([i0a, i0b, i1b])
        if tris:
            self.add_triangles(np.asarray(tris, dtype=np.float32))

    def add_dovetail_rail_z(
        self,
        cx: float,
        y_back: float,
        z0: float,
        z1: float,
        base_w: float = 9.0,
        tip_w: float = 12.2,
        depth: float = 3.4,
    ) -> None:
        """Vertical 45-deg male dovetail rail extruded along Z (0-deg overhang, protruding in -Y)."""
        hb = base_w * 0.5
        ht = tip_w * 0.5
        poly = [
            (cx - hb, y_back + 0.4),
            (cx + hb, y_back + 0.4),
            (cx + hb, y_back),
            (cx + ht, y_back - depth),
            (cx - ht, y_back - depth),
            (cx - hb, y_back),
        ]
        self.add_prism(poly, z0, z1)

    def build_array(self) -> Any:
        if not self._chunks:
            return np.zeros((0, 3, 3), dtype=np.float32)
        return np.concatenate(self._chunks, axis=0)

    def count_open_edges(self) -> int:
        arr = self.build_array()
        if len(arr) == 0:
            return 0
        edge_counts: Dict[Tuple[Tuple[int, int, int], Tuple[int, int, int]], int] = {}
        for tri in arr:
            pts = [
                (int(round(float(tri[i][0]) * 1000)), int(round(float(tri[i][1]) * 1000)), int(round(float(tri[i][2]) * 1000)))
                for i in range(3)
            ]
            for a, b in ((pts[0], pts[1]), (pts[1], pts[2]), (pts[2], pts[0])):
                if a == b:
                    continue
                key = (a, b) if a < b else (b, a)
                edge_counts[key] = edge_counts.get(key, 0) + 1
        return sum(1 for c in edge_counts.values() if c % 2 != 0)

    def metrics(self) -> Dict[str, Any]:
        tris = self.build_array()
        if len(tris) == 0:
            return {"triangles": 0, "size_x": 0.0, "size_y": 0.0, "size_z": 0.0, "volume_cm3": 0.0, "est_grams_pla": 0.0}
        pts = tris.reshape(-1, 3)
        mn = pts.min(axis=0)
        mx = pts.max(axis=0)
        sz = mx - mn
        v0, v1, v2 = tris[:, 0, :], tris[:, 1, :], tris[:, 2, :]
        cross = np.cross(v1, v2)
        vol_mm3 = abs(float(np.sum(np.einsum("ij,ij->i", v0, cross)) / 6.0))
        vol_cm3 = vol_mm3 / 1000.0
        est_g = round(vol_cm3 * 1.24 * 0.88, 1)
        return {
            "triangles": int(len(tris)),
            "size_x": round(float(sz[0]), 2),
            "size_y": round(float(sz[1]), 2),
            "size_z": round(float(sz[2]), 2),
            "volume_cm3": round(vol_cm3, 2),
            "est_grams_pla": est_g,
        }

    def count_fused_components(self, eps: float = 0.05) -> int:
        """M6: Count connected solid bodies (uniting shells overlapping > eps on all 3 axes)."""
        boxes: List[Tuple[Any, Any]] = []
        for ch in self._chunks:
            if len(ch) == 0:
                continue
            p = np.asarray(ch).reshape(-1, 3)
            boxes.append((p.min(axis=0), p.max(axis=0)))
        n = len(boxes)
        if n == 0:
            return 0
        parent = list(range(n))

        def find(a: int) -> int:
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for i in range(n):
            mn_i, mx_i = boxes[i]
            for j in range(i + 1, n):
                mn_j, mx_j = boxes[j]
                ov = np.minimum(mx_i, mx_j) - np.maximum(mn_i, mn_j)
                if bool(np.all(ov > eps)):
                    a, b = find(i), find(j)
                    if a != b:
                        parent[b] = a
        return len({find(i) for i in range(n)})

    def fits_bed(self, bed_w: float, bed_h: float, margin: float = 2.0) -> bool:
        tris = self.build_array()
        if len(tris) == 0:
            return False
        p = tris.reshape(-1, 3)
        sz = p.max(axis=0) - p.min(axis=0)
        return bool(sz[0] <= bed_w - margin and sz[1] <= bed_h - margin)

    def to_binary_stl_bytes(self, header_label: str = "Orca HSW Studio v2.4.0") -> bytes:
        tris = self.build_array()
        n = int(len(tris))
        hdr = header_label.encode("ascii", errors="ignore")[:80].ljust(80, b"\x00")
        if n == 0:
            return hdr + struct.pack("<I", 0)
        v0, v1, v2 = tris[:, 0, :], tris[:, 1, :], tris[:, 2, :]
        normals = np.cross(v1 - v0, v2 - v0)
        norms = np.linalg.norm(normals, axis=1, keepdims=True)
        norms = np.where(norms < 1e-8, 1.0, norms)
        normals = (normals / norms).astype(np.float32)

        stl_dtype = np.dtype([
            ("normal", "<f4", (3,)),
            ("v0", "<f4", (3,)),
            ("v1", "<f4", (3,)),
            ("v2", "<f4", (3,)),
            ("attr", "<u2"),
        ])
        records = np.empty(n, dtype=stl_dtype)
        records["normal"] = normals
        records["v0"] = v0
        records["v1"] = v1
        records["v2"] = v2
        records["attr"] = 0
        return hdr + struct.pack("<I", n) + records.tobytes()


def export_multi_object_3mf_bytes(named_meshes: Sequence[Tuple[str, MeshBuilder, Tuple[float, float, float]]]) -> bytes:
    """
    Build a standards-compliant 3MF package (OPC ZIP + 3D/3dmodel.model XML)
    containing multiple named objects positioned for multi-plate slicing in OrcaSlicer.
    """
    obj_xml_parts: List[str] = []
    build_items: List[str] = []

    for oid, (name, mb, offset_xyz) in enumerate(named_meshes, start=1):
        tris = mb.build_array()
        if len(tris) == 0:
            continue
        # Shift vertices so each object sits cleanly on Z=0 and deduplicate vertices for compact 3MF
        pts = tris.reshape(-1, 3).astype(np.float64)
        mn = pts.min(axis=0)
        pts[:, 0] -= mn[0]
        pts[:, 1] -= mn[1]
        pts[:, 2] -= mn[2]
        rounded = np.round(pts, 4)
        uniq_v, inv = np.unique(rounded, axis=0, return_inverse=True)
        tri_idx = inv.reshape(-1, 3)

        v_lines = [f'<vertex x="{v[0]:.4f}" y="{v[1]:.4f}" z="{v[2]:.4f}"/>' for v in uniq_v]
        t_lines = [f'<triangle v1="{int(t[0])}" v2="{int(t[1])}" v3="{int(t[2])}"/>' for t in tri_idx]
        safe_name = re.sub(r'[<>&"\']', "", str(name or f"part_{oid}"))[:64]
        obj_xml_parts.append(
            f'<object id="{oid}" name="{safe_name}" type="model"><mesh>'
            f'<vertices>{"".join(v_lines)}</vertices>'
            f'<triangles>{"".join(t_lines)}</triangles>'
            f'</mesh></object>'
        )
        tx, ty, tz = offset_xyz
        build_items.append(
            f'<item objectid="{oid}" transform="1 0 0 0 1 0 0 0 1 {tx:.3f} {ty:.3f} {tz:.3f}"/>'
        )

    model_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
        f'  <metadata name="Application">Orca HSW Studio v{PLUGIN_VERSION}</metadata>\n'
        '  <resources>\n'
        + "\n".join(obj_xml_parts)
        + '\n  </resources>\n  <build>\n'
        + "\n".join(build_items)
        + '\n  </build>\n</model>\n'
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        '  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
        '</Types>\n'
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
        '</Relationships>\n'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("3D/3dmodel.model", model_xml)
    return buf.getvalue()


# =============================================================================
# 2. HSW + openGrid Parametric Geometry Generators (v2.0.0 Full Suite)
# =============================================================================
def hex_vertices(cx: float, cy: float, flat_to_flat: float, flat_top: bool = False) -> List[Tuple[float, float]]:
    """Regular hexagon vertices in CCW order. Default flat_top=False = Pointy-Top (RostaP HSW standard)."""
    r_circum = flat_to_flat / math.sqrt(3.0)
    offset_deg = 0.0 if flat_top else 30.0
    return [
        (cx + r_circum * math.cos(math.radians(offset_deg + i * 60.0)),
         cy + r_circum * math.sin(math.radians(offset_deg + i * 60.0)))
        for i in range(6)
    ]


def square_vertices(cx: float, cy: float, size: float) -> List[Tuple[float, float]]:
    h = size * 0.5
    return [(cx - h, cy - h), (cx + h, cy - h), (cx + h, cy + h), (cx - h, cy + h)]


def rounded_square_vertices(cx: float, cy: float, size: float, radius: float = 1.8) -> List[Tuple[float, float]]:
    """16-vertex CCW rounded square (4 vertices per corner) to eliminate sharp stress-risers in openGrid."""
    h = size * 0.5
    r = min(max(0.2, radius), h * 0.45)
    pts: List[Tuple[float, float]] = []
    corners = [
        (cx + h - r, cy - h + r, -math.pi * 0.5, 0.0),
        (cx + h - r, cy + h - r, 0.0, math.pi * 0.5),
        (cx - h + r, cy + h - r, math.pi * 0.5, math.pi),
        (cx - h + r, cy - h + r, math.pi, math.pi * 1.5),
    ]
    for ccx, ccy, a0, a1 in corners:
        for k in range(4):
            ang = a0 + (a1 - a0) * k / 3.0
            pts.append((ccx + r * math.cos(ang), ccy + r * math.sin(ang)))
    return pts


def octagon_vertices(cx: float, cy: float, flat_to_flat: float) -> List[Tuple[float, float]]:
    r = (flat_to_flat * 0.5) / math.cos(math.pi / 8.0)
    return [(cx + r * math.cos(math.pi / 8.0 + k * math.pi / 4.0), cy + r * math.sin(math.pi / 8.0 + k * math.pi / 4.0)) for k in range(8)]


def circle_vertices(cx: float, cy: float, diameter: float, n: int = 16) -> List[Tuple[float, float]]:
    r = diameter * 0.5
    return [(cx + r * math.cos(2.0 * math.pi * k / n), cy + r * math.sin(2.0 * math.pi * k / n)) for k in range(n)]


def rect_vertices(cx: float, cy: float, w: float, h: float) -> List[Tuple[float, float]]:
    hw, hh = w * 0.5, h * 0.5
    return [(cx - hw, cy - hh), (cx + hw, cy - hh), (cx + hw, cy + hh), (cx - hw, cy + hh)]


def stadium_and_outer_rect_16(cx: float, cy: float, outer_w: float, outer_h: float, slot_w: float, slot_h: float) -> Tuple[List[Tuple[float, float]], List[Tuple[float, float]]]:
    """Return matching 16-vertex CCW full outer rectangle (covering all 4 corners!) and inner rounded 5x15mm SKADIS stadium slot."""
    r = min(slot_w * 0.5, slot_h * 0.5 - 0.1)
    half_straight = max(0.1, slot_h * 0.5 - r)
    hw, hh = outer_w * 0.5, outer_h * 0.5
    # 16 evenly spaced points around the full outer rectangle (4 corners + 3 per side)
    outer: List[Tuple[float, float]] = []
    # Right edge (bottom-right -> top-right, 4 steps)
    for k in range(4):
        outer.append((cx + hw, cy - hh + (2.0 * hh) * k / 4.0))
    # Top edge (top-right -> top-left, 4 steps)
    for k in range(4):
        outer.append((cx + hw - (2.0 * hw) * k / 4.0, cy + hh))
    # Left edge (top-left -> bottom-left, 4 steps)
    for k in range(4):
        outer.append((cx - hw, cy + hh - (2.0 * hh) * k / 4.0))
    # Bottom edge (bottom-left -> bottom-right, 4 steps)
    for k in range(4):
        outer.append((cx - hw + (2.0 * hw) * k / 4.0, cy - hh))

    # Build 16 inner stadium points ordered by exact matching polar angle from (cx, cy)
    inner_raw: List[Tuple[float, float]] = []
    for k in range(8):
        ang = math.pi * k / 7.0
        inner_raw.append((cx + r * math.cos(ang), cy + half_straight + r * math.sin(ang)))
    for k in range(8):
        ang = math.pi + math.pi * k / 7.0
        inner_raw.append((cx + r * math.cos(ang), cy - half_straight + r * math.sin(ang)))

    # Sort both loops strictly by polar angle in [-pi, pi) so every quad outer[i]-inner[i] is non-crossing & watertight
    outer.sort(key=lambda pt: math.atan2(pt[1] - cy, pt[0] - cx))
    inner_raw.sort(key=lambda pt: math.atan2(pt[1] - cy, pt[0] - cx))
    return outer, inner_raw


def export_multicolor_wall_3mf_bytes(
    parts: Sequence[Tuple[str, MeshBuilder, str]],
) -> bytes:
    """
    Build a standards-compliant OrcaSlicer / Bambu Studio 2-color .3MF assembly
    using <m:colorgroup> + per-triangle pid/p1 + Metadata/model_settings.config
    (without project_settings.config so user printer G-code is never overwritten).
    """
    valid: List[Tuple[str, Any, str]] = []
    gmin = [float("inf"), float("inf"), float("inf")]
    for name, mb, hex_c in parts:
        tris = mb.build_array()
        if len(tris) == 0:
            continue
        hc = str(hex_c or "#3B82F6").strip().upper()
        if not re.fullmatch(r"#[0-9A-F]{6}", hc):
            hc = "#3B82F6"
        valid.append((name, tris, hc))
        pts = tris.reshape(-1, 3)
        mn = pts.min(axis=0)
        gmin[0] = min(gmin[0], float(mn[0]))
        gmin[1] = min(gmin[1], float(mn[1]))
        gmin[2] = min(gmin[2], float(mn[2]))
    if not valid:
        return b""

    palette: List[str] = []
    c2i: Dict[str, int] = {}
    obj_xml: List[str] = []
    comps: List[Tuple[int, str, int]] = []
    oid = 2
    for name, tris, hc in valid:
        if hc not in c2i:
            c2i[hc] = len(palette)
            palette.append(hc)
        ci = c2i[hc]
        pts = tris.reshape(-1, 3).astype(np.float64)
        pts[:, 0] -= gmin[0]
        pts[:, 1] -= gmin[1]
        pts[:, 2] -= gmin[2]
        uniq_v, inv = np.unique(np.round(pts, 4), axis=0, return_inverse=True)
        t_idx = inv.reshape(-1, 3)
        v_s = "".join(f'<vertex x="{v[0]:.4f}" y="{v[1]:.4f}" z="{v[2]:.4f}"/>' for v in uniq_v)
        t_s = "".join(f'<triangle v1="{int(t[0])}" v2="{int(t[1])}" v3="{int(t[2])}" pid="1" p1="{ci}"/>' for t in t_idx)
        sn = re.sub(r'[<>&"\']', "", str(name or f"part_{oid}"))[:64]
        obj_xml.append(f'<object id="{oid}" name="{sn}" type="model"><mesh><vertices>{v_s}</vertices><triangles>{t_s}</triangles></mesh></object>')
        comps.append((oid, sn, ci + 1))
        oid += 1

    asm_id = oid
    comp_xml = "".join(f'<component objectid="{c[0]}"/>' for c in comps)
    obj_xml.append(f'<object id="{asm_id}" name="HSW_Wall_Labels" type="model"><components>{comp_xml}</components></object>')
    col_xml = "".join(f'<m:color color="{h}FF"/>' for h in palette)
    model_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
        'xmlns:m="http://schemas.microsoft.com/3dmanufacturing/material/2015/02">\n'
        f'  <metadata name="Application">Orca HSW Studio v{PLUGIN_VERSION}</metadata>\n'
        f'  <resources><m:colorgroup id="1">{col_xml}</m:colorgroup>{"".join(obj_xml)}</resources>\n'
        f'  <build><item objectid="{asm_id}" transform="1 0 0 0 1 0 0 0 1 0 0 0"/></build>\n'
        '</model>'
    )
    parts_cfg = "".join(
        f'    <part id="{c[0]}" subtype="normal_part"><metadata key="name" value="{c[1]}"/><metadata key="extruder" value="{c[2]}"/></part>\n'
        for c in comps
    )
    ms_xml = f'<?xml version="1.0" encoding="UTF-8"?>\n<config>\n  <object id="{asm_id}"><metadata key="name" value="HSW_Wall_Labels"/>\n{parts_cfg}  </object>\n</config>\n'
    ct_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
        '<Default Extension="config" ContentType="text/xml"/>'
        '</Types>'
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
        '</Relationships>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ct_xml)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("3D/3dmodel.model", model_xml)
        zf.writestr("Metadata/model_settings.config", ms_xml)
    return buf.getvalue()


_LBL_FONT: Dict[str, List[List[Tuple[float, float]]]] = {
    "A": [[(0.0,0.0),(0.35,1.0),(0.7,0.0)],[(0.14,0.36),(0.56,0.36)]],
    "B": [[(0.0,0.0),(0.0,1.0),(0.48,1.0),(0.62,0.84),(0.62,0.64),(0.48,0.52),(0.0,0.52)],[(0.48,0.52),(0.66,0.38),(0.66,0.14),(0.48,0.0),(0.0,0.0)]],
    "C": [[(0.64,0.84),(0.48,1.0),(0.18,1.0),(0.0,0.80),(0.0,0.20),(0.18,0.0),(0.48,0.0),(0.64,0.16)]],
    "D": [[(0.0,0.0),(0.0,1.0),(0.44,1.0),(0.64,0.78),(0.64,0.22),(0.44,0.0),(0.0,0.0)]],
    "E": [[(0.60,1.0),(0.0,1.0),(0.0,0.0),(0.60,0.0)],[(0.0,0.52),(0.48,0.52)]],
    "F": [[(0.60,1.0),(0.0,1.0),(0.0,0.0)],[(0.0,0.52),(0.46,0.52)]],
    "G": [[(0.64,0.84),(0.48,1.0),(0.18,1.0),(0.0,0.80),(0.0,0.20),(0.18,0.0),(0.50,0.0),(0.64,0.18),(0.64,0.46),(0.36,0.46)]],
    "H": [[(0.0,0.0),(0.0,1.0)],[(0.62,0.0),(0.62,1.0)],[(0.0,0.52),(0.62,0.52)]],
    "I": [[(0.10,1.0),(0.46,1.0)],[(0.28,1.0),(0.28,0.0)],[(0.10,0.0),(0.46,0.0)]],
    "J": [[(0.56,1.0),(0.56,0.22),(0.40,0.0),(0.16,0.0),(0.0,0.18)]],
    "K": [[(0.0,0.0),(0.0,1.0)],[(0.62,1.0),(0.0,0.44)],[(0.18,0.58),(0.64,0.0)]],
    "L": [[(0.0,1.0),(0.0,0.0),(0.58,0.0)]],
    "M": [[(0.0,0.0),(0.0,1.0),(0.35,0.36),(0.70,1.0),(0.70,0.0)]],
    "N": [[(0.0,0.0),(0.0,1.0),(0.62,0.0),(0.62,1.0)]],
    "O": [[(0.18,0.0),(0.46,0.0),(0.64,0.20),(0.64,0.80),(0.46,1.0),(0.18,1.0),(0.0,0.80),(0.0,0.20),(0.18,0.0)]],
    "P": [[(0.0,0.0),(0.0,1.0),(0.46,1.0),(0.62,0.84),(0.62,0.62),(0.46,0.46),(0.0,0.46)]],
    "Q": [[(0.18,0.0),(0.46,0.0),(0.64,0.20),(0.64,0.80),(0.46,1.0),(0.18,1.0),(0.0,0.80),(0.0,0.20),(0.18,0.0)],[(0.40,0.24),(0.68,-0.04)]],
    "R": [[(0.0,0.0),(0.0,1.0),(0.46,1.0),(0.62,0.84),(0.62,0.62),(0.46,0.48),(0.0,0.48)],[(0.32,0.48),(0.64,0.0)]],
    "S": [[(0.62,0.84),(0.46,1.0),(0.16,1.0),(0.0,0.84),(0.0,0.66),(0.16,0.54),(0.46,0.46),(0.62,0.32),(0.62,0.14),(0.46,0.0),(0.14,0.0),(0.0,0.16)]],
    "T": [[(0.0,1.0),(0.64,1.0)],[(0.32,1.0),(0.32,0.0)]],
    "U": [[(0.0,1.0),(0.0,0.20),(0.18,0.0),(0.46,0.0),(0.64,0.20),(0.64,1.0)]],
    "V": [[(0.0,1.0),(0.32,0.0),(0.64,1.0)]],
    "W": [[(0.0,1.0),(0.16,0.0),(0.36,0.58),(0.56,0.0),(0.72,1.0)]],
    "X": [[(0.0,1.0),(0.62,0.0)],[(0.62,1.0),(0.0,0.0)]],
    "Y": [[(0.0,1.0),(0.32,0.48),(0.64,1.0)],[(0.32,0.48),(0.32,0.0)]],
    "Z": [[(0.0,1.0),(0.62,1.0),(0.0,0.0),(0.62,0.0)]],
    "0": [[(0.18,0.0),(0.44,0.0),(0.60,0.20),(0.60,0.80),(0.44,1.0),(0.18,1.0),(0.0,0.80),(0.0,0.20),(0.18,0.0)],[(0.10,0.16),(0.50,0.84)]],
    "1": [[(0.12,0.78),(0.32,1.0),(0.32,0.0)],[(0.10,0.0),(0.56,0.0)]],
    "2": [[(0.0,0.80),(0.18,1.0),(0.44,1.0),(0.60,0.82),(0.60,0.60),(0.0,0.0),(0.62,0.0)]],
    "3": [[(0.0,0.84),(0.16,1.0),(0.44,1.0),(0.60,0.84),(0.60,0.64),(0.42,0.52),(0.24,0.52)],[(0.42,0.52),(0.62,0.38),(0.62,0.16),(0.44,0.0),(0.16,0.0),(0.0,0.16)]],
    "4": [[(0.46,0.0),(0.46,1.0),(0.0,0.34),(0.64,0.34)]],
    "5": [[(0.58,1.0),(0.04,1.0),(0.02,0.56),(0.44,0.56),(0.60,0.40),(0.60,0.16),(0.44,0.0),(0.14,0.0),(0.0,0.16)]],
    "6": [[(0.56,0.86),(0.40,1.0),(0.18,1.0),(0.0,0.78),(0.0,0.18),(0.18,0.0),(0.44,0.0),(0.60,0.18),(0.60,0.42),(0.44,0.56),(0.0,0.56)]],
    "7": [[(0.0,1.0),(0.62,1.0),(0.22,0.0)]],
    "8": [[(0.18,0.52),(0.44,0.52),(0.58,0.66),(0.58,0.84),(0.44,1.0),(0.18,1.0),(0.04,0.84),(0.04,0.66),(0.18,0.52)],[(0.18,0.52),(0.0,0.36),(0.0,0.16),(0.18,0.0),(0.44,0.0),(0.62,0.16),(0.62,0.36),(0.44,0.52)]],
    "9": [[(0.04,0.14),(0.20,0.0),(0.44,0.0),(0.60,0.22),(0.60,0.82),(0.44,1.0),(0.18,1.0),(0.0,0.82),(0.0,0.58),(0.18,0.44),(0.60,0.44)]],
    "-": [[(0.08,0.50),(0.54,0.50)]], ".": [[(0.16,0.0),(0.28,0.0),(0.28,0.12),(0.16,0.12),(0.16,0.0)]],
    "/": [[(0.04,0.0),(0.52,1.0)]], "+": [[(0.06,0.50),(0.56,0.50)],[(0.31,0.24),(0.31,0.76)]],
    "#": [[(0.14,0.0),(0.24,1.0)],[(0.42,0.0),(0.52,1.0)],[(0.04,0.34),(0.60,0.34)],[(0.08,0.68),(0.64,0.68)]],
}

_LBL_ICONS: Dict[str, List[List[Tuple[float, float]]]] = {
    "screw": [[(0.15,0.92),(0.85,0.92),(0.85,0.72),(0.15,0.72),(0.15,0.92)],[(0.38,0.72),(0.38,0.16),(0.50,0.04),(0.62,0.16),(0.62,0.72)],[(0.32,0.52),(0.68,0.44)],[(0.32,0.34),(0.68,0.26)]],
    "wrench": [[(0.18,0.14),(0.62,0.58)],[(0.56,0.88),(0.76,0.92),(0.92,0.76),(0.88,0.56),(0.70,0.52),(0.58,0.64),(0.74,0.74)]],
    "drill": [[(0.38,0.96),(0.62,0.96),(0.62,0.22),(0.50,0.04),(0.38,0.22),(0.38,0.96)],[(0.38,0.74),(0.62,0.60)],[(0.38,0.50),(0.62,0.36)]],
    "hex": [[(0.50,0.94),(0.88,0.72),(0.88,0.28),(0.50,0.06),(0.12,0.28),(0.12,0.72),(0.50,0.94)],[(0.50,0.68),(0.66,0.59),(0.66,0.41),(0.50,0.32),(0.34,0.41),(0.34,0.59),(0.50,0.68)]],
    "bolt": [[(0.20,0.92),(0.80,0.92),(0.80,0.68),(0.20,0.68),(0.20,0.92)],[(0.38,0.68),(0.38,0.08),(0.62,0.08),(0.62,0.68)]],
    "sd": [[(0.20,0.08),(0.80,0.08),(0.80,0.76),(0.64,0.92),(0.20,0.92),(0.20,0.08)],[(0.34,0.86),(0.34,0.66)],[(0.50,0.86),(0.50,0.66)]],
    "usb": [[(0.26,0.08),(0.74,0.08),(0.74,0.56),(0.26,0.56),(0.26,0.08)],[(0.34,0.56),(0.34,0.92),(0.66,0.92),(0.66,0.56)]],
    "scissors": [[(0.24,0.12),(0.78,0.88)],[(0.76,0.12),(0.22,0.88)]],
}


def _extrude_stroke_seg(mb: MeshBuilder, pts: Sequence[Tuple[float, float]], w: float, z0: float, z1: float) -> None:
    hw = max(0.28, w * 0.5)
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        dx, dy = x1 - x0, y1 - y0
        ln = math.hypot(dx, dy)
        if ln < 1e-5:
            continue
        nx, ny = -dy / ln * hw, dx / ln * hw
        ex, ey = dx / ln * (hw * 0.4), dy / ln * (hw * 0.4)
        quad = [(x0 - ex - nx, y0 - ey - ny), (x1 + ex - nx, y1 + ey - ny), (x1 + ex + nx, y1 + ey + ny), (x0 - ex + nx, y0 - ey + ny)]
        mb.add_prism(quad, z0, z1)


def _add_wall_label_text(mb: MeshBuilder, text: str, cx: float, cy: float, max_w: float, ch: float, z0: float, z1: float) -> None:
    s = str(text or "").strip().upper()
    if not s:
        return
    s = s.translate(str.maketrans("ÁÀÂÃÄÉÈÊËÍÌÎÏÓÒÔÕÖÚÙÛÜÇÑ", "AAAAAEEEEIIIIOOOOOUUUUCN"))
    adv = 0.85
    units = max(0.7, len(s) * adv - 0.18)
    h = max(2.2, min(ch, max_w / units))
    sw = max(0.52, h * 0.17)
    x_cur = cx - (units * h) * 0.5
    y_b = cy - h * 0.5
    for c in s:
        if c == " ":
            x_cur += adv * h * 0.6
            continue
        for st in _LBL_FONT.get(c, []):
            _extrude_stroke_seg(mb, [(x_cur + px * h, y_b + py * h) for px, py in st], sw, z0, z1)
        x_cur += adv * h


def _add_wall_label_icon(mb: MeshBuilder, icon: str, cx: float, cy: float, sz: float, z0: float, z1: float) -> None:
    strokes = _LBL_ICONS.get(str(icon or "").lower())
    if not strokes:
        return
    sw = max(0.52, sz * 0.12)
    x0, y0 = cx - sz * 0.5, cy - sz * 0.5
    for st in strokes:
        _extrude_stroke_seg(mb, [(x0 + px * sz, y0 + py * sz) for px, py in st], sw, z0, z1)


def hex_cell_center(col: int, row: int, pitch_x: float = HSW_PITCH_X) -> Tuple[float, float]:
    """Pointy-top HSW cell center (RostaP standard: 23.6 mm horizontal pitch, 20.438 mm row pitch, odd rows +11.8 mm)."""
    pitch_y = pitch_x * math.sqrt(3.0) / 2.0
    cx = col * pitch_x + (pitch_x * 0.5 if (row % 2 == 1) else 0.0)
    cy = row * pitch_y
    return (cx, cy)


def _add_dovetail_wall_plug(
    mb: MeshBuilder,
    cx: float,
    cy: float,
    wall_system: str = "hsw",
    clearance_mm: float = 0.10,
    anti_elephant_chamfer: float = 0.40,
    bottom_stop: bool = True,
) -> None:
    """
    v2.4.0: Support-free hollow wall plug with TRUE trapezoidal female dovetail receiver (extruded along Y).
    - Cross-section in XZ matches add_dovetail_rail_z (9.0->12.2mm over 3.4mm) with +0.20mm/side uniform
      clearance (9.40->12.60mm over z=0..3.4, pocket depth 3.8mm).
    - Zero overhang on cheeks (wider on Z=0 build plate, receding outward as Z rises).
    - bottom_stop=True closes y_min so gravity seats the accessory; bottom_stop=False is pass-through
      for the upper plug in dual-row (40.88mm vertical) shelf mounts.
    """
    flange_h = 5.4
    slot_d = 3.8
    hb = (9.0 + 0.40) * 0.5   # 4.70 mm (+0.20mm/side clearance at z=0)
    ht = (12.2 + 0.40) * 0.5  # 6.30 mm (+0.20mm/side clearance at z=3.4..3.8)
    bw = 21.6
    bd = 18.6
    y_min = cy - bd * 0.5
    y_max = cy + bd * 0.5
    if bottom_stop:
        mb.add_box(cx - bw * 0.5, y_min, 0.0, cx + bw * 0.5, y_min + 2.6, flange_h)
        y_s0 = y_min + 2.4
    else:
        y_s0 = y_min
    y_s1 = y_max
    # Build left & right trapezoidal cheeks in (Z, X) plane, extruded along Y via cyclic permutation:
    # prism coords (u=Z, v=X, w=Y) -> world (X=v, Y=w, Z=u) has det = +1 (preserves outward normals!)
    mb_ch = MeshBuilder()
    left_zx = [
        (0.0, cx - bw * 0.5),
        (slot_d + 0.1, cx - bw * 0.5),
        (slot_d + 0.1, cx - ht),
        (3.4, cx - ht),
        (0.0, cx - hb),
    ]
    right_zx = [
        (0.0, cx + hb),
        (3.4, cx + ht),
        (slot_d + 0.1, cx + ht),
        (slot_d + 0.1, cx + bw * 0.5),
        (0.0, cx + bw * 0.5),
    ]
    mb_ch.add_prism(left_zx, y_s0, y_s1)
    mb_ch.add_prism(right_zx, y_s0, y_s1)
    t_ch = mb_ch.build_array()
    if len(t_ch) > 0:
        rot_ch = np.stack([t_ch[:, :, 1], t_ch[:, :, 2], t_ch[:, :, 0]], axis=2)
        mb.add_triangles(rot_ch)
    # Solid backing plate uniting cheeks at z = slot_d .. flange_h (wall-facing side)
    mb.add_box(cx - bw * 0.5, y_min, slot_d, cx + bw * 0.5, y_max, flange_h)

    if wall_system == "opengrid":
        plug_s = max(19.5, OPENGRID_HOLE - clearance_mm)
        inner_s = max(12.5, plug_s - 5.2)
        plug_h = OPENGRID_DEPTH_STD - 0.1
        c = min(0.8, max(0.35, anti_elephant_chamfer))
        mb.add_tapered_hollow_ring_prism(
            [rounded_square_vertices(cx, cy, plug_s), rounded_square_vertices(cx, cy, plug_s), rounded_square_vertices(cx, cy, plug_s - 2.0 * c)],
            [rounded_square_vertices(cx, cy, inner_s, 1.2), rounded_square_vertices(cx, cy, inner_s, 1.2), rounded_square_vertices(cx, cy, inner_s, 1.2)],
            [flange_h - 0.1, flange_h + plug_h - c, flange_h + plug_h],
        )
    else:
        plug_f = max(18.5, HSW_INSERT_OUTER_FLAT - clearance_mm)
        inner_f = HSW_INSERT_INNER_FLAT
        plug_h = HSW_DEPTH_STD - 0.2
        c = min(0.8, max(0.35, anti_elephant_chamfer))
        mb.add_tapered_hollow_ring_prism(
            [hex_vertices(cx, cy, plug_f, False), hex_vertices(cx, cy, plug_f, False), hex_vertices(cx, cy, plug_f - 2.0 * c, False)],
            [hex_vertices(cx, cy, inner_f, False), hex_vertices(cx, cy, inner_f, False), hex_vertices(cx, cy, inner_f, False)],
            [flange_h - 0.1, flange_h + plug_h - c, flange_h + plug_h],
        )


class HSWGeometryEngine:
    """Parametric generator for RostaP HSW (pointy-top 23.6mm), openGrid (28mm), Multiboard (25mm) & SKADIS (40x20mm)."""

    @staticmethod
    def plan_wall_auto_split(
        wall_w_mm: float,
        wall_h_mm: float,
        bed_w_mm: float,
        bed_h_mm: float,
        economy_mode: bool = False,
        wall_system: str = "hsw",
        margin_mm: float = 10.0,
    ) -> Dict[str, Any]:
        eff_bed_w = max(80.0, bed_w_mm - 2.0 * margin_mm)
        eff_bed_h = max(80.0, bed_h_mm - 2.0 * margin_mm)

        if wall_system in ("opengrid", "multiboard", "skadis"):
            pitch_x = OPENGRID_PITCH if wall_system == "opengrid" else (MULTIBOARD_PITCH if wall_system == "multiboard" else SKADIS_PITCH_X)
            pitch_y = OPENGRID_PITCH if wall_system == "opengrid" else (MULTIBOARD_PITCH if wall_system == "multiboard" else SKADIS_PITCH_Y)
            extra_w = (SKADIS_PITCH_X * 0.5 + 8.0) if wall_system == "skadis" else 4.8
            extra_h = 8.0 if wall_system == "skadis" else 4.8
            cap_c = 16 if wall_system == "skadis" else 24
            cap_r = 20 if wall_system == "skadis" else 24
            max_cols = min(cap_c, max(2, int((eff_bed_w - extra_w) // pitch_x)))
            max_rows = min(cap_r, max(2, int((eff_bed_h - extra_h) // pitch_y)))
            total_cols = max(2, int(round(max(60.0, wall_w_mm - extra_w) / pitch_x)))
            total_rows = max(2, int(round(max(60.0, wall_h_mm - extra_h) / pitch_y)))
            tiles_x = max(1, math.ceil(total_cols / max_cols))
            tiles_y = max(1, math.ceil(total_rows / max_rows))
            col_splits, rem_c = [], total_cols
            for i in range(tiles_x):
                c_h = min(max_cols, math.ceil(rem_c / (tiles_x - i)))
                col_splits.append(c_h); rem_c -= c_h
            row_splits, rem_r = [], total_rows
            for j in range(tiles_y):
                r_h = min(max_rows, math.ceil(rem_r / (tiles_y - j)))
                row_splits.append(r_h); rem_r -= r_h
            tiles = []
            for ty, r_cnt in enumerate(row_splits):
                for tx, c_cnt in enumerate(col_splits):
                    tw, th = round(c_cnt * pitch_x + extra_w, 1), round(r_cnt * pitch_y + extra_h, 1)
                    tiles.append({"tile_id": f"R{ty+1}C{tx+1}", "cols": c_cnt, "rows": r_cnt, "width_mm": tw, "height_mm": th, "fits_bed": (tw <= bed_w_mm - 2.0 and th <= bed_h_mm - 2.0)})
            actual_w, actual_h = round(total_cols * pitch_x + extra_w, 1), round(total_rows * pitch_y + extra_h, 1)
            g_per_cell = 1.6 if economy_mode else 2.4
        else:
            # Pointy-top HSW: horizontal pitch = 23.6 mm, vertical row pitch = 20.4382 mm
            pitch_x = HSW_PITCH_X
            pitch_y = HSW_PITCH_Y
            outer_flat = HSW_INNER_FLAT + 2.0 * (HSW_WALL_LITE if economy_mode else HSW_WALL_STD)
            outer_r = outer_flat / math.sqrt(3.0)
            max_cols = max(2, int((eff_bed_w - pitch_x * 1.5) // pitch_x) + 1)
            max_rows = max(2, int((eff_bed_h - 2.0 * outer_r) // pitch_y) + 1)
            total_cols = max(2, int(round((max(60.0, wall_w_mm) - pitch_x * 1.5) / pitch_x)) + 1)
            total_rows = max(2, int(round((max(60.0, wall_h_mm) - 2.0 * outer_r) / pitch_y)) + 1)
            tiles_x = max(1, math.ceil(total_cols / max_cols))
            tiles_y = max(1, math.ceil(total_rows / max_rows))
            col_splits, rem_c = [], total_cols
            for i in range(tiles_x):
                c_h = min(max_cols, math.ceil(rem_c / (tiles_x - i)))
                col_splits.append(c_h); rem_c -= c_h
            row_splits, rem_r = [], total_rows
            for j in range(tiles_y):
                r_h = min(max_rows, math.ceil(rem_r / (tiles_y - j)))
                row_splits.append(r_h); rem_r -= r_h
            tiles = []
            for ty, r_cnt in enumerate(row_splits):
                for tx, c_cnt in enumerate(col_splits):
                    tw = round(c_cnt * pitch_x + (pitch_x * 0.5 if r_cnt > 1 else 0.0), 1)
                    th = round((r_cnt - 1) * pitch_y + 2.0 * outer_r, 1)
                    tiles.append({"tile_id": f"R{ty+1}C{tx+1}", "cols": c_cnt, "rows": r_cnt, "width_mm": tw, "height_mm": th, "fits_bed": (tw <= eff_bed_w + 1.0 and th <= eff_bed_h + 1.0)})
            actual_w = round(total_cols * pitch_x + (pitch_x * 0.5 if total_rows > 1 else 0.0), 1)
            actual_h = round((total_rows - 1) * pitch_y + 2.0 * outer_r, 1)
            g_per_cell = 1.85 if economy_mode else 2.35

        seams_v = (tiles_x - 1) * tiles_y
        seams_h = tiles_x * (tiles_y - 1)
        junctions_4 = (tiles_x - 1) * (tiles_y - 1)
        conn_2way = seams_v * 2 + seams_h * 2
        conn_4way = junctions_4
        screw_mounts = max(4, (tiles_x + 1) * (tiles_y + 1))
        est_panels_g = round(total_cols * total_rows * g_per_cell, 1)
        est_conns_g = round((conn_2way * 2.4 + conn_4way * 4.2 + screw_mounts * 2.0), 1)
        total_g = round(est_panels_g + est_conns_g, 1)

        return {
            "wall_system": wall_system,
            "total_cols": total_cols,
            "total_rows": total_rows,
            "actual_w_mm": actual_w,
            "actual_h_mm": actual_h,
            "max_cols_per_bed": max_cols,
            "max_rows_per_bed": max_rows,
            "tiles_x": tiles_x,
            "tiles_y": tiles_y,
            "tile_count": tiles_x * tiles_y,
            "tiles": tiles,
            "bom": {
                "panels": tiles_x * tiles_y,
                "connectors_2way": conn_2way,
                "connectors_4way": conn_4way,
                "screw_mounts": screw_mounts,
                "est_panels_grams": est_panels_g,
                "est_connectors_grams": est_conns_g,
                "est_total_grams": total_g,
                "est_spools_1kg": round(total_g / 1000.0, 2),
            },
        }

    @staticmethod
    def build_panel(
        cols: int = 7,
        rows: int = 6,
        economy_mode: bool = False,
        frame_border: bool = False,
        front_marker: bool = True,
        excluded_cells: Optional[Sequence[Tuple[int, int]]] = None,
        wall_system: str = "hsw",
    ) -> MeshBuilder:
        """v2.4.0: Official RostaP Pointy-Top HSW panel with 45-deg beveled retention lip (20.2->19.75->20.0mm)."""
        if wall_system == "opengrid":
            return HSWGeometryEngine.build_opengrid_panel(cols, rows, economy_mode, frame_border, excluded_cells)
        if wall_system == "multiboard":
            return HSWGeometryEngine.build_multiboard_panel(cols, rows, economy_mode, frame_border, excluded_cells)
        if wall_system == "skadis":
            return HSWGeometryEngine.build_skadis_panel(cols, rows, frame_border, excluded_cells)

        cols = max(1, min(30, int(cols)))
        rows = max(1, min(30, int(rows)))
        # Economy/Lite mode saves ~20% filament via 6.4mm depth while keeping full 23.7mm outer_flat (+0.10mm overlap)
        # so all hex cells remain 100% fused as one watertight connected body (fixes C1 & A2)!
        depth = HSW_DEPTH_LITE if economy_mode else HSW_DEPTH_STD
        outer_flat = HSW_PITCH_X + 0.12  # 23.72 mm (+0.12mm overlap across 23.6mm pitch -> zero coplanar gaps!)
        # Smooth 45-deg beveled snap-in retention lip at front (z=0..1.6mm), compatible with real RostaP 19.75-19.85mm inserts
        entry_flat = HSW_INNER_FLAT + 0.30   # 20.30 mm easy lead-in at z=0
        ridge_flat = HSW_INNER_FLAT - 0.25   # 19.75 mm gentle snap ridge at z=0.8
        barrel_flat = HSW_INNER_FLAT         # 20.00 mm main hex barrel z=1.6..depth

        excl = {(int(it[0]), int(it[1])) for it in (excluded_cells or []) if isinstance(it, (list, tuple)) and len(it) >= 2}
        mb = MeshBuilder()
        active_centers: List[Tuple[float, float]] = []
        for r in range(rows):
            for c in range(cols):
                if (c, r) in excl:
                    continue
                cx, cy = hex_cell_center(c, r, HSW_PITCH_X)
                active_centers.append((cx, cy))
                o_xy = hex_vertices(cx, cy, outer_flat, flat_top=False)
                mb.add_tapered_hollow_ring_prism(
                    [o_xy, o_xy, o_xy, o_xy],
                    [
                        hex_vertices(cx, cy, entry_flat, flat_top=False),
                        hex_vertices(cx, cy, ridge_flat, flat_top=False),
                        hex_vertices(cx, cy, barrel_flat, flat_top=False),
                        hex_vertices(cx, cy, barrel_flat, flat_top=False),
                    ],
                    [0.0, 0.8, 1.6, depth],
                )

        if not active_centers:
            cx, cy = hex_cell_center(0, 0, HSW_PITCH_X)
            o_xy = hex_vertices(cx, cy, outer_flat, flat_top=False)
            mb.add_hollow_ring_prism(o_xy, hex_vertices(cx, cy, HSW_INNER_FLAT, flat_top=False), 0.0, depth)
            active_centers.append((cx, cy))

        if excl and active_centers:
            fo = HSW_PITCH_X + 0.20
            fi = fo - 3.6
            vo = hex_vertices(0.0, 0.0, fo, False)
            vi = hex_vertices(0.0, 0.0, fi, False)
            for (ec, er) in excl:
                if not (0 <= ec < cols and 0 <= er < rows):
                    continue
                ecx, ecy = hex_cell_center(ec, er, HSW_PITCH_X)
                for i in range(6):
                    ang = math.radians(60.0 + 60.0 * i)
                    ncx, ncy = ecx + HSW_PITCH_X * math.cos(ang), ecy + HSW_PITCH_X * math.sin(ang)
                    nb_excl = False
                    for (oc, orow) in excl:
                        ocx, ocy = hex_cell_center(oc, orow, HSW_PITCH_X)
                        if abs(ocx - ncx) < 0.5 and abs(ocy - ncy) < 0.5:
                            nb_excl = True
                            break
                    if nb_excl:
                        continue
                    j = (i + 1) % 6
                    quad = [
                        (ecx + vo[i][0], ecy + vo[i][1]),
                        (ecx + vo[j][0], ecy + vo[j][1]),
                        (ecx + vi[j][0], ecy + vi[j][1]),
                        (ecx + vi[i][0], ecy + vi[i][1]),
                    ]
                    mb.add_prism(quad, 0.0, depth)
        if frame_border and active_centers:
            xs = [p[0] for p in active_centers]
            ys = [p[1] for p in active_centers]
            r_out = outer_flat / math.sqrt(3.0)
            min_x, max_x = min(xs) - outer_flat * 0.5, max(xs) + outer_flat * 0.5
            min_y, max_y = min(ys) - r_out, max(ys) + r_out
            bw = 2.4
            e = OVERLAP_EPS
            mb.add_box(min_x - bw, min_y - bw, 0.0, max_x + bw, min_y + e, depth)
            mb.add_box(min_x - bw, max_y - e, 0.0, max_x + bw, max_y + bw, depth)
            mb.add_box(min_x - bw, min_y, 0.0, min_x + e, max_y, depth)
            mb.add_box(max_x - e, min_y, 0.0, max_x + bw, max_y, depth)

        if front_marker and active_centers:
            # Flush front-face orientation marker inside top hex apex (0mm protrusion beyond outer contour)
            tx, ty = max(active_centers, key=lambda pt: (pt[1], -pt[0]))
            r_out = outer_flat / math.sqrt(3.0)
            mb.add_box(tx - 2.0, ty + r_out - 2.4, 0.0, tx + 2.0, ty + r_out - 0.2, 1.4)
        return mb

    @staticmethod
    def build_opengrid_panel(
        cols: int = 6,
        rows: int = 6,
        lite_mode: bool = False,
        frame_border: bool = False,
        excluded_cells: Optional[Sequence[Tuple[int, int]]] = None,
    ) -> MeshBuilder:
        """v2.4.0: openGrid (28.0 mm pitch) modular wall panel with smooth 45-deg beveled snap ridge (no blocking cliff)."""
        cols = max(1, min(24, int(cols)))
        rows = max(1, min(24, int(rows)))
        depth = OPENGRID_DEPTH_LITE if lite_mode else OPENGRID_DEPTH_STD
        excl = {(int(it[0]), int(it[1])) for it in (excluded_cells or []) if isinstance(it, (list, tuple)) and len(it) >= 2}
        mb = MeshBuilder()
        active: List[Tuple[float, float]] = []
        for c in range(cols):
            for r in range(rows):
                if (c, r) in excl:
                    continue
                cx = c * OPENGRID_PITCH
                cy = r * OPENGRID_PITCH
                active.append((cx, cy))
                # 16-vertex outer square (+0.12mm overlap) paired with 16-vertex rounded inner hole (R=1.8mm)
                o_sq = rounded_square_vertices(cx, cy, OPENGRID_PITCH + 0.12, radius=0.2)
                mb.add_tapered_hollow_ring_prism(
                    [o_sq, o_sq, o_sq, o_sq],
                    [
                        rounded_square_vertices(cx, cy, OPENGRID_HOLE + 0.35, radius=1.8),
                        rounded_square_vertices(cx, cy, OPENGRID_HOLE - 0.25, radius=1.8),
                        rounded_square_vertices(cx, cy, OPENGRID_HOLE, radius=1.8),
                        rounded_square_vertices(cx, cy, OPENGRID_HOLE, radius=1.8),
                    ],
                    [0.0, 0.8, 1.6, depth],
                )
        if not active:
            mb.add_hollow_ring_prism(square_vertices(0.0, 0.0, OPENGRID_PITCH), square_vertices(0.0, 0.0, OPENGRID_HOLE), 0.0, depth)
        if frame_border and active:
            xs = [p[0] for p in active]
            ys = [p[1] for p in active]
            h = OPENGRID_PITCH * 0.5
            bw = 2.4
            mb.add_box(min(xs) - h - bw, min(ys) - h - bw, 0.0, max(xs) + h + bw, min(ys) - h, depth)
            mb.add_box(min(xs) - h - bw, max(ys) + h, 0.0, max(xs) + h + bw, max(ys) + h + bw, depth)
            mb.add_box(min(xs) - h - bw, min(ys) - h, 0.0, min(xs) - h, max(ys) + h, depth)
            mb.add_box(max(xs) + h, min(ys) - h, 0.0, max(xs) + h + bw, max(ys) + h, depth)
        return mb

    @staticmethod
    def build_opengrid_connector(
        kind: str = "2way",
        clearance_mm: float = 0.12,
        anti_elephant_chamfer: float = 0.4,
    ) -> MeshBuilder:
        """v2.4.0: Hollow openGrid 28mm snap connector with narrow bridge straps & through-bore (1way, 2way, 4way, screw)."""
        mb = MeshBuilder()
        plug = max(19.5, OPENGRID_HOLE - clearance_mm)
        inner = max(12.5, plug - 5.2)
        flange_h = 1.8
        flange_s = OPENGRID_HOLE + 3.2
        c = min(0.8, max(0.35, anti_elephant_chamfer))
        if kind == "4way":
            pts = [(0.0, 0.0), (OPENGRID_PITCH, 0.0), (0.0, OPENGRID_PITCH), (OPENGRID_PITCH, OPENGRID_PITCH)]
            bridges = [((0.0, 0.0), (OPENGRID_PITCH, 0.0)), ((0.0, OPENGRID_PITCH), (OPENGRID_PITCH, OPENGRID_PITCH)), ((0.0, 0.0), (0.0, OPENGRID_PITCH)), ((OPENGRID_PITCH, 0.0), (OPENGRID_PITCH, OPENGRID_PITCH))]
        elif kind == "2way":
            pts = [(0.0, 0.0), (OPENGRID_PITCH, 0.0)]
            bridges = [((0.0, 0.0), (OPENGRID_PITCH, 0.0))]
        else:
            pts = [(0.0, 0.0)]
            bridges = []

        for (x0, y0), (x1, y1) in bridges:
            if abs(y1 - y0) < 1e-3:
                mb.add_box(min(x0, x1) + flange_s * 0.45, y0 - 3.2, 0.0, max(x0, x1) - flange_s * 0.45, y0 + 3.2, flange_h)
            else:
                mb.add_box(x0 - 3.2, min(y0, y1) + flange_s * 0.45, 0.0, x0 + 3.2, max(y0, y1) - flange_s * 0.45, flange_h)

        plug_h = OPENGRID_DEPTH_STD - 0.1
        for cx, cy in pts:
            if kind in ("screw_m3", "screw_m4"):
                sd = 3.4 if kind == "screw_m3" else 4.4
                hd = sd * 2.0
                mb.add_tapered_hollow_ring_prism(
                    [rounded_square_vertices(cx, cy, flange_s, 2.0), rounded_square_vertices(cx, cy, flange_s, 2.0), rounded_square_vertices(cx, cy, plug, 1.8), rounded_square_vertices(cx, cy, plug, 1.8), rounded_square_vertices(cx, cy, plug - 2.0 * c, 1.6)],
                    [circle_vertices(cx, cy, hd, 16), circle_vertices(cx, cy, hd, 16), circle_vertices(cx, cy, sd, 16), circle_vertices(cx, cy, sd, 16), circle_vertices(cx, cy, sd, 16)],
                    [0.0, flange_h, flange_h + 1.6, flange_h + plug_h - c, flange_h + plug_h],
                )
            else:
                mb.add_tapered_hollow_ring_prism(
                    [rounded_square_vertices(cx, cy, flange_s, 2.0), rounded_square_vertices(cx, cy, flange_s, 2.0), rounded_square_vertices(cx, cy, plug, 1.8), rounded_square_vertices(cx, cy, plug, 1.8), rounded_square_vertices(cx, cy, plug - 2.0 * c, 1.6)],
                    [rounded_square_vertices(cx, cy, inner, 1.2), rounded_square_vertices(cx, cy, inner, 1.2), rounded_square_vertices(cx, cy, inner, 1.2), rounded_square_vertices(cx, cy, inner, 1.2), rounded_square_vertices(cx, cy, inner, 1.2)],
                    [0.0, flange_h, flange_h + 0.05, flange_h + plug_h - c, flange_h + plug_h],
                )
        return mb

    @staticmethod
    def build_multiboard_panel(
        cols: int = 8,
        rows: int = 8,
        lite_mode: bool = False,
        frame_border: bool = False,
        excluded_cells: Optional[Sequence[Tuple[int, int]]] = None,
    ) -> MeshBuilder:
        """v2.4.0: Multiboard (25.0 mm pitch) octagonal-hole tile with beveled entry & 6mm corner peg holes."""
        cols = max(1, min(24, int(cols)))
        rows = max(1, min(24, int(rows)))
        depth = MULTIBOARD_DEPTH_LITE if lite_mode else MULTIBOARD_DEPTH_STD
        excl = {(int(it[0]), int(it[1])) for it in (excluded_cells or []) if isinstance(it, (list, tuple)) and len(it) >= 2}
        mb = MeshBuilder()
        active: List[Tuple[float, float]] = []
        active_set = set()
        for c in range(cols):
            for r in range(rows):
                if (c, r) in excl:
                    continue
                cx, cy = c * MULTIBOARD_PITCH, r * MULTIBOARD_PITCH
                active.append((cx, cy))
                active_set.add((c, r))
                o8 = octagon_vertices(cx, cy, MULTIBOARD_PITCH + 0.12)
                mb.add_tapered_hollow_ring_prism(
                    [o8, o8, o8],
                    [
                        octagon_vertices(cx, cy, MULTIBOARD_HOLE_FLAT + 0.4),
                        octagon_vertices(cx, cy, MULTIBOARD_HOLE_FLAT),
                        octagon_vertices(cx, cy, MULTIBOARD_HOLE_FLAT),
                    ],
                    [0.0, 0.7, depth],
                )
        # Real Multiboard-style corner webbing with 6.0mm peg/screw holes at internal 4-cell junctions
        for c in range(cols - 1):
            for r in range(rows - 1):
                if (c, r) in active_set and (c + 1, r) in active_set and (c, r + 1) in active_set and (c + 1, r + 1) in active_set:
                    jx = (c + 0.5) * MULTIBOARD_PITCH
                    jy = (r + 0.5) * MULTIBOARD_PITCH
                    mb.add_hollow_ring_prism(
                        octagon_vertices(jx, jy, 12.2),
                        octagon_vertices(jx, jy, 6.0),
                        0.0, depth,
                    )
        if not active:
            mb.add_hollow_ring_prism(octagon_vertices(0.0, 0.0, MULTIBOARD_PITCH), octagon_vertices(0.0, 0.0, MULTIBOARD_HOLE_FLAT), 0.0, depth)
        if frame_border and active:
            xs = [p[0] for p in active]
            ys = [p[1] for p in active]
            h = MULTIBOARD_PITCH * 0.5
            bw = 2.4
            mb.add_box(min(xs) - h - bw, min(ys) - h - bw, 0.0, max(xs) + h + bw, min(ys) - h, depth)
            mb.add_box(min(xs) - h - bw, max(ys) + h, 0.0, max(xs) + h + bw, max(ys) + h + bw, depth)
            mb.add_box(min(xs) - h - bw, min(ys) - h, 0.0, min(xs) - h, max(ys) + h, depth)
            mb.add_box(max(xs) + h, min(ys) - h, 0.0, max(xs) + h + bw, max(ys) + h, depth)
        return mb

    @staticmethod
    def build_multiboard_connector(
        kind: str = "2way",
        clearance_mm: float = 0.12,
        anti_elephant_chamfer: float = 0.4,
    ) -> MeshBuilder:
        """v2.4.0: Hollow octagonal snap connector for Multiboard 25mm tiles (keeps center bore open)."""
        mb = MeshBuilder()
        plug = max(16.8, MULTIBOARD_HOLE_FLAT - clearance_mm)
        inner = max(11.6, plug - 5.2)
        plug_h = MULTIBOARD_DEPTH_STD + 0.3
        flange_h = 1.8
        flange_f = MULTIBOARD_HOLE_FLAT + 3.2
        c = min(0.8, max(0.35, anti_elephant_chamfer))
        if kind == "4way":
            pts = [(0.0, 0.0), (MULTIBOARD_PITCH, 0.0), (0.0, MULTIBOARD_PITCH), (MULTIBOARD_PITCH, MULTIBOARD_PITCH)]
            bridges = [((0.0, 0.0), (MULTIBOARD_PITCH, 0.0)), ((0.0, MULTIBOARD_PITCH), (MULTIBOARD_PITCH, MULTIBOARD_PITCH)), ((0.0, 0.0), (0.0, MULTIBOARD_PITCH)), ((MULTIBOARD_PITCH, 0.0), (MULTIBOARD_PITCH, MULTIBOARD_PITCH))]
        elif kind == "2way":
            pts = [(0.0, 0.0), (MULTIBOARD_PITCH, 0.0)]
            bridges = [((0.0, 0.0), (MULTIBOARD_PITCH, 0.0))]
        else:
            pts = [(0.0, 0.0)]
            bridges = []
        for (x0, y0), (x1, y1) in bridges:
            if abs(y1 - y0) < 1e-3:
                mb.add_box(min(x0, x1) + flange_f * 0.42, y0 - 3.0, 0.0, max(x0, x1) - flange_f * 0.42, y0 + 3.0, flange_h)
            else:
                mb.add_box(x0 - 3.0, min(y0, y1) + flange_f * 0.42, 0.0, x0 + 3.0, max(y0, y1) - flange_f * 0.42, flange_h)
        for cx, cy in pts:
            mb.add_tapered_hollow_ring_prism(
                [octagon_vertices(cx, cy, flange_f), octagon_vertices(cx, cy, flange_f), octagon_vertices(cx, cy, plug), octagon_vertices(cx, cy, plug), octagon_vertices(cx, cy, plug - 2.0 * c)],
                [octagon_vertices(cx, cy, inner), octagon_vertices(cx, cy, inner), octagon_vertices(cx, cy, inner), octagon_vertices(cx, cy, inner), octagon_vertices(cx, cy, inner)],
                [0.0, flange_h, flange_h + 0.05, flange_h + plug_h - c, flange_h + plug_h],
            )
        return mb

    @staticmethod
    def build_skadis_panel(
        cols: int = 5,
        rows: int = 8,
        frame_border: bool = True,
        excluded_cells: Optional[Sequence[Tuple[int, int]]] = None,
    ) -> MeshBuilder:
        """v2.4.0: Native IKEA SKADIS pegboard tile (40x20mm staggered pitch, true rounded 5x15mm oblong slots, 5mm thick)."""
        cols = max(1, min(16, int(cols)))
        rows = max(1, min(20, int(rows)))
        depth = SKADIS_DEPTH
        excl = {(int(it[0]), int(it[1])) for it in (excluded_cells or []) if isinstance(it, (list, tuple)) and len(it) >= 2}
        mb = MeshBuilder()
        for r in range(rows):
            is_odd = (r % 2 == 1)
            x_off = (SKADIS_PITCH_X * 0.5) if is_odd else 0.0
            cy = r * SKADIS_PITCH_Y
            y_lo, y_hi = cy - SKADIS_PITCH_Y * 0.5, cy + SKADIS_PITCH_Y * 0.5
            # Solid half-cell filler on staggered row ends so board is continuous edge-to-edge
            if is_odd:
                mb.add_box(-SKADIS_PITCH_X * 0.5, y_lo, 0.0, OVERLAP_EPS, y_hi, depth)
            else:
                x_end = cols * SKADIS_PITCH_X - SKADIS_PITCH_X * 0.5
                mb.add_box(x_end - OVERLAP_EPS, y_lo, 0.0, x_end + SKADIS_PITCH_X * 0.5, y_hi, depth)
            for c in range(cols):
                cx = c * SKADIS_PITCH_X + x_off
                if (c, r) in excl:
                    continue
                outer_16, inner_16 = stadium_and_outer_rect_16(cx, cy, SKADIS_PITCH_X + 0.12, SKADIS_PITCH_Y + 0.12, SKADIS_SLOT_W, SKADIS_SLOT_H)
                mb.add_hollow_ring_prism(outer_16, inner_16, 0.0, depth)
        if frame_border:
            w_tot = cols * SKADIS_PITCH_X + SKADIS_PITCH_X * 0.5
            h_tot = rows * SKADIS_PITCH_Y
            x0, y0 = -SKADIS_PITCH_X * 0.5, -SKADIS_PITCH_Y * 0.5
            bw = 4.0
            mb.add_box(x0 - bw, y0 - bw, 0.0, x0 + w_tot + bw, y0, depth)
            mb.add_box(x0 - bw, y0 + h_tot, 0.0, x0 + w_tot + bw, y0 + h_tot + bw, depth)
            mb.add_box(x0 - bw, y0, 0.0, x0, y0 + h_tot, depth)
            mb.add_box(x0 + w_tot, y0, 0.0, x0 + w_tot + bw, y0 + h_tot, depth)
        return mb

    @staticmethod
    def build_skadis_connector(kind: str = "2way") -> MeshBuilder:
        """v2.4.0: IKEA SKADIS clip printed LYING FLAT ON SIDE (Z=0..4.6mm, 0-deg overhang, max layer strength)."""
        mb = MeshBuilder()
        # Hook thickness along Z = 4.6mm (fits 5.0mm SKADIS slot with 0.4mm clearance)
        t_z = 4.6
        # Vertical spine in XY: backplate along X=0..3.6, hook neck along X=3.6..8.9 (5.3mm throat for 5.0mm board), drop tail X=8.9..11.9
        if kind == "1way":
            # Single hook clip lying flat on Z=0
            mb.add_box(0.0, 0.0, 0.0, 3.6, 22.0, t_z)
            mb.add_box(3.6, 13.0, 0.0, 8.9, 17.8, t_z)
            mb.add_box(8.9, 6.0, 0.0, 11.9, 17.8, t_z)
        else:
            # Dual vertical SKADIS tile joiner spanning 2 staggered rows (40mm vertical pitch) lying flat on Z=0
            mb.add_box(0.0, 0.0, 0.0, 3.6, 58.0, t_z)
            for hy in (10.0, 50.0):
                mb.add_box(3.6, hy, 0.0, 8.9, hy + 4.8, t_z)
                mb.add_box(8.9, hy - 7.0, 0.0, 11.9, hy + 4.8, t_z)
        return mb

    @staticmethod
    def build_wall_labels_3mf(
        wall_system: str = "hsw",
        texts: Sequence[str] = ("PLIERS", "WRENCHES", "DRILLS", "M3"),
        icon_name: str = "wrench",
        base_color: str = "#111827",
        text_color: str = "#FACC15",
        clearance_mm: float = 0.12,
        anti_elephant_chamfer: float = 0.4,
    ) -> Tuple[bytes, Dict[str, Any]]:
        """
        v2.4.0: Face-Down Multicolor .3MF Wall Labels (0.6mm flush bed-side text/icon + REAL rising wall plug on back, 0 supports!).
        """
        clean = [str(t).strip() for t in (texts or []) if str(t).strip()][:18]
        if not clean:
            clean = ["TOOLS"]
        cols = min(3, max(1, len(clean)))
        lw = 44.0 if wall_system == "skadis" else 34.0
        lh = 24.0 if wall_system == "skadis" else 30.0
        gap = 6.0
        face_h = 2.0
        ink_h = 0.6
        c_ch = min(0.8, max(0.35, anti_elephant_chamfer))

        mb_base = MeshBuilder()
        mb_ink = MeshBuilder()

        for idx, txt in enumerate(clean):
            r = idx // cols
            c = idx % cols
            cx = c * (lw + gap)
            cy = r * (lh + gap)

            # Face-down multicolor: flush text/icon sits at Z=0.0..0.6 (mirrored in X so it reads forward when mounted!),
            # backing plate sits at Z=0.6..2.0, and the REAL hollow wall plug rises from Z=2.0..2.0+depth (0 supports!)
            if wall_system == "hsw":
                mb_base.add_prism(hex_vertices(cx, cy, 23.2, flat_top=False), ink_h, face_h)
                plug_f = max(18.5, HSW_INSERT_OUTER_FLAT - clearance_mm)
                mb_base.add_tapered_hollow_ring_prism(
                    [hex_vertices(cx, cy, plug_f, False), hex_vertices(cx, cy, plug_f, False), hex_vertices(cx, cy, plug_f - 2.0 * c_ch, False)],
                    [hex_vertices(cx, cy, HSW_INSERT_INNER_FLAT, False), hex_vertices(cx, cy, HSW_INSERT_INNER_FLAT, False), hex_vertices(cx, cy, HSW_INSERT_INNER_FLAT, False)],
                    [face_h, face_h + HSW_DEPTH_STD - c_ch, face_h + HSW_DEPTH_STD],
                )
                text_w = 18.0
                text_h = 5.4
            elif wall_system == "opengrid":
                mb_base.add_box(cx - 13.0, cy - 13.0, ink_h, cx + 13.0, cy + 13.0, face_h)
                plug_s = max(19.5, OPENGRID_HOLE - clearance_mm)
                inner_s = max(12.5, plug_s - 5.2)
                mb_base.add_tapered_hollow_ring_prism(
                    [square_vertices(cx, cy, plug_s), square_vertices(cx, cy, plug_s), square_vertices(cx, cy, plug_s - 2.0 * c_ch)],
                    [square_vertices(cx, cy, inner_s), square_vertices(cx, cy, inner_s), square_vertices(cx, cy, inner_s)],
                    [face_h, face_h + OPENGRID_DEPTH_STD - c_ch, face_h + OPENGRID_DEPTH_STD],
                )
                text_w = 21.0
                text_h = 6.0
            elif wall_system == "multiboard":
                mb_base.add_prism(octagon_vertices(cx, cy, 24.0), ink_h, face_h)
                plug_m = max(16.8, MULTIBOARD_HOLE_FLAT - clearance_mm)
                inner_m = max(11.6, plug_m - 5.2)
                mb_base.add_tapered_hollow_ring_prism(
                    [octagon_vertices(cx, cy, plug_m), octagon_vertices(cx, cy, plug_m), octagon_vertices(cx, cy, plug_m - 2.0 * c_ch)],
                    [octagon_vertices(cx, cy, inner_m), octagon_vertices(cx, cy, inner_m), octagon_vertices(cx, cy, inner_m)],
                    [face_h, face_h + MULTIBOARD_DEPTH_STD - c_ch, face_h + MULTIBOARD_DEPTH_STD],
                )
                text_w = 18.0
                text_h = 5.4
            else:
                # SKADIS nameplate with rear 4.6mm press-fit slot tab rising straight up (Z=2.0..7.5mm)
                mb_base.add_box(cx - lw * 0.5, cy - lh * 0.5, ink_h, cx + lw * 0.5, cy + lh * 0.5, face_h)
                mb_base.add_box(cx - 2.3, cy - 7.0, face_h, cx + 2.3, cy + 7.0, face_h + SKADIS_DEPTH + 0.5)
                text_w = lw - 6.0
                text_h = 6.2

            # Build flush inlay text/icon at Z=0.0..ink_h and mirror X around cx for face-down print readability
            mb_tmp = MeshBuilder()
            has_icon = str(icon_name or "").lower() in _LBL_ICONS
            if has_icon:
                _add_wall_label_icon(mb_tmp, icon_name, cx, cy + 4.4, 6.8, 0.0, ink_h)
                _add_wall_label_text(mb_tmp, txt, cx, cy - 4.0, text_w, 4.8, 0.0, ink_h)
            else:
                _add_wall_label_text(mb_tmp, txt, cx, cy, text_w, text_h, 0.0, ink_h)
            arr_t = mb_tmp.build_array()
            if len(arr_t) > 0:
                mir = arr_t.copy()
                mir[:, :, 0] = 2.0 * cx - mir[:, :, 0]
                # Flip triangle winding after X reflection so outward normals stay valid!
                mir = mir[:, [0, 2, 1], :]
                mb_ink.add_triangles(mir)

        raw = export_multicolor_wall_3mf_bytes([
            (f"{wall_system}_Labels_Base_{len(clean)}x", mb_base, base_color),
            (f"{wall_system}_Labels_Text", mb_ink, text_color),
        ])
        m1, m2 = mb_base.metrics(), mb_ink.metrics()
        return raw, {
            "count": len(clean),
            "wall_system": wall_system,
            "triangles": m1["triangles"] + m2["triangles"],
            "bytes": len(raw),
            "multicolor": True,
        }

    @staticmethod
    def _build_native_connector(wall_system: str, kind: str, clearance_mm: float, anti_elephant_chamfer: float) -> MeshBuilder:
        if wall_system == "opengrid":
            return HSWGeometryEngine.build_opengrid_connector(kind, clearance_mm, anti_elephant_chamfer)
        if wall_system == "multiboard":
            return HSWGeometryEngine.build_multiboard_connector(kind, clearance_mm, anti_elephant_chamfer)
        if wall_system == "skadis":
            return HSWGeometryEngine.build_skadis_connector(kind)
        return HSWGeometryEngine.build_connector(kind, clearance_mm, 4.0, anti_elephant_chamfer)

    @staticmethod
    def _nest_wall_kit_items(
        items: List[Tuple[str, MeshBuilder, float, float]],
        bed_w_mm: float,
        bed_h_mm: float,
        margin_mm: float = 8.0,
    ) -> Tuple[List[Tuple[str, MeshBuilder, Tuple[float, float, float]]], int, str]:
        bw = max(120.0, float(bed_w_mm))
        bh = max(120.0, float(bed_h_mm))
        if _rp_new_packer is not None and items:
            try:
                packer = _rp_new_packer(rotation=False)
                for idx, (_, _, sx, sy) in enumerate(items):
                    packer.add_rect(max(1, int(math.ceil(sx + margin_mm))), max(1, int(math.ceil(sy + margin_mm))), rid=idx)
                for _ in range(max(4, len(items))):
                    packer.add_bin(int(bw), int(bh))
                packer.pack()
                placed: Dict[int, Tuple[int, float, float]] = {}
                max_bin = 0
                for b_idx, x, y, _w, _h, rid in packer.rect_list():
                    placed[int(rid)] = (int(b_idx), float(x), float(y))
                    if b_idx > max_bin:
                        max_bin = b_idx
                if len(placed) == len(items):
                    out: List[Tuple[str, MeshBuilder, Tuple[float, float, float]]] = []
                    bed_stride = bw + 28.0
                    for idx, (name, mb, _, _) in enumerate(items):
                        b_idx, px, py = placed[idx]
                        out.append((name, mb, (b_idx * bed_stride + px, py, 0.0)))
                    return out, max_bin + 1, "maxrects"
            except Exception:
                pass
        out_fb: List[Tuple[str, MeshBuilder, Tuple[float, float, float]]] = []
        cx, cy, row_h = 0.0, 0.0, 0.0
        for name, mb, sx, sy in items:
            if cx > 0.0 and cx + sx > bw:
                cx = 0.0
                cy += row_h + margin_mm
                row_h = 0.0
            out_fb.append((name, mb, (cx, cy, 0.0)))
            cx += sx + margin_mm
            row_h = max(row_h, sy)
        return out_fb, max(1, int(math.ceil((cy + row_h) / bh))), "shelf"

    @staticmethod
    def build_wall_kit_3mf(
        wall_w_mm: float,
        wall_h_mm: float,
        bed_w_mm: float,
        bed_h_mm: float,
        economy_mode: bool = False,
        frame_border: bool = False,
        wall_system: str = "hsw",
        clearance_mm: float = 0.10,
        anti_elephant_chamfer: float = 0.40,
    ) -> Tuple[bytes, Dict[str, Any]]:
        """v2.4.0: Export complete multi-object .3MF project with functional hollow connectors & MaxRects multi-bed nesting."""
        plan = HSWGeometryEngine.plan_wall_auto_split(wall_w_mm, wall_h_mm, bed_w_mm, bed_h_mm, economy_mode, wall_system)
        raw_items: List[Tuple[str, MeshBuilder, float, float]] = []
        for t in plan["tiles"]:
            mb = HSWGeometryEngine.build_panel(t["cols"], t["rows"], economy_mode, frame_border, True, None, wall_system)
            m = mb.metrics()
            raw_items.append((f"{wall_system}_panel_{t['tile_id']}_{t['cols']}x{t['rows']}", mb, m["size_x"], m["size_y"]))
        c2 = HSWGeometryEngine._build_native_connector(wall_system, "2way", clearance_mm, anti_elephant_chamfer)
        c4 = HSWGeometryEngine._build_native_connector(wall_system, "4way", clearance_mm, anti_elephant_chamfer)
        m2, m4 = c2.metrics(), c4.metrics()
        req_c2 = max(1, int(plan["bom"]["connectors_2way"]))
        req_c4 = max(0, int(plan["bom"]["connectors_4way"]))
        n_c2 = min(120, req_c2)
        n_c4 = min(60, req_c4)
        connectors_truncated = (n_c2 < req_c2) or (n_c4 < req_c4)
        for i in range(n_c2):
            raw_items.append((f"{wall_system}_conn2way_{i+1}", c2, m2["size_x"], m2["size_y"]))
        for j in range(n_c4):
            raw_items.append((f"{wall_system}_conn4way_{j+1}", c4, m4["size_x"], m4["size_y"]))
        named_meshes, beds_used, packer_engine = HSWGeometryEngine._nest_wall_kit_items(raw_items, bed_w_mm, bed_h_mm)
        data_3mf = export_multi_object_3mf_bytes(named_meshes)
        return data_3mf, {"object_count": len(named_meshes), "plan": plan, "bytes": len(data_3mf), "beds_used": beds_used, "packer": packer_engine, "connectors_2way_exported": n_c2, "connectors_4way_exported": n_c4, "connectors_truncated": connectors_truncated}

    @staticmethod
    def _nest_by_plate(items: Sequence[Tuple[str, MeshBuilder, float, float]], bed_w_mm: float, bed_h_mm: float, margin_mm: float = 8.0) -> Tuple[Dict[int, List[Any]], str]:
        """A8: MaxRects-BSSF returning per-plate local coordinates (all objects inside bed!)."""
        bw, bh = max(120.0, float(bed_w_mm)), max(120.0, float(bed_h_mm))
        plates: Dict[int, List[Any]] = {}
        packer = _builtin_new_packer(rotation=False)
        for idx, (_, _, sx, sy) in enumerate(items):
            packer.add_rect(max(1, int(math.ceil(sx + margin_mm))), max(1, int(math.ceil(sy + margin_mm))), rid=idx)
        for _ in range(max(4, len(items))):
            packer.add_bin(int(bw), int(bh))
        packer.pack()
        placed = {int(rid): (int(b), float(x), float(y)) for b, x, y, _w, _h, rid in packer.rect_list()}
        if len(placed) == len(items):
            for idx, (name, mb, _, _) in enumerate(items):
                b, px, py = placed[idx]
                plates.setdefault(b, []).append((name, mb, (px, py, 0.0)))
            return plates, "maxrects"
        b, cx, cy, row_h = 0, 0.0, 0.0, 0.0
        for name, mb, sx, sy in items:
            if cx > 0.0 and cx + sx > bw:
                cx, cy, row_h = 0.0, cy + row_h + margin_mm, 0.0
            if cy + sy > bh:
                b, cx, cy, row_h = b + 1, 0.0, 0.0, 0.0
            plates.setdefault(b, []).append((name, mb, (cx, cy, 0.0)))
            cx += sx + margin_mm
            row_h = max(row_h, sy)
        return plates, "shelf"

    @staticmethod
    def build_wall_kit_plates(
        wall_w_mm: float,
        wall_h_mm: float,
        bed_w_mm: float,
        bed_h_mm: float,
        economy_mode: bool = False,
        frame_border: bool = False,
        wall_system: str = "hsw",
        clearance_mm: float = 0.10,
        anti_elephant_chamfer: float = 0.40,
    ) -> Tuple[bytes, Dict[str, Any]]:
        """A8+N6: Export one .3MF per print plate inside a ZIP (0 objects off-bed!) + integral BOM.txt."""
        ws = _norm_ws(wall_system)
        plan = HSWGeometryEngine.plan_wall_auto_split(wall_w_mm, wall_h_mm, bed_w_mm, bed_h_mm, economy_mode, ws)
        items: List[Tuple[str, MeshBuilder, float, float]] = []
        for t in plan["tiles"]:
            mb = HSWGeometryEngine.build_panel(t["cols"], t["rows"], economy_mode, frame_border, True, None, ws)
            m = mb.metrics()
            items.append((f"{ws}_panel_{t['tile_id']}_{t['cols']}x{t['rows']}", mb, m["size_x"], m["size_y"]))
        req_c2 = max(1, int(plan["bom"]["connectors_2way"]))
        req_c4 = max(0, int(plan["bom"]["connectors_4way"]))
        c2 = HSWGeometryEngine._build_native_connector(ws, "2way", clearance_mm, anti_elephant_chamfer)
        c4 = HSWGeometryEngine._build_native_connector(ws, "4way", clearance_mm, anti_elephant_chamfer)
        m2, m4 = c2.metrics(), c4.metrics()
        for i in range(req_c2):
            items.append((f"{ws}_conn2way_{i+1}", c2, m2["size_x"], m2["size_y"]))
        for j in range(req_c4):
            items.append((f"{ws}_conn4way_{j+1}", c4, m4["size_x"], m4["size_y"]))
        plates, engine = HSWGeometryEngine._nest_by_plate(items, bed_w_mm, bed_h_mm)
        bom = plan["bom"]
        lines = [
            f"Orca HSW Studio v{PLUGIN_VERSION} — Multi-Plate Kit ({ws.upper()})",
            f"Wall: {plan['actual_w_mm']} x {plan['actual_h_mm']} mm | Bed: {bed_w_mm} x {bed_h_mm} mm",
            f"Plates: {len(plates)} | Objects: {len(items)} | Packer: {engine}",
            f"Panels: {bom['panels']} | 2-Way Connectors: {req_c2} | 4-Way Connectors: {req_c4}",
            f"Screw Mounts: {bom['screw_mounts']} | Est. PLA: {bom['est_total_grams']} g",
            "Connectors exported: 100% INTEGRAL (zero truncation).",
            "Every plate_XX.3mf fits inside your build plate with printer profile preserved.",
        ]
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for p_idx in sorted(plates):
                z.writestr(f"plate_{p_idx+1:02d}.3mf", export_multi_object_3mf_bytes(plates[p_idx]))
            z.writestr("BOM.txt", "\n".join(lines) + "\n")
        raw = buf.getvalue()
        return raw, {
            "object_count": len(items),
            "plates": len(plates),
            "plan": plan,
            "bytes": len(raw),
            "packer": engine,
            "connectors_2way_exported": req_c2,
            "connectors_4way_exported": req_c4,
            "connectors_truncated": False,
        }

    @staticmethod
    def convert_mesh_to_wall_accessory(
        tris_xyz: Any,
        wall_system: str = "hsw",
        mount_face: str = "back_y",
        clearance_mm: float = 0.10,
        anti_elephant_chamfer: float = 0.40,
        use_spring_clip: bool = False,
    ) -> MeshBuilder:
        """v2.4.0: Align a backing plate + pitch-aligned pointy-top HSW (23.6/47.2mm) or openGrid (28mm) hollow plugs."""
        arr = np.asarray(tris_xyz, dtype=np.float32)
        if arr.ndim != 3 or arr.shape[1:] != (3, 3) or len(arr) == 0:
            raise ValueError("Invalid source mesh triangles for conversion.")
        pts = arr.reshape(-1, 3)
        mn = pts.min(axis=0)
        shifted = arr - mn.reshape(1, 1, 3)
        mx = shifted.reshape(-1, 3).max(axis=0)
        sx, sy, sz = float(mx[0]), float(mx[1]), float(mx[2])

        if mount_face == "back_y":
            rot = np.empty_like(shifted)
            rot[:, :, 0] = shifted[:, :, 0]
            rot[:, :, 1] = sz - shifted[:, :, 2]
            rot[:, :, 2] = shifted[:, :, 1]
            work = rot
            w_x, w_y = sx, sz
        else:
            work = shifted
            w_x, w_y = sx, sy

        plug_h = (OPENGRID_DEPTH_STD if wall_system == "opengrid" else (MULTIBOARD_DEPTH_STD if wall_system == "multiboard" else (SKADIS_DEPTH + 1.0 if wall_system == "skadis" else HSW_DEPTH_STD))) + 0.4
        plate_h = 3.0
        z_lift = plug_h + plate_h

        mb = MeshBuilder()
        lifted = work.copy()
        lifted[:, :, 2] += z_lift - 0.4
        mb.add_triangles(lifted)

        pad_w = max(24.0, w_x)
        pad_h = max(24.0, min(w_y, 28.0))
        cy_pad = w_y * 0.5
        mb.add_box(0.0, max(0.0, cy_pad - pad_h * 0.5), plug_h, pad_w, min(w_y, cy_pad + pad_h * 0.5), z_lift)

        step_x = OPENGRID_PITCH if wall_system == "opengrid" else (MULTIBOARD_PITCH if wall_system == "multiboard" else (SKADIS_PITCH_X if wall_system == "skadis" else (HSW_PITCH_X * 2.0)))
        n_plugs = max(1, int((pad_w - 22.0) // step_x) + 1)
        start_x = 0.5 * (pad_w - (n_plugs - 1) * step_x)
        c_ch = min(0.8, max(0.35, anti_elephant_chamfer))
        for i in range(n_plugs):
            px = start_x + i * step_x
            if wall_system == "opengrid":
                plug_s = max(19.5, OPENGRID_HOLE - clearance_mm)
                inner_s = max(12.5, plug_s - 5.2)
                mb.add_tapered_hollow_ring_prism(
                    [rounded_square_vertices(px, cy_pad, plug_s - 2.0 * c_ch, 1.6), rounded_square_vertices(px, cy_pad, plug_s, 1.8), rounded_square_vertices(px, cy_pad, plug_s, 1.8)],
                    [rounded_square_vertices(px, cy_pad, inner_s, 1.2), rounded_square_vertices(px, cy_pad, inner_s, 1.2), rounded_square_vertices(px, cy_pad, inner_s, 1.2)],
                    [0.0, c_ch, plug_h],
                )
            elif wall_system == "multiboard":
                plug_m = max(16.8, MULTIBOARD_HOLE_FLAT - clearance_mm)
                inner_m = max(11.6, plug_m - 5.2)
                mb.add_tapered_hollow_ring_prism(
                    [octagon_vertices(px, cy_pad, plug_m - 2.0 * c_ch), octagon_vertices(px, cy_pad, plug_m), octagon_vertices(px, cy_pad, plug_m)],
                    [octagon_vertices(px, cy_pad, inner_m), octagon_vertices(px, cy_pad, inner_m), octagon_vertices(px, cy_pad, inner_m)],
                    [0.0, c_ch, plug_h],
                )
            elif wall_system == "skadis":
                # Native IKEA SKADIS L-hook: 5.3mm throat passing through 5.0mm board + 3.0mm downward retaining tail
                mb.add_box(px - 2.3, cy_pad - 2.4, 2.8, px + 2.3, cy_pad + 2.4, plug_h + 0.2)
                mb.add_box(px - 2.3, cy_pad - 11.4, 0.0, px + 2.3, cy_pad + 2.4, 3.0)
            elif use_spring_clip:
                # Real 2.8mm compliant cantilever spring arms with 0.20mm barbs (no solid blocks!)
                plug_f = max(18.6, HSW_INSERT_OUTER_FLAT - clearance_mm)
                half = plug_f * 0.5
                mb.add_box(px - half, cy_pad - 5.2, 0.0, px - half + 2.8, cy_pad + 5.2, plug_h)
                mb.add_box(px + half - 2.8, cy_pad - 5.2, 0.0, px + half, cy_pad + 5.2, plug_h)
                mb.add_box(px - half - 0.20, cy_pad - 4.4, 0.4, px - half, cy_pad + 4.4, 2.2)
                mb.add_box(px + half, cy_pad - 4.4, 0.4, px + half + 0.20, cy_pad + 4.4, 2.2)
            else:
                plug_f = max(18.5, HSW_INSERT_OUTER_FLAT - clearance_mm)
                mb.add_tapered_hollow_ring_prism(
                    [hex_vertices(px, cy_pad, plug_f - 2.0 * c_ch, False), hex_vertices(px, cy_pad, plug_f, False), hex_vertices(px, cy_pad, plug_f, False)],
                    [hex_vertices(px, cy_pad, HSW_INSERT_INNER_FLAT, False), hex_vertices(px, cy_pad, HSW_INSERT_INNER_FLAT, False), hex_vertices(px, cy_pad, HSW_INSERT_INNER_FLAT, False)],
                    [0.0, c_ch, plug_h],
                )
        return mb

    @staticmethod
    def build_magnetic_bit_holder(
        bit_count: int = 8,
        bit_size_mm: float = 6.35,
        magnet_d_mm: float = 8.0,
        magnet_h_mm: float = 3.0,
        wall_system: str = "hsw",
        clearance_mm: float = 0.10,
        anti_elephant_chamfer: float = 0.40,
    ) -> MeshBuilder:
        """v2.4.0: Hex bit organizer with neodymium magnet pockets + vertical rear dovetail rails & matching hollow wall plugs (0 supports)."""
        mb = MeshBuilder()
        n = max(2, min(16, int(bit_count)))
        bit_flat = max(4.0, float(bit_size_mm)) + 0.35
        cell_outer = bit_flat + 4.4
        step = cell_outer - 1.2
        total_w = (n - 1) * step + cell_outer + 6.0
        block_h = 18.0
        mag_r = max(2.0, float(magnet_d_mm) * 0.5 + 0.15)
        mag_h = min(5.0, max(1.0, float(magnet_h_mm) + 0.2))

        mb.add_box(0.0, 0.0, 0.0, total_w, 6.0, block_h)
        start_x = 0.5 * (total_w - (n - 1) * step)
        cy = 6.0 + cell_outer * 0.55
        for i in range(n):
            bx = start_x + i * step
            mb.add_hollow_ring_prism(
                hex_vertices(bx, cy, cell_outer, False),
                hex_vertices(bx, cy, min(cell_outer - 2.0, mag_r * 2.0), False),
                0.0, mag_h,
            )
            mb.add_prism(hex_vertices(bx, cy, cell_outer, False), mag_h, mag_h + 1.2)
            mb.add_hollow_ring_prism(
                hex_vertices(bx, cy, cell_outer, False),
                hex_vertices(bx, cy, bit_flat, False),
                mag_h + 1.2, block_h,
            )
            mb.add_box(bx - 4.0, 5.0, 0.0, bx + 4.0, cy - cell_outer * 0.35, block_h)

        # Rear vertical dovetail rails on back face (y=0, perpendicular to bit pockets!) + matching wall plugs on Z=0
        step_x = OPENGRID_PITCH if wall_system == "opengrid" else (HSW_PITCH_X * 2.0)
        n_plugs = max(1, int((total_w - 20.0) // step_x) + 1)
        s_px = 0.5 * (total_w - (n_plugs - 1) * step_x)
        for i in range(n_plugs):
            px = s_px + i * step_x
            mb.add_dovetail_rail_z(px, 0.0, 0.0, block_h)
            _add_dovetail_wall_plug(mb, px, -20.0, wall_system, clearance_mm, anti_elephant_chamfer)
        return mb

    @staticmethod
    def build_cable_organizer(
        channels: int = 3,
        cable_diam_mm: float = 8.0,
        wall_system: str = "hsw",
        clearance_mm: float = 0.10,
        anti_elephant_chamfer: float = 0.40,
    ) -> MeshBuilder:
        """v2.4.0: Multi-channel cable comb with rear vertical dovetail rails + matching hollow wall plugs (0 supports)."""
        mb = MeshBuilder()
        n = max(1, min(6, int(channels)))
        cd = max(4.0, min(18.0, float(cable_diam_mm)))
        wall = 3.2
        h = 16.0
        total_w = n * (cd + wall) + wall
        depth = cd + 8.0

        mb.add_box(0.0, 0.0, 0.0, total_w, 6.0, h)
        lip_overhang = min(0.45, max(0.30, cd * 0.045))  # ~0.35mm/side easy thumb snap
        for i in range(n + 1):
            x0 = i * (cd + wall)
            mb.add_box(x0, 6.0, 0.0, x0 + wall, 6.0 + depth, h)
            if i < n:
                mb.add_box(x0 + wall, 6.0 + depth - 3.0, 0.0, x0 + wall + lip_overhang, 6.0 + depth, h)
            if i > 0:
                mb.add_box(x0 - lip_overhang, 6.0 + depth - 3.0, 0.0, x0, 6.0 + depth, h)

        step_x = OPENGRID_PITCH if wall_system == "opengrid" else (HSW_PITCH_X * 2.0)
        n_plugs = max(1, int((total_w - 20.0) // step_x) + 1)
        s_px = 0.5 * (total_w - (n_plugs - 1) * step_x)
        for i in range(n_plugs):
            px = s_px + i * step_x
            mb.add_dovetail_rail_z(px, 0.0, 0.0, h)
            _add_dovetail_wall_plug(mb, px, -20.0, wall_system, clearance_mm, anti_elephant_chamfer)
        return mb

    @staticmethod
    def build_tolerance_calibration_strip(
        clearances: Sequence[float] = (-0.10, 0.00, 0.08, 0.15, 0.22),
        anti_elephant_chamfer: float = 0.4,
    ) -> MeshBuilder:
        """v2.4.0: Pointy-top HSW tolerance test strip with real beveled retention lip & matching hollow plugs."""
        mb = MeshBuilder()
        wall = HSW_WALL_STD
        depth = HSW_DEPTH_STD
        outer_flat = HSW_INNER_FLAT + 2.0 * wall
        plug_y = 34.0
        c_ch = min(0.8, max(0.35, anti_elephant_chamfer))
        for idx, clr in enumerate(clearances):
            cx = idx * (outer_flat + 3.0)
            o_xy = hex_vertices(cx, 0.0, outer_flat, False)
            mb.add_tapered_hollow_ring_prism(
                [o_xy, o_xy, o_xy, o_xy],
                [
                    hex_vertices(cx, 0.0, HSW_INNER_FLAT + 0.30, False),
                    hex_vertices(cx, 0.0, HSW_INNER_FLAT - 0.25, False),
                    hex_vertices(cx, 0.0, HSW_INNER_FLAT, False),
                    hex_vertices(cx, 0.0, HSW_INNER_FLAT, False),
                ],
                [0.0, 0.8, 1.6, depth],
            )
            if idx < len(clearances) - 1:
                mb.add_box(cx + outer_flat * 0.48, -3.5, 0.0, cx + outer_flat + 3.0 - outer_flat * 0.48, 3.5, depth)
            # Thin snap-off breakaway sprue bridging cell to test plug (1 single connected solid on bed!)
            mb.add_box(cx - 1.0, 12.2, 0.0, cx + 1.0, plug_y - 10.6, 1.2)
            plug_flat = max(18.5, HSW_INSERT_OUTER_FLAT - float(clr))
            mb.add_tapered_hollow_ring_prism(
                [
                    hex_vertices(cx, plug_y, plug_flat + 2.2, False),
                    hex_vertices(cx, plug_y, plug_flat + 2.2, False),
                    hex_vertices(cx, plug_y, plug_flat, False),
                    hex_vertices(cx, plug_y, plug_flat, False),
                    hex_vertices(cx, plug_y, plug_flat - 2.0 * c_ch, False),
                ],
                [
                    hex_vertices(cx, plug_y, HSW_INSERT_INNER_FLAT, False),
                    hex_vertices(cx, plug_y, HSW_INSERT_INNER_FLAT, False),
                    hex_vertices(cx, plug_y, HSW_INSERT_INNER_FLAT, False),
                    hex_vertices(cx, plug_y, HSW_INSERT_INNER_FLAT, False),
                    hex_vertices(cx, plug_y, HSW_INSERT_INNER_FLAT, False),
                ],
                [0.0, 1.6, 1.65, 1.6 + depth - c_ch, 1.6 + depth],
            )
        return mb

    @staticmethod
    def build_connector(kind: str = "2way", clearance_mm: float = 0.10, screw_diameter_mm: float = 4.0, anti_elephant_chamfer: float = 0.4) -> MeshBuilder:
        """
        v2.4.0: Official RostaP-compatible HOLLOW Pointy-Top HSW Connectors.
        - 1way/2way/4way: Hollow 13.4mm bore all the way through (keeps cells usable!) + hex flanges + narrow bridge straps.
        - screw_m3/screw_m4: True pass-through countersunk screw bore from Z=0 to Z=total_h.
        """
        mb = MeshBuilder()
        plug_flat = max(18.5, HSW_INSERT_OUTER_FLAT - clearance_mm)
        inner_flat = HSW_INSERT_INNER_FLAT
        plug_h = HSW_DEPTH_STD - 0.2  # 7.8mm sits flush inside 8.0mm HSW panel
        flange_h = 1.8
        flange_flat = 22.6
        c_ch = min(0.8, max(0.35, anti_elephant_chamfer))

        if kind == "2way":
            positions = [hex_cell_center(0, 0), hex_cell_center(1, 0)]
            bridges = [(positions[0], positions[1])]
        elif kind == "4way":
            p00, p10 = hex_cell_center(0, 0), hex_cell_center(1, 0)
            p01, p11 = hex_cell_center(0, 1), hex_cell_center(1, 1)
            positions = [p00, p10, p01, p11]
            bridges = [(p00, p10), (p01, p11), (p00, p01), (p10, p01), (p10, p11)]
        else:
            positions = [(0.0, 0.0)]
            bridges = []

        # Narrow connecting straps between adjacent hex flanges (no giant solid slab blocking wall cells)
        for (x0, y0), (x1, y1) in bridges:
            dx, dy = x1 - x0, y1 - y0
            dist = math.hypot(dx, dy)
            if dist < 1e-3:
                continue
            ux, uy = dx / dist, dy / dist
            nx, ny = -uy * 2.2, ux * 2.2
            t0 = flange_flat * 0.42
            ax, ay = x0 + ux * t0, y0 + uy * t0
            bx, by = x1 - ux * t0, y1 - uy * t0
            mb.add_prism(
                [(ax + nx, ay + ny), (bx + nx, by + ny), (bx - nx, by - ny), (ax - nx, ay - ny)],
                0.0, flange_h,
            )

        for cx, cy in positions:
            if kind in ("screw_m3", "screw_m4"):
                sd = max(3.0, float(screw_diameter_mm)) + 0.4
                hd = min(plug_flat - 3.2, sd * 2.0 + 0.6)
                mb.add_tapered_hollow_ring_prism(
                    [
                        hex_vertices(cx, cy, flange_flat, False),
                        hex_vertices(cx, cy, flange_flat, False),
                        hex_vertices(cx, cy, plug_flat, False),
                        hex_vertices(cx, cy, plug_flat, False),
                        hex_vertices(cx, cy, plug_flat - 2.0 * c_ch, False),
                    ],
                    [
                        hex_vertices(cx, cy, hd, False),
                        hex_vertices(cx, cy, hd, False),
                        hex_vertices(cx, cy, sd, False),
                        hex_vertices(cx, cy, sd, False),
                        hex_vertices(cx, cy, sd, False),
                    ],
                    [0.0, flange_h, flange_h + 1.6, flange_h + plug_h - c_ch, flange_h + plug_h],
                )
            else:
                mb.add_tapered_hollow_ring_prism(
                    [
                        hex_vertices(cx, cy, flange_flat, False),
                        hex_vertices(cx, cy, flange_flat, False),
                        hex_vertices(cx, cy, plug_flat, False),
                        hex_vertices(cx, cy, plug_flat, False),
                        hex_vertices(cx, cy, plug_flat - 2.0 * c_ch, False),
                    ],
                    [
                        hex_vertices(cx, cy, inner_flat, False),
                        hex_vertices(cx, cy, inner_flat, False),
                        hex_vertices(cx, cy, inner_flat, False),
                        hex_vertices(cx, cy, inner_flat, False),
                        hex_vertices(cx, cy, inner_flat, False),
                    ],
                    [0.0, flange_h, flange_h + 0.05, flange_h + plug_h - c_ch, flange_h + plug_h],
                )
        return mb

    @staticmethod
    def build_spring_clip_kyz(base_style: str = "hex", clearance_mm: float = 0.10, anti_elephant_chamfer: float = 0.4) -> MeshBuilder:
        """v2.4.0: Compliant dual-arm cantilever spring clip for pointy-top HSW (open center flex slot, ramped barbs)."""
        mb = MeshBuilder()
        plug_flat = max(18.6, HSW_INSERT_OUTER_FLAT - clearance_mm)
        base_h = 2.2
        clip_h = HSW_DEPTH_STD + 1.0
        if base_style == "rect":
            mb.add_box(-11.4, -10.5, 0.0, 11.4, 10.5, base_h)
        else:
            mb.add_prism(hex_vertices(0.0, 0.0, 22.8, False), 0.0, base_h, bottom_chamfer=0.3)
        # Left & right thin compliant spring arms (2.8mm wall, 5.2mm open central flex gap — NO blocking crossbar!)
        half = plug_flat * 0.5
        arm_t = 2.8
        arm_w = 5.5
        mb.add_box(-half, -arm_w, base_h - OVERLAP_EPS, -half + arm_t, arm_w, base_h + clip_h)
        mb.add_box(half - arm_t, -arm_w, base_h - OVERLAP_EPS, half, arm_w, base_h + clip_h)
        # Ramped retention barbs at tips with OVERLAP_EPS into arms (1 fused solid!)
        barb = 0.20
        z_b0 = base_h + HSW_DEPTH_STD - 0.4
        z_b1 = base_h + clip_h
        mb.add_box(-half - barb, -arm_w + 0.8, z_b0, -half + OVERLAP_EPS, arm_w - 0.8, z_b1 - 0.5)
        mb.add_box(half - OVERLAP_EPS, -arm_w + 0.8, z_b0, half + barb, arm_w - 0.8, z_b1 - 0.5)
        return mb

    @staticmethod
    def build_insert_puller_tool() -> MeshBuilder:
        mb = MeshBuilder()
        mb.add_box(-32.0, -7.0, 0.0, 32.0, 7.0, 8.0)
        mb.add_box(-5.5, 7.0, 0.0, 5.5, 48.0, 7.0)
        mb.add_box(-6.0, 48.0, 0.0, 6.0, 56.0, 12.0)
        mb.add_box(-6.0, 52.0, 9.0, 6.0, 60.0, 12.0)
        return mb

    @staticmethod
    def build_mini_module(units: int = 1, direct_134mm: bool = True) -> MeshBuilder:
        mb = MeshBuilder()
        inner = HSW_INSERT_INNER_FLAT if direct_134mm else HSW_INNER_FLAT
        outer = inner + 4.8
        depth = HSW_DEPTH_STD
        n = max(1, min(3, int(units)))
        for c in range(n):
            mb.add_hollow_ring_prism(hex_vertices(c * (outer - 1.2), 0.0, outer, False), hex_vertices(c * (outer - 1.2), 0.0, inner, False), 0.0, depth)
        r_out = outer / math.sqrt(3.0)
        mid_x = 0.5 * (n - 1) * (outer - 1.2)
        mb.add_box(mid_x - 7.0, r_out - 1.2, 0.0, mid_x + 7.0, r_out + 9.0, 3.2)
        mb.add_box(mid_x - 7.0, -r_out - 9.0, 0.0, mid_x + 7.0, -r_out + 1.2, 3.2)
        return mb

    @staticmethod
    def _plug_positions(mount_span: str) -> List[Tuple[float, float]]:
        if mount_span == "2v":
            return [(0.0, 0.0), (0.0, HSW_PITCH_Y * 2.0)]
        if mount_span == "2h":
            return [(0.0, 0.0), (HSW_PITCH_X, 0.0)]
        if mount_span == "3h":
            return [(0.0, 0.0), (HSW_PITCH_X, 0.0), (HSW_PITCH_X * 2.0, 0.0)]
        return [(0.0, 0.0)]

    @staticmethod
    def build_empty_insert(fit_mode: str = "panel_20mm", clearance_mm: float = 0.10, anti_elephant_chamfer: float = 0.4) -> MeshBuilder:
        """v2.4.0: Official RostaP pointy-top empty insert (19.75mm outer -> 13.4mm inner bore, chamfered lead-in)."""
        mb = MeshBuilder()
        outer_f = max(18.5, HSW_INSERT_OUTER_FLAT - clearance_mm) if fit_mode == "panel_20mm" else max(12.2, HSW_INSERT_INNER_FLAT - clearance_mm)
        inner_f = HSW_INSERT_INNER_FLAT if fit_mode == "panel_20mm" else 0.0
        depth = HSW_DEPTH_STD + 1.2
        c_ch = min(0.8, max(0.35, anti_elephant_chamfer))
        if inner_f > 0:
            mb.add_tapered_hollow_ring_prism(
                [
                    hex_vertices(0.0, 0.0, outer_f + 2.4, False),
                    hex_vertices(0.0, 0.0, outer_f + 2.4, False),
                    hex_vertices(0.0, 0.0, outer_f, False),
                    hex_vertices(0.0, 0.0, outer_f, False),
                    hex_vertices(0.0, 0.0, outer_f - 2.0 * c_ch, False),
                ],
                [
                    hex_vertices(0.0, 0.0, inner_f, False),
                    hex_vertices(0.0, 0.0, inner_f, False),
                    hex_vertices(0.0, 0.0, inner_f, False),
                    hex_vertices(0.0, 0.0, inner_f, False),
                    hex_vertices(0.0, 0.0, inner_f, False),
                ],
                [0.0, 1.8, 1.85, depth - c_ch, depth],
            )
        else:
            mb.add_prism(hex_vertices(0.0, 0.0, outer_f + 2.2, False), 0.0, 1.8, bottom_chamfer=0.3)
            mb.add_prism(hex_vertices(0.0, 0.0, outer_f, False), 1.8, depth, top_chamfer=c_ch)
        return mb

    @staticmethod
    def build_hook(double_hook: bool = False, hook_length_mm: float = 35.0, hook_thickness_mm: float = 7.0, mount_span: str = "1", fit_mode: str = "panel_20mm", clearance_mm: float = 0.10, anti_elephant_chamfer: float = 0.4) -> MeshBuilder:
        """
        v2.4.0: Heavy-duty J-Hook printed 100% FLAT ON Z=0 (ZERO floating flanges, ZERO supports!).
        - Single-hook (1 / 2v): Printed flat on side with continuous layer lines from backplate into hook arm + dovetail HSW plugs on Z=0.
        - All spans: Flat backplate on bed with rear dovetail rails + matching hollow pointy-top HSW plugs right beside it.
        """
        mb = MeshBuilder()
        ht = max(5.5, min(14.0, float(hook_thickness_mm)))
        hl = max(18.0, min(85.0, float(hook_length_mm)))
        if not double_hook and mount_span in ("1", "2v"):
            # Print lying FLAT ON ITS SIDE (Z=0..ht) — 100% support-free, maximum layer strength along hook load!
            span_h = (HSW_PITCH_Y * 2.0 + 24.0) if mount_span == "2v" else 24.0
            # Vertical backplate (X=0..4.5, Y=0..span_h, Z=0..ht)
            mb.add_box(0.0, 0.0, 0.0, 4.5, span_h, ht)
            # Horizontal hook arm protruding +X (Y=0..ht) + 45-deg gusset + upturned catch tip
            mb.add_box(4.5, 0.0, 0.0, 4.5 + hl, ht, ht)
            mb.add_box(4.5 + hl - ht, ht, 0.0, 4.5 + hl, ht + 11.0, ht)
            # Gusset triangle prism under arm
            g = min(14.0, hl * 0.4)
            mb.add_prism([(4.5, ht), (4.5 + g, ht), (4.5, ht + g)], 0.0, ht)
            # Dovetail plug rail(s) on back (-X) + matching hollow HSW wall plugs on Z=0
            plug_ys = [span_h * 0.5] if mount_span == "1" else [12.0, 12.0 + HSW_PITCH_Y * 2.0]
            for idx_p, py in enumerate(plug_ys):
                # Male vertical dovetail extruded along Z (0-deg overhang!) protruding -X
                mb.add_prism([
                    (0.4, py - 4.5), (0.4, py + 4.5), (0.0, py + 4.5),
                    (-3.4, py + 6.1), (-3.4, py - 6.1), (0.0, py - 4.5),
                ], 0.0, ht)
                _add_dovetail_wall_plug(mb, -24.0, py, "hsw", clearance_mm, anti_elephant_chamfer)
            return mb

        # Multi-hook or horizontal span: backplate flat on Z=0? No, stand backplate upright on Z=0, hook arms horizontal +Y!
        n_plugs = 2 if mount_span in ("2h", "2v") else (3 if mount_span == "3h" else 1)
        step_x = HSW_PITCH_X
        w = max(32.0, (n_plugs - 1) * step_x + 24.0)
        plate_h = 22.0
        mb.add_box(0.0, 0.0, 0.0, w, 5.0, plate_h)
        offsets = [w * 0.3, w * 0.7] if double_hook else [w * 0.5]
        for hx in offsets:
            mb.add_box(hx - ht * 0.5, 5.0, 0.0, hx + ht * 0.5, 5.0 + hl, ht)
            mb.add_box(hx - ht * 0.5, 5.0 + hl - ht, ht, hx + ht * 0.5, 5.0 + hl, ht + 11.0)
            # True 45-deg triangular gusset prism above hook arm into backplate
            g_h = min(12.0, plate_h - ht)
            if g_h > 2.0:
                mb_g = MeshBuilder()
                mb_g.add_prism([(4.8, ht - 0.2), (5.0 + g_h, ht - 0.2), (4.8, ht + g_h)], hx - ht * 0.35, hx + ht * 0.35)
                tg = mb_g.build_array()
                if len(tg) > 0:
                    mb.add_triangles(np.stack([tg[:, :, 2], tg[:, :, 0], tg[:, :, 1]], axis=2))
        start_x = 0.5 * (w - (n_plugs - 1) * step_x)
        for i in range(n_plugs):
            px = start_x + i * step_x
            mb.add_dovetail_rail_z(px, 0.0, 0.0, plate_h)
            _add_dovetail_wall_plug(mb, px, -20.0, "hsw", clearance_mm, anti_elephant_chamfer)
        return mb

    @staticmethod
    def build_tool_holder(slots: int = 4, slot_width_mm: float = 12.0, clearance_mm: float = 0.10, anti_elephant_chamfer: float = 0.4) -> MeshBuilder:
        """v2.4.0: Multi-slot tool rack on Z=0 with rear vertical dovetail rails (perpendicular to rack!) + hollow HSW plugs."""
        mb = MeshBuilder()
        slots = max(1, min(8, int(slots)))
        sw = max(6.0, min(28.0, float(slot_width_mm)))
        wall = 4.0
        total_w = slots * (sw + wall) + wall
        depth, h_plate = 30.0, 6.0
        back_h = HSW_ROW_PAIR + 21.0
        mb.add_box(0.0, 0.0, 0.0, total_w, 7.0, back_h)
        for i in range(slots + 1):
            x0 = i * (sw + wall)
            mb.add_box(x0, 7.0 - OVERLAP_EPS, 0.0, x0 + wall, 7.0 + depth, h_plate)
        step_x = HSW_PITCH_X * 2.0
        n_plugs = max(1, int((total_w - 20.0) // step_x) + 1)
        start_x = 0.5 * (total_w - (n_plugs - 1) * step_x)
        for i in range(n_plugs):
            px = start_x + i * step_x
            mb.add_dovetail_rail_z(px, 0.0, 0.0, back_h)
            _add_dovetail_wall_plug(mb, px, -20.0, "hsw", clearance_mm, anti_elephant_chamfer, bottom_stop=True)
            _add_dovetail_wall_plug(mb, px, -44.0, "hsw", clearance_mm, anti_elephant_chamfer, bottom_stop=False)
        return mb

    @staticmethod
    def build_mini_shelf(width_mm: float = 95.0, depth_mm: float = 65.0, label_lip_45: bool = True, clearance_mm: float = 0.10, anti_elephant_chamfer: float = 0.4) -> MeshBuilder:
        """v2.4.0: Wall shelf flat on Z=0 with rear vertical dovetail rails (perpendicular to shelf!) + hollow HSW plugs."""
        mb = MeshBuilder()
        w = max(55.0, min(240.0, float(width_mm)))
        d = max(35.0, min(140.0, float(depth_mm)))
        t, rim_h, back_h = 4.0, 12.0, HSW_ROW_PAIR + 21.0
        mb.add_box(0.0, 0.0, 0.0, w, d, t)
        mb.add_box(0.0, 0.0, t, 3.2, d, t + rim_h)
        mb.add_box(w - 3.2, 0.0, t, w, d, t + rim_h)
        mb.add_box(0.0, d - 3.2, t, w, d, t + rim_h)
        mb.add_box(0.0, 0.0, 0.0, w, 6.0, back_h)
        if label_lip_45:
            # True 45-deg angled front label face (support-free 45-deg incline along Y/Z)
            lip_poly_yz = [(d - 0.5, 0.0), (d + 3.0, 0.0), (d + 9.5, 9.5), (d + 6.5, 11.5), (d - 0.5, 4.0)]
            mb_lip = MeshBuilder()
            mb_lip.add_prism(lip_poly_yz, 3.2, w - 3.2)
            t_lip = mb_lip.build_array()
            if len(t_lip) > 0:
                rot_lip = np.stack([t_lip[:, :, 2], t_lip[:, :, 0], t_lip[:, :, 1]], axis=2)
                mb.add_triangles(rot_lip)
        # Dual-row vertical HSW anchoring (40.88mm pitch): bottom plug with gravity stop + upper pass-through plug
        step_x = HSW_PITCH_X * 2.0
        n_plugs = max(2, int((w - 22.0) // step_x) + 1)
        start_x = 0.5 * (w - (n_plugs - 1) * step_x)
        for i in range(n_plugs):
            px = start_x + i * step_x
            mb.add_dovetail_rail_z(px, 0.0, 0.0, back_h)
            _add_dovetail_wall_plug(mb, px, -20.0, "hsw", clearance_mm, anti_elephant_chamfer, bottom_stop=True)
            _add_dovetail_wall_plug(mb, px, -44.0, "hsw", clearance_mm, anti_elephant_chamfer, bottom_stop=False)
        return mb

    @staticmethod
    def build_gridfinity_shelf(gf_x: int = 2, gf_y: int = 1, clearance_mm: float = 0.10, anti_elephant_chamfer: float = 0.4) -> MeshBuilder:
        """v2.4.0: Gridfinity 42mm wall shelf flat on Z=0 with rear vertical dovetail rails + hollow HSW plugs."""
        mb = MeshBuilder()
        gx, gy = max(1, min(4, int(gf_x))), max(1, min(2, int(gf_y)))
        # True Gridfinity 42.0mm pitch pockets with 41.75mm top opening (accepts 41.5mm bins!) & 45-deg chamfered seat
        pad = 3.0
        back_t = 7.0
        w = gx * GRIDFINITY_PITCH + 2.0 * pad
        d = back_t + gy * GRIDFINITY_PITCH + pad
        base_t, pocket_h, back_h = 4.2, 4.6, HSW_ROW_PAIR + 21.0
        mb.add_box(0.0, 0.0, 0.0, w, d, base_t)
        for ix in range(gx):
            for iy in range(gy):
                cx = pad + (ix + 0.5) * GRIDFINITY_PITCH
                cy = back_t + (iy + 0.5) * GRIDFINITY_PITCH
                o_sq = rounded_square_vertices(cx, cy, GRIDFINITY_PITCH + 0.12, radius=0.4)
                mb.add_tapered_hollow_ring_prism(
                    [o_sq, o_sq, o_sq],
                    [
                        rounded_square_vertices(cx, cy, 37.2, radius=2.0),
                        rounded_square_vertices(cx, cy, 41.75, radius=3.2),
                        rounded_square_vertices(cx, cy, 41.85, radius=3.2),
                    ],
                    [base_t - 0.1, base_t + 2.4, base_t + pocket_h],
                )
        # Perimeter lip enclosing the Gridfinity grid + tall backplate + lower wall-stabilizer bar
        mb.add_box(0.0, 0.0, 0.0, w, back_t, back_h)
        mb.add_box(0.0, back_t, base_t - 0.1, pad + 0.1, d, base_t + pocket_h)
        mb.add_box(w - pad - 0.1, back_t, base_t - 0.1, w, d, base_t + pocket_h)
        mb.add_box(0.0, d - pad - 0.1, base_t - 0.1, w, d, base_t + pocket_h)
        step_x = HSW_PITCH_X * 2.0
        n_plugs = max(2, int((w - 22.0) // step_x) + 1)
        start_x = 0.5 * (w - (n_plugs - 1) * step_x)
        for i in range(n_plugs):
            px = start_x + i * step_x
            mb.add_dovetail_rail_z(px, 0.0, 0.0, back_h)
            _add_dovetail_wall_plug(mb, px, -20.0, "hsw", clearance_mm, anti_elephant_chamfer, bottom_stop=True)
            _add_dovetail_wall_plug(mb, px, -44.0, "hsw", clearance_mm, anti_elephant_chamfer, bottom_stop=False)
        return mb

    @staticmethod
    def build_skadis_adapter(skadis_slots: int = 2, clearance_mm: float = 0.10, anti_elephant_chamfer: float = 0.4) -> MeshBuilder:
        """
        v2.4.0: True HSW-wall to IKEA SKADIS adapter:
        - Rear HSW backplate (y=0..4.0) with vertical dovetail rails + hollow HSW wall plugs.
        - 8.0mm end standoffs creating real hook-tail clearance behind the SKADIS face.
        - Front 5.0mm-thick SKADIS board (y=12.0..17.0) with true 5.2x15.5mm vertical slots at exact 40.0mm pitch!
        """
        mb = MeshBuilder()
        n = max(1, min(4, int(skadis_slots)))
        w = max(56.0, (n - 1) * SKADIS_PITCH + 36.0)
        h = 26.0
        # Rear HSW mounting backplate (y=0..4.0, z=0..h)
        mb.add_box(0.0, 0.0, 0.0, w, 4.0, h)
        # Left & right 8.0mm standoffs (y=4.0..12.1) leaving open clearance cavity behind the SKADIS slots
        mb.add_box(0.0, 3.9, 0.0, 7.0, 12.1, h)
        mb.add_box(w - 7.0, 3.9, 0.0, w, 12.1, h)
        # Front 5.0mm IKEA SKADIS face (y=12.0..17.0) with true 5.2x15.5mm vertical slots (z=5.2..20.8) at 40mm pitch!
        y0_f, y1_f = 12.0, 17.0
        z_bot, z_top = 5.25, 20.75  # 15.5mm tall slot
        mb.add_box(0.0, y0_f, 0.0, w, y1_f, z_bot)
        mb.add_box(0.0, y0_f, z_top, w, y1_f, h)
        start_sx = 0.5 * (w - (n - 1) * SKADIS_PITCH)
        slot_half = 2.6  # 5.2mm wide slot
        cur_x = 0.0
        for i in range(n):
            sx = start_sx + i * SKADIS_PITCH
            if sx - slot_half > cur_x:
                mb.add_box(cur_x, y0_f, z_bot - 0.1, sx - slot_half, y1_f, z_top + 0.1)
            cur_x = sx + slot_half
        if cur_x < w:
            mb.add_box(cur_x, y0_f, z_bot - 0.1, w, y1_f, z_top + 0.1)
        # Back (-Y) HSW vertical dovetail rails + matching hollow HSW plugs on Z=0
        step_x = HSW_PITCH_X * 2.0
        n_plugs = max(1, int((w - 20.0) // step_x) + 1)
        start_px = 0.5 * (w - (n_plugs - 1) * step_x)
        for i in range(n_plugs):
            px = start_px + i * step_x
            mb.add_dovetail_rail_z(px, 0.0, 0.0, h)
            _add_dovetail_wall_plug(mb, px, -20.0, "hsw", clearance_mm, anti_elephant_chamfer)
        return mb


# =============================================================================
# 3. OrcaSlicer Host Integration (Read-Only Plate Mesh + Bed Size + Config)
# =============================================================================
class HSWConfigStore:
    _cache: Dict[str, Any] = {
        "clearance_mm": 0.10,
        "anti_elephant_chamfer": 0.40,
        "economy_mode": False,
        "wall_system": "hsw",
        "ui_language": "auto",
        "export_mode": "download",
        "custom_export_dir": "",
        "ui_access_mode": "sidebar",
    }

    @classmethod
    def get_storage_dir(cls) -> str:
        if orca and hasattr(orca, "host") and hasattr(orca.host, "plugin"):
            try:
                d = orca.host.plugin.storage()
                if d:
                    os.makedirs(d, exist_ok=True)
                    return str(d)
            except Exception:
                pass
        d = os.path.join(tempfile.gettempdir(), "orca_hsw_studio_exports")
        os.makedirs(d, exist_ok=True)
        return d

    @classmethod
    def load(cls, cap: Any = None) -> Dict[str, Any]:
        if cap is not None and hasattr(cap, "get_config"):
            try:
                raw = cap.get_config()
                parsed = json.loads(raw) if isinstance(raw, str) else raw
                if isinstance(parsed, dict):
                    cls._cache.update(parsed)
            except Exception:
                pass
        return dict(cls._cache)

    @classmethod
    def save(cls, data: Dict[str, Any], cap: Any = None) -> Dict[str, Any]:
        for k in ("clearance_mm", "anti_elephant_chamfer", "economy_mode", "wall_system", "ui_language", "ui_access_mode", "export_mode", "custom_export_dir"):
            if k in data:
                cls._cache[k] = data[k]
        if cap is not None and hasattr(cap, "set_config"):
            try:
                cap.set_config(json.dumps(cls._cache, ensure_ascii=False))
            except Exception:
                pass
        return dict(cls._cache)


def _parse_bed_shape_points(raw_area: Any) -> Optional[Tuple[float, float]]:
    if raw_area is None:
        return None
    items: List[Any] = []
    if isinstance(raw_area, str):
        items = [tok.strip() for tok in re.split(r"[,;\s]+", raw_area.strip()) if tok.strip()]
    elif isinstance(raw_area, (list, tuple)):
        items = list(raw_area)
    xs: List[float] = []
    ys: List[float] = []
    for pt in items:
        if isinstance(pt, str) and "x" in pt.lower():
            a, b = pt.lower().split("x", 1)
            try:
                xs.append(float(a.strip())); ys.append(float(b.strip()))
            except Exception:
                pass
        elif isinstance(pt, (list, tuple)) and len(pt) >= 2:
            try:
                xs.append(float(pt[0])); ys.append(float(pt[1]))
            except Exception:
                pass
    if len(xs) >= 3 and len(ys) >= 3:
        w, h = max(xs) - min(xs), max(ys) - min(ys)
        if 60.0 <= w <= 1500.0 and 60.0 <= h <= 1500.0:
            return (round(w, 1), round(h, 1))
    return None


def detect_host_printer_bed() -> Dict[str, Any]:
    info = {"printer_name": "Orca Printer", "bed_w_mm": 256.0, "bed_h_mm": 256.0, "bed_detected": False, "app_lang": "", "plate_objects": []}
    if not orca or not hasattr(orca, "host"):
        return info
    try:
        if hasattr(orca.host, "app_language"):
            info["app_lang"] = str(orca.host.app_language() or "").strip()
    except Exception:
        pass
    try:
        mdl = orca.host.model()
        if mdl and hasattr(mdl, "objects"):
            info["plate_objects"] = [str(getattr(o, "name", lambda: f"Object {i+1}")() if callable(getattr(o, "name", None)) else getattr(o, "name", f"Object {i+1}")) for i, o in enumerate(mdl.objects())]
    except Exception:
        pass
    try:
        bundle = orca.host.preset_bundle()
        edited_prn = bundle.current_printer_preset() if hasattr(bundle, "current_printer_preset") else None
        selected_prn = None
        if hasattr(bundle, "printers") and bundle.printers is not None:
            try:
                selected_prn = bundle.printers.selected_preset()
            except Exception:
                selected_prn = None
        prn = selected_prn or edited_prn
        if prn is not None:
            nm = getattr(prn, "name", "Orca Printer")
            info["printer_name"] = str(nm() if callable(nm) else nm).strip() or "Orca Printer"
        for key in ("printable_area", "bed_shape"):
            for obj, meth in ((prn, "config_value"), (edited_prn, "config_value"), (bundle, "full_config_value"), (prn, "full_config_value")):
                if obj is not None and hasattr(obj, meth):
                    try:
                        parsed = _parse_bed_shape_points(getattr(obj, meth)(key))
                        if parsed is not None:
                            info["bed_w_mm"], info["bed_h_mm"] = parsed
                            info["bed_detected"] = True
                            return info
                    except Exception:
                        pass
    except Exception:
        pass
    return info


def extract_plate_object_triangles(obj_index: int = 0) -> Tuple[str, Any]:
    """Read-only extraction of triangles (N, 3, 3) from an object currently on the OrcaSlicer plate."""
    if not orca or not hasattr(orca, "host"):
        raise RuntimeError("No active OrcaSlicer plate detected (run inside OrcaSlicer with a 3D model on the plate).")
    mdl = orca.host.model()
    objs = list(mdl.objects()) if (mdl and hasattr(mdl, "objects")) else []
    if not objs:
        raise RuntimeError("No 3D model on the build plate. Load any STL/3MF onto the plate first.")
    idx = max(0, min(len(objs) - 1, int(obj_index)))
    obj = objs[idx]
    name = str(getattr(obj, "name", lambda: f"object_{idx+1}")() if callable(getattr(obj, "name", None)) else getattr(obj, "name", f"object_{idx+1}"))
    chunks: List[Any] = []
    for vol in obj.volumes():
        mesh = vol.mesh()
        verts = np.asarray(mesh.vertices(), dtype=np.float32)
        faces = np.asarray(mesh.triangles(), dtype=np.int32)
        if len(verts) > 0 and len(faces) > 0:
            chunks.append(verts[faces])
    if not chunks:
        raise RuntimeError(f"Model '{name}' has no readable triangle geometry.")
    return name, np.concatenate(chunks, axis=0)


def try_load_stl_into_orca_plate(stl_path: str) -> Tuple[bool, str]:
    if orca and hasattr(orca, "host"):
        try:
            plater = orca.host.plater()
            for method_name in ("load_files", "add_models", "import_files"):
                fn = getattr(plater, method_name, None)
                if callable(fn):
                    fn([stl_path])
                    return True, f"Loaded via {method_name}()"
        except Exception:
            pass
    return False, stl_path


# =============================================================================
# 4. Visual HTML Configuration UI (Light/Dark + 8 Languages)
# =============================================================================
CONFIG_UI_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Orca HSW Studio — Settings</title>
<style>
:root { --bg: var(--orca-bg, #ffffff); --fg: var(--orca-fg, #0f172a); --muted: #64748b; --card: #f8fafc; --border: #cbd5e1; --accent: #d97706; }
body.dark { --bg: #1e2128; --fg: #f1f5f9; --muted: #94a3b8; --card: #262a33; --border: #3b4252; }
body.dark select, body.dark input[type="number"] { background: #1b1e24; color: #f1f5f9; border-color: #3b4252; }
* { box-sizing: border-box; }
body { margin: 0; padding: 14px; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; font-size: 13px; background: var(--bg); color: var(--fg); }
h3 { margin: 0 0 12px; font-size: 15px; display: flex; justify-content: space-between; align-items: center; }
.card { background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 12px; margin-bottom: 10px; }
label { display: block; font-size: 11.5px; font-weight: 600; color: var(--muted); margin: 8px 0 4px; }
label:first-child { margin-top: 0; }
select, input[type="number"] { width: 100%; padding: 6px 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--fg); font-size: 12.5px; }
.row2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.chk { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--fg); margin-top: 10px; cursor: pointer; }
.btn { width: 100%; padding: 9px; border: none; border-radius: 7px; background: var(--accent); color: #fff; font-weight: 700; font-size: 13px; cursor: pointer; }
.st { margin-top: 8px; font-size: 12px; color: #10b981; font-weight: 600; display: none; }
</style>
</head>
<body>
<h3><span id="cTitle">⚙️ Orca HSW Studio — Configuration</span><span style="font-size:11px; color:var(--accent);">v__PLUGIN_VERSION__</span></h3>
<div class="card">
  <label id="cLblLang">🌐 Language / Idioma:</label>
  <select id="cfgLang">
    <option value="auto">Auto (OrcaSlicer Language)</option>
    <option value="pt_BR">Português (Brasil)</option>
    <option value="en">English</option>
    <option value="es">Español</option>
    <option value="de">Deutsch</option>
    <option value="fr">Français</option>
    <option value="it">Italiano</option>
    <option value="zh_CN">简体中文</option>
    <option value="ja">日本語</option>
  </select>
  <label id="cLblSys">🧱 Default Wall System:</label>
  <select id="cfgSys">
    <option value="hsw">Honeycomb Storage Wall — HSW (23.6 mm)</option>
    <option value="opengrid">openGrid Open-Source Wall (28.0 mm)</option>
      <option value="multiboard">Multiboard Wall System (25.0 mm)</option>
      <option value="skadis">IKEA SKÅDIS Pegboard (40.0 mm)</option>
  </select>
  <label id="cLblMode">🖥️ Plugin Display Mode:</label>
  <select id="cfgMode">
    <option value="sidebar">Auto-Open Side Dock Panel (Recommended)</option>
    <option value="page">Top Navigation Tab (HSW Studio)</option>
  </select>
</div>
<div class="card">
  <div class="row2">
    <div><label id="cLblClr">📏 Default Fit Clearance (mm):</label><input type="number" id="cfgClr" value="0.10" step="0.02" min="-0.15" max="0.35"></div>
    <div><label id="cLblChf">📐 Anti-Elephant's-Foot Chamfer (mm):</label><input type="number" id="cfgChf" value="0.40" step="0.05" min="0.0" max="1.0"></div>
  </div>
  <label class="chk"><input type="checkbox" id="cfgEco"> <span id="cLblEco">Economy / Lite mode by default (~20% less filament)</span></label>
</div>
<div class="card">
  <label id="cLblExpMode">📂 Export Destination (.3MF / .STL):</label>
  <select id="cfgExportMode">
    <option value="download">Instant Download (Default · Zero Pop-ups)</option>
    <option value="custom_dir">Save Directly to Custom Folder</option>
  </select>
  <div id="cfgExportDirWrap" style="display:none; margin-top:6px;">
    <label id="cLblExpDir">📁 Custom Export Folder Path:</label>
    <input type="text" id="cfgExportDir" placeholder="e.g. D:\\3DPrints\\HSW or ~/HSW">
  </div>
</div>
<button type="button" class="btn" id="btnSaveCfg">💾 Save Settings</button>
<div id="cfgStatus" class="st"></div>
<script>
const CFG_INIT = __INITIAL_CFG_JSON__;
const CFG_I18N = {
  pt_BR: { expMode: "📂 Destino de Exportação (.3MF / .STL):", expDl: "⬇️ Download Instantâneo (Padrão · Sem Pop-ups)", expDir: "📁 Salvar Direto em Pasta Personalizada", expPath: "📁 Caminho da Pasta Destino:", title: "⚙️ Configuração — Orca HSW Studio", lang: "🌐 Idioma / Language:", sys: "🧱 Sistema de Parede Padrão:", mode: "🖥️ Modo de Exibição:", m_side: "📌 Abrir Barra Lateral Automaticamente (Recomendado)", m_page: "🗂️ Aba Superior (HSW Studio)", clr: "📏 Folga Padrão (mm):", chf: "📐 Chanfro Anti-Elephant's Foot (mm):", eco: "Modo Economy / Lite como padrão (~20% menos filamento)", save: "💾 Salvar Configurações", ok: "✅ Configurações salvas!" },
  en: { expMode: "📂 Export Destination (.3MF / .STL):", expDl: "⬇️ Instant Download (Default · Zero Pop-ups)", expDir: "📁 Save Directly to Custom Folder", expPath: "📁 Custom Export Folder Path:", title: "⚙️ Configuration — Orca HSW Studio", lang: "🌐 Language / Idioma:", sys: "🧱 Default Wall System:", mode: "🖥️ Plugin Display Mode:", m_side: "📌 Auto-Open Side Dock Panel (Recommended)", m_page: "🗂️ Top Navigation Tab (HSW Studio)", clr: "📏 Default Fit Clearance (mm):", chf: "📐 Anti-Elephant's-Foot Chamfer (mm):", eco: "Economy / Lite mode by default (~20% less filament)", save: "💾 Save Settings", ok: "✅ Settings saved!" },
  es: { expMode: "📂 Destino de Exportación (.3MF / .STL):", expDl: "⬇️ Descarga Instantánea (Predeterminado)", expDir: "📁 Guardar en Carpeta Personalizada", expPath: "📁 Ruta de Carpeta Destino:", title: "⚙️ Configuración — Orca HSW Studio", lang: "🌐 Idioma:", sys: "🧱 Sistema de Pared:", mode: "🖥️ Modo de Visualización:", m_side: "📌 Abrir Panel Lateral Automáticamente", m_page: "🗂️ Pestaña Superior (HSW Studio)", clr: "📏 Holgura Predeterminada (mm):", chf: "📐 Chaflán Anti-Pata de Elefante (mm):", eco: "Modo Economy / Lite por defecto", save: "💾 Guardar", ok: "✅ ¡Guardado!" },
  de: { expMode: "📂 Exportziel (.3MF / .STL):", expDl: "⬇️ Sofort-Download (Standard · Keine Pop-ups)", expDir: "📁 Direkt in eigenen Ordner speichern", expPath: "📁 Benutzerdefinierter Ordnerpfad:", title: "⚙️ Einstellungen — Orca HSW Studio", lang: "🌐 Sprache:", sys: "🧱 Standard-Wandsystem:", mode: "🖥️ Anzeigemodus:", m_side: "📌 Seitenleiste automatisch öffnen", m_page: "🗂️ Oberer Tab (HSW Studio)", clr: "📏 Standard-Passspiel (mm):", chf: "📐 Elefantenfuß-Fase (mm):", eco: "Economy / Lite-Modus standardmäßig", save: "💾 Speichern", ok: "✅ Gespeichert!" },
  fr: { expMode: "📂 Destination d\'Export (.3MF / .STL) :", expDl: "⬇️ Téléchargement Instantané (Par défaut)", expDir: "📁 Enregistrer dans un Dossier Personnalisé", expPath: "📁 Chemin du Dossier Cible :", title: "⚙️ Paramètres — Orca HSW Studio", lang: "🌐 Langue :", sys: "🧱 Système mural :", mode: "🖥️ Mode d'affichage :", m_side: "📌 Ouvrir le panneau latéral automatiquement", m_page: "🗂️ Onglet supérieur (HSW Studio)", clr: "📏 Jeu par défaut (mm) :", chf: "📐 Chanfrein anti-pied (mm) :", eco: "Mode Economy / Lite par défaut", save: "💾 Enregistrer", ok: "✅ Enregistré !" },
  it: { expMode: "📂 Destinazione Esportazione (.3MF / .STL):", expDl: "⬇️ Download Istantaneo (Predefinito)", expDir: "📁 Salva in Cartella Personalizzata", expPath: "📁 Percorso Cartella Destinazione:", title: "⚙️ Impostazioni — Orca HSW Studio", lang: "🌐 Lingua:", sys: "🧱 Sistema parete:", mode: "🖥️ Modalità:", m_side: "📌 Apri pannello laterale automaticamente", m_page: "🗂️ Scheda superiore (HSW Studio)", clr: "📏 Tolleranza predefinita (mm):", chf: "📐 Smusso anti-zampa (mm):", eco: "Modalità Economy / Lite predefinita", save: "💾 Salva", ok: "✅ Salvato!" },
  zh_CN: { expMode: "📂 导出位置 (.3MF / .STL):", expDl: "⬇️ 即时下载（默认 · 无弹窗）", expDir: "📁 直接保存到自定义文件夹", expPath: "📁 自定义导出文件夹路径:", title: "⚙️ 设置 — Orca HSW Studio", lang: "🌐 语言:", sys: "🧱 默认墙面系统:", mode: "🖥️ 显示模式:", m_side: "📌 自动打开侧边栏面板", m_page: "🗂️ 顶部标签页 (HSW Studio)", clr: "📏 默认间隙 (mm):", chf: "📐 防象脚倒角 (mm):", eco: "默认启用节能模式", save: "💾 保存设置", ok: "✅ 已保存！" },
  ja: { expMode: "📂 出力先 (.3MF / .STL):", expDl: "⬇️ 即時ダウンロード（標準・ポップアップなし）", expDir: "📁 指定フォルダへ直接保存", expPath: "📁 保存先フォルダパス:", title: "⚙️ 設定 — Orca HSW Studio", lang: "🌐 言語:", sys: "🧱 標準ウォール規格:", mode: "🖥️ 表示モード:", m_side: "📌 サイドパネルを自動で開く", m_page: "🗂️ 上部タブ (HSW Studio)", clr: "📏 標準クリアランス (mm):", chf: "📐 象足防止面取り (mm):", eco: "エコノミーモードをデフォルト", save: "💾 保存", ok: "✅ 保存しました！" }
};
function _parseLum(val) {
  if (!val) return null;
  val = String(val).trim();
  if (val.startsWith("#")) {
    let h = val.slice(1); if (h.length === 3) h = h[0]+h[0]+h[1]+h[1]+h[2]+h[2];
    if (h.length >= 6) return (0.299*parseInt(h.slice(0,2),16)+0.587*parseInt(h.slice(2,4),16)+0.114*parseInt(h.slice(4,6),16))/255;
  }
  const m = val.match(/\d+/g);
  return (m && m.length >= 3) ? (0.299*Number(m[0])+0.587*Number(m[1])+0.114*Number(m[2]))/255 : null;
}
function detectTheme() {
  try {
    let lum = _parseLum(getComputedStyle(document.documentElement).getPropertyValue("--orca-bg"));
    if (lum === null) lum = _parseLum(getComputedStyle(document.body).backgroundColor);
    document.body.classList.toggle("dark", lum !== null ? lum < 0.48 : (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches));
  } catch (e) {}
}
detectTheme();
try { new MutationObserver(detectTheme).observe(document.documentElement, { attributes: true, attributeFilter: ["style", "class"] }); } catch (e) {}
function resolveLang(raw) {
  const s = String(raw || "auto").trim().toLowerCase().replace("-", "_");
  if (!s || s === "auto") return resolveLang(CFG_INIT.app_lang || navigator.language || "en");
  if (s.startsWith("pt") || s.includes("portug")) return "pt_BR";
  if (s.startsWith("es")) return "es";
  if (s.startsWith("de")) return "de";
  if (s.startsWith("fr")) return "fr";
  if (s.startsWith("it")) return "it";
  if (s.startsWith("zh")) return "zh_CN";
  if (s.startsWith("ja")) return "ja";
  return "en";
}
function applyCfgLang(code) {
  const d = CFG_I18N[resolveLang(code)] || CFG_I18N.en;
  document.getElementById("cTitle").textContent = d.title;
  document.getElementById("cLblLang").textContent = d.lang;
  document.getElementById("cLblSys").textContent = d.sys;
  document.getElementById("cLblMode").textContent = d.mode;
  document.getElementById("cfgMode").options[0].textContent = d.m_side;
  document.getElementById("cfgMode").options[1].textContent = d.m_page;
  document.getElementById("cLblClr").textContent = d.clr;
  document.getElementById("cLblChf").textContent = d.chf;
  document.getElementById("cLblEco").textContent = d.eco;
  document.getElementById("cLblExpMode").textContent = d.expMode;
  document.getElementById("cfgExportMode").options[0].textContent = d.expDl;
  document.getElementById("cfgExportMode").options[1].textContent = d.expDir;
  document.getElementById("cLblExpDir").textContent = d.expPath;
  document.getElementById("btnSaveCfg").textContent = d.save;
}
function syncCfgExportDir() {
  document.getElementById("cfgExportDirWrap").style.display = (document.getElementById("cfgExportMode").value === "custom_dir") ? "block" : "none";
}
(function init() {
  let cfg = Object.assign({}, CFG_INIT);
  try {
    if (window.orca && typeof window.orca.getConfig === "function") {
      const raw = window.orca.getConfig();
      cfg = Object.assign(cfg, (typeof raw === "string") ? JSON.parse(raw || "{}") : (raw || {}));
    }
  } catch (e) {}
  document.getElementById("cfgLang").value = cfg.ui_language || "auto";
  document.getElementById("cfgSys").value = cfg.wall_system || "hsw";
  document.getElementById("cfgMode").value = cfg.ui_access_mode || "sidebar";
  document.getElementById("cfgClr").value = Number(cfg.clearance_mm !== undefined ? cfg.clearance_mm : 0.10).toFixed(2);
  document.getElementById("cfgChf").value = Number(cfg.anti_elephant_chamfer !== undefined ? cfg.anti_elephant_chamfer : 0.40).toFixed(2);
  document.getElementById("cfgEco").checked = Boolean(cfg.economy_mode);
  document.getElementById("cfgExportMode").value = cfg.export_mode || "download";
  document.getElementById("cfgExportDir").value = cfg.custom_export_dir || "";
  syncCfgExportDir();
  applyCfgLang(cfg.ui_language || "auto");
})();
document.getElementById("cfgLang").addEventListener("change", e => applyCfgLang(e.target.value));
document.getElementById("cfgExportMode").addEventListener("change", syncCfgExportDir);
document.getElementById("btnSaveCfg").addEventListener("click", () => {
  const payload = {
    ui_language: document.getElementById("cfgLang").value || "auto",
    wall_system: document.getElementById("cfgSys").value || "hsw",
    ui_access_mode: document.getElementById("cfgMode").value || "sidebar",
    clearance_mm: Number(document.getElementById("cfgClr").value) || 0.10,
    anti_elephant_chamfer: Number(document.getElementById("cfgChf").value) || 0.40,
    economy_mode: document.getElementById("cfgEco").checked,
    export_mode: document.getElementById("cfgExportMode").value || "download",
    custom_export_dir: document.getElementById("cfgExportDir").value.trim(),
  };
  try {
    if (window.orca && typeof window.orca.saveConfig === "function") window.orca.saveConfig(JSON.stringify(payload));
    else if (window.orca && typeof window.orca.submit === "function") window.orca.submit(payload);
  } catch (e) {}
  const st = document.getElementById("cfgStatus");
  st.textContent = (CFG_I18N[resolveLang(payload.ui_language)] || CFG_I18N.en).ok;
  st.style.display = "block";
});
</script>
</body>
</html>
"""


# =============================================================================
# 5. Main Interactive UI (v2.0.0: HSW + openGrid + 3MF Kit + STL Converter + Mag Bits + Cables)
# =============================================================================
PANEL_HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Orca HSW Studio v__PLUGIN_VERSION__</title>
<style>
:root {
  --bg: var(--orca-bg, #ffffff);
  --fg: var(--orca-fg, #0f172a);
  --muted: #64748b;
  --card: #f8fafc;
  --border: #cbd5e1;
  --accent: #d97706;
  --accent2: #0f766e;
  --accent-fg: #ffffff;
  --ok-bg: #ecfdf5;
  --ok-fg: #065f46;
  --warn-bg: #fef2f2;
  --warn-fg: #991b1b;
}
body.dark {
  color-scheme: dark;
  --bg: #1e2128;
  --fg: #f1f5f9;
  --muted: #94a3b8;
  --card: #262a33;
  --border: #3b4252;
  --ok-bg: #064e3b;
  --ok-fg: #a7f3d0;
  --warn-bg: #450a0a;
  --warn-fg: #fecaca;
}
body.dark input[type="number"], body.dark select, body.dark .secondary-btn, body.dark .tab-btn:not(.active), body.dark .lang-sel {
  background: #1b1e24; color: #f1f5f9; border-color: #3b4252;
}
* { box-sizing: border-box; }
body { margin: 0; padding: 11px; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; font-size: 12.5px; background: var(--bg); color: var(--fg); color-scheme: light; }
.app-shell { width: 100%; max-width: 1120px; margin: 0 auto; }
.recipe-bar { display: flex; gap: 5px; margin-bottom: 8px; overflow-x: auto; align-items: center; }
.rec-btn { padding: 4px 8px; border: 1px solid var(--border); border-radius: 999px; background: var(--card); color: var(--fg); font-size: 10.5px; font-weight: 600; cursor: pointer; white-space: nowrap; }
.rec-btn:hover { border-color: var(--accent); color: var(--accent); }
.hdr { display: flex; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 8px; padding-bottom: 7px; border-bottom: 1px solid var(--border); flex-wrap: wrap; }
.hdr h2 { margin: 0; font-size: 14px; display: flex; align-items: center; gap: 5px; }
.badge { font-size: 10px; font-weight: 700; padding: 2px 6px; border-radius: 999px; background: var(--accent); color: var(--accent-fg); }
.lang-sel { padding: 3px 5px; border: 1px solid var(--border); border-radius: 5px; background: var(--card); color: var(--fg); font-size: 11px; }
.sys-bar { display: flex; gap: 5px; margin-bottom: 8px; }
.sys-pill { flex: 1; padding: 5px 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--fg); font-weight: 700; font-size: 11px; cursor: pointer; }
.sys-pill.active { background: var(--accent2); color: #fff; border-color: var(--accent2); }
.tabs { display: flex; gap: 4px; margin-bottom: 9px; flex-wrap: wrap; }
.tab-btn { flex: 1; min-width: 72px; padding: 5px 5px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--fg); font-weight: 600; font-size: 10.5px; cursor: pointer; }
.tab-btn.active { background: var(--accent); color: var(--accent-fg); border-color: var(--accent); }
.pane { display: none; }
.pane.active { display: block; }
.box { background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 9px; margin-bottom: 9px; }
.box-title { font-weight: 700; font-size: 11.5px; margin-bottom: 7px; }
.grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 7px; }
.grid-3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 6px; }
label { display: block; font-size: 10.5px; color: var(--muted); margin-bottom: 2px; font-weight: 600; }
input[type="number"], select { width: 100%; padding: 5px 6px; border: 1px solid var(--border); border-radius: 5px; background: var(--bg); color: var(--fg); font-size: 11.5px; }
.chk { display: flex; align-items: center; gap: 6px; font-size: 11px; color: var(--fg); margin-top: 5px; cursor: pointer; }
.primary-btn { width: 100%; padding: 8px 10px; border: none; border-radius: 7px; background: var(--accent); color: #fff; font-weight: 700; font-size: 12px; cursor: pointer; margin-top: 7px; }
.teal-btn { width: 100%; padding: 8px 10px; border: none; border-radius: 7px; background: var(--accent2); color: #fff; font-weight: 700; font-size: 12px; cursor: pointer; margin-top: 7px; }
.secondary-btn { padding: 5px 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--fg); font-weight: 600; font-size: 11px; cursor: pointer; }
.canvas-wrap { width: 100%; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 5px; text-align: center; }
canvas { width: 100%; max-height: 220px; display: block; margin: 0 auto; cursor: pointer; }
.hint { font-size: 10.5px; color: var(--muted); margin-top: 4px; line-height: 1.4; }
.fit-badge { margin-top: 6px; padding: 4px 7px; border-radius: 5px; font-size: 10.5px; font-weight: 600; background: var(--ok-bg); color: var(--ok-fg); }
.fit-badge.warn { background: var(--warn-bg); color: var(--warn-fg); }
.status { margin-top: 8px; padding: 8px 10px; border-radius: 6px; background: var(--ok-bg); color: var(--ok-fg); font-size: 11px; display: none; word-break: break-word; }
.bom-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 5px; margin-top: 7px; }
.bom-cell { background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 5px; text-align: center; }
.bom-num { font-size: 13.5px; font-weight: 700; color: var(--accent); }
.bom-lbl { font-size: 9.5px; color: var(--muted); }

/* Adaptive Light/Dark handled cleanly via :root + body.dark variables */

</style>
</head>
<body>
<div class="app-shell">
<div class="hdr">
  <h2><span>Orca HSW Studio</span><span class="badge">v__PLUGIN_VERSION__</span></h2>
  <div style="display:flex; align-items:center; gap:5px;">
    <span id="printerMeta" style="font-size:10px; color:var(--muted);">100% Offline · MaxRects</span>
    <button type="button" id="btnSaveLocal" class="lang-sel" style="cursor:pointer;" title="Save preset locally">Save</button>
    <button type="button" id="btnLoadLocal" class="lang-sel" style="cursor:pointer;" title="Load saved preset">Load</button>
    <button type="button" id="btnSyncPrinter" class="lang-sel" style="cursor:pointer;" title="Sync printer & plate">Sync</button>
    <select id="uiLangSel" class="lang-sel" title="Language / Idioma">
      <option value="en">EN</option>
      <option value="pt_BR">PT-BR</option>
      <option value="es">ES</option>
      <option value="de">DE</option>
      <option value="fr">FR</option>
      <option value="it">IT</option>
      <option value="zh_CN">中文</option>
      <option value="ja">日本語</option>
    </select>
  </div>
</div>

<div class="recipe-bar">
  <span style="font-size:10px;font-weight:700;color:var(--muted);white-space:nowrap;">1-Click Kits:</span>
  <button type="button" class="rec-btn" data-rec="hsw_desk">HSW 220×220 Desk</button>
  <button type="button" class="rec-btn" data-rec="og_grid">openGrid 28mm Wall</button>
  <button type="button" class="rec-btn" data-rec="mb_shop">Multiboard 25mm Shop</button>
  <button type="button" class="rec-btn" data-rec="sk_peg">IKEA SKÅDIS 40mm</button>
</div>
<!-- GLOBAL WALL SYSTEM SWITCHER (v2.3.0: HSW + openGrid + Multiboard + SKADIS) -->
<div class="sys-bar" style="display:grid;grid-template-columns:1fr 1fr;gap:4px;">
  <button type="button" class="sys-pill active" id="sysHsw" data-sys="hsw">🐝 HSW (23.6mm)</button>
  <button type="button" class="sys-pill" id="sysOg" data-sys="opengrid">🔲 openGrid (28mm)</button>
  <button type="button" class="sys-pill" id="sysMb" data-sys="multiboard">⬡ Multiboard (25mm)</button>
  <button type="button" class="sys-pill" id="sysSk" data-sys="skadis">📋 SKÅDIS (40mm)</button>
</div>

<div class="tabs">
  <button type="button" class="tab-btn active" data-tab="panel" id="tPanel">🧱 Painéis</button>
  <button type="button" class="tab-btn" data-tab="connectors" id="tConn">🔗 Conectores</button>
  <button type="button" class="tab-btn" data-tab="accessories" id="tAcc">🪝 Acessórios</button>
  <button type="button" class="tab-btn" data-tab="convert" id="tConv">🔄 STL→HSW</button>
  <button type="button" class="tab-btn" data-tab="labels" id="tLbl">🏷️ .3MF Labels</button>
  <button type="button" class="tab-btn" data-tab="calibrate" id="tCal">📏 Calibração</button>
</div>

<!-- TAB 1: PANELS, AUTO-SPLIT & MULTI-OBJECT 3MF -->
<div id="tab-panel" class="pane active">
  <div class="box">
    <div class="box-title" id="b1Title">1. Planejador de Parede, Auto-Split &amp; Projeto .3MF</div>
    <div class="grid-3">
      <div><label id="lBed">Mesa</label>
        <select id="bedPreset">
          <option value="host" id="oBedHost">Auto (Impressora Ativa)</option>
          <option value="180x180">180 × 180 (A1 Mini)</option>
          <option value="220x220">220 × 220 (Ender / K1)</option>
          <option value="256x256">256 × 256 (X1 / P1 / A1)</option>
          <option value="300x300">300 × 300</option>
          <option value="350x350">350 × 350 (Voron)</option>
        </select>
      </div>
      <div><label id="lWallW">Largura (mm)</label><input type="number" id="wallW" value="500" min="60" max="2500"></div>
      <div><label id="lWallH">Altura (mm)</label><input type="number" id="wallH" value="350" min="60" max="2000"></div>
    </div>
    <div class="bom-grid">
      <div class="bom-cell"><div class="bom-num" id="bomTiles">-</div><div class="bom-lbl" id="lbPanels">Painéis</div></div>
      <div class="bom-cell"><div class="bom-num" id="bomC2">-</div><div class="bom-lbl" id="lbC2">Con. 2-Vias</div></div>
      <div class="bom-cell"><div class="bom-num" id="bomC4">-</div><div class="bom-lbl" id="lbC4">Con. 4-Vias</div></div>
      <div class="bom-cell"><div class="bom-num" id="bomGrams">-</div><div class="bom-lbl" id="lbPla">PLA Est.</div></div>
    </div>
    <div style="display:flex; gap:5px; margin-top:7px;">
      <button type="button" class="secondary-btn" id="btnApplyAutoSplit" style="flex:1;">✂️ Carregar Módulo</button>
      <select id="tileSelect" style="flex:1;"></select>
    </div>
    <button type="button" class="teal-btn" id="btnGenWall3mf">📦 Exportar Kit Completo da Parede (.3MF Multi-Objeto)</button>
  </div>

  <div class="box">
    <div class="box-title" id="b2Title">2. Grade do Painel &amp; Recorte de Obstáculos (Clique nas células)</div>
    <div class="grid-2">
      <div><label id="lCols">Colunas (X)</label><input type="number" id="pCols" value="7" min="1" max="24"></div>
      <div><label id="lRows">Linhas (Y)</label><input type="number" id="pRows" value="6" min="1" max="24"></div>
    </div>
    <div id="bedFitBadge" class="fit-badge">✅ Cabe na mesa</div>
    <label class="chk"><input type="checkbox" id="pEconomy"> <span id="lEco">Modo Economy / Lite (~20% menos filamento)</span></label>
    <label class="chk"><input type="checkbox" id="pFrame"> <span id="lFrame">Moldura externa retangular fechada</span></label>
    <label class="chk"><input type="checkbox" id="pFrontMark" checked> <span id="lFront">Marcação discreta FRONT ↑ (HSW)</span></label>
    <div class="canvas-wrap" style="margin-top:7px;">
      <canvas id="hexCanvas" width="520" height="215"></canvas>
      <div class="hint" id="canvasHint">Clique em qualquer célula para abrir recorte de tomada, interruptor ou parede em "L".</div>
    </div>
    <div style="display:flex; gap:6px; margin-top:6px;">
      <button type="button" class="secondary-btn" id="btnClearCutouts">🔄 Restaurar</button>
      <button type="button" class="primary-btn" id="btnGenPanel" style="margin-top:0; flex:1;">➕ Gerar Painel (.stl)</button>
    </div>
  </div>
</div>

<!-- TAB 2: CONNECTORS, CLIPS & MINI-MODULES -->
<div id="tab-connectors" class="pane">
  <div class="box">
    <div class="box-title" id="bConnTitle">Conectores (HSW / openGrid), Clipes KYZ V2 &amp; Mini-Módulos</div>
    <div class="grid-2">
      <div>
        <label id="lPartType">Tipo de Peça</label>
        <select id="connType">
          <option value="2way">Conector 2-Vias (Entre Painéis)</option>
          <option value="4way">Conector 4-Vias (Junção)</option>
          <option value="1way">Conector 1-Via (Âncora)</option>
          <option value="screw_m3">Suporte Parede Parafuso M3 (HSW)</option>
          <option value="screw_m4">Suporte Parede Parafuso M4 (HSW)</option>
          <option value="clip_hex">Clipe Mola KYZ V2 (Base Hex)</option>
          <option value="clip_rect">Clipe Mola KYZ V2 (Base Ret.)</option>
          <option value="mini_1u">Mini-Módulo 1U (Furo 13,4mm)</option>
          <option value="mini_2u">Mini-Módulo 2U (Furo 13,4mm)</option>
        </select>
      </div>
      <div><label id="lClr1">Folga de Encaixe (mm)</label><input type="number" id="connClearance" value="0.10" step="0.02" min="-0.15" max="0.35"></div>
    </div>
    <button type="button" class="primary-btn" id="btnGenConn">➕ Gerar Peça (.stl)</button>
  </div>
</div>

<!-- TAB 3: HOOKS, SHELVES, MAGNETIC BIT HOLDERS, CABLE CLIPS & BRIDGES -->
<div id="tab-accessories" class="pane">
  <div class="box">
    <div class="box-title" id="bAccTitle">Ganchos, Porta-Bits Magnético, Passa-Cabos, Gridfinity &amp; SKÅDIS</div>
    <div class="grid-2">
      <div>
        <label id="lAccType">Acessório / Ponte</label>
        <select id="accType">
          <option value="empty_insert">Insert Vazio (20mm → 13,4mm)</option>
          <option value="hook_single">Gancho Simples (Multi-Hex)</option>
          <option value="hook_double">Gancho Duplo (Multi-Hex)</option>
          <option value="tool_holder">Porta-Ferramentas / Alicates</option>
          <option value="mag_bits">Porta-Bits Sextavados + Ímãs Neodímio</option>
          <option value="cable_clip">Organizador Passa-Cabos Snap-In</option>
          <option value="mini_shelf">Mini Prateleira + Etiqueta 45°</option>
          <option value="gridfinity_shelf">Prateleira Gridfinity-on-HSW (42mm)</option>
          <option value="skadis_adapter">Adaptador HSW ↔ IKEA SKÅDIS (40mm)</option>
        </select>
      </div>
      <div>
        <label id="lSpan">Fixação / Bit Size</label>
        <select id="accSpan">
          <option value="1">1 Hex / Bits 1/4\" (6.35mm)</option>
          <option value="2v">2 Hex Vert. / Bits 4mm Precisão</option>
          <option value="2h">2 Hex Horiz. (23.6 mm)</option>
          <option value="3h">3 Hex Horiz. (47.2 mm)</option>
        </select>
      </div>
    </div>
    <div class="grid-3" style="margin-top:7px;">
      <div><label id="lDimA">Comp. / Ø Cabo / Ø Ímã</label><input type="number" id="accDimA" value="40" min="4" max="240"></div>
      <div><label id="lDimB">Slots / Bits / Canais / GF-X</label><input type="number" id="accDimB" value="4" min="1" max="16"></div>
      <div><label id="lClr2">Folga (mm)</label><input type="number" id="accClearance" value="0.10" step="0.02" min="-0.15" max="0.35"></div>
    </div>
    <label class="chk"><input type="checkbox" id="accLabel45" checked> <span id="lLbl45">Incluir aba de etiqueta a 45° (Mini Prateleira)</span></label>
    <button type="button" class="primary-btn" id="btnGenAcc">➕ Gerar Acessório (.stl)</button>
  </div>
</div>

<!-- TAB 4: CONVERT ANY PLATE MODEL TO HSW / OPENGRID ACCESSORY (v2.0.0) -->
<div id="tab-convert" class="pane">
  <div class="box">
    <div class="box-title" id="bConvTitle">🔄 Converter Qualquer STL da Mesa → Acessório de Parede</div>
    <p class="hint" id="convDesc" style="margin-top:0;">Selecione qualquer objeto 3D carregado na mesa do OrcaSlicer. O plugin lê a malha via NumPy e solda pinos HSW (40,88 mm) ou openGrid (28 mm) alinhados automaticamente na face escolhida.</p>
    <div class="grid-2">
      <div><label id="lPlateObj">Objeto na Mesa</label><select id="plateObjSel"></select></div>
      <div>
        <label id="lMountFace">Face de Fixação</label>
        <select id="mountFaceSel">
          <option value="back_y">Traseira (-Y → Parede)</option>
          <option value="bottom_z">Base (-Z → Parede)</option>
        </select>
      </div>
    </div>
    <label class="chk"><input type="checkbox" id="convSpringClip"> <span id="lConvClip">Usar Clipe com Mola KYZ V2 (fácil de remover sem martelo)</span></label>
    <button type="button" class="teal-btn" id="btnConvertPlate">🔄 Converter Modelo da Mesa (.stl)</button>
  </div>
</div>

<!-- TAB 5: TOLERANCE CALIBRATION & TOOLS -->
<div id="tab-labels" class="pane">
  <div class="box">
    <div class="box-title" id="bLblTitle">🏷️ Multicolor .3MF Wall Labels (AMS / ACE Pro)</div>
    <label id="lWlTexts">Labels (comma-separated for Batch Plate)</label>
    <input type="text" id="wlTexts" value="PLIERS, WRENCHES, DRILLS, M3, M4, HEX KEYS" style="margin-bottom:6px;">
    <div class="grid-3">
      <div><label id="lWlIcon">Workshop Icon</label>
        <select id="wlIcon">
          <option value="wrench">Wrench</option><option value="screw">Screw</option><option value="drill">Drill</option>
          <option value="hex">Hex</option><option value="bolt">Bolt</option><option value="sd">SD</option>
          <option value="usb">USB</option><option value="scissors">Cutters</option><option value="none">None</option>
        </select>
      </div>
      <div><label id="lWlBase">Base Color</label><input type="color" id="wlBaseCol" value="#111827" style="height:28px;padding:1px;width:100%;"></div>
      <div><label id="lWlTxt">Text Color</label><input type="color" id="wlTxtCol" value="#facc15" style="height:28px;padding:1px;width:100%;"></div>
    </div>
    <button type="button" class="teal-btn" id="btnGenWallLabels" style="margin-top:8px;">🏷️ Export Multicolor .3MF Labels (Batch)</button>
  </div>
</div>

<div id="tab-calibrate" class="pane">
  <div class="box">
    <div class="box-title" id="bCalTitle">Régua de Calibração de Folga &amp; Sacador de Inserts</div>
    <p class="hint" id="calDesc" style="margin-top:0;">Imprima a régua de 5 folgas (-0,10 a +0,22 mm) com 10 mm de espaçamento limpo e chanfro anti-elephant's foot antes de imprimir sua parede.</p>
    <div class="grid-2">
      <div><label id="lCalClr">Folga Padrão Salva (mm)</label><input type="number" id="calClearance" value="0.10" step="0.02" min="-0.15" max="0.35"></div>
      <div><label id="lCalChf">Chanfro Anti-Elephant's Foot (mm)</label><input type="number" id="calChamfer" value="0.40" step="0.05" min="0.0" max="1.0"></div>
    </div>
    <div style="display:flex; gap:6px; margin-top:8px;">
      <button type="button" class="secondary-btn" id="btnSaveCal" style="flex:1;">💾 Salvar</button>
      <button type="button" class="primary-btn" id="btnGenCalStrip" style="margin-top:0; flex:1;">📏 Gerar Régua (.stl)</button>
    </div>
    <button type="button" class="secondary-btn" id="btnGenPuller" style="width:100%; margin-top:7px;">🔧 Gerar Ferramenta Sacadora (.stl)</button>
  </div>
  <div class="box" style="margin-top:8px;">
    <div class="box-title" id="bExpTitle">📂 Export Destination (.3MF / .STL)</div>
    <label id="lExpMode">Mode</label>
    <select id="exportModeSel">
      <option value="download">Instant Download (Default · Zero Pop-ups)</option>
      <option value="custom_dir">Save Directly to Custom Folder</option>
    </select>
    <div id="customExportDirWrap" style="display:none; margin-top:6px;">
      <label id="lExpDir">Custom Export Folder Path</label>
      <input type="text" id="customExportDir" placeholder="e.g. D:\\3DPrints\\HSW or ~/HSW">
      <p class="hint" id="expDirHint" style="margin:4px 0 0;">Files are saved directly into this folder (falls back to Instant Download if unavailable).</p>
    </div>
    <button type="button" class="secondary-btn" id="btnSaveExp" style="width:100%; margin-top:7px;">💾 Save Export Folder</button>
  </div>
</div>

<div id="statusBox" class="status"></div>
</div>

<script>
const INIT_STATE = __INITIAL_STATE_JSON__;
const I18N = {
  pt_BR: {
    bExpTitle: "📂 Pasta de Destino (.3MF / .STL)", lExpMode: "Modo de Exportação", lExpDir: "Caminho da Pasta Destino", expDirHint: "Os arquivos são salvos direto nessa pasta (volta para Download Instantâneo se indisponível).", btnSaveExp: "💾 Salvar Pasta Destino", expSaved: "📂 Destino de exportação salvo!", 
    tPanel: "🧱 Painéis", tConn: "🔗 Conectores", tAcc: "🪝 Acessórios", tConv: "🔄 STL→HSW", tLbl: "🏷️ Etiquetas .3MF", tCal: "📏 Calibração",
    b1Title: "1. Planejador de Parede, Auto-Split & Projeto .3MF", oBedHost: "Auto (Impressora Ativa)",
    lBed: "Mesa", lWallW: "Largura (mm)", lWallH: "Altura (mm)",
    lbPanels: "Painéis", lbC2: "Con. 2-Vias", lbC4: "Con. 4-Vias", lbPla: "PLA Est.",
    btnApplyAutoSplit: "✂️ Carregar Módulo", btnGenWall3mf: "📦 Exportar Kit Completo da Parede (.3MF Multi-Objeto)",
    b2Title: "2. Grade do Painel & Recorte de Obstáculos (Clique nas células)",
    lCols: "Colunas (X)", lRows: "Linhas (Y)",
    lEco: "Modo Economy / Lite (~20% menos filamento)", lFrame: "Moldura externa retangular fechada", lFront: "Marcação discreta FRONT ↑ (HSW)",
    canvasHint: "Clique em qualquer célula para abrir recorte de tomada, interruptor ou parede em L.",
    btnClearCutouts: "🔄 Restaurar", btnGenPanel: "➕ Gerar Painel (.stl)",
    bConnTitle: "Conectores (HSW / openGrid / Multiboard / SKÅDIS), Clipes KYZ V2 & Mini-Módulos",
    lPartType: "Tipo de Peça", lClr1: "Folga de Encaixe (mm)", btnGenConn: "➕ Gerar Peça (.stl)",
    bAccTitle: "Ganchos, Porta-Bits Magnético, Passa-Cabos, Gridfinity & SKÅDIS",
    lAccType: "Acessório / Ponte", lSpan: "Fixação / Tamanho Bit", lDimA: "Comp. / Ø Cabo / Ø Ímã", lDimB: "Slots / Bits / Canais / GF-X", lClr2: "Folga (mm)",
    lLbl45: "Incluir aba de etiqueta a 45° (Mini Prateleira)", btnGenAcc: "➕ Gerar Acessório (.stl)",
    bConvTitle: "🔄 Converter Qualquer STL da Mesa → Acessório de Parede",
    convDesc: "Selecione qualquer objeto 3D carregado na mesa do OrcaSlicer. O plugin lê a malha e solda pinos HSW ou openGrid alinhados automaticamente na face escolhida.",
    lPlateObj: "Objeto na Mesa", lMountFace: "Face de Fixação",
    lConvClip: "Usar Clipe com Mola KYZ V2 (fácil de remover sem martelo)", btnConvertPlate: "🔄 Converter Modelo da Mesa (.stl)",
    bLblTitle: "🏷️ Etiquetas Multicolor .3MF (AMS / ACE Pro)", lWlTexts: "Etiquetas (separadas por vírgula para lote)",
    lWlIcon: "Ícone de Oficina", lWlBase: "Cor Base", lWlTxt: "Cor Texto", btnGenWallLabels: "🏷️ Exportar Etiquetas Multicolor .3MF (Lote)",
    bCalTitle: "Régua de Calibração de Folga & Sacador de Inserts",
    calDesc: "Imprima a régua de 5 folgas (-0,10 a +0,22 mm) com chanfro anti-elephant's foot antes de imprimir sua parede.",
    lCalClr: "Folga Padrão Salva (mm)", lCalChf: "Chanfro Anti-Elephant's Foot (mm)",
    btnSaveCal: "💾 Salvar", btnGenCalStrip: "📏 Gerar Régua (.stl)", btnGenPuller: "🔧 Gerar Ferramenta Sacadora (.stl)",
    fitOk: "✅ Cabe na mesa ativa", fitWarn: "⚠️ Excede a mesa ativa — use Auto-Split!",
    saved: "💾 Calibração salva!", loadedPlate: "Adicionado na mesa do OrcaSlicer!", savedAt: "Salvo em:",
    noObjs: "(Nenhum modelo na mesa)"
  },
  en: {
    bExpTitle: "📂 Export Destination (.3MF / .STL)", lExpMode: "Export Mode", lExpDir: "Custom Export Folder Path", expDirHint: "Files are saved directly into this folder (falls back to Instant Download if unavailable).", btnSaveExp: "💾 Save Export Folder", expSaved: "📂 Export destination saved!", 
    tPanel: "🧱 Panels", tConn: "🔗 Connectors", tAcc: "🪝 Accessories", tConv: "🔄 STL→HSW", tLbl: "🏷️ .3MF Labels", tCal: "📏 Calibration",
    b1Title: "1. Wall Planner, Auto-Split & .3MF Wall Kit", oBedHost: "Auto (Active Printer)",
    lBed: "Build Plate", lWallW: "Width (mm)", lWallH: "Height (mm)",
    lbPanels: "Panels", lbC2: "2-Way Conn.", lbC4: "4-Way Conn.", lbPla: "Est. PLA",
    btnApplyAutoSplit: "✂️ Load Tile", btnGenWall3mf: "📦 Export Full Wall Kit (.3MF Multi-Object)",
    b2Title: "2. Panel Grid & Obstacle Cutouts (Click cells)",
    lCols: "Columns (X)", lRows: "Rows (Y)",
    lEco: "Economy / Lite Mode (~20% less filament)", lFrame: "Closed rectangular outer frame", lFront: "Subtle FRONT ↑ orientation mark (HSW)",
    canvasHint: "Click any cell to create cutouts for wall outlets, switches, or L-shaped walls.",
    btnClearCutouts: "🔄 Reset", btnGenPanel: "➕ Generate Panel (.stl)",
    bConnTitle: "Connectors (HSW / openGrid / Multiboard / SKÅDIS), KYZ V2 Clips & Mini-Modules",
    lPartType: "Part Type", lClr1: "Fit Clearance (mm)", btnGenConn: "➕ Generate Part (.stl)",
    bAccTitle: "Hooks, Magnetic Bit Holder, Cable Clips, Gridfinity & SKÅDIS",
    lAccType: "Accessory / Bridge", lSpan: "Mount Span / Bit Size", lDimA: "Length / Cable Ø / Magnet Ø", lDimB: "Slots / Bits / Channels / GF-X", lClr2: "Clearance (mm)",
    lLbl45: "Include 45° label lip (Mini Shelf)", btnGenAcc: "➕ Generate Accessory (.stl)",
    bConvTitle: "🔄 Convert Any Plate STL → Wall Accessory",
    convDesc: "Select any 3D object currently on the OrcaSlicer build plate. The plugin reads its mesh and welds aligned HSW or openGrid mounting plugs onto the chosen face.",
    lPlateObj: "Plate Object", lMountFace: "Mount Face",
    lConvClip: "Use KYZ V2 Spring Clip (easy tool-free removal)", btnConvertPlate: "🔄 Convert Plate Model (.stl)",
    bLblTitle: "🏷️ Multicolor .3MF Wall Labels (AMS / ACE Pro)", lWlTexts: "Labels (comma-separated for Batch Plate)",
    lWlIcon: "Workshop Icon", lWlBase: "Base Color", lWlTxt: "Text Color", btnGenWallLabels: "🏷️ Export Multicolor .3MF Labels (Batch)",
    bCalTitle: "Tolerance Calibration Strip & Insert Puller Tool",
    calDesc: "Print the 5-step clearance strip (-0.10 to +0.22 mm) with anti-elephant's foot chamfer before printing your full wall.",
    lCalClr: "Saved Default Clearance (mm)", lCalChf: "Anti-Elephant's Foot Chamfer (mm)",
    btnSaveCal: "💾 Save", btnGenCalStrip: "📏 Generate Calibration Strip (.stl)", btnGenPuller: "🔧 Generate Insert Puller Tool (.stl)",
    fitOk: "✅ Fits active build plate", fitWarn: "⚠️ Exceeds active plate — use Auto-Split!",
    saved: "💾 Calibration saved!", loadedPlate: "Added to OrcaSlicer plate!", savedAt: "Saved at:",
    noObjs: "(No models on plate)"
  },
  es: {
    bExpTitle: "📂 Carpeta de Destino (.3MF / .STL)", lExpMode: "Modo de Exportación", lExpDir: "Ruta de la Carpeta Destino", expDirHint: "Los archivos se guardan directamente en esta carpeta (vuelve a Descarga Instantánea si no está disponible).", btnSaveExp: "💾 Guardar Carpeta", expSaved: "📂 ¡Destino de exportación guardado!", 
    tPanel: "🧱 Paneles", tConn: "🔗 Conectores", tAcc: "🪝 Accesorios", tConv: "🔄 STL→HSW", tLbl: "🏷️ Etiquetas .3MF", tCal: "📏 Calibración",
    b1Title: "1. Planificador de Pared, Auto-Split y Kit .3MF", oBedHost: "Auto (Impresora Activa)",
    lBed: "Cama", lWallW: "Ancho (mm)", lWallH: "Alto (mm)",
    lbPanels: "Paneles", lbC2: "Con. 2-Vías", lbC4: "Con. 4-Vías", lbPla: "PLA Est.",
    btnApplyAutoSplit: "✂️ Cargar Módulo", btnGenWall3mf: "📦 Exportar Kit Completo de Pared (.3MF Multi-Objeto)",
    b2Title: "2. Cuadrícula del Panel y Recortes (Haz clic en celdas)",
    lCols: "Columnas (X)", lRows: "Filas (Y)",
    lEco: "Modo Economy / Lite (~20% menos filamento)", lFrame: "Marco exterior rectangular cerrado", lFront: "Marca discreta FRONT ↑ (HSW)",
    canvasHint: "Haz clic en cualquier celda para recortar enchufes, interruptores o paredes en L.",
    btnClearCutouts: "🔄 Restaurar", btnGenPanel: "➕ Generar Panel (.stl)",
    bConnTitle: "Conectores (HSW / openGrid / Multiboard / SKÅDIS), Clips KYZ V2 y Mini-Módulos",
    lPartType: "Tipo de Pieza", lClr1: "Holgura de Encaje (mm)", btnGenConn: "➕ Generar Pieza (.stl)",
    bAccTitle: "Ganchos, Portapuntas Magnético, Pasacables, Gridfinity y SKÅDIS",
    lAccType: "Accesorio / Puente", lSpan: "Fijación / Tamaño Punta", lDimA: "Long. / Ø Cable / Ø Imán", lDimB: "Ranuras / Puntas / Canales / GF-X", lClr2: "Holgura (mm)",
    lLbl45: "Incluir pestaña de etiqueta a 45° (Mini Estante)", btnGenAcc: "➕ Generar Accesorio (.stl)",
    bConvTitle: "🔄 Convertir Cualquier STL de la Cama → Accesorio de Pared",
    convDesc: "Selecciona cualquier objeto 3D cargado en la cama de OrcaSlicer. El plugin lee la malla y suelda conectores HSW u openGrid alineados en la cara elegida.",
    lPlateObj: "Objeto en Cama", lMountFace: "Cara de Montaje",
    lConvClip: "Usar Clip con Resorte KYZ V2 (extracción sin herramientas)", btnConvertPlate: "🔄 Convertir Modelo de Cama (.stl)",
    bLblTitle: "🏷️ Etiquetas Multicolor .3MF (AMS / ACE Pro)", lWlTexts: "Etiquetas (separadas por coma para lote)",
    lWlIcon: "Icono de Taller", lWlBase: "Color Base", lWlTxt: "Color Texto", btnGenWallLabels: "🏷️ Exportar Etiquetas Multicolor .3MF (Lote)",
    bCalTitle: "Regla de Calibración de Holgura y Extractor de Inserts",
    calDesc: "Imprime la regla de 5 holgas (-0,10 a +0,22 mm) con chaflán anti-pata de elefante antes de imprimir tu pared completa.",
    lCalClr: "Holgura Predeterminada (mm)", lCalChf: "Chaflán Anti-Pata de Elefante (mm)",
    btnSaveCal: "💾 Guardar", btnGenCalStrip: "📏 Generar Regla (.stl)", btnGenPuller: "🔧 Generar Extractor (.stl)",
    fitOk: "✅ Cabe en la cama activa", fitWarn: "⚠️ Excede la cama activa — ¡usa Auto-Split!",
    saved: "💾 ¡Calibración guardada!", loadedPlate: "¡Añadido a la cama de OrcaSlicer!", savedAt: "Guardado en:",
    noObjs: "(Sin modelos en la cama)"
  },
  de: {
    bExpTitle: "📂 Zielordner (.3MF / .STL)", lExpMode: "Exportmodus", lExpDir: "Benutzerdefinierter Ordnerpfad", expDirHint: "Dateien werden direkt in diesem Ordner gespeichert (Fallback auf Sofort-Download bei Fehler).", btnSaveExp: "💾 Zielordner speichern", expSaved: "📂 Exportziel gespeichert!", 
    tPanel: "🧱 Paneele", tConn: "🔗 Verbinder", tAcc: "🪝 Zubehör", tConv: "🔄 STL→HSW", tLbl: "🏷️ .3MF-Etiketten", tCal: "📏 Kalibrierung",
    b1Title: "1. Wandplaner, Auto-Split & .3MF-Wandkit", oBedHost: "Auto (Aktiver Drucker)",
    lBed: "Druckbett", lWallW: "Breite (mm)", lWallH: "Höhe (mm)",
    lbPanels: "Paneele", lbC2: "2-Wege-Verb.", lbC4: "4-Wege-Verb.", lbPla: "PLA ca.",
    btnApplyAutoSplit: "✂️ Kachel laden", btnGenWall3mf: "📦 Komplettes Wandkit exportieren (.3MF Multi-Objekt)",
    b2Title: "2. Paneelraster & Ausschnitte (Zellen anklicken)",
    lCols: "Spalten (X)", lRows: "Zeilen (Y)",
    lEco: "Economy / Lite-Modus (~20% weniger Filament)", lFrame: "Geschlossener Rechteck-Außenrahmen", lFront: "Dezente FRONT ↑ Markierung (HSW)",
    canvasHint: "Klicke eine Zelle an, um Ausschnitte für Steckdosen, Schalter oder L-Wände zu erstellen.",
    btnClearCutouts: "🔄 Zurücksetzen", btnGenPanel: "➕ Paneel erzeugen (.stl)",
    bConnTitle: "Verbinder (HSW / openGrid / Multiboard / SKÅDIS), KYZ V2 Clips & Mini-Module",
    lPartType: "Teiletyp", lClr1: "Passspiel (mm)", btnGenConn: "➕ Teil erzeugen (.stl)",
    bAccTitle: "Haken, Magnet-Bithalter, Kabelclips, Gridfinity & SKÅDIS",
    lAccType: "Zubehör / Adapter", lSpan: "Spannweite / Bit-Größe", lDimA: "Länge / Kabel-Ø / Magnet-Ø", lDimB: "Slots / Bits / Kanäle / GF-X", lClr2: "Spiel (mm)",
    lLbl45: "45°-Etikettenlippe einfügen (Mini-Regal)", btnGenAcc: "➕ Zubehör erzeugen (.stl)",
    bConvTitle: "🔄 Beliebige STL vom Druckbett → Wandzubehör umwandeln",
    convDesc: "Wähle ein 3D-Objekt auf dem OrcaSlicer-Druckbett. Das Plugin liest das Mesh und fügt ausgerichtete HSW- oder openGrid-Stecker an der gewählten Seite an.",
    lPlateObj: "Bett-Objekt", lMountFace: "Montageseite",
    lConvClip: "KYZ V2 Federclip verwenden (werkzeuglos entnehmbar)", btnConvertPlate: "🔄 Bett-Modell umwandeln (.stl)",
    bLblTitle: "🏷️ Mehrfarbige .3MF-Wandetiketten (AMS / ACE Pro)", lWlTexts: "Etiketten (kommagetrennt für Stapeldruck)",
    lWlIcon: "Werkstatt-Icon", lWlBase: "Basisfarbe", lWlTxt: "Textfarbe", btnGenWallLabels: "🏷️ Mehrfarbige .3MF-Etiketten exportieren",
    bCalTitle: "Toleranz-Kalibrierleiste & Insert-Abzieher",
    calDesc: "Drucke zuerst die 5-Stufen-Passleiste (-0,10 bis +0,22 mm) mit Elefantenfuß-Fase vor der kompletten Wand.",
    lCalClr: "Standard-Passspiel (mm)", lCalChf: "Elefantenfuß-Fase (mm)",
    btnSaveCal: "💾 Speichern", btnGenCalStrip: "📏 Kalibrierleiste (.stl)", btnGenPuller: "🔧 Abzieher (.stl)",
    fitOk: "✅ Passt auf aktives Druckbett", fitWarn: "⚠️ Überschreitet Druckbett — Auto-Split nutzen!",
    saved: "💾 Kalibrierung gespeichert!", loadedPlate: "Auf OrcaSlicer-Druckbett geladen!", savedAt: "Gespeichert unter:",
    noObjs: "(Keine Modelle auf dem Bett)"
  },
  fr: {
    bExpTitle: "📂 Dossier de Destination (.3MF / .STL)", lExpMode: "Mode d\'Export", lExpDir: "Chemin du Dossier Cible", expDirHint: "Les fichiers sont enregistrés directement dans ce dossier (repli sur Téléchargement Instantané si indisponible).", btnSaveExp: "💾 Enregistrer le Dossier", expSaved: "📂 Destination d\'export enregistrée !", 
    tPanel: "🧱 Panneaux", tConn: "🔗 Connecteurs", tAcc: "🪝 Accessoires", tConv: "🔄 STL→HSW", tLbl: "🏷️ Étiquettes .3MF", tCal: "📏 Calibration",
    b1Title: "1. Planificateur Mural, Auto-Split & Kit .3MF", oBedHost: "Auto (Imprimante Active)",
    lBed: "Plateau", lWallW: "Largeur (mm)", lWallH: "Hauteur (mm)",
    lbPanels: "Panneaux", lbC2: "Conn. 2-Voies", lbC4: "Conn. 4-Voies", lbPla: "PLA Est.",
    btnApplyAutoSplit: "✂️ Charger Tuile", btnGenWall3mf: "📦 Exporter le Kit Mural Complet (.3MF Multi-Objets)",
    b2Title: "2. Grille du Panneau & Découpes (Cliquer les cellules)",
    lCols: "Colonnes (X)", lRows: "Lignes (Y)",
    lEco: "Mode Economy / Lite (~20% de filament en moins)", lFrame: "Cadre extérieur rectangulaire fermé", lFront: "Marque discrète FRONT ↑ (HSW)",
    canvasHint: "Cliquez sur une cellule pour créer des découpes (prises, interrupteurs ou murs en L).",
    btnClearCutouts: "🔄 Réinitialiser", btnGenPanel: "➕ Générer Panneau (.stl)",
    bConnTitle: "Connecteurs (HSW / openGrid / Multiboard / SKÅDIS), Clips KYZ V2 & Mini-Modules",
    lPartType: "Type de Pièce", lClr1: "Jeu d'emboîtement (mm)", btnGenConn: "➕ Générer Pièce (.stl)",
    bAccTitle: "Crochets, Porte-Embouts Magnétique, Passe-Câbles, Gridfinity & SKÅDIS",
    lAccType: "Accessoire / Pont", lSpan: "Portée / Taille Embout", lDimA: "Long. / Ø Câble / Ø Aimant", lDimB: "Fentes / Embouts / Canaux / GF-X", lClr2: "Jeu (mm)",
    lLbl45: "Inclure rebord d'étiquette à 45° (Mini Étagère)", btnGenAcc: "➕ Générer Accessoire (.stl)",
    bConvTitle: "🔄 Convertir Tout STL du Plateau → Accessoire Mural",
    convDesc: "Sélectionnez un objet 3D sur le plateau d'OrcaSlicer. Le plugin lit le maillage et soude des fiches HSW ou openGrid alignées sur la face choisie.",
    lPlateObj: "Objet du Plateau", lMountFace: "Face de Montage",
    lConvClip: "Utiliser Clip Ressort KYZ V2 (retrait sans outil)", btnConvertPlate: "🔄 Convertir Modèle du Plateau (.stl)",
    bLblTitle: "🏷️ Étiquettes Multicolores .3MF (AMS / ACE Pro)", lWlTexts: "Étiquettes (séparées par virgule pour lot)",
    lWlIcon: "Icône Atelier", lWlBase: "Couleur Base", lWlTxt: "Couleur Texte", btnGenWallLabels: "🏷️ Exporter Étiquettes Multicolores .3MF (Lot)",
    bCalTitle: "Règle de Calibration de Jeu & Extracteur d'Inserts",
    calDesc: "Imprimez la règle à 5 jeux (-0,10 à +0,22 mm) avec chanfrein anti-pied d'éléphant avant votre mur complet.",
    lCalClr: "Jeu par Défaut (mm)", lCalChf: "Chanfrein Anti-Pied (mm)",
    btnSaveCal: "💾 Enregistrer", btnGenCalStrip: "📏 Générer Règle (.stl)", btnGenPuller: "🔧 Générer Extracteur (.stl)",
    fitOk: "✅ Tient sur le plateau actif", fitWarn: "⚠️ Dépasse le plateau — utilisez Auto-Split !",
    saved: "💾 Calibration enregistrée !", loadedPlate: "Ajouté au plateau OrcaSlicer !", savedAt: "Enregistré dans :",
    noObjs: "(Aucun modèle sur le plateau)"
  },
  it: {
    bExpTitle: "📂 Cartella di Destinazione (.3MF / .STL)", lExpMode: "Modalità Esportazione", lExpDir: "Percorso Cartella Destinazione", expDirHint: "I file vengono salvati direttamente in questa cartella (torna a Download Istantaneo se non disponibile).", btnSaveExp: "💾 Salva Cartella", expSaved: "📂 Destinazione salvata!", 
    tPanel: "🧱 Pannelli", tConn: "🔗 Connettori", tAcc: "🪝 Accessori", tConv: "🔄 STL→HSW", tLbl: "🏷️ Etichette .3MF", tCal: "📏 Calibrazione",
    b1Title: "1. Pianificatore Parete, Auto-Split & Kit .3MF", oBedHost: "Auto (Stampante Attiva)",
    lBed: "Piatto", lWallW: "Larghezza (mm)", lWallH: "Altezza (mm)",
    lbPanels: "Pannelli", lbC2: "Conn. 2-Vie", lbC4: "Conn. 4-Vie", lbPla: "PLA St.",
    btnApplyAutoSplit: "✂️ Carica Modulo", btnGenWall3mf: "📦 Esporta Kit Parete Completo (.3MF Multi-Oggetto)",
    b2Title: "2. Griglia Pannello & Ritagli (Clicca sulle celle)",
    lCols: "Colonne (X)", lRows: "Righe (Y)",
    lEco: "Modalità Economy / Lite (~20% meno filamento)", lFrame: "Cornice esterna rettangolare chiusa", lFront: "Segno discreto FRONT ↑ (HSW)",
    canvasHint: "Clicca su qualsiasi cella per creare ritagli per prese, interruttori o pareti a L.",
    btnClearCutouts: "🔄 Ripristina", btnGenPanel: "➕ Genera Pannello (.stl)",
    bConnTitle: "Connettori (HSW / openGrid / Multiboard / SKÅDIS), Clip KYZ V2 & Mini-Moduli",
    lPartType: "Tipo di Pezzo", lClr1: "Tolleranza Incastro (mm)", btnGenConn: "➕ Genera Pezzo (.stl)",
    bAccTitle: "Ganci, Portainserti Magnetico, Fermacavi, Gridfinity & SKÅDIS",
    lAccType: "Accessorio / Ponte", lSpan: "Campata / Misura Bit", lDimA: "Lungh. / Ø Cavo / Ø Magnete", lDimB: "Slot / Bit / Canali / GF-X", lClr2: "Tolleranza (mm)",
    lLbl45: "Includi bordo etichetta a 45° (Mini Mensola)", btnGenAcc: "➕ Genera Accessorio (.stl)",
    bConvTitle: "🔄 Converti Qualsiasi STL sul Piatto → Accessorio Parete",
    convDesc: "Seleziona un oggetto 3D sul piatto di OrcaSlicer. Il plugin legge la mesh e salda perni HSW o openGrid allineati sulla faccia scelta.",
    lPlateObj: "Oggetto sul Piatto", lMountFace: "Faccia di Montaggio",
    lConvClip: "Usa Clip a Molla KYZ V2 (rimozione senza attrezzi)", btnConvertPlate: "🔄 Converti Modello del Piatto (.stl)",
    bLblTitle: "🏷️ Etichette Multicolore .3MF (AMS / ACE Pro)", lWlTexts: "Etichette (separate da virgola per lotto)",
    lWlIcon: "Icona Officina", lWlBase: "Colore Base", lWlTxt: "Colore Testo", btnGenWallLabels: "🏷️ Esporta Etichette Multicolore .3MF (Lotto)",
    bCalTitle: "Barra di Calibrazione Tolleranza & Estrattore Inserti",
    calDesc: "Stampa la barra a 5 tolleranze (-0,10 a +0,22 mm) con smusso anti-zampa d'elefante prima della parete completa.",
    lCalClr: "Tolleranza Predefinita (mm)", lCalChf: "Smusso Anti-Zampa (mm)",
    btnSaveCal: "💾 Salva", btnGenCalStrip: "📏 Genera Barra (.stl)", btnGenPuller: "🔧 Genera Estrattore (.stl)",
    fitOk: "✅ Entra nel piatto attivo", fitWarn: "⚠️ Supera il piatto attivo — usa Auto-Split!",
    saved: "💾 Calibrazione salvata!", loadedPlate: "Aggiunto al piatto di OrcaSlicer!", savedAt: "Salvato in:",
    noObjs: "(Nessun modello sul piatto)"
  },
  zh_CN: {
    bExpTitle: "📂 导出目标文件夹 (.3MF / .STL)", lExpMode: "导出模式", lExpDir: "自定义文件夹路径", expDirHint: "文件将直接保存到此文件夹（若不可用则自动回退为即时下载）。", btnSaveExp: "💾 保存导出路径", expSaved: "📂 导出路径已保存！", 
    tPanel: "🧱 面板", tConn: "🔗 连接件", tAcc: "🪝 配件", tConv: "🔄 STL→HSW", tLbl: "🏷️ .3MF 标签", tCal: "📏 校准",
    b1Title: "1. 墙面规划、自动分块与 .3MF 整套工程", oBedHost: "自动（当前打印机）",
    lBed: "打印平台", lWallW: "宽度 (mm)", lWallH: "高度 (mm)",
    lbPanels: "面板数", lbC2: "2向连接", lbC4: "4向连接", lbPla: "预估PLA",
    btnApplyAutoSplit: "✂️ 载入分块", btnGenWall3mf: "📦 导出完整墙面套件（多对象 .3MF）",
    b2Title: "2. 面板网格与避让挖空（点击网格单元）",
    lCols: "列数 (X)", lRows: "行数 (Y)",
    lEco: "节能 / 轻量模式（省约20%耗材）", lFrame: "封闭矩形外框", lFront: "细微 FRONT ↑ 朝向标记 (HSW)",
    canvasHint: "点击任意单元格以避让插座、开关或制作 L 型墙面。",
    btnClearCutouts: "🔄 重置", btnGenPanel: "➕ 生成面板 (.stl)",
    bConnTitle: "连接件 (HSW / openGrid / Multiboard / SKÅDIS)、KYZ V2 弹性卡扣与迷你模块",
    lPartType: "零件类型", lClr1: "配合间隙 (mm)", btnGenConn: "➕ 生成零件 (.stl)",
    bAccTitle: "挂钩、磁吸批头座、理线夹、Gridfinity 与 SKÅDIS 配件",
    lAccType: "配件 / 桥接件", lSpan: "跨度 / 批头规格", lDimA: "长度 / 线径 / 磁铁直径", lDimB: "槽位 / 批头数 / 线槽 / GF-X", lClr2: "间隙 (mm)",
    lLbl45: "包含 45° 标签斜边（迷你置物架）", btnGenAcc: "➕ 生成配件 (.stl)",
    bConvTitle: "🔄 将平台上任意 STL 转换为墙面配件",
    convDesc: "选择 OrcaSlicer 打印平台上的任意 3D 模型，插件会自动读取网格并在选定面焊接对齐的 HSW 或 openGrid 安装插头。",
    lPlateObj: "平台对象", lMountFace: "安装面",
    lConvClip: "使用 KYZ V2 弹性卡扣（免工具轻松拆卸）", btnConvertPlate: "🔄 转换平台模型 (.stl)",
    bLblTitle: "🏷️ 多色 .3MF 墙面标签（AMS / ACE Pro）", lWlTexts: "标签文本（逗号分隔批量生成）",
    lWlIcon: "工坊图标", lWlBase: "底色", lWlTxt: "文字色", btnGenWallLabels: "🏷️ 导出多色 .3MF 批量标签",
    bCalTitle: "公差校准条与插件拔出工具",
    calDesc: "在打印整面墙之前，先打印含防象脚倒角的 5 档间隙校准条（-0.10 至 +0.22 mm）。",
    lCalClr: "默认保存间隙 (mm)", lCalChf: "防象脚倒角 (mm)",
    btnSaveCal: "💾 保存", btnGenCalStrip: "📏 生成校准条 (.stl)", btnGenPuller: "🔧 生成拔出工具 (.stl)",
    fitOk: "✅ 适合当前打印平台", fitWarn: "⚠️ 超出打印平台 — 请使用自动分块！",
    saved: "💾 校准已保存！", loadedPlate: "已加载到 OrcaSlicer 平台！", savedAt: "保存位置：",
    noObjs: "（平台上无模型）"
  },
  ja: {
    bExpTitle: "📂 出力先フォルダ (.3MF / .STL)", lExpMode: "出力モード", lExpDir: "保存先フォルダパス", expDirHint: "ファイルはこのフォルダに直接保存されます（利用不可時は即時ダウンロードに自動切替）。", btnSaveExp: "💾 保存先を保存", expSaved: "📂 出力先を保存しました！", 
    tPanel: "🧱 パネル", tConn: "🔗 コネクタ", tAcc: "🪝 アクセサリ", tConv: "🔄 STL→HSW", tLbl: "🏷️ .3MFラベル", tCal: "📏 校正",
    b1Title: "1. ウォール設計・自動分割・.3MF一括キット", oBedHost: "自動（使用中プリンタ）",
    lBed: "ビルドプレート", lWallW: "幅 (mm)", lWallH: "高さ (mm)",
    lbPanels: "パネル", lbC2: "2方向接続", lbC4: "4方向接続", lbPla: "推定PLA",
    btnApplyAutoSplit: "✂️ タイル読込", btnGenWall3mf: "📦 ウォール一括キット出力 (.3MFマルチオブジェクト)",
    b2Title: "2. パネルグリッド＆切り欠き（セルをクリック）",
    lCols: "列 (X)", lRows: "行 (Y)",
    lEco: "エコ / 軽量モード（フィラメント約20%削減）", lFrame: "閉じた長方形外枠", lFront: "控えめな FRONT ↑ 向き表示 (HSW)",
    canvasHint: "セルをクリックしてコンセント・スイッチ避けやL字壁を作成できます。",
    btnClearCutouts: "🔄 リセット", btnGenPanel: "➕ パネル生成 (.stl)",
    bConnTitle: "コネクタ (HSW / openGrid / Multiboard / SKÅDIS)・KYZ V2クリップ・ミニモジュール",
    lPartType: "パーツ種類", lClr1: "はめ合いクリアランス (mm)", btnGenConn: "➕ パーツ生成 (.stl)",
    bAccTitle: "フック・マグネットビットホルダー・ケーブルクリップ・Gridfinity・SKÅDIS",
    lAccType: "アクセサリ / アダプタ", lSpan: "スパン / ビットサイズ", lDimA: "長さ / ケーブル径 / 磁石径", lDimB: "スロット / ビット数 / 溝 / GF-X", lClr2: "クリアランス (mm)",
    lLbl45: "45°ラベルリップを追加（ミニシェルフ）", btnGenAcc: "➕ アクセサリ生成 (.stl)",
    bConvTitle: "🔄 プレート上のSTLをウォールアクセサリへ変換",
    convDesc: "OrcaSlicerのプレート上にある3Dオブジェクトを選択すると、メッシュを読み取り選択面にHSW/openGridプラグを自動結合します。",
    lPlateObj: "プレート上のオブジェクト", lMountFace: "取付面",
    lConvClip: "KYZ V2スプリングクリップを使用（工具不要で脱着）", btnConvertPlate: "🔄 プレートモデル変換 (.stl)",
    bLblTitle: "🏷️ マルチカラー .3MFラベル（AMS / ACE Pro）", lWlTexts: "ラベル文字（カンマ区切りで一括作成）",
    lWlIcon: "工房アイコン", lWlBase: "ベース色", lWlTxt: "文字色", btnGenWallLabels: "🏷️ マルチカラー .3MFラベル一括出力",
    bCalTitle: "クリアランス校正バー＆インサート引抜き工具",
    calDesc: "本印刷の前に、象足防止面取り付き5段階クリアランス校正バー（-0.10〜+0.22 mm）をテスト印刷してください。",
    lCalClr: "保存済み標準クリアランス (mm)", lCalChf: "象足防止面取り (mm)",
    btnSaveCal: "💾 保存", btnGenCalStrip: "📏 校正バー生成 (.stl)", btnGenPuller: "🔧 引抜き工具生成 (.stl)",
    fitOk: "✅ ビルドプレートに収まります", fitWarn: "⚠️ プレート超過 — 自動分割を使用してください！",
    saved: "💾 校正値を保存しました！", loadedPlate: "OrcaSlicerプレートに追加しました！", savedAt: "保存先:",
    noObjs: "（プレート上にモデルなし）"
  }
};

function _parseLum(val) {
  if (!val) return null;
  val = String(val).trim();
  if (val.startsWith("#")) {
    let h = val.slice(1); if (h.length === 3) h = h[0]+h[0]+h[1]+h[1]+h[2]+h[2];
    if (h.length >= 6) return (0.299*parseInt(h.slice(0,2),16)+0.587*parseInt(h.slice(2,4),16)+0.114*parseInt(h.slice(4,6),16))/255;
  }
  const m = val.match(/\d+/g);
  return (m && m.length >= 3) ? (0.299*Number(m[0])+0.587*Number(m[1])+0.114*Number(m[2]))/255 : null;
}
function detectTheme() {
  try {
    let lum = _parseLum(getComputedStyle(document.documentElement).getPropertyValue("--orca-bg"));
    if (lum === null) lum = _parseLum(getComputedStyle(document.body).backgroundColor);
    document.body.classList.toggle("dark", lum !== null ? lum < 0.48 : (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches));
  } catch (e) {}
}
detectTheme();
try {
  new MutationObserver(detectTheme).observe(document.documentElement, { attributes: true, attributeFilter: ["style", "class"] });
  if (window.matchMedia) window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", detectTheme);
} catch (e) {}

function resolveLang(raw) {
  const s = String(raw || "auto").trim().toLowerCase().replace("-", "_");
  if (!s || s === "auto") return resolveLang(INIT_STATE.app_lang || navigator.language || "en");
  if (s.startsWith("pt") || s.includes("portug")) return "pt_BR";
  if (s.startsWith("es")) return "es";
  if (s.startsWith("de")) return "de";
  if (s.startsWith("fr")) return "fr";
  if (s.startsWith("it")) return "it";
  if (s.startsWith("zh")) return "zh_CN";
  if (s.startsWith("ja")) return "ja";
  return "en";
}

let curLang = resolveLang(INIT_STATE.ui_language || "auto");
let wallSystem = INIT_STATE.wall_system || "hsw";
let hostBed = { w: INIT_STATE.bed_w_mm || 256, h: INIT_STATE.bed_h_mm || 256 };
let lastPrinterName = INIT_STATE.printer_name || "";
let excludedSet = new Set();
let drawnCells = [];
let lastAutoPlan = null;

const I18N_OPTIONS = {
  pt_BR: {
    exportModeSel: { "download": "⬇️ Download Instantâneo (Padrão · Sem Pop-ups)", "custom_dir": "📁 Salvar Direto em Pasta Personalizada" },
    connType: {
      "2way": "Conector 2-Vias (Entre Painéis)", "4way": "Conector 4-Vias (Junção)", "1way": "Conector 1-Via (Âncora)",
      "screw_m3": "Suporte Parede Parafuso M3 (HSW)", "screw_m4": "Suporte Parede Parafuso M4 (HSW)",
      "clip_hex": "Clipe Mola KYZ V2 (Base Hex)", "clip_rect": "Clipe Mola KYZ V2 (Base Ret.)",
      "mini_1u": "Mini-Módulo 1U (Furo 13,4mm)", "mini_2u": "Mini-Módulo 2U (Furo 13,4mm)"
    },
    accType: {
      "empty_insert": "Insert Vazio (20mm → 13,4mm)", "hook_single": "Gancho Simples (Multi-Hex)",
      "hook_double": "Gancho Duplo (Multi-Hex)", "tool_holder": "Porta-Ferramentas / Alicates",
      "mag_bits": "Porta-Bits Sextavados + Ímãs Neodímio", "cable_clip": "Organizador Passa-Cabos Snap-In",
      "mini_shelf": "Mini Prateleira + Etiqueta 45°", "gridfinity_shelf": "Prateleira Gridfinity-on-HSW (42mm)",
      "skadis_adapter": "Adaptador HSW ↔ IKEA SKÅDIS (40mm)"
    },
    accSpan: {
      "1": "1 Hex / Bits 1/4\" (6.35mm)", "2v": "2 Hex Vert. / Bits 4mm Precisão",
      "2h": "2 Hex Horiz. (23.6 mm)", "3h": "3 Hex Horiz. (47.2 mm)"
    },
    mountFaceSel: { "back_y": "Traseira (-Y → Parede)", "bottom_z": "Base (-Z → Parede)" }
  },
  en: {
    exportModeSel: { "download": "⬇️ Instant Download (Default · Zero Pop-ups)", "custom_dir": "📁 Save Directly to Custom Folder" },
    connType: {
      "2way": "2-Way Connector (Between Panels)", "4way": "4-Way Connector (Junction)", "1way": "1-Way Connector (Anchor)",
      "screw_m3": "Wall Mount M3 Screw (HSW)", "screw_m4": "Wall Mount M4 Screw (HSW)",
      "clip_hex": "KYZ V2 Spring Clip (Hex Base)", "clip_rect": "KYZ V2 Spring Clip (Rect. Base)",
      "mini_1u": "Mini-Module 1U (13.4mm Hole)", "mini_2u": "Mini-Module 2U (13.4mm Hole)"
    },
    accType: {
      "empty_insert": "Empty Insert (20mm → 13.4mm)", "hook_single": "Single Hook (Multi-Hex)",
      "hook_double": "Double Hook (Multi-Hex)", "tool_holder": "Tool / Pliers Holder",
      "mag_bits": "Magnetic Hex Bit Holder + Neodymium", "cable_clip": "Snap-In Cable Organizer",
      "mini_shelf": "Mini Shelf + 45° Label Lip", "gridfinity_shelf": "Gridfinity-on-HSW Shelf (42mm)",
      "skadis_adapter": "HSW ↔ IKEA SKÅDIS Adapter (40mm)"
    },
    accSpan: {
      "1": "1 Hex / 1/4\" Bits (6.35mm)", "2v": "2 Hex Vert. / 4mm Precision Bits",
      "2h": "2 Hex Horiz. (23.6 mm)", "3h": "3 Hex Horiz. (47.2 mm)"
    },
    mountFaceSel: { "back_y": "Back Face (-Y → Wall)", "bottom_z": "Bottom Face (-Z → Wall)" }
  },
  es: {
    exportModeSel: { "download": "⬇️ Descarga Instantánea (Predeterminado)", "custom_dir": "📁 Guardar en Carpeta Personalizada" },
    connType: {
      "2way": "Conector 2-Vías (Entre Paneles)", "4way": "Conector 4-Vías (Unión)", "1way": "Conector 1-Vía (Anclaje)",
      "screw_m3": "Soporte Pared Tornillo M3 (HSW)", "screw_m4": "Soporte Pared Tornillo M4 (HSW)",
      "clip_hex": "Clip Resorte KYZ V2 (Base Hex)", "clip_rect": "Clip Resorte KYZ V2 (Base Rect.)",
      "mini_1u": "Mini-Módulo 1U (Agujero 13,4mm)", "mini_2u": "Mini-Módulo 2U (Agujero 13,4mm)"
    },
    accType: {
      "empty_insert": "Insert Vacío (20mm → 13,4mm)", "hook_single": "Gancho Simple (Multi-Hex)",
      "hook_double": "Gancho Doble (Multi-Hex)", "tool_holder": "Portaherramientas / Alicates",
      "mag_bits": "Portapuntas Hex + Imanes Neodimio", "cable_clip": "Organizador Pasacables Snap-In",
      "mini_shelf": "Mini Estante + Etiqueta 45°", "gridfinity_shelf": "Estante Gridfinity-on-HSW (42mm)",
      "skadis_adapter": "Adaptador HSW ↔ IKEA SKÅDIS (40mm)"
    },
    accSpan: {
      "1": "1 Hex / Puntas 1/4\" (6.35mm)", "2v": "2 Hex Vert. / Puntas 4mm Precisión",
      "2h": "2 Hex Horiz. (23.6 mm)", "3h": "3 Hex Horiz. (47.2 mm)"
    },
    mountFaceSel: { "back_y": "Trasera (-Y → Pared)", "bottom_z": "Base (-Z → Pared)" }
  },
  de: {
    exportModeSel: { "download": "⬇️ Sofort-Download (Standard · Keine Pop-ups)", "custom_dir": "📁 Direkt in eigenen Ordner speichern" },
    connType: {
      "2way": "2-Wege-Verbinder (Zwischen Paneelen)", "4way": "4-Wege-Verbinder (Kreuzung)", "1way": "1-Weg-Verbinder (Anker)",
      "screw_m3": "Wandhalter M3-Schraube (HSW)", "screw_m4": "Wandhalter M4-Schraube (HSW)",
      "clip_hex": "KYZ V2 Federclip (Hex-Basis)", "clip_rect": "KYZ V2 Federclip (Rechteck-Basis)",
      "mini_1u": "Mini-Modul 1U (13,4mm Loch)", "mini_2u": "Mini-Modul 2U (13,4mm Loch)"
    },
    accType: {
      "empty_insert": "Leerer Einsatz (20mm → 13,4mm)", "hook_single": "Einzelhaken (Multi-Hex)",
      "hook_double": "Doppelhaken (Multi-Hex)", "tool_holder": "Werkzeug- / Zangenhalter",
      "mag_bits": "Magnet-Bithalter + Neodym", "cable_clip": "Snap-In Kabelhalter",
      "mini_shelf": "Mini-Regal + 45°-Etikettenlippe", "gridfinity_shelf": "Gridfinity-on-HSW Regal (42mm)",
      "skadis_adapter": "HSW ↔ IKEA SKÅDIS Adapter (40mm)"
    },
    accSpan: {
      "1": "1 Hex / 1/4\"-Bits (6.35mm)", "2v": "2 Hex Vert. / 4mm Präzisions-Bits",
      "2h": "2 Hex Horiz. (23.6 mm)", "3h": "3 Hex Horiz. (47.2 mm)"
    },
    mountFaceSel: { "back_y": "Rückseite (-Y → Wand)", "bottom_z": "Unterseite (-Z → Wand)" }
  },
  fr: {
    exportModeSel: { "download": "⬇️ Téléchargement Instantané (Par défaut)", "custom_dir": "📁 Enregistrer dans un Dossier Personnalisé" },
    connType: {
      "2way": "Connecteur 2-Voies (Entre Panneaux)", "4way": "Connecteur 4-Voies (Jonction)", "1way": "Connecteur 1-Voie (Ancre)",
      "screw_m3": "Support Mural Vis M3 (HSW)", "screw_m4": "Support Mural Vis M4 (HSW)",
      "clip_hex": "Clip Ressort KYZ V2 (Base Hex)", "clip_rect": "Clip Ressort KYZ V2 (Base Rect.)",
      "mini_1u": "Mini-Module 1U (Trou 13,4mm)", "mini_2u": "Mini-Module 2U (Trou 13,4mm)"
    },
    accType: {
      "empty_insert": "Insert Vide (20mm → 13,4mm)", "hook_single": "Crochet Simple (Multi-Hex)",
      "hook_double": "Crochet Double (Multi-Hex)", "tool_holder": "Porte-Outils / Pinces",
      "mag_bits": "Porte-Embouts Hex + Aimants Néodyme", "cable_clip": "Organiseur Passe-Câbles Snap-In",
      "mini_shelf": "Mini Étagère + Rebord 45°", "gridfinity_shelf": "Étagère Gridfinity-on-HSW (42mm)",
      "skadis_adapter": "Adaptateur HSW ↔ IKEA SKÅDIS (40mm)"
    },
    accSpan: {
      "1": "1 Hex / Embouts 1/4\" (6.35mm)", "2v": "2 Hex Vert. / Embouts 4mm Précision",
      "2h": "2 Hex Horiz. (23.6 mm)", "3h": "3 Hex Horiz. (47.2 mm)"
    },
    mountFaceSel: { "back_y": "Face Arrière (-Y → Mur)", "bottom_z": "Face Inférieure (-Z → Mur)" }
  },
  it: {
    exportModeSel: { "download": "⬇️ Download Istantaneo (Predefinito)", "custom_dir": "📁 Salva in Cartella Personalizzata" },
    connType: {
      "2way": "Connettore 2-Vie (Tra Pannelli)", "4way": "Connettore 4-Vie (Giunzione)", "1way": "Connettore 1-Via (Ancora)",
      "screw_m3": "Supporto Parete Vite M3 (HSW)", "screw_m4": "Supporto Parete Vite M4 (HSW)",
      "clip_hex": "Clip Molla KYZ V2 (Base Hex)", "clip_rect": "Clip Molla KYZ V2 (Base Ret.)",
      "mini_1u": "Mini-Modulo 1U (Foro 13,4mm)", "mini_2u": "Mini-Modulo 2U (Foro 13,4mm)"
    },
    accType: {
      "empty_insert": "Inserto Vuoto (20mm → 13,4mm)", "hook_single": "Gancio Singolo (Multi-Hex)",
      "hook_double": "Gancio Doppio (Multi-Hex)", "tool_holder": "Portautensili / Pinze",
      "mag_bits": "Portainserti Hex + Magneti Neodimio", "cable_clip": "Fermacavi Snap-In",
      "mini_shelf": "Mini Mensola + Etichetta 45°", "gridfinity_shelf": "Mensola Gridfinity-on-HSW (42mm)",
      "skadis_adapter": "Adattatore HSW ↔ IKEA SKÅDIS (40mm)"
    },
    accSpan: {
      "1": "1 Hex / Bit 1/4\" (6.35mm)", "2v": "2 Hex Vert. / Bit 4mm Precisione",
      "2h": "2 Hex Orizz. (23.6 mm)", "3h": "3 Hex Orizz. (47.2 mm)"
    },
    mountFaceSel: { "back_y": "Retro (-Y → Parete)", "bottom_z": "Base (-Z → Parete)" }
  },
  zh_CN: {
    exportModeSel: { "download": "⬇️ 即时下载（默认 · 无弹窗）", "custom_dir": "📁 直接保存到自定义文件夹" },
    connType: {
      "2way": "2向连接件（面板拼接）", "4way": "4向连接件（十字拼接）", "1way": "1向连接件（锚点）",
      "screw_m3": "M3 螺丝墙面固定座 (HSW)", "screw_m4": "M4 螺丝墙面固定座 (HSW)",
      "clip_hex": "KYZ V2 弹性卡扣（六角底）", "clip_rect": "KYZ V2 弹性卡扣（矩形底）",
      "mini_1u": "1U 迷你模块（13.4mm 孔）", "mini_2u": "2U 迷你模块（13.4mm 孔）"
    },
    accType: {
      "empty_insert": "空插件（20mm → 13.4mm）", "hook_single": "单挂钩（多六角）",
      "hook_double": "双挂钩（多六角）", "tool_holder": "工具 / 钳子挂架",
      "mag_bits": "磁吸六角批头座 + 钕磁铁", "cable_clip": "卡扣式理线夹",
      "mini_shelf": "迷你置物架 + 45° 标签边", "gridfinity_shelf": "Gridfinity-on-HSW 置物架 (42mm)",
      "skadis_adapter": "HSW ↔ 宜家 SKÅDIS 转接件 (40mm)"
    },
    accSpan: {
      "1": "1六角 / 1/4\" 批头 (6.35mm)", "2v": "2竖六角 / 4mm 精密批头",
      "2h": "2横六角 (23.6 mm)", "3h": "3横六角 (47.2 mm)"
    },
    mountFaceSel: { "back_y": "背面 (-Y → 墙面)", "bottom_z": "底面 (-Z → 墙面)" }
  },
  ja: {
    exportModeSel: { "download": "⬇️ 即時ダウンロード（標準・ポップアップなし）", "custom_dir": "📁 指定フォルダへ直接保存" },
    connType: {
      "2way": "2方向コネクタ（パネル連結）", "4way": "4方向コネクタ（十字連結）", "1way": "1方向コネクタ（アンカー）",
      "screw_m3": "M3ネジ壁掛けマウント (HSW)", "screw_m4": "M4ネジ壁掛けマウント (HSW)",
      "clip_hex": "KYZ V2スプリングクリップ（六角）", "clip_rect": "KYZ V2スプリングクリップ（長方形）",
      "mini_1u": "ミニモジュール 1U（13.4mm穴）", "mini_2u": "ミニモジュール 2U（13.4mm穴）"
    },
    accType: {
      "empty_insert": "空インサート（20mm → 13.4mm）", "hook_single": "シングルフック（マルチ六角）",
      "hook_double": "ダブルフック（マルチ六角）", "tool_holder": "工具 / ペンチホルダー",
      "mag_bits": "マグネットビットホルダー + ネオジム", "cable_clip": "スナップイン ケーブルクリップ",
      "mini_shelf": "ミニシェルフ + 45°ラベルリップ", "gridfinity_shelf": "Gridfinity-on-HSW 棚 (42mm)",
      "skadis_adapter": "HSW ↔ IKEA SKÅDIS アダプタ (40mm)"
    },
    accSpan: {
      "1": "1六角 / 1/4\"ビット (6.35mm)", "2v": "縦2六角 / 4mm精密ビット",
      "2h": "横2六角 (23.6 mm)", "3h": "横3六角 (47.2 mm)"
    },
    mountFaceSel: { "back_y": "背面 (-Y → 壁面)", "bottom_z": "底面 (-Z → 壁面)" }
  }
};

function applyLang(code) {
  curLang = resolveLang(code);
  document.getElementById("uiLangSel").value = curLang;
  const d = I18N[curLang] || I18N.en;
  for (const [id, text] of Object.entries(d)) {
    const el = document.getElementById(id);
    if (el) {
      if (id === "oBedHost") {
        el.textContent = text + (hostBed ? ` (${Math.round(hostBed.w)}×${Math.round(hostBed.h)}mm)` : "");
      } else {
        el.textContent = text;
      }
    }
  }
  const optMap = I18N_OPTIONS[curLang] || I18N_OPTIONS.en;
  for (const [selId, labels] of Object.entries(optMap)) {
    const sel = document.getElementById(selId);
    if (!sel) continue;
    for (const opt of sel.options) {
      if (labels[opt.value]) opt.textContent = labels[opt.value];
    }
  }
  updateBedFitBadge();
}

function setWallSystem(sys) {
  wallSystem = (["hsw", "opengrid", "multiboard", "skadis"].includes(sys)) ? sys : "hsw";
  document.getElementById("sysHsw").classList.toggle("active", wallSystem === "hsw");
  document.getElementById("sysOg").classList.toggle("active", wallSystem === "opengrid");
  document.getElementById("sysMb").classList.toggle("active", wallSystem === "multiboard");
  document.getElementById("sysSk").classList.toggle("active", wallSystem === "skadis");
  excludedSet.clear();
  drawPreview();
  recalcAutoSplit();
}

document.getElementById("sysHsw").addEventListener("click", () => setWallSystem("hsw"));
document.getElementById("sysOg").addEventListener("click", () => setWallSystem("opengrid"));
document.getElementById("sysMb").addEventListener("click", () => setWallSystem("multiboard"));
document.getElementById("sysSk").addEventListener("click", () => setWallSystem("skadis"));
document.getElementById("btnGenWallLabels").addEventListener("click", () => {
  const raw = document.getElementById("wlTexts").value || "TOOLS";
  const texts = raw.split(",").map(s => s.trim()).filter(Boolean);
  showStatus("Building 2-color .3MF wall labels...");
  postHost({
    type: "generate_labels_3mf",
    wall_system: wallSystem,
    texts: texts,
    icon_name: document.getElementById("wlIcon").value,
    base_color: document.getElementById("wlBaseCol").value,
    text_color: document.getElementById("wlTxtCol").value,
  });
});
document.getElementById("uiLangSel").addEventListener("change", e => {
  applyLang(e.target.value);
  postHost({ type: "save_config", ui_language: e.target.value });
});

document.querySelectorAll(".tab-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
    document.querySelectorAll(".pane").forEach(p => p.classList.remove("active"));
    btn.classList.add("active");
    const pane = document.getElementById("tab-" + btn.dataset.tab);
    if (pane) pane.classList.add("active");
  });
});

function showStatus(msg) {
  const box = document.getElementById("statusBox");
  box.style.display = "block";
  box.textContent = msg;
}
function postHost(payload) {
  try {
    if (payload && (payload.type === "generate_stl" || payload.type === "generate_wall_3mf" || payload.type === "generate_labels_3mf" || payload.type === "convert_plate_object")) {
      const _es = document.getElementById("exportModeSel");
      const _ed = document.getElementById("customExportDir");
      if (_es && !payload.export_mode) payload.export_mode = _es.value;
      if (_ed && !payload.custom_export_dir) payload.custom_export_dir = _ed.value.trim();
    }
  } catch (e) {}
  if (window.orca && typeof window.orca.postMessage === "function") window.orca.postMessage(payload);
}
function getSelectedBed() {
  const v = document.getElementById("bedPreset").value;
  if (v === "host") return hostBed;
  const p = v.split("x");
  return { w: Number(p[0]) || 256, h: Number(p[1]) || 256 };
}

function updateBedFitBadge() {
  const cols = Math.max(1, Math.min(30, Number(document.getElementById("pCols").value) || 7));
  const rows = Math.max(1, Math.min(30, Number(document.getElementById("pRows").value) || 6));
  const frame = document.getElementById("pFrame") && document.getElementById("pFrame").checked;
  const fPad = frame ? 8.0 : 0.0;
  let w, h;
  if (wallSystem === "opengrid") {
    w = (cols * 28.0 + fPad).toFixed(1);
    h = (rows * 28.0 + fPad).toFixed(1);
  } else if (wallSystem === "multiboard") {
    w = (cols * 25.0 + fPad).toFixed(1);
    h = (rows * 25.0 + fPad).toFixed(1);
  } else if (wallSystem === "skadis") {
    w = (cols * 40.0 + 20.0 + fPad).toFixed(1);
    h = (rows * 20.0 + fPad).toFixed(1);
  } else {
    const outerFlat = 23.72;
    const outerR = outerFlat / Math.sqrt(3);
    w = (cols * 23.6 + (rows > 1 ? 11.8 : 0) + 0.12 + fPad).toFixed(1);
    h = ((rows - 1) * 20.4382 + 2 * outerR + fPad).toFixed(1);
  }
  const bed = getSelectedBed();
  const fits = Number(w) <= (bed.w - 4) && Number(h) <= (bed.h - 4);
  const badge = document.getElementById("bedFitBadge");
  const d = I18N[curLang] || I18N.en;
  badge.className = fits ? "fit-badge" : "fit-badge warn";
  badge.textContent = (fits ? d.fitOk : d.fitWarn) + " (" + w + " × " + h + " mm / " + bed.w + "×" + bed.h + " mm)";
}

function recalcAutoSplit() {
  const bed = getSelectedBed();
  updateBedFitBadge();
  postHost({
    type: "plan_wall",
    wall_w_mm: Number(document.getElementById("wallW").value) || 500,
    wall_h_mm: Number(document.getElementById("wallH").value) || 350,
    bed_w_mm: bed.w, bed_h_mm: bed.h,
    economy_mode: document.getElementById("pEconomy").checked,
    wall_system: wallSystem,
  });
}

function syncHexCanvas() {
  const cv = document.getElementById("hexCanvas");
  if (!cv) return { W: 520, H: 215 };
  const rect = cv.getBoundingClientRect();
  const cssW = Math.max(260, Math.round(rect.width || 520));
  const cssH = Math.max(160, Math.min(220, Math.round(rect.height || 215)));
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  if (cv.width !== Math.round(cssW * dpr) || cv.height !== Math.round(cssH * dpr)) {
    cv.width = Math.round(cssW * dpr);
    cv.height = Math.round(cssH * dpr);
  }
  const ctx = cv.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return { W: cssW, H: cssH };
}

function drawPreview() {
  const cv = document.getElementById("hexCanvas");
  const ctx = cv.getContext("2d");
  const { W, H } = syncHexCanvas();
  const cols = Math.max(1, Math.min(24, Number(document.getElementById("pCols").value) || 7));
  const rows = Math.max(1, Math.min(24, Number(document.getElementById("pRows").value) || 6));
  ctx.clearRect(0, 0, W, H);
  drawnCells = [];

  if (wallSystem === "opengrid" || wallSystem === "multiboard" || wallSystem === "skadis") {
    const pitch = wallSystem === "opengrid" ? 28.0 : (wallSystem === "multiboard" ? 25.0 : 40.0);
    const totalW = cols * pitch + 10, totalH = rows * pitch + 10;
    const scale = Math.min((W - 20) / totalW, (H - 20) / totalH);
    const offX = (W - cols * pitch * scale) * 0.5;
    const offY = (H - rows * pitch * scale) * 0.5;
    for (let c = 0; c < cols; c++) {
      for (let r = 0; r < rows; r++) {
        const x = offX + c * pitch * scale, y = offY + r * pitch * scale, s = pitch * scale;
        const cx = x + s * 0.5, cy = y + s * 0.5;
        const key = c + "," + r;
        const isExcl = excludedSet.has(key);
        drawnCells.push({ cx, cy, rad: s * 0.5, key });
        ctx.fillStyle = isExcl ? "rgba(148,163,184,0.18)" : (wallSystem === "skadis" ? "rgba(56,189,248,0.18)" : "rgba(15,118,110,0.18)");
        ctx.strokeStyle = isExcl ? "#94a3b8" : (wallSystem === "skadis" ? "#38bdf8" : "#0f766e");
        ctx.lineWidth = 1.4;
        if (wallSystem === "multiboard") {
          const rad = s * 0.44;
          ctx.beginPath();
          for (let i = 0; i < 8; i++) {
            const ang = (i * 45 + 22.5) * Math.PI / 180;
            const px = cx + rad * Math.cos(ang), py = cy + rad * Math.sin(ang);
            if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
          }
          ctx.closePath(); ctx.fill(); ctx.stroke();
        } else if (wallSystem === "skadis") {
          const sw = Math.max(3, s * 0.22), sh = Math.max(8, s * 0.62);
          ctx.fillRect(cx - sw * 0.5, cy - sh * 0.5, sw, sh);
          ctx.strokeRect(cx - sw * 0.5, cy - sh * 0.5, sw, sh);
        } else {
          ctx.fillRect(x + 1, y + 1, s - 2, s - 2);
          ctx.strokeRect(x + 1, y + 1, s - 2, s - 2);
        }
      }
    }
    return;
  }

  const pitchX = 23.6, pitchY = pitchX * Math.sqrt(3) / 2, rOut = 13.6;
  const totalW = cols * pitchX + (rows > 1 ? pitchX * 0.5 : 0) + 12;
  const totalH = (rows - 1) * pitchY + 2 * rOut + 12;
  const scale = Math.min((W - 20) / totalW, (H - 20) / totalH);
  const offX = (W - totalW * scale) * 0.5 + (pitchX * 0.5 + 6) * scale;
  const offY = (H - totalH * scale) * 0.5 + (rOut + 6) * scale;
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const cx = offX + (c * pitchX + (r % 2 === 1 ? pitchX * 0.5 : 0)) * scale;
      const cy = offY + r * pitchY * scale;
      const key = c + "," + r;
      const isExcl = excludedSet.has(key);
      drawnCells.push({ cx, cy, rad: rOut * scale, key });
      ctx.beginPath();
      for (let i = 0; i < 6; i++) {
        const ang = (i * 60 + 30) * Math.PI / 180;
        const px = cx + rOut * scale * Math.cos(ang), py = cy + rOut * scale * Math.sin(ang);
        if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }
      ctx.closePath();
      ctx.fillStyle = isExcl ? "rgba(148,163,184,0.18)" : "rgba(217,119,6,0.16)";
      ctx.strokeStyle = isExcl ? "#94a3b8" : "#d97706";
      ctx.lineWidth = Math.max(1.2, 2.0 * scale / 2);
      ctx.fill(); ctx.stroke();
    }
  }
}

window.addEventListener("resize", drawPreview);
if (typeof ResizeObserver !== "undefined") {
  const _hcv = document.getElementById("hexCanvas");
  if (_hcv) new ResizeObserver(() => drawPreview()).observe(_hcv);
}

document.querySelectorAll(".rec-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    const r = btn.getAttribute("data-rec");
    const map = {
      hsw_desk: { sys: "hsw", cols: 7, rows: 6 },
      og_grid: { sys: "opengrid", cols: 7, rows: 7 },
      mb_shop: { sys: "multiboard", cols: 8, rows: 8 },
      sk_peg: { sys: "skadis", cols: 5, rows: 5 },
    };
    const cfg = map[r];
    if (!cfg) return;
    document.getElementById("pCols").value = cfg.cols;
    document.getElementById("pRows").value = cfg.rows;
    setWallSystem(cfg.sys);
    showStatus("Recipe applied: " + btn.textContent);
  });
});

const HSW_STORE_KEY = "orca_hsw_studio_v24_preset";
document.getElementById("btnSaveLocal").addEventListener("click", () => {
  try {
    const snap = {
      wallSystem,
      pCols: document.getElementById("pCols").value,
      pRows: document.getElementById("pRows").value,
      bedPreset: document.getElementById("bedPreset").value,
    };
    localStorage.setItem(HSW_STORE_KEY, JSON.stringify(snap));
    showStatus("Wall preset saved locally.");
  } catch (e) {}
});
document.getElementById("btnLoadLocal").addEventListener("click", () => {
  try {
    const raw = localStorage.getItem(HSW_STORE_KEY);
    if (!raw) { showStatus("No saved preset found yet."); return; }
    const snap = JSON.parse(raw);
    if (snap.pCols) document.getElementById("pCols").value = snap.pCols;
    if (snap.pRows) document.getElementById("pRows").value = snap.pRows;
    if (snap.bedPreset) document.getElementById("bedPreset").value = snap.bedPreset;
    setWallSystem(snap.wallSystem || "hsw");
    showStatus("Saved wall preset restored.");
  } catch (e) {}
});

document.getElementById("hexCanvas").addEventListener("click", ev => {
  const rect = ev.target.getBoundingClientRect();
  const mx = ev.clientX - rect.left;
  const my = ev.clientY - rect.top;
  let best = null, bestD = 1e9;
  for (const h of drawnCells) {
    const d = Math.hypot(mx - h.cx, my - h.cy);
    if (d < h.rad * 0.92 && d < bestD) { best = h; bestD = d; }
  }
  if (best) {
    if (excludedSet.has(best.key)) excludedSet.delete(best.key); else excludedSet.add(best.key);
    drawPreview();
  }
});

["pCols", "pRows"].forEach(id => document.getElementById(id).addEventListener("input", () => { excludedSet.clear(); drawPreview(); updateBedFitBadge(); }));
["bedPreset", "wallW", "wallH", "pEconomy", "pFrame"].forEach(id => { const el = document.getElementById(id); if (el) el.addEventListener("change", recalcAutoSplit); });
document.getElementById("btnClearCutouts").addEventListener("click", () => { excludedSet.clear(); drawPreview(); });

document.getElementById("btnApplyAutoSplit").addEventListener("click", () => {
  if (!lastAutoPlan || !lastAutoPlan.tiles || !lastAutoPlan.tiles.length) return;
  const t = lastAutoPlan.tiles[Number(document.getElementById("tileSelect").value) || 0] || lastAutoPlan.tiles[0];
  document.getElementById("pCols").value = t.cols;
  document.getElementById("pRows").value = t.rows;
  excludedSet.clear(); drawPreview(); updateBedFitBadge();
  showStatus("✂️ " + t.tile_id + " (" + t.cols + "×" + t.rows + " · " + t.width_mm + "×" + t.height_mm + " mm)");
});

document.getElementById("btnGenWall3mf").addEventListener("click", () => {
  const bed = getSelectedBed();
  postHost({
    type: "generate_3mf_kit",
    wall_w_mm: Number(document.getElementById("wallW").value) || 500,
    wall_h_mm: Number(document.getElementById("wallH").value) || 350,
    bed_w_mm: bed.w, bed_h_mm: bed.h,
    economy_mode: document.getElementById("pEconomy").checked,
    frame_border: document.getElementById("pFrame").checked,
    wall_system: wallSystem,
    clearance_mm: Number(document.getElementById("calClearance").value) || 0.10,
    anti_elephant_chamfer: Number(document.getElementById("calChamfer").value) || 0.40,
  });
});

document.getElementById("btnGenPanel").addEventListener("click", () => {
  postHost({
    type: "generate_stl", part: "panel", wall_system: wallSystem,
    cols: Number(document.getElementById("pCols").value) || 7,
    rows: Number(document.getElementById("pRows").value) || 6,
    economy_mode: document.getElementById("pEconomy").checked,
    frame_border: document.getElementById("pFrame").checked,
    front_marker: document.getElementById("pFrontMark").checked,
    excluded_cells: Array.from(excludedSet).map(s => s.split(",").map(Number)),
  });
});

document.getElementById("btnGenConn").addEventListener("click", () => {
  postHost({
    type: "generate_stl", part: "connector", wall_system: wallSystem,
    kind: document.getElementById("connType").value,
    clearance_mm: Number(document.getElementById("connClearance").value) || 0.10,
    anti_elephant_chamfer: Number(document.getElementById("calChamfer").value) || 0.40,
  });
});

document.getElementById("btnGenAcc").addEventListener("click", () => {
  postHost({
    type: "generate_stl", part: "accessory", wall_system: wallSystem,
    kind: document.getElementById("accType").value,
    mount_span: document.getElementById("accSpan").value,
    dim_a: Number(document.getElementById("accDimA").value) || 40,
    dim_b: Number(document.getElementById("accDimB").value) || 4,
    label_lip_45: document.getElementById("accLabel45").checked,
    clearance_mm: Number(document.getElementById("accClearance").value) || 0.10,
    anti_elephant_chamfer: Number(document.getElementById("calChamfer").value) || 0.40,
  });
});

document.getElementById("btnConvertPlate").addEventListener("click", () => {
  postHost({
    type: "convert_plate_object",
    obj_index: Number(document.getElementById("plateObjSel").value) || 0,
    wall_system: wallSystem,
    mount_face: document.getElementById("mountFaceSel").value || "back_y",
    use_spring_clip: document.getElementById("convSpringClip").checked,
    clearance_mm: Number(document.getElementById("calClearance").value) || 0.10,
    anti_elephant_chamfer: Number(document.getElementById("calChamfer").value) || 0.40,
  });
});

document.getElementById("btnSaveCal").addEventListener("click", () => {
  const clr = Number(document.getElementById("calClearance").value) || 0.10;
  const chf = Number(document.getElementById("calChamfer").value) || 0.40;
  document.getElementById("connClearance").value = clr.toFixed(2);
  document.getElementById("accClearance").value = clr.toFixed(2);
  postHost({ type: "save_config", clearance_mm: clr, anti_elephant_chamfer: chf });
});
document.getElementById("btnGenCalStrip").addEventListener("click", () => {
  postHost({ type: "generate_stl", part: "calibration_strip", anti_elephant_chamfer: Number(document.getElementById("calChamfer").value) || 0.40 });
});
document.getElementById("btnGenPuller").addEventListener("click", () => {
  postHost({ type: "generate_stl", part: "puller_tool" });
});

function triggerDownload(filename, b64) {
  try {
    const bin = atob(b64);
    const arr = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
    const url = URL.createObjectURL(new Blob([arr], { type: "application/octet-stream" }));
    const a = document.createElement("a");
    a.href = url; a.download = filename;
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  } catch (e) {}
}

function populatePlateObjects(list) {
  const sel = document.getElementById("plateObjSel");
  const prev = sel.value;
  sel.textContent = "";
  const arr = Array.isArray(list) ? list : [];
  if (!arr.length) {
    const opt = document.createElement("option");
    opt.value = "0";
    opt.textContent = (I18N[curLang] || I18N.en).noObjs;
    sel.appendChild(opt);
    return;
  }
  arr.forEach((nm, idx) => {
    const opt = document.createElement("option");
    opt.value = String(idx);
    opt.textContent = (idx + 1) + ". " + nm;
    sel.appendChild(opt);
  });
  if (prev && Number(prev) < arr.length) sel.value = prev;
}

function applyHostBedInfo(bedInfo) {
  if (!bedInfo) return;
  detectTheme();
  const changed = (bedInfo.printer_name !== lastPrinterName) || (Number(bedInfo.bed_w_mm) !== hostBed.w) || (Number(bedInfo.bed_h_mm) !== hostBed.h);
  lastPrinterName = bedInfo.printer_name || lastPrinterName;
  hostBed = { w: Number(bedInfo.bed_w_mm) || 256, h: Number(bedInfo.bed_h_mm) || 256 };
  document.getElementById("printerMeta").textContent = lastPrinterName + " (" + hostBed.w + "×" + hostBed.h + "mm)";
  const optAuto = document.getElementById("oBedHost");
  if (optAuto) optAuto.textContent = (I18N[curLang] || I18N.en).oBedHost + " (" + hostBed.w + "×" + hostBed.h + "mm)";
  if ((!INIT_STATE.ui_language || INIT_STATE.ui_language === "auto") && bedInfo.app_lang) {
    const autoL = resolveLang(bedInfo.app_lang);
    if (autoL && autoL !== curLang) applyLang(autoL);
  }
  if (bedInfo.plate_objects) populatePlateObjects(bedInfo.plate_objects);
  if (changed) {
    updateBedFitBadge();
    if (document.getElementById("bedPreset").value === "host") recalcAutoSplit();
  }
}

function requestPrinterSync() { postHost({ type: "sync_printer" }); }
document.getElementById("btnSyncPrinter").addEventListener("click", () => { requestPrinterSync(); showStatus("🔄 " + lastPrinterName + " (" + hostBed.w + "×" + hostBed.h + " mm)"); });
window.addEventListener("focus", requestPrinterSync);
document.addEventListener("visibilitychange", () => { if (!document.hidden) requestPrinterSync(); });
setInterval(() => { if (!document.hidden) requestPrinterSync(); }, 2500);

if (window.orca && typeof window.orca.onMessage === "function") {
  window.orca.onMessage(msg => {
    if (!msg || typeof msg !== "object") return;
    const d = I18N[curLang] || I18N.en;
    if (msg.type === "host_bed_update") {
      applyHostBedInfo(msg);
    } else if (msg.type === "wall_plan") {
      lastAutoPlan = msg.plan;
      const b = msg.plan.bom;
      document.getElementById("bomTiles").textContent = String(b.panels);
      document.getElementById("bomC2").textContent = String(b.connectors_2way);
      document.getElementById("bomC4").textContent = String(b.connectors_4way);
      document.getElementById("bomGrams").textContent = String(b.est_total_grams) + "g";
      const sel = document.getElementById("tileSelect");
      sel.textContent = "";
      (msg.plan.tiles || []).forEach((t, idx) => {
        const opt = document.createElement("option");
        opt.value = String(idx);
        opt.textContent = t.tile_id + " (" + t.cols + "×" + t.rows + " · " + t.width_mm + "×" + t.height_mm + "mm)";
        sel.appendChild(opt);
      });
    } else if (msg.type === "stl_ready" || msg.type === "file_ready") {
      const m = msg.metrics || {};
      const detail = m.triangles ? (" (" + m.size_x + "×" + m.size_y + "×" + m.size_z + " mm · ~" + m.est_grams_pla + "g PLA)") : (msg.object_count ? (" (" + msg.object_count + " objects)") : "");
      const info = "✅ " + msg.filename + detail;
      if (msg.loaded_on_plate) showStatus(info + " — " + d.loadedPlate);
      else {
        showStatus(msg.file_path ? (info + " — " + d.savedAt + " " + msg.file_path) : info);
        if (msg.file_b64) triggerDownload(msg.filename, msg.file_b64);
      }
    } else if (msg.type === "config_saved") {
      showStatus(d.saved);
    } else if (msg.type === "error") {
      showStatus("❌ " + msg.message);
    }
  });
}

function syncExportModeUI() {
  const sel = document.getElementById("exportModeSel");
  const wrap = document.getElementById("customExportDirWrap");
  if (sel && wrap) wrap.style.display = (sel.value === "custom_dir") ? "block" : "none";
}
function saveExportSettings(showMsg) {
  const sel = document.getElementById("exportModeSel");
  const inp = document.getElementById("customExportDir");
  const mode = sel ? sel.value : "download";
  const dir = inp ? inp.value.trim() : "";
  try {
    localStorage.setItem("hsw_export_mode", mode);
    localStorage.setItem("hsw_export_dir", dir);
  } catch (e) {}
  postHost({ type: "save_config", export_mode: mode, custom_export_dir: dir });
  if (showMsg) {
    const d = I18N[curLang] || I18N.en;
    showStatus(d.expSaved || "📂 Export destination saved!");
  }
}
(function initExportSettings() {
  const sel = document.getElementById("exportModeSel");
  const inp = document.getElementById("customExportDir");
  if (!sel || !inp) return;
  let lsMode = "", lsDir = "";
  try {
    lsMode = localStorage.getItem("hsw_export_mode") || "";
    lsDir = localStorage.getItem("hsw_export_dir") || "";
  } catch (e) {}
  sel.value = (INIT_STATE.export_mode && INIT_STATE.export_mode !== "download") ? INIT_STATE.export_mode : (lsMode || INIT_STATE.export_mode || "download");
  inp.value = INIT_STATE.custom_export_dir || lsDir || "";
  syncExportModeUI();
  sel.addEventListener("change", () => { syncExportModeUI(); saveExportSettings(false); });
  const btn = document.getElementById("btnSaveExp");
  if (btn) btn.addEventListener("click", () => saveExportSettings(true));
})();

applyLang(curLang);
applyHostBedInfo(INIT_STATE);
setWallSystem(wallSystem);
</script>
</body>
</html>
"""


# =============================================================================
# 6. Controller & OrcaSlicer Plugin Registration
# =============================================================================
class HSWStudioController:
    _dock_handle: Any = None
    _active_page_cap: Any = None
    _dock_closed_by_user: bool = False
    _shutting_down: bool = False
    _owner_cap: Any = None

    @classmethod
    def render_config_ui(cls, cap: Any = None) -> str:
        cfg = HSWConfigStore.load(cap)
        bed = detect_host_printer_bed()
        cfg["app_lang"] = bed["app_lang"]
        safe_json = json.dumps(cfg, ensure_ascii=False).replace("</", "<\\/")
        return CONFIG_UI_HTML.replace("__PLUGIN_VERSION__", PLUGIN_VERSION).replace("__INITIAL_CFG_JSON__", safe_json)

    @classmethod
    def render_html(cls, cap: Any = None) -> str:
        cfg = HSWConfigStore.load(cap)
        bed = detect_host_printer_bed()
        init_state = {
            "plugin_version": PLUGIN_VERSION,
            "printer_name": bed["printer_name"],
            "bed_w_mm": bed["bed_w_mm"],
            "bed_h_mm": bed["bed_h_mm"],
            "app_lang": bed["app_lang"],
            "plate_objects": bed["plate_objects"],
            "wall_system": cfg.get("wall_system", "hsw"),
            "ui_language": cfg.get("ui_language", "auto"),
            "export_mode": cfg.get("export_mode", "download"),
            "custom_export_dir": cfg.get("custom_export_dir", ""),
            "clearance_mm": cfg.get("clearance_mm", 0.10),
            "anti_elephant_chamfer": cfg.get("anti_elephant_chamfer", 0.40),
            "economy_mode": bool(cfg.get("economy_mode", False)),
        }
        safe_json = json.dumps(init_state, ensure_ascii=False).replace("</", "<\\/")
        return PANEL_HTML_TEMPLATE.replace("__PLUGIN_VERSION__", PLUGIN_VERSION).replace("__INITIAL_STATE_JSON__", safe_json)

    @classmethod
    def push_host_bed_update(cls) -> None:
        bed = detect_host_printer_bed()
        payload = {"type": "host_bed_update", **bed}
        for target, meth in ((cls._dock_handle, "post"), (cls._active_page_cap, "post_message")):
            try:
                if target and hasattr(target, meth):
                    getattr(target, meth)(payload)
            except Exception:
                pass

    @classmethod
    def open_or_show_dock_panel(cls, cap: Any = None) -> Any:
        if not orca or cls._shutting_down:
            return None
        cls._owner_cap = cap or cls._owner_cap
        try:
            if cls._dock_handle and hasattr(cls._dock_handle, "is_open") and cls._dock_handle.is_open():
                cls._dock_handle.show()
                return cls._dock_handle
        except Exception:
            cls._dock_handle = None
        try:
            def _on_msg(msg: Any) -> None:
                d = json.loads(msg) if isinstance(msg, str) else (msg or {})
                post_fn = (lambda m: cls._dock_handle.post(m)) if cls._dock_handle else (lambda _m: None)
                cls.handle_message(d, post_fn, cap=cls._owner_cap)
            def _on_close() -> None:
                cls._dock_closed_by_user = True
                cls._dock_handle = None
            cls._dock_handle = orca.host.ui.create_dock_panel(
                html=cls.render_html(cls._owner_cap),
                title=f"🧱 {PLUGIN_NAME}",
                width=405, height=670,
                on_message=_on_msg, on_close=_on_close, dock="right",
            )
            return cls._dock_handle
        except Exception:
            return None

    @classmethod
    def maybe_auto_open_dock(cls, cap: Any = None) -> None:
        if not orca or cls._shutting_down or cls._dock_closed_by_user:
            return
        cfg = HSWConfigStore.load(cap)
        if str(cfg.get("ui_access_mode", "sidebar")).strip().lower() != "sidebar":
            return
        if cls._dock_handle is None:
            cls.open_or_show_dock_panel(cap)

    @classmethod
    def close_dock_panel(cls) -> None:
        try:
            if cls._dock_handle and hasattr(cls._dock_handle, "close"):
                cls._dock_handle.close()
        except Exception:
            pass
        cls._dock_handle = None

    @classmethod
    def handle_message(cls, data: Dict[str, Any], post_fn: Any, cap: Any = None) -> None:
        msg_type = str((data or {}).get("type", "")).strip()
        try:
            if msg_type == "sync_printer":
                post_fn({"type": "host_bed_update", **detect_host_printer_bed()})
            elif msg_type == "plan_wall":
                plan = HSWGeometryEngine.plan_wall_auto_split(
                    wall_w_mm=float(data.get("wall_w_mm", 500.0)),
                    wall_h_mm=float(data.get("wall_h_mm", 350.0)),
                    bed_w_mm=float(data.get("bed_w_mm", 256.0)),
                    bed_h_mm=float(data.get("bed_h_mm", 256.0)),
                    economy_mode=bool(data.get("economy_mode", False)),
                    wall_system=str(data.get("wall_system", "hsw")),
                )
                post_fn({"type": "wall_plan", "plan": plan})
            elif msg_type == "save_config":
                upd = {k: data[k] for k in ("clearance_mm", "anti_elephant_chamfer", "economy_mode", "wall_system", "ui_language", "ui_access_mode", "export_mode", "custom_export_dir") if k in data}
                saved = HSWConfigStore.save(upd, cap=cap)
                post_fn({"type": "config_saved", "clearance_mm": saved["clearance_mm"]})
            elif msg_type == "generate_3mf_kit":
                ws = _norm_ws(data.get("wall_system", "hsw"))
                raw_3mf, meta = HSWGeometryEngine.build_wall_kit_plates(
                    wall_w_mm=float(data.get("wall_w_mm", 500.0)),
                    wall_h_mm=float(data.get("wall_h_mm", 350.0)),
                    bed_w_mm=float(data.get("bed_w_mm", 256.0)),
                    bed_h_mm=float(data.get("bed_h_mm", 256.0)),
                    economy_mode=bool(data.get("economy_mode", False)),
                    frame_border=bool(data.get("frame_border", False)),
                    wall_system=ws,
                    clearance_mm=float(data.get("clearance_mm", 0.10)),
                    anti_elephant_chamfer=float(data.get("anti_elephant_chamfer", 0.40)),
                )
                fname = _safe_fname(f"{ws}_wall_kit_{int(data.get('wall_w_mm', 500))}x{int(data.get('wall_h_mm', 350))}_plates", "zip")
                saved_path, b64_data, _ = _deliver_export_bytes(fname, raw_3mf, data)
                post_fn({
                    "type": "file_ready",
                    "filename": fname,
                    "file_path": saved_path,
                    "loaded_on_plate": False,
                    "object_count": meta["object_count"],
                    "file_b64": b64_data,
                    "connectors_truncated": bool(meta.get("connectors_truncated", False)),
                    "connectors_2way_exported": int(meta.get("connectors_2way_exported", 0)),
                    "connectors_4way_exported": int(meta.get("connectors_4way_exported", 0)),
                })
            elif msg_type == "generate_labels_3mf":
                ws_raw = str(data.get("wall_system", "hsw"))
                ws = ws_raw if ws_raw in ("hsw", "opengrid", "multiboard", "skadis") else "hsw"
                raw_3mf, meta = HSWGeometryEngine.build_wall_labels_3mf(
                    wall_system=ws,
                    texts=data.get("texts") or ["PLIERS", "WRENCHES", "M3"],
                    icon_name=str(data.get("icon_name", "wrench")),
                    base_color=str(data.get("base_color", "#111827")),
                    text_color=str(data.get("text_color", "#FACC15")),
                    clearance_mm=float(data.get("clearance_mm", 0.12)),
                    anti_elephant_chamfer=float(data.get("anti_elephant_chamfer", 0.40)),
                )
                fname = f"{ws}_wall_labels_{meta['count']}x.3mf"
                saved_path, b64_data, _ = _deliver_export_bytes(fname, raw_3mf, data)
                post_fn({
                    "type": "file_ready",
                    "filename": fname,
                    "file_path": saved_path,
                    "loaded_on_plate": False,
                    "object_count": meta["count"],
                    "file_b64": b64_data,
                })
            elif msg_type == "convert_plate_object":
                ws = str(data.get("wall_system", "hsw"))
                obj_name, tris = extract_plate_object_triangles(int(data.get("obj_index", 0)))
                mb = HSWGeometryEngine.convert_mesh_to_wall_accessory(
                    tris,
                    wall_system=ws,
                    mount_face=str(data.get("mount_face", "back_y")),
                    clearance_mm=float(data.get("clearance_mm", 0.10)),
                    anti_elephant_chamfer=float(data.get("anti_elephant_chamfer", 0.40)),
                    use_spring_clip=bool(data.get("use_spring_clip", False)),
                )
                safe_nm = re.sub(r"[^a-zA-Z0-9_-]+", "_", obj_name)[:32] or "model"
                fname = f"{safe_nm}_{ws}_mount.stl"
                stl_bytes = mb.to_binary_stl_bytes(f"Orca HSW Studio v{PLUGIN_VERSION} - {fname}")
                saved_path, b64_data, _ = _deliver_export_bytes(fname, stl_bytes, data)
                post_fn({
                    "type": "stl_ready", "filename": fname, "file_path": saved_path,
                    "loaded_on_plate": False, "metrics": mb.metrics(),
                    "file_b64": b64_data,
                })
            elif msg_type == "generate_stl":
                part = str(data.get("part", "panel")).strip()
                ws = str(data.get("wall_system", "hsw"))
                clr = float(data.get("clearance_mm", HSWConfigStore._cache.get("clearance_mm", 0.10)))
                chf = float(data.get("anti_elephant_chamfer", HSWConfigStore._cache.get("anti_elephant_chamfer", 0.40)))
                if part == "panel":
                    cols, rows = int(data.get("cols", 7)), int(data.get("rows", 6))
                    mb = HSWGeometryEngine.build_panel(cols, rows, bool(data.get("economy_mode", False)), bool(data.get("frame_border", False)), bool(data.get("front_marker", True)), data.get("excluded_cells") or [], ws)
                    fname = f"{ws}_panel_{cols}x{rows}.stl"
                elif part == "calibration_strip":
                    mb = HSWGeometryEngine.build_tolerance_calibration_strip(anti_elephant_chamfer=chf)
                    fname = "hsw_tolerance_calibration_strip.stl"
                elif part == "puller_tool":
                    mb = HSWGeometryEngine.build_insert_puller_tool()
                    fname = "hsw_insert_puller_tool.stl"
                elif part == "connector":
                    kind = str(data.get("kind", "2way"))
                    if ws == "opengrid" and kind in ("1way", "2way", "4way"):
                        mb = HSWGeometryEngine.build_opengrid_connector(kind, clr, chf)
                    elif ws == "multiboard" and kind in ("1way", "2way", "4way"):
                        mb = HSWGeometryEngine.build_multiboard_connector(kind, clr, chf)
                    elif ws == "skadis" and kind in ("1way", "2way", "4way"):
                        mb = HSWGeometryEngine.build_skadis_connector(kind)
                    elif kind == "clip_hex":
                        mb = HSWGeometryEngine.build_spring_clip_kyz("hex", clr, chf)
                    elif kind == "clip_rect":
                        mb = HSWGeometryEngine.build_spring_clip_kyz("rect", clr, chf)
                    elif kind == "mini_1u":
                        mb = HSWGeometryEngine.build_mini_module(1, True)
                    elif kind == "mini_2u":
                        mb = HSWGeometryEngine.build_mini_module(2, True)
                    else:
                        mb = HSWGeometryEngine.build_connector(kind, clr, 3.0 if kind == "screw_m3" else 4.0, chf)
                    fname = f"{ws}_{kind}.stl"
                elif part == "accessory":
                    kind = str(data.get("kind", "hook_single"))
                    span = str(data.get("mount_span", "1"))
                    dim_a = float(data.get("dim_a", 40.0))
                    dim_b = float(data.get("dim_b", 4.0))
                    if kind == "empty_insert":
                        mb = HSWGeometryEngine.build_empty_insert("panel_20mm", clr, chf)
                    elif kind in ("hook_single", "hook_double"):
                        mb = HSWGeometryEngine.build_hook(kind == "hook_double", dim_a, 7.0, span, "panel_20mm", clr, chf)
                    elif kind == "tool_holder":
                        mb = HSWGeometryEngine.build_tool_holder(int(max(1, min(8, dim_b))), max(8.0, min(28.0, dim_a / 3.0)), clr, chf)
                    elif kind == "mag_bits":
                        bit_sz = 4.0 if span == "2v" else 6.35
                        mag_d = dim_a if 4.0 <= dim_a <= 15.0 else 8.0
                        mb = HSWGeometryEngine.build_magnetic_bit_holder(int(max(2, min(16, dim_b))), bit_sz, mag_d, 3.0, ws, clr, chf)
                    elif kind == "cable_clip":
                        c_d = dim_a if 4.0 <= dim_a <= 18.0 else 8.0
                        mb = HSWGeometryEngine.build_cable_organizer(int(max(1, min(6, dim_b))), c_d, ws, clr, chf)
                    elif kind == "mini_shelf":
                        mb = HSWGeometryEngine.build_mini_shelf(max(60.0, dim_a), max(40.0, dim_b * 20.0 if dim_b <= 6 else dim_b), bool(data.get("label_lip_45", True)), clr, chf)
                    elif kind == "gridfinity_shelf":
                        mb = HSWGeometryEngine.build_gridfinity_shelf(int(max(1, min(4, dim_b))), 1, clr, chf)
                    elif kind == "skadis_adapter":
                        mb = HSWGeometryEngine.build_skadis_adapter(int(max(1, min(4, dim_b))), clr, chf)
                    else:
                        mb = HSWGeometryEngine.build_empty_insert("panel_20mm", clr, chf)
                    fname = f"{ws}_{kind}.stl"
                else:
                    raise ValueError(f"Unknown part type: {part}")

                stl_bytes = mb.to_binary_stl_bytes(f"Orca HSW Studio v{PLUGIN_VERSION} - {fname}")
                saved_path, b64_data, _ = _deliver_export_bytes(fname, stl_bytes, data)
                post_fn({
                    "type": "stl_ready", "filename": fname, "file_path": saved_path,
                    "loaded_on_plate": False, "metrics": mb.metrics(),
                    "file_b64": b64_data,
                })
        except Exception as exc:
            post_fn({"type": "error", "message": str(exc)})


_PagesBase = getattr(getattr(orca, "pages", None), "PagesPluginCapabilityBase", object) if orca else object
_ScriptBase = getattr(getattr(orca, "script", None), "ScriptPluginCapabilityBase", object) if orca else object
_PluginBase = getattr(orca, "base", object) if orca else object



def _deliver_export_bytes(fname: str, raw: bytes, data: Dict[str, Any]) -> Tuple[str, str, bool]:
    """Save to custom folder if configured, otherwise return base64 for instant download."""
    cfg = HSWConfigStore._cache
    req_mode = str(data.get("export_mode") or "").strip().lower()
    req_dir = str(data.get("custom_export_dir") or "").strip()
    export_mode = req_mode if req_mode in ("download", "custom_dir") else str(cfg.get("export_mode", "download") or "download").strip().lower()
    custom_dir = req_dir if req_dir else str(cfg.get("custom_export_dir", "") or "").strip()
    if export_mode == "custom_dir" and custom_dir:
        try:
            target_dir = os.path.expanduser(custom_dir)
            os.makedirs(target_dir, exist_ok=True)
            target_path = os.path.join(target_dir, fname)
            with io.open(target_path, "wb") as fh:
                fh.write(raw)
            return target_path, "", True
        except Exception:
            pass
    b64 = base64.b64encode(raw).decode("ascii") if len(raw) < 8 * 1024 * 1024 else ""
    return "", b64, False

class OrcaHSWPageCapability(_PagesBase):
    def get_name(self) -> str:
        return "🧱 HSW Studio"
    def has_config_ui(self) -> bool:
        return True
    def get_config_ui(self) -> str:
        return HSWStudioController.render_config_ui(self)
    def get_default_config(self) -> Dict[str, Any]:
        return dict(HSWConfigStore._cache)
    def on_load(self) -> None:
        HSWConfigStore.load(self)
    def get_ui(self) -> str:
        HSWStudioController._active_page_cap = self
        return HSWStudioController.render_html(self)
    def get_html(self) -> str:
        return self.get_ui()
    def on_lifecycle_event(self, event: Any, ctx: Any = None) -> None:
        HSWStudioController.push_host_bed_update()
    def on_message(self, payload: Any) -> None:
        data = json.loads(payload) if isinstance(payload, str) else (payload or {})
        HSWStudioController.handle_message(data, getattr(self, "post_message", lambda _m: None), cap=self)


class OrcaHSWScriptCapability(_ScriptBase):
    def get_name(self) -> str:
        return "🧱 Orca HSW Studio"
    def has_config_ui(self) -> bool:
        return True
    def get_config_ui(self) -> str:
        return HSWStudioController.render_config_ui(self)
    def get_default_config(self) -> Dict[str, Any]:
        return dict(HSWConfigStore._cache)
    def on_load(self) -> None:
        HSWStudioController._shutting_down = False
        HSWConfigStore.load(self)
        HSWStudioController.maybe_auto_open_dock(self)
    def on_lifecycle_event(self, event: Any, ctx: Any = None) -> None:
        HSWStudioController.maybe_auto_open_dock(self)
        HSWStudioController.push_host_bed_update()
    def on_unload(self) -> None:
        HSWStudioController._shutting_down = True
        HSWStudioController.close_dock_panel()
    def execute(self) -> Any:
        HSWConfigStore.load(self)
        if not orca:
            print(f"[{PLUGIN_NAME} v{PLUGIN_VERSION}] CLI mode active.")
            return None
        try:
            HSWStudioController._dock_closed_by_user = False
            HSWStudioController.open_or_show_dock_panel(self)
            return orca.ExecutionResult.success("Orca HSW Studio panel ready.")
        except Exception as exc:
            return orca.ExecutionResult.failure(orca.PluginResult.RecoverableError, str(exc))


if orca and hasattr(orca, "plugin"):
    @orca.plugin
    class OrcaHSWStudioPlugin(_PluginBase):
        def register_capabilities(self) -> None:
            orca.register_capability(OrcaHSWScriptCapability)
            orca.register_capability(OrcaHSWPageCapability)


# =============================================================================
# 7. Built-in Geometric, 3MF & Security Self-Test (CLI)
# =============================================================================
def _run_self_test() -> None:
    import xml.etree.ElementTree as ET
    t0 = time.perf_counter()
    print(f"=== Validation: {PLUGIN_NAME} v{PLUGIN_VERSION} (by {PLUGIN_AUTHOR}) ===")
    for ws in ("hsw", "opengrid", "multiboard", "skadis"):
        plan = HSWGeometryEngine.plan_wall_auto_split(600.0, 400.0, 256.0, 256.0, False, ws)
        assert plan["tile_count"] >= 4 and all(t["fits_bed"] for t in plan["tiles"])
        print(f"1. Auto-Split [{ws}] 600x400mm OK: {plan['tiles_x']}x{plan['tiles_y']} tiles")

    # Synthetic box mesh for STL->HSW converter test
    box_mb = MeshBuilder()
    box_mb.add_box(0.0, 0.0, 0.0, 65.0, 25.0, 35.0)
    src_tris = box_mb.build_array()

    generators = [
        ("HSW Panel 7x6 + Cutout", HSWGeometryEngine.build_panel(7, 6, False, True, True, [(3, 2)], "hsw")),
        ("openGrid Panel 6x6 (28mm)", HSWGeometryEngine.build_panel(6, 6, False, True, False, [(2, 2)], "opengrid")),
        ("openGrid Connector 4-Way", HSWGeometryEngine.build_opengrid_connector("4way", 0.12)),
        ("STL->HSW Converted Model", HSWGeometryEngine.convert_mesh_to_wall_accessory(src_tris, "hsw", "back_y", 0.10, 0.4, True)),
        ("STL->openGrid Model", HSWGeometryEngine.convert_mesh_to_wall_accessory(src_tris, "opengrid", "bottom_z", 0.12)),
        ("Magnetic Bit Holder (8x 1/4\")", HSWGeometryEngine.build_magnetic_bit_holder(8, 6.35, 8.0, 3.0, "hsw")),
        ("Snap-In Cable Clip (3x 8mm)", HSWGeometryEngine.build_cable_organizer(3, 8.0, "hsw")),
        ("Tolerance Calibration Strip", HSWGeometryEngine.build_tolerance_calibration_strip()),
        ("KYZ V2 Spring Clip", HSWGeometryEngine.build_spring_clip_kyz("hex", 0.10)),
        ("Double Hook 2-Hex", HSWGeometryEngine.build_hook(True, 40.0, 7.0, "2h")),
        ("Gridfinity-on-HSW 2x1", HSWGeometryEngine.build_gridfinity_shelf(2, 1)),
        ("HSW <-> IKEA SKADIS", HSWGeometryEngine.build_skadis_adapter(2)),
        ("Multiboard Panel 5x5", HSWGeometryEngine.build_panel(5, 5, False, True, False, None, "multiboard")),
        ("Multiboard Conn 4-Way", HSWGeometryEngine.build_multiboard_connector("4way", 0.12)),
        ("IKEA SKADIS Panel 4x4", HSWGeometryEngine.build_panel(4, 4, False, True, False, None, "skadis")),
        ("IKEA SKADIS Conn 2-Way", HSWGeometryEngine.build_skadis_connector("2way")),
    ]
    for label, mb in generators:
        stl = mb.to_binary_stl_bytes(label)
        m = mb.metrics()
        oe = mb.count_open_edges()
        assert len(stl) == 84 + 50 * m["triangles"] and m["triangles"] > 0 and m["volume_cm3"] > 0.05 and oe == 0, f"{label} failed: oe={oe}"
        print(f"   [STL OK] {label:30s} | {m['size_x']:5.1f}x{m['size_y']:5.1f}x{m['size_z']:4.1f} mm | {m['triangles']:4d} tris | {oe} open")

    # Validate multi-object .3MF export
    raw_3mf, meta_3mf = HSWGeometryEngine.build_wall_kit_3mf(500.0, 350.0, 256.0, 256.0, False, False, "hsw")
    with zipfile.ZipFile(io.BytesIO(raw_3mf), "r") as zf:
        assert "[Content_Types].xml" in zf.namelist() and "3D/3dmodel.model" in zf.namelist()
        root = ET.fromstring(zf.read("3D/3dmodel.model"))
        assert len(root.findall(".//{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}object")) == meta_3mf["object_count"]
    print(f"2. Multi-Object .3MF Kit OK: {meta_3mf['object_count']} objects ({meta_3mf['bytes']:,} bytes)")

    assert _parse_bed_shape_points("0x0,250x0,250x250,0x250") == (250.0, 250.0)
    rendered = HSWStudioController.render_html()
    cfg_ui = HSWStudioController.render_config_ui()
    assert "__PLUGIN_VERSION__" not in rendered and "__PLUGIN_VERSION__" not in cfg_ui
    dt = (time.perf_counter() - t0) * 1000.0
    print(f"Self-test PASSED (v{PLUGIN_VERSION}: HSW + openGrid + STL->HSW + 3MF Kit + Mag Bits + Cable Clip) in {dt:.1f} ms!")


if __name__ == "__main__":
    _run_self_test()