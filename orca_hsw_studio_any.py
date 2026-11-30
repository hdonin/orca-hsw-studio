# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy"]
# [tool.orcaslicer.plugin]
# name = "Orca HSW Studio"
# description = "100% offline parametric Honeycomb Storage Wall (HSW) generator for OrcaSlicer 2.5+. Generates watertight binary STL panels (official RostaP 20mm / 23.6mm pitch) with printer-bed Auto-Split, interactive obstacle/outlet cutouts, 1-click tolerance calibration strip, anti-elephant's-foot chamfers, connectors, KYZ-style spring clips, insert puller, 1U/2U mini-modules, hooks, 45-degree label shelves, Gridfinity-on-HSW shelves, and IKEA SKADIS adapters."
# author = "sevenlabs3d"
# version = "1.0.0"
# ///
"""
Orca HSW Studio — v1.0.0 (by sevenlabs3d)

100% Offline Parametric Honeycomb Storage Wall (HSW) Generator for OrcaSlicer 2.5+.
Pure Python + NumPy watertight binary STL mesh engine (zero OpenSCAD, zero network calls).
"""
import base64
import json
import math
import os
import re
import struct
import tempfile
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    import orca
except ImportError:
    orca = None

try:
    import numpy as np
except ImportError:
    np = None

PLUGIN_VERSION = "1.0.0"
PLUGIN_NAME = "Orca HSW Studio"
PLUGIN_AUTHOR = "sevenlabs3d"

# Official RostaP Honeycomb Storage Wall geometric constants (mm)
HSW_INNER_FLAT = 20.0
HSW_WALL_STD = 1.8
HSW_WALL_LITE = 1.4
HSW_PITCH_Y = 23.6
HSW_PITCH_X = HSW_PITCH_Y * math.sqrt(3.0) / 2.0  # 20.4382 mm (40.88 mm alternate columns)
HSW_DEPTH_STD = 8.0
HSW_DEPTH_LITE = 6.4
HSW_INSERT_INNER_FLAT = 13.4
HSW_INSERT_OUTER_FLAT = 19.9
GRIDFINITY_PITCH = 42.0
SKADIS_PITCH = 40.0


# =============================================================================
# 1. Pure Python + NumPy Watertight Binary STL Mesh Builder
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
            if offset <= 1e-5:
                return pts.copy()
            vecs = pts - center
            norms = np.linalg.norm(vecs, axis=1, keepdims=True)
            norms = np.where(norms < 1e-6, 1.0, norms)
            scale = np.maximum(0.25, (norms - offset) / norms)
            return center + vecs * scale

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

    def build_array(self) -> Any:
        if not self._chunks:
            return np.zeros((0, 3, 3), dtype=np.float32)
        return np.concatenate(self._chunks, axis=0)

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

    def to_binary_stl_bytes(self, header_label: str = "Orca HSW Studio v1.0.0") -> bytes:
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


# =============================================================================
# 2. HSW Parametric Geometry Generators (v1.0.0 Consolidated Suite)
# =============================================================================
def hex_vertices(cx: float, cy: float, flat_to_flat: float, flat_top: bool = True) -> List[Tuple[float, float]]:
    r_circum = flat_to_flat / math.sqrt(3.0)
    offset_deg = 0.0 if flat_top else 30.0
    return [
        (cx + r_circum * math.cos(math.radians(offset_deg + i * 60.0)),
         cy + r_circum * math.sin(math.radians(offset_deg + i * 60.0)))
        for i in range(6)
    ]


def hex_cell_center(col: int, row: int, pitch_y: float = HSW_PITCH_Y) -> Tuple[float, float]:
    pitch_x = pitch_y * math.sqrt(3.0) / 2.0
    cx = col * pitch_x
    cy = row * pitch_y + (pitch_y * 0.5 if (col % 2 == 1) else 0.0)
    return (cx, cy)


class HSWGeometryEngine:
    """Parametric generator for all HSW v1.0.0 panels, connectors, clips, and ecosystem bridges."""

    @staticmethod
    def plan_wall_auto_split(
        wall_w_mm: float,
        wall_h_mm: float,
        bed_w_mm: float,
        bed_h_mm: float,
        economy_mode: bool = False,
        margin_mm: float = 10.0,
    ) -> Dict[str, Any]:
        pitch_y = HSW_PITCH_Y
        pitch_x = HSW_PITCH_X
        outer_r = (HSW_INNER_FLAT + 2.0 * (HSW_WALL_LITE if economy_mode else HSW_WALL_STD)) / math.sqrt(3.0)
        eff_bed_w = max(80.0, bed_w_mm - 2.0 * margin_mm)
        eff_bed_h = max(80.0, bed_h_mm - 2.0 * margin_mm)

        max_cols = max(2, int((eff_bed_w - 2.0 * outer_r) // pitch_x) + 1)
        max_rows = max(2, int((eff_bed_h - pitch_y * 1.5) // pitch_y) + 1)

        total_cols = max(2, int(round((max(60.0, wall_w_mm) - 2.0 * outer_r) / pitch_x)) + 1)
        total_rows = max(2, int(round((max(60.0, wall_h_mm) - pitch_y * 1.5) / pitch_y)) + 1)

        tiles_x = max(1, math.ceil(total_cols / max_cols))
        tiles_y = max(1, math.ceil(total_rows / max_rows))

        col_splits: List[int] = []
        rem_c = total_cols
        for i in range(tiles_x):
            c_here = min(max_cols, math.ceil(rem_c / (tiles_x - i)))
            col_splits.append(c_here)
            rem_c -= c_here

        row_splits: List[int] = []
        rem_r = total_rows
        for j in range(tiles_y):
            r_here = min(max_rows, math.ceil(rem_r / (tiles_y - j)))
            row_splits.append(r_here)
            rem_r -= r_here

        tiles: List[Dict[str, Any]] = []
        for ty, r_cnt in enumerate(row_splits):
            for tx, c_cnt in enumerate(col_splits):
                tw = round((c_cnt - 1) * pitch_x + 2.0 * outer_r, 1)
                th = round(r_cnt * pitch_y + (pitch_y * 0.5 if c_cnt > 1 else 0.0), 1)
                tiles.append({
                    "tile_id": f"R{ty+1}C{tx+1}",
                    "cols": c_cnt,
                    "rows": r_cnt,
                    "width_mm": tw,
                    "height_mm": th,
                    "fits_bed": (tw <= eff_bed_w + 1.0 and th <= eff_bed_h + 1.0),
                })

        seams_v = (tiles_x - 1) * tiles_y
        seams_h = tiles_x * (tiles_y - 1)
        junctions_4 = (tiles_x - 1) * (tiles_y - 1)
        conn_2way = seams_v * 2 + seams_h * 2
        conn_4way = junctions_4
        screw_mounts = max(4, (tiles_x + 1) * (tiles_y + 1))

        g_per_cell = 1.85 if economy_mode else 2.35
        total_cells = total_cols * total_rows
        est_panels_g = round(total_cells * g_per_cell, 1)
        est_conns_g = round((conn_2way * 2.2 + conn_4way * 3.8 + screw_mounts * 2.0), 1)
        total_g = round(est_panels_g + est_conns_g, 1)

        return {
            "total_cols": total_cols,
            "total_rows": total_rows,
            "actual_w_mm": round((total_cols - 1) * pitch_x + 2.0 * outer_r, 1),
            "actual_h_mm": round(total_rows * pitch_y + pitch_y * 0.5, 1),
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
    ) -> MeshBuilder:
        cols = max(1, min(30, int(cols)))
        rows = max(1, min(30, int(rows)))
        wall = HSW_WALL_LITE if economy_mode else HSW_WALL_STD
        depth = HSW_DEPTH_LITE if economy_mode else HSW_DEPTH_STD
        outer_flat = HSW_INNER_FLAT + 2.0 * wall
        lip_depth = min(1.8, depth * 0.22)
        lip_inner_flat = HSW_INNER_FLAT - 0.6

        excl = set()
        for item in (excluded_cells or []):
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                excl.add((int(item[0]), int(item[1])))

        mb = MeshBuilder()
        active_centers: List[Tuple[float, float]] = []
        for c in range(cols):
            for r in range(rows):
                if (c, r) in excl:
                    continue
                cx, cy = hex_cell_center(c, r, HSW_PITCH_Y)
                active_centers.append((cx, cy))
                outer_xy = hex_vertices(cx, cy, outer_flat, flat_top=True)
                inner_main_xy = hex_vertices(cx, cy, HSW_INNER_FLAT, flat_top=True)
                inner_lip_xy = hex_vertices(cx, cy, lip_inner_flat, flat_top=True)
                mb.add_hollow_ring_prism(outer_xy, inner_lip_xy, 0.0, lip_depth)
                mb.add_hollow_ring_prism(outer_xy, inner_main_xy, lip_depth, depth)

        if not active_centers:
            cx, cy = hex_cell_center(0, 0, HSW_PITCH_Y)
            mb.add_hollow_ring_prism(
                hex_vertices(cx, cy, outer_flat, True),
                hex_vertices(cx, cy, HSW_INNER_FLAT, True),
                0.0, depth,
            )
            active_centers.append((cx, cy))

        if frame_border and active_centers:
            xs = [p[0] for p in active_centers]
            ys = [p[1] for p in active_centers]
            r_out = outer_flat / math.sqrt(3.0)
            min_x, max_x = min(xs) - r_out, max(xs) + r_out
            min_y, max_y = min(ys) - outer_flat * 0.5, max(ys) + outer_flat * 0.5
            bw = 2.4
            mb.add_box(min_x - bw, min_y - bw, 0.0, max_x + bw, min_y, depth)
            mb.add_box(min_x - bw, max_y, 0.0, max_x + bw, max_y + bw, depth)
            mb.add_box(min_x - bw, min_y, 0.0, min_x, max_y, depth)
            mb.add_box(max_x, min_y, 0.0, max_x + bw, max_y, depth)

        if front_marker and active_centers:
            top_cell = max(active_centers, key=lambda pt: (pt[1], -pt[0]))
            tx, ty = top_cell
            top_edge_y = ty + outer_flat * 0.5 - 0.9
            mb.add_box(tx - 3.0, top_edge_y - 0.6, depth, tx + 3.0, top_edge_y + 0.6, depth + 0.6)
            mb.add_box(tx - 0.6, top_edge_y - 0.6, depth, tx + 0.6, top_edge_y + 1.4, depth + 0.6)

        return mb

    @staticmethod
    def build_tolerance_calibration_strip(
        clearances: Sequence[float] = (-0.10, 0.00, 0.08, 0.15, 0.22),
        anti_elephant_chamfer: float = 0.4,
    ) -> MeshBuilder:
        """1-click 5-slot HSW tolerance test strip + 5 separated test plugs (10mm clean bed gap)."""
        mb = MeshBuilder()
        wall = HSW_WALL_STD
        depth = HSW_DEPTH_STD
        outer_flat = HSW_INNER_FLAT + 2.0 * wall
        plug_y = 36.0  # Generous 10mm+ gap from socket outer rim so plugs NEVER fuse to sockets!
        for idx, clr in enumerate(clearances):
            cx = idx * (outer_flat + 3.0)
            cy = 0.0
            mb.add_hollow_ring_prism(
                hex_vertices(cx, cy, outer_flat, True),
                hex_vertices(cx, cy, HSW_INNER_FLAT, True),
                0.0, depth,
            )
            if idx < len(clearances) - 1:
                mb.add_box(cx + outer_flat * 0.45, -3.5, 0.0, cx + outer_flat + 3.0 - outer_flat * 0.45, 3.5, depth)
            plug_flat = max(18.5, HSW_INSERT_OUTER_FLAT - float(clr))
            mb.add_prism(
                hex_vertices(cx, plug_y, plug_flat, True),
                0.0, depth + 1.5,
                bottom_chamfer=anti_elephant_chamfer,
                top_chamfer=0.4,
            )
            for pip in range(idx + 1):
                px = cx - (idx * 1.4) + pip * 2.8
                mb.add_box(px - 0.6, plug_y - 1.0, depth + 1.5, px + 0.6, plug_y + 1.0, depth + 2.3)
        return mb

    @staticmethod
    def build_connector(
        kind: str = "2way",
        clearance_mm: float = 0.10,
        screw_diameter_mm: float = 4.0,
        anti_elephant_chamfer: float = 0.4,
    ) -> MeshBuilder:
        mb = MeshBuilder()
        plug_flat = max(18.5, HSW_INSERT_OUTER_FLAT - clearance_mm)
        plug_h = HSW_DEPTH_STD + 0.4
        flange_h = 2.6

        if kind == "1way":
            positions = [(0.0, 0.0)]
        elif kind == "2way":
            positions = [(0.0, 0.0), (0.0, HSW_PITCH_Y)]
        elif kind == "4way":
            positions = [
                hex_cell_center(0, 0),
                hex_cell_center(0, 1),
                hex_cell_center(1, 0),
                hex_cell_center(1, 1),
            ]
        else:
            positions = [(0.0, 0.0)]

        if len(positions) > 1:
            xs = [p[0] for p in positions]
            ys = [p[1] for p in positions]
            mb.add_box(min(xs) - 7.5, min(ys) - 7.5, 0.0, max(xs) + 7.5, max(ys) + 7.5, flange_h)
        else:
            mb.add_prism(hex_vertices(0.0, 0.0, plug_flat + 2.8, True), 0.0, flange_h, bottom_chamfer=0.3)

        for cx, cy in positions:
            if kind in ("screw_m3", "screw_m4"):
                hole_r = max(1.6, float(screw_diameter_mm) * 0.5 + 0.25)
                mb.add_hollow_ring_prism(
                    hex_vertices(cx, cy, plug_flat, True),
                    hex_vertices(cx, cy, hole_r * 2.0, True),
                    flange_h, flange_h + plug_h,
                )
            else:
                mb.add_prism(
                    hex_vertices(cx, cy, plug_flat, True),
                    flange_h, flange_h + plug_h,
                    bottom_chamfer=0.0,
                    top_chamfer=anti_elephant_chamfer,
                )
        return mb

    @staticmethod
    def build_spring_clip_kyz(
        base_style: str = "hex",
        clearance_mm: float = 0.10,
        anti_elephant_chamfer: float = 0.4,
    ) -> MeshBuilder:
        mb = MeshBuilder()
        plug_flat = max(18.6, HSW_INSERT_OUTER_FLAT - clearance_mm)
        base_h = 2.8
        clip_h = HSW_DEPTH_STD + 0.6

        if base_style == "rect":
            mb.add_box(-11.0, -10.0, 0.0, 11.0, 10.0, base_h)
        else:
            mb.add_prism(hex_vertices(0.0, 0.0, plug_flat + 2.4, True), 0.0, base_h, bottom_chamfer=0.3)

        mb.add_box(-plug_flat * 0.5, -6.5, base_h, -2.25, 6.5, base_h + clip_h)
        mb.add_box(2.25, -6.5, base_h, plug_flat * 0.5, 6.5, base_h + clip_h)
        barb = 0.45
        mb.add_box(-plug_flat * 0.5 - barb, -5.0, base_h + clip_h - 2.2, -plug_flat * 0.5, 5.0, base_h + clip_h - 0.6)
        mb.add_box(plug_flat * 0.5, -5.0, base_h + clip_h - 2.2, plug_flat * 0.5 + barb, 5.0, base_h + clip_h - 0.6)
        mb.add_box(-1.6, -plug_flat * 0.42, base_h, 1.6, plug_flat * 0.42, base_h + clip_h - 1.2)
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
        outer = inner + 2.0 * 2.4
        depth = HSW_DEPTH_STD
        n = max(1, min(3, int(units)))
        for r in range(n):
            cx, cy = 0.0, r * (outer - 1.2)
            mb.add_hollow_ring_prism(
                hex_vertices(cx, cy, outer, True),
                hex_vertices(cx, cy, inner, True),
                0.0, depth,
            )
        top_y = (n - 1) * (outer - 1.2) + outer * 0.5
        mb.add_box(-7.0, top_y - 1.0, 0.0, 7.0, top_y + 10.0, 3.2)
        mb.add_box(-7.0, -outer * 0.5 - 10.0, 0.0, 7.0, -outer * 0.5 + 1.0, 3.2)
        return mb

    @staticmethod
    def _plug_positions(mount_span: str) -> List[Tuple[float, float]]:
        if mount_span == "2v":
            return [(0.0, 0.0), (0.0, HSW_PITCH_Y)]
        if mount_span == "2h":
            return [(0.0, 0.0), (HSW_PITCH_X * 2.0, 0.0)]
        if mount_span == "3h":
            return [(0.0, 0.0), (HSW_PITCH_X * 2.0, 0.0), (HSW_PITCH_X * 4.0, 0.0)]
        return [(0.0, 0.0)]

    @staticmethod
    def build_empty_insert(
        fit_mode: str = "panel_20mm",
        clearance_mm: float = 0.10,
        anti_elephant_chamfer: float = 0.4,
    ) -> MeshBuilder:
        mb = MeshBuilder()
        outer_f = max(18.5, HSW_INSERT_OUTER_FLAT - clearance_mm) if fit_mode == "panel_20mm" else max(12.2, HSW_INSERT_INNER_FLAT - clearance_mm)
        inner_f = HSW_INSERT_INNER_FLAT if fit_mode == "panel_20mm" else 0.0
        depth = HSW_DEPTH_STD + 1.2
        mb.add_hollow_ring_prism(
            hex_vertices(0.0, 0.0, outer_f + 2.2, True),
            hex_vertices(0.0, 0.0, max(5.0, inner_f), True),
            0.0, 1.8,
        )
        if inner_f > 0:
            mb.add_hollow_ring_prism(
                hex_vertices(0.0, 0.0, outer_f, True),
                hex_vertices(0.0, 0.0, inner_f, True),
                1.8, depth,
            )
        else:
            mb.add_prism(hex_vertices(0.0, 0.0, outer_f, True), 1.8, depth, top_chamfer=anti_elephant_chamfer)
        return mb

    @staticmethod
    def build_hook(
        double_hook: bool = False,
        hook_length_mm: float = 35.0,
        hook_thickness_mm: float = 7.0,
        mount_span: str = "1",
        fit_mode: str = "panel_20mm",
        clearance_mm: float = 0.10,
        anti_elephant_chamfer: float = 0.4,
    ) -> MeshBuilder:
        """
        Single or double HSW tool hook:
        Plugs sit at z=0..plug_h (facing wall -Z), backplate at z=plug_h..plug_h+base_h,
        and hook arm(s) extend OUTWARD (+Z) perpendicular to the wall with upward catch lip (+Y)!
        """
        mb = MeshBuilder()
        plug_f = max(12.0, (HSW_INSERT_OUTER_FLAT if fit_mode == "panel_20mm" else HSW_INSERT_INNER_FLAT) - clearance_mm)
        positions = HSWGeometryEngine._plug_positions(mount_span)
        xs = [p[0] for p in positions]
        ys = [p[1] for p in positions]
        plug_h = HSW_DEPTH_STD + 0.4
        base_h = 3.6
        z_front = plug_h + base_h

        # Hex plugs at z=0..plug_h (with bottom anti-elephant's-foot chamfer)
        for cx, cy in positions:
            mb.add_prism(
                hex_vertices(cx, cy, plug_f, True),
                0.0, plug_h,
                bottom_chamfer=anti_elephant_chamfer,
            )
        # Front backplate joining all plugs (z=plug_h..z_front)
        mb.add_box(min(xs) - 9.0, min(ys) - 9.0, plug_h, max(xs) + 9.0, max(ys) + 9.0, z_front)

        # Hook arm(s) extending perpendicular to the wall (+Z) with upward catch lip (+Y)
        mid_x = 0.5 * (min(xs) + max(xs))
        mid_y = 0.5 * (min(ys) + max(ys))
        ht = max(5.5, min(14.0, float(hook_thickness_mm)))
        hl = max(18.0, min(85.0, float(hook_length_mm)))
        offsets = [-10.0, 10.0] if double_hook else [0.0]
        for ox in offsets:
            hx = mid_x + ox
            # Outward shaft along +Z
            mb.add_box(hx - ht * 0.5, mid_y - ht * 0.5, z_front, hx + ht * 0.5, mid_y + ht * 0.5, z_front + hl)
            # Upward catch lip along +Y at the tip
            mb.add_box(hx - ht * 0.5, mid_y - ht * 0.5, z_front + hl - ht, hx + ht * 0.5, mid_y + ht * 0.5 + 11.0, z_front + hl)
            # Small underside gusset rib for strength
            mb.add_box(hx - ht * 0.35, mid_y - ht * 0.5 - 5.0, z_front, hx + ht * 0.35, mid_y - ht * 0.5, z_front + min(12.0, hl * 0.4))
        return mb

    @staticmethod
    def build_tool_holder(
        slots: int = 4,
        slot_width_mm: float = 12.0,
        clearance_mm: float = 0.10,
        anti_elephant_chamfer: float = 0.4,
    ) -> MeshBuilder:
        mb = MeshBuilder()
        slots = max(1, min(8, int(slots)))
        sw = max(6.0, min(28.0, float(slot_width_mm)))
        wall = 4.0
        total_w = slots * (sw + wall) + wall
        depth = 30.0
        h_plate = 6.0
        plug_f = max(18.5, HSW_INSERT_OUTER_FLAT - clearance_mm)

        mb.add_box(0.0, 0.0, 0.0, total_w, 10.0, h_plate + 8.0)
        for i in range(slots + 1):
            x0 = i * (sw + wall)
            mb.add_box(x0, 10.0, 0.0, x0 + wall, 10.0 + depth, h_plate)

        step_x = HSW_PITCH_X * 2.0
        n_plugs = max(1, int((total_w - 20.0) // step_x) + 1)
        start_x = 0.5 * (total_w - (n_plugs - 1) * step_x)
        for p in range(n_plugs):
            px = start_x + p * step_x
            mb.add_prism(
                hex_vertices(px, 5.0, plug_f, True),
                h_plate + 8.0, h_plate + 8.0 + HSW_DEPTH_STD,
                top_chamfer=anti_elephant_chamfer,
            )
        return mb

    @staticmethod
    def build_mini_shelf(
        width_mm: float = 95.0,
        depth_mm: float = 65.0,
        label_lip_45: bool = True,
        clearance_mm: float = 0.10,
        anti_elephant_chamfer: float = 0.4,
    ) -> MeshBuilder:
        mb = MeshBuilder()
        w = max(55.0, min(240.0, float(width_mm)))
        d = max(35.0, min(140.0, float(depth_mm)))
        t = 4.0
        rim_h = 12.0
        plug_f = max(18.5, HSW_INSERT_OUTER_FLAT - clearance_mm)

        mb.add_box(0.0, 0.0, 0.0, w, d, t)
        mb.add_box(0.0, 0.0, t, 3.0, d, t + rim_h)
        mb.add_box(w - 3.0, 0.0, t, w, d, t + rim_h)
        mb.add_box(0.0, d - 3.0, t, w, d, t + rim_h)
        mb.add_box(0.0, 0.0, 0.0, w, 6.0, 22.0)

        if label_lip_45:
            mb.add_box(4.0, d, 0.0, w - 4.0, d + 4.5, 4.0)
            mb.add_box(4.0, d + 2.5, 3.0, w - 4.0, d + 7.0, 11.5)

        step_x = HSW_PITCH_X * 2.0
        n_plugs = max(2, int((w - 22.0) // step_x) + 1)
        start_x = 0.5 * (w - (n_plugs - 1) * step_x)
        for i in range(n_plugs):
            px = start_x + i * step_x
            mb.add_prism(
                hex_vertices(px, 3.0, plug_f, True),
                22.0, 22.0 + HSW_DEPTH_STD,
                top_chamfer=anti_elephant_chamfer,
            )
        return mb

    @staticmethod
    def build_gridfinity_shelf(
        gf_x: int = 2,
        gf_y: int = 1,
        clearance_mm: float = 0.10,
        anti_elephant_chamfer: float = 0.4,
    ) -> MeshBuilder:
        mb = MeshBuilder()
        gx = max(1, min(4, int(gf_x)))
        gy = max(1, min(2, int(gf_y)))
        w = gx * GRIDFINITY_PITCH + 6.0
        d = gy * GRIDFINITY_PITCH + 6.0
        base_t = 4.4
        socket_rim_h = 5.0
        plug_f = max(18.5, HSW_INSERT_OUTER_FLAT - clearance_mm)

        mb.add_box(0.0, 0.0, 0.0, w, d, base_t)
        for ix in range(gx + 1):
            rx = 3.0 + ix * GRIDFINITY_PITCH
            mb.add_box(rx - 1.4, 3.0, base_t, rx + 1.4, d - 3.0, base_t + socket_rim_h)
        for iy in range(gy + 1):
            ry = 3.0 + iy * GRIDFINITY_PITCH
            mb.add_box(3.0, ry - 1.4, base_t, w - 3.0, ry + 1.4, base_t + socket_rim_h)

        mb.add_box(0.0, 0.0, 0.0, w, 7.0, 24.0)
        step_x = HSW_PITCH_X * 2.0
        n_plugs = max(2, int((w - 22.0) // step_x) + 1)
        start_x = 0.5 * (w - (n_plugs - 1) * step_x)
        for i in range(n_plugs):
            px = start_x + i * step_x
            mb.add_prism(
                hex_vertices(px, 3.5, plug_f, True),
                24.0, 24.0 + HSW_DEPTH_STD,
                top_chamfer=anti_elephant_chamfer,
            )
        return mb

    @staticmethod
    def build_skadis_adapter(
        skadis_slots: int = 2,
        clearance_mm: float = 0.10,
        anti_elephant_chamfer: float = 0.4,
    ) -> MeshBuilder:
        mb = MeshBuilder()
        n = max(1, min(4, int(skadis_slots)))
        w = max(56.0, (n - 1) * SKADIS_PITCH + 30.0)
        h = 26.0
        t = 5.0
        plug_f = max(18.5, HSW_INSERT_OUTER_FLAT - clearance_mm)

        mb.add_box(0.0, 0.0, 0.0, w, h, t)
        start_sx = 0.5 * (w - (n - 1) * SKADIS_PITCH)
        for i in range(n):
            sx = start_sx + i * SKADIS_PITCH
            mb.add_box(sx - 6.5, 4.0, t, sx - 2.6, 22.0, t + 4.5)
            mb.add_box(sx + 2.6, 4.0, t, sx + 6.5, 22.0, t + 4.5)
            mb.add_box(sx - 6.5, 19.0, t, sx + 6.5, 22.0, t + 4.5)

        step_x = HSW_PITCH_X * 2.0
        n_plugs = max(1, int((w - 20.0) // step_x) + 1)
        start_px = 0.5 * (w - (n_plugs - 1) * step_x)
        for i in range(n_plugs):
            px = start_px + i * step_x
            mb.add_prism(
                hex_vertices(px, h * 0.5, plug_f, True),
                t + 4.5, t + 4.5 + HSW_DEPTH_STD,
                top_chamfer=anti_elephant_chamfer,
            )
        return mb


# =============================================================================
# 3. OrcaSlicer Host Integration & Local Config Store (100% Offline / Low Risk)
# =============================================================================
class HSWConfigStore:
    """Stores user tolerance, language, and UI mode strictly inside OrcaSlicer's plugin config."""

    _cache: Dict[str, Any] = {
        "clearance_mm": 0.10,
        "anti_elephant_chamfer": 0.40,
        "economy_mode": False,
        "ui_language": "auto",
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
        for k in ("clearance_mm", "anti_elephant_chamfer", "economy_mode", "ui_language", "ui_access_mode"):
            if k in data:
                cls._cache[k] = data[k]
        if cap is not None and hasattr(cap, "set_config"):
            try:
                cap.set_config(json.dumps(cls._cache, ensure_ascii=False))
            except Exception:
                pass
        return dict(cls._cache)


def _parse_bed_shape_points(raw_area: Any) -> Optional[Tuple[float, float]]:
    """Parse OrcaSlicer printable_area / bed_shape from str, list[str], or list[tuple]."""
    if raw_area is None:
        return None
    items: List[Any] = []
    if isinstance(raw_area, str):
        # Handles "0x0,250x0,250x250,0x250" or semicolon/space separated
        items = [tok.strip() for tok in re.split(r"[,;\s]+", raw_area.strip()) if tok.strip()]
    elif isinstance(raw_area, (list, tuple)):
        items = list(raw_area)
    xs: List[float] = []
    ys: List[float] = []
    for pt in items:
        if isinstance(pt, str) and "x" in pt.lower():
            parts = pt.lower().split("x", 1)
            try:
                xs.append(float(parts[0].strip()))
                ys.append(float(parts[1].strip()))
            except Exception:
                pass
        elif isinstance(pt, (list, tuple)) and len(pt) >= 2:
            try:
                xs.append(float(pt[0]))
                ys.append(float(pt[1]))
            except Exception:
                pass
    if len(xs) >= 3 and len(ys) >= 3:
        w = max(xs) - min(xs)
        h = max(ys) - min(ys)
        if 60.0 <= w <= 1500.0 and 60.0 <= h <= 1500.0:
            return (round(w, 1), round(h, 1))
    return None


def detect_host_printer_bed() -> Dict[str, Any]:
    """Read currently selected printer and real printable_area directly from OrcaSlicer preset_bundle."""
    info = {"printer_name": "Orca Printer", "bed_w_mm": 256.0, "bed_h_mm": 256.0, "bed_detected": False, "app_lang": ""}
    if not orca or not hasattr(orca, "host"):
        return info
    try:
        if hasattr(orca.host, "app_language"):
            lang = str(orca.host.app_language() or "").strip()
            if lang:
                info["app_lang"] = lang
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

        # Resolve printable_area / bed_shape from selected preset FIRST, then bundle.full_config_value()
        for key in ("printable_area", "bed_shape"):
            candidates: List[Any] = []
            for obj, meth in (
                (prn, "config_value"),
                (edited_prn, "config_value"),
                (bundle, "full_config_value"),
                (prn, "full_config_value"),
            ):
                if obj is not None and hasattr(obj, meth):
                    try:
                        val = getattr(obj, meth)(key)
                        if val is not None:
                            candidates.append(val)
                    except Exception:
                        pass
            for raw_area in candidates:
                parsed = _parse_bed_shape_points(raw_area)
                if parsed is not None:
                    info["bed_w_mm"], info["bed_h_mm"] = parsed
                    info["bed_detected"] = True
                    return info
    except Exception:
        pass
    return info
    try:
        if hasattr(orca.host, "app_language"):
            lang = str(orca.host.app_language() or "en").strip()
            if lang:
                info["app_lang"] = lang
    except Exception:
        pass
    try:
        pb = orca.host.preset_bundle()
        prn = pb.current_printer_preset()
        if prn:
            info["printer_name"] = str(getattr(prn, "name", lambda: "Orca Printer")() if callable(getattr(prn, "name", None)) else getattr(prn, "name", "Orca Printer"))
            area = None
            for key in ("printable_area", "bed_shape"):
                try:
                    val = prn.full_config_value(key) if hasattr(prn, "full_config_value") else None
                    if val:
                        area = val
                        break
                except Exception:
                    pass
            if isinstance(area, (list, tuple)) and len(area) >= 3:
                xs: List[float] = []
                ys: List[float] = []
                for pt in area:
                    if isinstance(pt, str) and "x" in pt.lower():
                        a, b = pt.lower().split("x", 1)
                        xs.append(float(a))
                        ys.append(float(b))
                    elif isinstance(pt, (list, tuple)) and len(pt) >= 2:
                        xs.append(float(pt[0]))
                        ys.append(float(pt[1]))
                if xs and ys:
                    w = max(xs) - min(xs)
                    h = max(ys) - min(ys)
                    if 80.0 <= w <= 1200.0 and 80.0 <= h <= 1200.0:
                        info["bed_w_mm"] = round(w, 1)
                        info["bed_h_mm"] = round(h, 1)
    except Exception:
        pass
    return info


def try_load_stl_into_orca_plate(stl_path: str) -> Tuple[bool, str]:
    if orca and hasattr(orca, "host"):
        try:
            plater = orca.host.plater()
            for method_name in ("load_files", "add_models", "import_files"):
                fn = getattr(plater, method_name, None)
                if callable(fn):
                    fn([stl_path])
                    return True, f"Loaded onto OrcaSlicer plate via {method_name}()"
        except Exception:
            pass
    return False, stl_path


# =============================================================================
# 4. Visual HTML Configuration UI (No Raw JSON!)
# =============================================================================
CONFIG_UI_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Orca HSW Studio — Settings</title>
<style>
:root { --bg: var(--orca-bg, #ffffff); --fg: var(--orca-fg, #0f172a); --muted: #64748b; --card: #f8fafc; --border: #cbd5e1; --accent: #d97706; }
body.dark { --bg: var(--orca-bg, #181a1f); --fg: #f1f5f9; --muted: #94a3b8; --card: #22262e; --border: #334155; }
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
.st { margin-top: 8px; font-size: 12px; color: #059669; font-weight: 600; display: none; }
</style>
</head>
<body>
<h3><span id="cTitle">⚙️ Orca HSW Studio — Configuration</span><span style="font-size:11px; color:var(--accent);">v__PLUGIN_VERSION__</span></h3>
<div class="card">
  <label id="cLblLang">🌐 Language / Idioma:</label>
  <select id="cfgLang">
    <option value="auto">🌐 Auto (OrcaSlicer Language)</option>
    <option value="pt_BR">🇧🇷 Português (Brasil)</option>
    <option value="en">🇺🇸 English</option>
    <option value="es">🇪🇸 Español</option>
    <option value="de">🇩🇪 Deutsch</option>
    <option value="fr">🇫🇷 Français</option>
    <option value="it">🇮🇹 Italiano</option>
    <option value="zh_CN">🇨🇳 简体中文</option>
    <option value="ja">🇯🇵 日本語</option>
  </select>
  <label id="cLblMode">🖥️ Plugin Display Mode:</label>
  <select id="cfgMode">
    <option value="sidebar">📌 Auto-Open Side Dock Panel (Recommended)</option>
    <option value="page">🗂️ Top Navigation Tab (HSW Studio)</option>
  </select>
</div>
<div class="card">
  <div class="row2">
    <div>
      <label id="cLblClr">📏 Default Fit Clearance (mm):</label>
      <input type="number" id="cfgClr" value="0.10" step="0.02" min="-0.15" max="0.35">
    </div>
    <div>
      <label id="cLblChf">📐 Anti-Elephant's-Foot Chamfer (mm):</label>
      <input type="number" id="cfgChf" value="0.40" step="0.05" min="0.0" max="1.0">
    </div>
  </div>
  <label class="chk"><input type="checkbox" id="cfgEco"> <span id="cLblEco">Economy / Lite mode by default (~20% less filament)</span></label>
</div>
<button type="button" class="btn" id="btnSaveCfg">💾 Save Settings</button>
<div id="cfgStatus" class="st"></div>
<script>
const CFG_INIT = __INITIAL_CFG_JSON__;
const CFG_I18N = {
  pt_BR: { title: "⚙️ Configuração — Orca HSW Studio", lang: "🌐 Idioma / Language:", mode: "🖥️ Modo de Exibição do Plugin:", m_side: "📌 Abrir Barra Lateral Automaticamente (Recomendado)", m_page: "🗂️ Aba Superior (HSW Studio)", clr: "📏 Folga de Encaixe Padrão (mm):", chf: "📐 Chanfro Anti-Elephant's Foot (mm):", eco: "Modo Economy / Lite como padrão (~20% menos filamento)", save: "💾 Salvar Configurações", ok: "✅ Configurações salvas!" },
  en: { title: "⚙️ Configuration — Orca HSW Studio", lang: "🌐 Language / Idioma:", mode: "🖥️ Plugin Display Mode:", m_side: "📌 Auto-Open Side Dock Panel (Recommended)", m_page: "🗂️ Top Navigation Tab (HSW Studio)", clr: "📏 Default Fit Clearance (mm):", chf: "📐 Anti-Elephant's-Foot Chamfer (mm):", eco: "Economy / Lite mode by default (~20% less filament)", save: "💾 Save Settings", ok: "✅ Settings saved!" },
  es: { title: "⚙️ Configuración — Orca HSW Studio", lang: "🌐 Idioma:", mode: "🖥️ Modo de Visualización:", m_side: "📌 Abrir Panel Lateral Automáticamente (Recomendado)", m_page: "🗂️ Pestaña Superior (HSW Studio)", clr: "📏 Holgura de Encaje Predeterminada (mm):", chf: "📐 Chaflán Anti-Pata de Elefante (mm):", eco: "Modo Economy / Lite por defecto (~20% menos filamento)", save: "💾 Guardar Configuración", ok: "✅ ¡Configuración guardada!" },
  de: { title: "⚙️ Einstellungen — Orca HSW Studio", lang: "🌐 Sprache:", mode: "🖥️ Anzeigemodus:", m_side: "📌 Seitenleiste automatisch öffnen (Empfohlen)", m_page: "🗂️ Oberer Tab (HSW Studio)", clr: "📏 Standard-Passspiel (mm):", chf: "📐 Anti-Elefantenfuß-Fase (mm):", eco: "Economy / Lite-Modus standardmäßig (~20% weniger Filament)", save: "💾 Speichern", ok: "✅ Einstellungen gespeichert!" },
  fr: { title: "⚙️ Paramètres — Orca HSW Studio", lang: "🌐 Langue :", mode: "🖥️ Mode d'affichage :", m_side: "📌 Ouvrir le panneau latéral automatiquement (Recommandé)", m_page: "🗂️ Onglet supérieur (HSW Studio)", clr: "📏 Jeu d'ajustement par défaut (mm) :", chf: "📐 Chanfrein anti-pied d'éléphant (mm) :", eco: "Mode Economy / Lite par défaut (~20% moins de filament)", save: "💾 Enregistrer", ok: "✅ Paramètres enregistrés !" },
  it: { title: "⚙️ Impostazioni — Orca HSW Studio", lang: "🌐 Lingua:", mode: "🖥️ Modalità di visualizzazione:", m_side: "📌 Apri pannello laterale automaticamente (Consigliato)", m_page: "🗂️ Scheda superiore (HSW Studio)", clr: "📏 Tolleranza predefinita (mm):", chf: "📐 Smusso anti-zampa d'elefante (mm):", eco: "Modalità Economy / Lite predefinita (~20% meno filamento)", save: "💾 Salva impostazioni", ok: "✅ Impostazioni salvate!" },
  zh_CN: { title: "⚙️ 设置 — Orca HSW Studio", lang: "🌐 语言 / Language:", mode: "🖥️ 插件显示模式:", m_side: "📌 自动打开侧边栏面板（推荐）", m_page: "🗂️ 顶部导航标签页 (HSW Studio)", clr: "📏 默认配合间隙 (mm):", chf: "📐 防象脚倒角 (mm):", eco: "默认启用节能/轻量模式（节省约20%耗材）", save: "💾 保存设置", ok: "✅ 设置已保存！" },
  ja: { title: "⚙️ 設定 — Orca HSW Studio", lang: "🌐 言語 / Language:", mode: "🖥️ プラグイン表示モード:", m_side: "📌 サイドパネルを自動で開く（推奨）", m_page: "🗂️ 上部タブ (HSW Studio)", clr: "📏 標準クリアランス (mm):", chf: "📐 象足防止面取り (mm):", eco: "エコノミー/軽量モードをデフォルトにする（材料約20%節約）", save: "💾 設定を保存", ok: "✅ 設定を保存しました！" }
};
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
  document.getElementById("cLblMode").textContent = d.mode;
  document.getElementById("cfgMode").options[0].textContent = d.m_side;
  document.getElementById("cfgMode").options[1].textContent = d.m_page;
  document.getElementById("cLblClr").textContent = d.clr;
  document.getElementById("cLblChf").textContent = d.chf;
  document.getElementById("cLblEco").textContent = d.eco;
  document.getElementById("btnSaveCfg").textContent = d.save;
}
function _parseColorLum(val) {
  if (!val) return null;
  val = String(val).trim();
  if (val.startsWith("#")) {
    let h = val.slice(1);
    if (h.length === 3) h = h[0]+h[0]+h[1]+h[1]+h[2]+h[2];
    if (h.length >= 6) {
      const r = parseInt(h.slice(0,2),16), g = parseInt(h.slice(2,4),16), b = parseInt(h.slice(4,6),16);
      if (!isNaN(r) && !isNaN(g) && !isNaN(b)) return (0.299*r + 0.587*g + 0.114*b) / 255;
    }
  }
  const m = val.match(/\d+/g);
  if (m && m.length >= 3) return (0.299*Number(m[0]) + 0.587*Number(m[1]) + 0.114*Number(m[2])) / 255;
  return null;
}
function detectTheme() {
  try {
    const rootStyle = getComputedStyle(document.documentElement);
    const orcaBg = rootStyle.getPropertyValue("--orca-bg");
    let lum = _parseColorLum(orcaBg);
    if (lum === null) lum = _parseColorLum(getComputedStyle(document.body).backgroundColor);
    const isDark = (lum !== null) ? (lum < 0.48) : (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
    document.body.classList.toggle("dark", isDark);
  } catch (e) {}
}
detectTheme();
try { new MutationObserver(detectTheme).observe(document.documentElement, { attributes: true, attributeFilter: ["style", "class"] }); } catch (e) {}
(function init() {
  let cfg = Object.assign({}, CFG_INIT);
  try {
    if (window.orca && typeof window.orca.getConfig === "function") {
      const raw = window.orca.getConfig();
      const parsed = (typeof raw === "string") ? JSON.parse(raw || "{}") : (raw || {});
      cfg = Object.assign(cfg, parsed);
    }
  } catch (e) {}
  document.getElementById("cfgLang").value = cfg.ui_language || "auto";
  document.getElementById("cfgMode").value = cfg.ui_access_mode || "sidebar";
  document.getElementById("cfgClr").value = Number(cfg.clearance_mm !== undefined ? cfg.clearance_mm : 0.10).toFixed(2);
  document.getElementById("cfgChf").value = Number(cfg.anti_elephant_chamfer !== undefined ? cfg.anti_elephant_chamfer : 0.40).toFixed(2);
  document.getElementById("cfgEco").checked = Boolean(cfg.economy_mode);
  applyCfgLang(cfg.ui_language || "auto");
})();
document.getElementById("cfgLang").addEventListener("change", e => applyCfgLang(e.target.value));
document.getElementById("btnSaveCfg").addEventListener("click", () => {
  const payload = {
    ui_language: document.getElementById("cfgLang").value || "auto",
    ui_access_mode: document.getElementById("cfgMode").value || "sidebar",
    clearance_mm: Number(document.getElementById("cfgClr").value) || 0.10,
    anti_elephant_chamfer: Number(document.getElementById("cfgChf").value) || 0.40,
    economy_mode: document.getElementById("cfgEco").checked,
  };
  try {
    if (window.orca && typeof window.orca.saveConfig === "function") window.orca.saveConfig(JSON.stringify(payload));
    else if (window.orca && typeof window.orca.submit === "function") window.orca.submit(payload);
  } catch (e) {}
  const d = CFG_I18N[resolveLang(payload.ui_language)] || CFG_I18N.en;
  const st = document.getElementById("cfgStatus");
  st.textContent = d.ok;
  st.style.display = "block";
});
</script>
</body>
</html>
"""


# =============================================================================
# 5. Main Interactive HTML/CSS/JS UI (8 Languages + Live Bed-Fit Check)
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
  --accent-fg: #ffffff;
  --ok-bg: #ecfdf5;
  --ok-fg: #065f46;
  --warn-bg: #fef2f2;
  --warn-fg: #991b1b;
}
body.dark {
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
  background: #1b1e24;
  color: #f1f5f9;
  border-color: #3b4252;
}
* { box-sizing: border-box; }
body { margin: 0; padding: 12px; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; font-size: 12.5px; background: var(--bg); color: var(--fg); }
.hdr { display: flex; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 10px; padding-bottom: 8px; border-bottom: 1px solid var(--border); flex-wrap: wrap; }
.hdr h2 { margin: 0; font-size: 14.5px; display: flex; align-items: center; gap: 6px; }
.badge { font-size: 10px; font-weight: 700; padding: 2px 6px; border-radius: 999px; background: var(--accent); color: var(--accent-fg); }
.lang-sel { padding: 3px 6px; border: 1px solid var(--border); border-radius: 5px; background: var(--card); color: var(--fg); font-size: 11px; }
.tabs { display: flex; gap: 4px; margin-bottom: 10px; flex-wrap: wrap; }
.tab-btn { flex: 1; min-width: 82px; padding: 6px 6px; border: 1px solid var(--border); border-radius: 6px; background: var(--card); color: var(--fg); font-weight: 600; font-size: 11px; cursor: pointer; }
.tab-btn.active { background: var(--accent); color: var(--accent-fg); border-color: var(--accent); }
.pane { display: none; }
.pane.active { display: block; }
.box { background: var(--card); border: 1px solid var(--border); border-radius: 8px; padding: 10px; margin-bottom: 10px; }
.box-title { font-weight: 700; font-size: 12px; margin-bottom: 8px; }
.grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.grid-3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 6px; }
label { display: block; font-size: 11px; color: var(--muted); margin-bottom: 3px; font-weight: 600; }
input[type="number"], select { width: 100%; padding: 5px 7px; border: 1px solid var(--border); border-radius: 5px; background: var(--bg); color: var(--fg); font-size: 12px; }
.chk { display: flex; align-items: center; gap: 6px; font-size: 11.5px; color: var(--fg); margin-top: 6px; cursor: pointer; }
.primary-btn { width: 100%; padding: 9px 12px; border: none; border-radius: 7px; background: var(--accent); color: #fff; font-weight: 700; font-size: 12.5px; cursor: pointer; margin-top: 8px; }
.secondary-btn { padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--bg); color: var(--fg); font-weight: 600; font-size: 11.5px; cursor: pointer; }
.canvas-wrap { width: 100%; background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 6px; text-align: center; }
canvas { width: 100%; max-height: 240px; display: block; margin: 0 auto; cursor: pointer; }
.hint { font-size: 10.5px; color: var(--muted); margin-top: 4px; line-height: 1.4; }
.fit-badge { margin-top: 6px; padding: 5px 8px; border-radius: 5px; font-size: 11px; font-weight: 600; background: var(--ok-bg); color: var(--ok-fg); }
.fit-badge.warn { background: var(--warn-bg); color: var(--warn-fg); }
.status { margin-top: 8px; padding: 8px 10px; border-radius: 6px; background: var(--ok-bg); color: var(--ok-fg); font-size: 11.5px; display: none; word-break: break-word; }
.bom-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-top: 8px; }
.bom-cell { background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 6px; text-align: center; }
.bom-num { font-size: 14px; font-weight: 700; color: var(--accent); }
.bom-lbl { font-size: 10px; color: var(--muted); }
</style>
</head>
<body>
<div class="hdr">
  <h2><span>🧱 Orca HSW Studio</span><span class="badge">v__PLUGIN_VERSION__</span></h2>
  <div style="display:flex; align-items:center; gap:6px;">
    <span id="printerMeta" style="font-size:10.5px; color:var(--muted);">100% Offline</span><button type="button" id="btnSyncPrinter" class="lang-sel" style="cursor:pointer;" title="Sync active printer & bed size">🔄</button>
    <select id="uiLangSel" class="lang-sel" title="Language / Idioma">
      <option value="pt_BR">🇧🇷 PT</option>
      <option value="en">🇺🇸 EN</option>
      <option value="es">🇪🇸 ES</option>
      <option value="de">🇩🇪 DE</option>
      <option value="fr">🇫🇷 FR</option>
      <option value="it">🇮🇹 IT</option>
      <option value="zh_CN">🇨🇳 中文</option>
      <option value="ja">🇯🇵 日本語</option>
    </select>
  </div>
</div>

<div class="tabs">
  <button type="button" class="tab-btn active" data-tab="panel" id="tPanel">🧱 Painéis</button>
  <button type="button" class="tab-btn" data-tab="connectors" id="tConn">🔗 Conectores</button>
  <button type="button" class="tab-btn" data-tab="accessories" id="tAcc">🪝 Acessórios</button>
  <button type="button" class="tab-btn" data-tab="calibrate" id="tCal">📏 Calibração</button>
</div>

<!-- TAB 1 -->
<div id="tab-panel" class="pane active">
  <div class="box">
    <div class="box-title" id="b1Title">1. Planejador de Parede &amp; Auto-Split pela Mesa</div>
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
      <div><label id="lWallW">Largura Parede (mm)</label><input type="number" id="wallW" value="500" min="60" max="2500"></div>
      <div><label id="lWallH">Altura Parede (mm)</label><input type="number" id="wallH" value="350" min="60" max="2000"></div>
    </div>
    <div class="bom-grid">
      <div class="bom-cell"><div class="bom-num" id="bomTiles">-</div><div class="bom-lbl" id="lbPanels">Painéis</div></div>
      <div class="bom-cell"><div class="bom-num" id="bomC2">-</div><div class="bom-lbl" id="lbC2">Con. 2-Vias</div></div>
      <div class="bom-cell"><div class="bom-num" id="bomC4">-</div><div class="bom-lbl" id="lbC4">Con. 4-Vias</div></div>
      <div class="bom-cell"><div class="bom-num" id="bomGrams">-</div><div class="bom-lbl" id="lbPla">PLA Est.</div></div>
    </div>
    <div style="display:flex; gap:6px; margin-top:8px;">
      <button type="button" class="secondary-btn" id="btnApplyAutoSplit" style="flex:1;">✂️ Carregar Módulo do Auto-Split</button>
      <select id="tileSelect" style="flex:1;"></select>
    </div>
  </div>

  <div class="box">
    <div class="box-title" id="b2Title">2. Grade do Painel &amp; Recorte de Obstáculos (Clique nos hexágonos)</div>
    <div class="grid-2">
      <div><label id="lCols">Colunas (X)</label><input type="number" id="pCols" value="7" min="1" max="24"></div>
      <div><label id="lRows">Linhas (Y)</label><input type="number" id="pRows" value="6" min="1" max="24"></div>
    </div>
    <div id="bedFitBadge" class="fit-badge">✅ Cabe na mesa</div>
    <label class="chk"><input type="checkbox" id="pEconomy"> <span id="lEco">Modo Economy / Lite (parede 1,4mm — economiza ~20% filamento)</span></label>
    <label class="chk"><input type="checkbox" id="pFrame"> <span id="lFrame">Moldura externa retangular fechada</span></label>
    <label class="chk"><input type="checkbox" id="pFrontMark" checked> <span id="lFront">Marcação discreta FRONT ↑ (evita instalar de ponta-cabeça)</span></label>
    <div class="canvas-wrap" style="margin-top:8px;">
      <canvas id="hexCanvas" width="520" height="230"></canvas>
      <div class="hint" id="canvasHint">Clique em qualquer hexágono para abrir recorte de tomada, interruptor ou parede em "L".</div>
    </div>
    <div style="display:flex; gap:6px; margin-top:6px;">
      <button type="button" class="secondary-btn" id="btnClearCutouts">🔄 Restaurar</button>
      <button type="button" class="primary-btn" id="btnGenPanel" style="margin-top:0; flex:1;">➕ Gerar &amp; Exportar Painel (.stl)</button>
    </div>
  </div>
</div>

<!-- TAB 2 -->
<div id="tab-connectors" class="pane">
  <div class="box">
    <div class="box-title" id="bConnTitle">Conectores, Clipes KYZ V2 com Mola &amp; Mini-Módulos 1U/2U</div>
    <div class="grid-2">
      <div>
        <label id="lPartType">Tipo de Peça</label>
        <select id="connType">
          <option value="2way">Conector 2-Vias (Entre Painéis)</option>
          <option value="4way">Conector 4-Vias (Junção)</option>
          <option value="1way">Conector 1-Via (Âncora)</option>
          <option value="screw_m3">Suporte Parede Parafuso M3</option>
          <option value="screw_m4">Suporte Parede Parafuso M4</option>
          <option value="clip_hex">Clipe Mola KYZ V2 (Base Hex)</option>
          <option value="clip_rect">Clipe Mola KYZ V2 (Base Ret.)</option>
          <option value="mini_1u">Mini-Módulo 1U (Furo 13,4mm)</option>
          <option value="mini_2u">Mini-Módulo 2U (Furo 13,4mm)</option>
        </select>
      </div>
      <div>
        <label id="lClr1">Folga de Encaixe (mm)</label>
        <input type="number" id="connClearance" value="0.10" step="0.02" min="-0.15" max="0.35">
      </div>
    </div>
    <button type="button" class="primary-btn" id="btnGenConn">➕ Gerar &amp; Exportar Peça (.stl)</button>
  </div>
</div>

<!-- TAB 3 -->
<div id="tab-accessories" class="pane">
  <div class="box">
    <div class="box-title" id="bAccTitle">Ganchos, Suportes, Prateleira 45°, Gridfinity &amp; IKEA SKÅDIS</div>
    <div class="grid-2">
      <div>
        <label id="lAccType">Acessório / Ponte</label>
        <select id="accType">
          <option value="empty_insert">Insert Vazio (20mm → 13,4mm)</option>
          <option value="hook_single">Gancho Simples (Multi-Hex)</option>
          <option value="hook_double">Gancho Duplo (Multi-Hex)</option>
          <option value="tool_holder">Porta-Ferramentas / Alicates</option>
          <option value="mini_shelf">Mini Prateleira + Etiqueta 45°</option>
          <option value="gridfinity_shelf">Prateleira Gridfinity-on-HSW (42mm)</option>
          <option value="skadis_adapter">Adaptador HSW ↔ IKEA SKÅDIS (40mm)</option>
        </select>
      </div>
      <div>
        <label id="lSpan">Fixação / Span</label>
        <select id="accSpan">
          <option value="1">1 Hex (Padrão)</option>
          <option value="2v">2 Hex Vertical (23,6 mm)</option>
          <option value="2h">2 Hex Horizontal (40,88 mm)</option>
          <option value="3h">3 Hex Horizontal (81,76 mm)</option>
        </select>
      </div>
    </div>
    <div class="grid-3" style="margin-top:8px;">
      <div><label id="lDimA">Comp. / Largura (mm)</label><input type="number" id="accDimA" value="40" min="18" max="240"></div>
      <div><label id="lDimB">Slots / Prof. / GF-X</label><input type="number" id="accDimB" value="2" min="1" max="120"></div>
      <div><label id="lClr2">Folga (mm)</label><input type="number" id="accClearance" value="0.10" step="0.02" min="-0.15" max="0.35"></div>
    </div>
    <label class="chk"><input type="checkbox" id="accLabel45" checked> <span id="lLbl45">Incluir aba de etiqueta a 45° (Mini Prateleira)</span></label>
    <button type="button" class="primary-btn" id="btnGenAcc">➕ Gerar &amp; Exportar Acessório (.stl)</button>
  </div>
</div>

<!-- TAB 4 -->
<div id="tab-calibrate" class="pane">
  <div class="box">
    <div class="box-title" id="bCalTitle">Régua de Calibração de Folga (1 Clique) &amp; Sacador de Inserts</div>
    <p class="hint" id="calDesc" style="margin-top:0;">Imprima a régua de 5 folgas (-0,10 a +0,22 mm) com 10 mm de espaçamento limpo e chanfro anti-elephant's foot antes de imprimir sua parede.</p>
    <div class="grid-2">
      <div><label id="lCalClr">Folga Padrão Salva (mm)</label><input type="number" id="calClearance" value="0.10" step="0.02" min="-0.15" max="0.35"></div>
      <div><label id="lCalChf">Chanfro Anti-Elephant's Foot (mm)</label><input type="number" id="calChamfer" value="0.40" step="0.05" min="0.0" max="1.0"></div>
    </div>
    <div style="display:flex; gap:6px; margin-top:8px;">
      <button type="button" class="secondary-btn" id="btnSaveCal" style="flex:1;">💾 Salvar Calibração</button>
      <button type="button" class="primary-btn" id="btnGenCalStrip" style="margin-top:0; flex:1;">📏 Gerar Régua de Folga (.stl)</button>
    </div>
    <button type="button" class="secondary-btn" id="btnGenPuller" style="width:100%; margin-top:8px;">🔧 Gerar Ferramenta Sacadora de Inserts (.stl)</button>
  </div>
</div>

<div id="statusBox" class="status"></div>

<script>
const INIT_STATE = __INITIAL_STATE_JSON__;
const I18N = {
  pt_BR: {
    tPanel: "🧱 Painéis", tConn: "🔗 Conectores", tAcc: "🪝 Acessórios", tCal: "📏 Calibração",
    b1: "1. Planejador de Parede & Auto-Split pela Mesa", lBed: "Mesa", oBedHost: "Auto (Impressora Ativa)",
    lWallW: "Largura Parede (mm)", lWallH: "Altura Parede (mm)", lbPanels: "Painéis", lbC2: "Con. 2-Vias", lbC4: "Con. 4-Vias", lbPla: "PLA Est.",
    btnSplit: "✂️ Carregar Módulo do Auto-Split", b2: "2. Grade do Painel & Recorte de Obstáculos (Clique nos hexágonos)",
    lCols: "Colunas (X)", lRows: "Linhas (Y)", lEco: "Modo Economy / Lite (parede 1,4mm — economiza ~20% filamento)",
    lFrame: "Moldura externa retangular fechada", lFront: "Marcação discreta FRONT ↑ (evita instalar de ponta-cabeça)",
    hint: "Clique em qualquer hexágono para abrir recorte de tomada, interruptor ou parede em 'L'.",
    btnReset: "🔄 Restaurar", btnGenP: "➕ Gerar & Exportar Painel (.stl)",
    bConn: "Conectores, Clipes KYZ V2 com Mola & Mini-Módulos 1U/2U", lPart: "Tipo de Peça", lClr: "Folga de Encaixe (mm)", btnGenC: "➕ Gerar & Exportar Peça (.stl)",
    bAcc: "Ganchos, Suportes, Prateleira 45°, Gridfinity & IKEA SKÅDIS", lAcc: "Acessório / Ponte", lSpan: "Fixação / Span",
    lDimA: "Comp. / Largura (mm)", lDimB: "Slots / Prof. / GF-X", lLbl45: "Incluir aba de etiqueta a 45° (Mini Prateleira)", btnGenA: "➕ Gerar & Exportar Acessório (.stl)",
    bCal: "Régua de Calibração de Folga (1 Clique) & Sacador de Inserts",
    calDesc: "Imprima a régua de 5 folgas (-0,10 a +0,22 mm) com 10 mm de espaçamento limpo e chanfro anti-elephant's foot antes de imprimir sua parede.",
    lCalClr: "Folga Padrão Salva (mm)", lCalChf: "Chanfro Anti-Elephant's Foot (mm)", btnSave: "💾 Salvar Calibração",
    btnStrip: "📏 Gerar Régua de Folga (.stl)", btnPuller: "🔧 Gerar Ferramenta Sacadora (.stl)",
    fitOk: "✅ Cabe na mesa ativa", fitWarn: "⚠️ Excede a mesa ativa — use o Auto-Split acima!",
    saved: "💾 Calibração salva!", loadedPlate: "Adicionado direto na mesa do OrcaSlicer!", savedAt: "Salvo em:"
  },
  en: {
    tPanel: "🧱 Panels", tConn: "🔗 Connectors", tAcc: "🪝 Accessories", tCal: "📏 Calibration",
    b1: "1. Wall Planner & Printer-Bed Auto-Split", lBed: "Build Plate", oBedHost: "Auto (Active Printer)",
    lWallW: "Wall Width (mm)", lWallH: "Wall Height (mm)", lbPanels: "Panels", lbC2: "2-Way Conns", lbC4: "4-Way Conns", lbPla: "Est. PLA",
    btnSplit: "✂️ Load Auto-Split Tile", b2: "2. Panel Grid & Obstacle Cutouts (Click hexes)",
    lCols: "Columns (X)", lRows: "Rows (Y)", lEco: "Economy / Lite mode (1.4mm wall — saves ~20% filament)",
    lFrame: "Closed outer rectangular frame border", lFront: "Subtle FRONT ↑ orientation mark (prevents upside-down install)",
    hint: "Click any hexagon to cut out space for wall outlets, switches, or L-shaped walls.",
    btnReset: "🔄 Restore", btnGenP: "➕ Generate & Export Panel (.stl)",
    bConn: "Connectors, KYZ V2 Spring Clips & 1U/2U Mini-Modules", lPart: "Part Type", lClr: "Fit Clearance (mm)", btnGenC: "➕ Generate & Export Part (.stl)",
    bAcc: "Hooks, Holders, 45° Shelf, Gridfinity & IKEA SKÅDIS", lAcc: "Accessory / Bridge", lSpan: "Mount Span",
    lDimA: "Length / Width (mm)", lDimB: "Slots / Depth / GF-X", lLbl45: "Include 45° angled label strip (Mini Shelf)", btnGenA: "➕ Generate & Export Accessory (.stl)",
    bCal: "1-Click Tolerance Calibration Strip & Insert Puller",
    calDesc: "Print the 5-slot test strip (-0.10 to +0.22 mm) with a clean 10mm gap and anti-elephant's-foot chamfer before printing your full wall.",
    lCalClr: "Saved Clearance (mm)", lCalChf: "Anti-Elephant's-Foot Chamfer (mm)", btnSave: "💾 Save Calibration",
    btnStrip: "📏 Generate Calibration Strip (.stl)", btnPuller: "🔧 Generate Insert Puller Tool (.stl)",
    fitOk: "✅ Fits active build plate", fitWarn: "⚠️ Exceeds active build plate — use Auto-Split above!",
    saved: "💾 Calibration saved!", loadedPlate: "Added directly to OrcaSlicer plate!", savedAt: "Saved at:"
  },
  es: {
    tPanel: "🧱 Paneles", tConn: "🔗 Conectores", tAcc: "🪝 Accesorios", tCal: "📏 Calibración",
    b1: "1. Planificador de Pared y Auto-Split por Cama", lBed: "Cama", oBedHost: "Auto (Impresora Activa)",
    lWallW: "Ancho Pared (mm)", lWallH: "Alto Pared (mm)", lbPanels: "Paneles", lbC2: "Con. 2-Vías", lbC4: "Con. 4-Vías", lbPla: "PLA Est.",
    btnSplit: "✂️ Cargar Módulo Auto-Split", b2: "2. Cuadrícula y Recorte de Obstáculos (Clic en hexágonos)",
    lCols: "Columnas (X)", lRows: "Filas (Y)", lEco: "Modo Economy / Lite (pared 1,4mm — ahorra ~20% filamento)",
    lFrame: "Marco rectangular cerrado", lFront: "Marca FRONT ↑ (evita instalación invertida)",
    hint: "Haz clic en cualquier hexágono para recortar enchufes, interruptores o paredes en L.",
    btnReset: "🔄 Restaurar", btnGenP: "➕ Generar y Exportar Panel (.stl)",
    bConn: "Conectores, Clips KYZ V2 y Mini-Módulos 1U/2U", lPart: "Tipo de Pieza", lClr: "Holgura (mm)", btnGenC: "➕ Generar Pieza (.stl)",
    bAcc: "Ganchos, Soportes, Estante 45°, Gridfinity y SKÅDIS", lAcc: "Accesorio / Puente", lSpan: "Fijación",
    lDimA: "Largo / Ancho (mm)", lDimB: "Ranuras / Prof. / GF-X", lLbl45: "Incluir etiqueta a 45°", btnGenA: "➕ Generar Accesorio (.stl)",
    bCal: "Regla de Calibración (1 Clic) y Extractor de Inserts",
    calDesc: "Imprime la regla de 5 holguras (-0,10 a +0,22 mm) antes de imprimir tu pared completa.",
    lCalClr: "Holgura Guardada (mm)", lCalChf: "Chaflán Anti-Pata de Elefante (mm)", btnSave: "💾 Guardar",
    btnStrip: "📏 Generar Regla (.stl)", btnPuller: "🔧 Generar Extractor (.stl)",
    fitOk: "✅ Cabe en la cama activa", fitWarn: "⚠️ Excede la cama activa — ¡usa Auto-Split arriba!",
    saved: "💾 ¡Calibración guardada!", loadedPlate: "¡Añadido a la placa de OrcaSlicer!", savedAt: "Guardado en:"
  },
  de: {
    tPanel: "🧱 Paneele", tConn: "🔗 Verbinder", tAcc: "🪝 Zubehör", tCal: "📏 Kalibrierung",
    b1: "1. Wandplaner & Druckbett Auto-Split", lBed: "Druckbett", oBedHost: "Auto (Aktiver Drucker)",
    lWallW: "Wandbreite (mm)", lWallH: "Wandhöhe (mm)", lbPanels: "Paneele", lbC2: "2-Fach", lbC4: "4-Fach", lbPla: "PLA ca.",
    btnSplit: "✂️ Auto-Split-Modul laden", b2: "2. Gitter & Ausschnitte (Hexagone anklicken)",
    lCols: "Spalten (X)", lRows: "Reihen (Y)", lEco: "Economy / Lite Modus (~20% weniger Filament)",
    lFrame: "Geschlossener Außenrahmen", lFront: "FRONT ↑ Markierung",
    hint: "Klicke auf Hexagone, um Steckdosen oder L-Formen auszusparen.",
    btnReset: "🔄 Zurücksetzen", btnGenP: "➕ Paneel erzeugen (.stl)",
    bConn: "Verbinder, KYZ V2 Federclips & 1U/2U Mini-Module", lPart: "Teiletyp", lClr: "Passspiel (mm)", btnGenC: "➕ Teil erzeugen (.stl)",
    bAcc: "Haken, Halter, 45° Regal, Gridfinity & SKÅDIS", lAcc: "Zubehör / Brücke", lSpan: "Raster",
    lDimA: "Länge / Breite (mm)", lDimB: "Slots / Tiefe / GF-X", lLbl45: "45°-Etikettenkante", btnGenA: "➕ Zubehör erzeugen (.stl)",
    bCal: "Toleranz-Kalibrierstreifen & Auszieher",
    calDesc: "Drucke zuerst den 5-stufigen Teststreifen (-0,10 bis +0,22 mm).",
    lCalClr: "Standard-Spiel (mm)", lCalChf: "Elefantenfuß-Fase (mm)", btnSave: "💾 Speichern",
    btnStrip: "📏 Teststreifen (.stl)", btnPuller: "🔧 Auszieher (.stl)",
    fitOk: "✅ Passt aufs Druckbett", fitWarn: "⚠️ Zu groß fürs Druckbett — Auto-Split nutzen!",
    saved: "💾 Gespeichert!", loadedPlate: "Direkt auf OrcaSlicer-Platte geladen!", savedAt: "Gespeichert:"
  },
  fr: {
    tPanel: "🧱 Panneaux", tConn: "🔗 Connecteurs", tAcc: "🪝 Accessoires", tCal: "📏 Calibration",
    b1: "1. Planificateur de Mur & Auto-Split", lBed: "Plateau", oBedHost: "Auto (Imprimante Active)",
    lWallW: "Largeur Mur (mm)", lWallH: "Hauteur Mur (mm)", lbPanels: "Panneaux", lbC2: "Con. 2-Voies", lbC4: "Con. 4-Voies", lbPla: "PLA Est.",
    btnSplit: "✂️ Charger Module Auto-Split", b2: "2. Grille & Découpes (Cliquer sur les hexagones)",
    lCols: "Colonnes (X)", lRows: "Lignes (Y)", lEco: "Mode Economy / Lite (~20% moins de filament)",
    lFrame: "Cadre extérieur fermé", lFront: "Marque FRONT ↑",
    hint: "Cliquez sur un hexagone pour découper prises ou formes en L.",
    btnReset: "🔄 Réinitialiser", btnGenP: "➕ Générer Panneau (.stl)",
    bConn: "Connecteurs, Clips KYZ V2 & Mini-Modules 1U/2U", lPart: "Type de Pièce", lClr: "Jeu (mm)", btnGenC: "➕ Générer Pièce (.stl)",
    bAcc: "Crochets, Supports, Étagère 45°, Gridfinity & SKÅDIS", lAcc: "Accessoire / Pont", lSpan: "Portée",
    lDimA: "Long. / Larg. (mm)", lDimB: "Fentes / Prof. / GF-X", lLbl45: "Bande d'étiquette 45°", btnGenA: "➕ Générer Accessoire (.stl)",
    bCal: "Règle de Tolérance (1 Clic) & Extracteur",
    calDesc: "Imprimez la règle 5 jeux (-0,10 à +0,22 mm) avant votre mur complet.",
    lCalClr: "Jeu Sauvegardé (mm)", lCalChf: "Chanfrein anti-pied (mm)", btnSave: "💾 Enregistrer",
    btnStrip: "📏 Générer Règle (.stl)", btnPuller: "🔧 Générer Extracteur (.stl)",
    fitOk: "✅ Tient sur le plateau", fitWarn: "⚠️ Dépasse le plateau — utilisez Auto-Split !",
    saved: "💾 Enregistré !", loadedPlate: "Ajouté sur le plateau OrcaSlicer !", savedAt: "Enregistré :"
  },
  it: {
    tPanel: "🧱 Pannelli", tConn: "🔗 Connettori", tAcc: "🪝 Accessori", tCal: "📏 Calibrazione",
    b1: "1. Pianificatore Parete & Auto-Split", lBed: "Piatto", oBedHost: "Auto (Stampante Attiva)",
    lWallW: "Larghezza (mm)", lWallH: "Altezza (mm)", lbPanels: "Pannelli", lbC2: "Con. 2-Vie", lbC4: "Con. 4-Vie", lbPla: "PLA St.",
    btnSplit: "✂️ Carica Modulo Auto-Split", b2: "2. Griglia & Ritagli (Clicca sugli esagoni)",
    lCols: "Colonne (X)", lRows: "Righe (Y)", lEco: "Modalità Economy / Lite (~20% meno filamento)",
    lFrame: "Cornice esterna chiusa", lFront: "Segno FRONT ↑",
    hint: "Clicca un esagono per ritagliare prese o pareti a L.",
    btnReset: "🔄 Ripristina", btnGenP: "➕ Genera Pannello (.stl)",
    bConn: "Connettori, Clip KYZ V2 & Mini-Moduli 1U/2U", lPart: "Tipo Pezzo", lClr: "Tolleranza (mm)", btnGenC: "➕ Genera Pezzo (.stl)",
    bAcc: "Ganci, Supporti, Mensola 45°, Gridfinity & SKÅDIS", lAcc: "Accessorio / Ponte", lSpan: "Passo",
    lDimA: "Lungh. / Largh. (mm)", lDimB: "Slot / Prof. / GF-X", lLbl45: "Etichetta a 45°", btnGenA: "➕ Genera Accessorio (.stl)",
    bCal: "Striscia Calibrazione & Estrattore",
    calDesc: "Stampa la striscia 5 tolleranze (-0,10 a +0,22 mm) prima della parete.",
    lCalClr: "Tolleranza Salvata (mm)", lCalChf: "Smusso anti-zampa (mm)", btnSave: "💾 Salva",
    btnStrip: "📏 Genera Striscia (.stl)", btnPuller: "🔧 Genera Estrattore (.stl)",
    fitOk: "✅ Entra nel piatto attivo", fitWarn: "⚠️ Supera il piatto — usa Auto-Split!",
    saved: "💾 Salvato!", loadedPlate: "Aggiunto al piatto di OrcaSlicer!", savedAt: "Salvato in:"
  },
  zh_CN: {
    tPanel: "🧱 面板", tConn: "🔗 连接件", tAcc: "🪝 配件", tCal: "📏 校准",
    b1: "1. 墙面规划与打印平台自动分块", lBed: "打印平台", oBedHost: "自动（当前打印机）",
    lWallW: "墙面宽度 (mm)", lWallH: "墙面高度 (mm)", lbPanels: "面板数", lbC2: "二通连接", lbC4: "四通连接", lbPla: "预估PLA",
    btnSplit: "✂️ 加载自动分块尺寸", b2: "2. 网格与障碍避让（点击六边形开关）",
    lCols: "列数 (X)", lRows: "行数 (Y)", lEco: "节能轻量模式（省约20%耗材）",
    lFrame: "封闭矩形外框", lFront: "正面 ↑ 方向标记",
    hint: "点击任意六边形可避让插座、开关或制作L型墙。",
    btnReset: "🔄 恢复全部", btnGenP: "➕ 生成并导出面板 (.stl)",
    bConn: "连接件、KYZ V2 弹簧卡扣与 1U/2U 迷你模块", lPart: "零件类型", lClr: "配合间隙 (mm)", btnGenC: "➕ 生成零件 (.stl)",
    bAcc: "挂钩、工具架、45°层板、Gridfinity 与宜家 SKÅDIS", lAcc: "配件 / 桥接", lSpan: "跨度",
    lDimA: "长度 / 宽度 (mm)", lDimB: "槽数 / 深度 / GF-X", lLbl45: "包含45°标签边", btnGenA: "➕ 生成配件 (.stl)",
    bCal: "一键公差校准尺与拔出工具",
    calDesc: "打印整墙前请先打印5档公差测试尺（-0.10 至 +0.22 mm）。",
    lCalClr: "默认间隙 (mm)", lCalChf: "防象脚倒角 (mm)", btnSave: "💾 保存校准",
    btnStrip: "📏 生成校准尺 (.stl)", btnPuller: "🔧 生成拔出工具 (.stl)",
    fitOk: "✅ 适合当前平台", fitWarn: "⚠️ 超出当前平台 — 请使用上方自动分块！",
    saved: "💾 校准已保存！", loadedPlate: "已直接添加到 OrcaSlicer 平台！", savedAt: "保存路径："
  },
  ja: {
    tPanel: "🧱 パネル", tConn: "🔗 コネクタ", tAcc: "🪝 アクセサリ", tCal: "📏 校正",
    b1: "1. ウォール設計＆ベッド自動分割", lBed: "ビルドプレート", oBedHost: "自動（使用中プリンタ）",
    lWallW: "壁の幅 (mm)", lWallH: "壁の高さ (mm)", lbPanels: "パネル", lbC2: "2方向", lbC4: "4方向", lbPla: "推定PLA",
    btnSplit: "✂️ 分割サイズを読込", b2: "2. グリッド＆切り抜き（六角形をクリック）",
    lCols: "列数 (X)", lRows: "行数 (Y)", lEco: "エコノミーモード（材料約20%節約）",
    lFrame: "外周フレームを閉じる", lFront: "FRONT ↑ 向きマーク",
    hint: "六角形をクリックするとコンセント避けやL字形状にできます。",
    btnReset: "🔄 リセット", btnGenP: "➕ パネル生成 (.stl)",
    bConn: "コネクタ、KYZ V2 クリップ、1U/2U ミニモジュール", lPart: "パーツ種類", lClr: "クリアランス (mm)", btnGenC: "➕ パーツ生成 (.stl)",
    bAcc: "フック、ホルダー、45°棚、Gridfinity＆SKÅDIS", lAcc: "アクセサリ", lSpan: "スパン",
    lDimA: "長さ / 幅 (mm)", lDimB: "スロット / 奥行 / GF-X", lLbl45: "45°ラベルエッジ付き", btnGenA: "➕ アクセサリ生成 (.stl)",
    bCal: "ワンクリック公差テスト＆引き抜き工具",
    calDesc: "本印刷前に5段階の公差テスト（-0.10〜+0.22 mm）を印刷してください。",
    lCalClr: "保存クリアランス (mm)", lCalChf: "象足防止面取り (mm)", btnSave: "💾 保存",
    btnStrip: "📏 テスト生成 (.stl)", btnPuller: "🔧 引き抜き工具 (.stl)",
    fitOk: "✅ ビルドプレートに収まります", fitWarn: "⚠️ プレートを超過 — 上の自動分割を使用！",
    saved: "💾 保存しました！", loadedPlate: "OrcaSlicerプレートに直接追加しました！", savedAt: "保存先:"
  }
};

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
let hostBed = { w: INIT_STATE.bed_w_mm || 256, h: INIT_STATE.bed_h_mm || 256 };
let excludedSet = new Set();
let drawnHexes = [];
let lastAutoPlan = null;

function applyLang(langCode) {
  curLang = I18N[langCode] ? langCode : "en";
  document.getElementById("uiLangSel").value = curLang;
  const d = I18N[curLang];
  const map = {
    tPanel: d.tPanel, tConn: d.tConn, tAcc: d.tAcc, tCal: d.tCal,
    b1Title: d.b1, lBed: d.lBed, oBedHost: d.oBedHost, lWallW: d.lWallW, lWallH: d.lWallH,
    lbPanels: d.lbPanels, lbC2: d.lbC2, lbC4: d.lbC4, lbPla: d.lbPla,
    btnApplyAutoSplit: d.btnSplit, b2Title: d.b2, lCols: d.lCols, lRows: d.lRows,
    lEco: d.lEco, lFrame: d.lFrame, lFront: d.lFront, canvasHint: d.hint,
    btnClearCutouts: d.btnReset, btnGenPanel: d.btnGenP,
    bConnTitle: d.bConn, lPartType: d.lPart, lClr1: d.lClr, btnGenConn: d.btnGenC,
    bAccTitle: d.bAcc, lAccType: d.lAcc, lSpan: d.lSpan, lDimA: d.lDimA, lDimB: d.lDimB,
    lClr2: d.lClr, lLbl45: d.lLbl45, btnGenAcc: d.btnGenA,
    bCalTitle: d.bCal, calDesc: d.calDesc, lCalClr: d.lCalClr, lCalChf: d.lCalChf,
    btnSaveCal: d.btnSave, btnGenCalStrip: d.btnStrip, btnGenPuller: d.btnPuller
  };
  Object.keys(map).forEach(id => { const el = document.getElementById(id); if (el) el.textContent = map[id]; });
  updateBedFitBadge();
}

function _parseColorLum(val) {
  if (!val) return null;
  val = String(val).trim();
  if (val.startsWith("#")) {
    let h = val.slice(1);
    if (h.length === 3) h = h[0]+h[0]+h[1]+h[1]+h[2]+h[2];
    if (h.length >= 6) {
      const r = parseInt(h.slice(0,2),16), g = parseInt(h.slice(2,4),16), b = parseInt(h.slice(4,6),16);
      if (!isNaN(r) && !isNaN(g) && !isNaN(b)) return (0.299*r + 0.587*g + 0.114*b) / 255;
    }
  }
  const m = val.match(/\d+/g);
  if (m && m.length >= 3) return (0.299*Number(m[0]) + 0.587*Number(m[1]) + 0.114*Number(m[2])) / 255;
  return null;
}
function detectTheme() {
  try {
    const rootStyle = getComputedStyle(document.documentElement);
    const orcaBg = rootStyle.getPropertyValue("--orca-bg");
    let lum = _parseColorLum(orcaBg);
    if (lum === null) lum = _parseColorLum(getComputedStyle(document.body).backgroundColor);
    const isDark = (lum !== null) ? (lum < 0.48) : (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches);
    document.body.classList.toggle("dark", isDark);
  } catch (e) {}
}
detectTheme();
try {
  new MutationObserver(detectTheme).observe(document.documentElement, { attributes: true, attributeFilter: ["style", "class"] });
  if (window.matchMedia) window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", detectTheme);
} catch (e) {}

if (INIT_STATE.printer_name) {
  document.getElementById("printerMeta").textContent = INIT_STATE.printer_name + " (" + hostBed.w + "×" + hostBed.h + "mm)";
}
if (INIT_STATE.clearance_mm !== undefined) {
  const c = Number(INIT_STATE.clearance_mm).toFixed(2);
  document.getElementById("connClearance").value = c;
  document.getElementById("accClearance").value = c;
  document.getElementById("calClearance").value = c;
}
if (INIT_STATE.anti_elephant_chamfer !== undefined) {
  document.getElementById("calChamfer").value = Number(INIT_STATE.anti_elephant_chamfer).toFixed(2);
}
if (INIT_STATE.economy_mode) document.getElementById("pEconomy").checked = true;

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
  if (window.orca && typeof window.orca.postMessage === "function") {
    window.orca.postMessage(payload);
  }
}

function getSelectedBed() {
  const v = document.getElementById("bedPreset").value;
  if (v === "host") return hostBed;
  const parts = v.split("x");
  return { w: Number(parts[0]) || 256, h: Number(parts[1]) || 256 };
}

function updateBedFitBadge() {
  const cols = Math.max(1, Math.min(24, Number(document.getElementById("pCols").value) || 7));
  const rows = Math.max(1, Math.min(24, Number(document.getElementById("pRows").value) || 6));
  const eco = document.getElementById("pEconomy").checked;
  const outerR = (20.0 + 2.0 * (eco ? 1.4 : 1.8)) / Math.sqrt(3);
  const w = ((cols - 1) * 20.4382 + 2 * outerR).toFixed(1);
  const h = (rows * 23.6 + (cols > 1 ? 11.8 : 0)).toFixed(1);
  const bed = getSelectedBed();
  const fits = Number(w) <= (bed.w - 4) && Number(h) <= (bed.h - 4);
  const badge = document.getElementById("bedFitBadge");
  const d = I18N[curLang] || I18N.en;
  badge.className = fits ? "fit-badge" : "fit-badge warn";
  badge.textContent = (fits ? d.fitOk : d.fitWarn) + " (" + w + " × " + h + " mm / " + bed.w + "×" + bed.h + " mm)";
}

function recalcAutoSplit() {
  const bed = getSelectedBed();
  const w = Number(document.getElementById("wallW").value) || 500;
  const h = Number(document.getElementById("wallH").value) || 350;
  const eco = document.getElementById("pEconomy").checked;
  updateBedFitBadge();
  postHost({ type: "plan_wall", wall_w_mm: w, wall_h_mm: h, bed_w_mm: bed.w, bed_h_mm: bed.h, economy_mode: eco });
}

function drawHexPreview() {
  const cv = document.getElementById("hexCanvas");
  const ctx = cv.getContext("2d");
  const cols = Math.max(1, Math.min(24, Number(document.getElementById("pCols").value) || 7));
  const rows = Math.max(1, Math.min(24, Number(document.getElementById("pRows").value) || 6));
  const pitchY = 23.6;
  const pitchX = pitchY * Math.sqrt(3) / 2;
  const rOut = 13.6;

  ctx.clearRect(0, 0, cv.width, cv.height);
  const totalW = (cols - 1) * pitchX + 2 * rOut + 12;
  const totalH = rows * pitchY + pitchY * 0.5 + 12;
  const scale = Math.min((cv.width - 20) / totalW, (cv.height - 20) / totalH);
  const offX = (cv.width - totalW * scale) * 0.5 + (rOut + 6) * scale;
  const offY = (cv.height - totalH * scale) * 0.5 + (pitchY * 0.6 + 6) * scale;

  drawnHexes = [];
  for (let c = 0; c < cols; c++) {
    for (let r = 0; r < rows; r++) {
      const cx = offX + c * pitchX * scale;
      const cy = offY + (r * pitchY + (c % 2 === 1 ? pitchY * 0.5 : 0)) * scale;
      const key = c + "," + r;
      const isExcl = excludedSet.has(key);
      drawnHexes.push({ c, r, cx, cy, rad: rOut * scale, key });

      ctx.beginPath();
      for (let i = 0; i < 6; i++) {
        const ang = (i * 60) * Math.PI / 180;
        const px = cx + rOut * scale * Math.cos(ang);
        const py = cy + rOut * scale * Math.sin(ang);
        if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }
      ctx.closePath();
      if (isExcl) {
        ctx.fillStyle = "rgba(148,163,184,0.18)";
        ctx.strokeStyle = "#94a3b8";
        ctx.setLineDash([3, 3]);
        ctx.fill(); ctx.stroke();
        ctx.setLineDash([]);
      } else {
        ctx.fillStyle = "rgba(217,119,6,0.16)";
        ctx.strokeStyle = "#d97706";
        ctx.lineWidth = Math.max(1.2, 2.0 * scale / 2);
        ctx.fill(); ctx.stroke();
      }
    }
  }
}

document.getElementById("hexCanvas").addEventListener("click", ev => {
  const rect = ev.target.getBoundingClientRect();
  const mx = (ev.clientX - rect.left) * (ev.target.width / rect.width);
  const my = (ev.clientY - rect.top) * (ev.target.height / rect.height);
  let best = null, bestD = 1e9;
  for (const h of drawnHexes) {
    const d = Math.hypot(mx - h.cx, my - h.cy);
    if (d < h.rad * 0.92 && d < bestD) { best = h; bestD = d; }
  }
  if (best) {
    if (excludedSet.has(best.key)) excludedSet.delete(best.key); else excludedSet.add(best.key);
    drawHexPreview();
  }
});

["pCols", "pRows"].forEach(id => document.getElementById(id).addEventListener("input", () => { excludedSet.clear(); drawHexPreview(); updateBedFitBadge(); }));
["bedPreset", "wallW", "wallH", "pEconomy"].forEach(id => document.getElementById(id).addEventListener("change", recalcAutoSplit));
document.getElementById("btnClearCutouts").addEventListener("click", () => { excludedSet.clear(); drawHexPreview(); });

document.getElementById("btnApplyAutoSplit").addEventListener("click", () => {
  if (!lastAutoPlan || !lastAutoPlan.tiles || !lastAutoPlan.tiles.length) return;
  const idx = Number(document.getElementById("tileSelect").value) || 0;
  const t = lastAutoPlan.tiles[idx] || lastAutoPlan.tiles[0];
  document.getElementById("pCols").value = t.cols;
  document.getElementById("pRows").value = t.rows;
  excludedSet.clear();
  drawHexPreview();
  updateBedFitBadge();
  showStatus("✂️ " + t.tile_id + " (" + t.cols + "×" + t.rows + " · " + t.width_mm + "×" + t.height_mm + " mm)");
});

document.getElementById("btnGenPanel").addEventListener("click", () => {
  const excl = Array.from(excludedSet).map(s => s.split(",").map(Number));
  postHost({
    type: "generate_stl", part: "panel",
    cols: Number(document.getElementById("pCols").value) || 7,
    rows: Number(document.getElementById("pRows").value) || 6,
    economy_mode: document.getElementById("pEconomy").checked,
    frame_border: document.getElementById("pFrame").checked,
    front_marker: document.getElementById("pFrontMark").checked,
    excluded_cells: excl,
  });
});
document.getElementById("btnGenConn").addEventListener("click", () => {
  postHost({
    type: "generate_stl", part: "connector",
    kind: document.getElementById("connType").value,
    clearance_mm: Number(document.getElementById("connClearance").value) || 0.10,
    anti_elephant_chamfer: Number(document.getElementById("calChamfer").value) || 0.40,
  });
});
document.getElementById("btnGenAcc").addEventListener("click", () => {
  postHost({
    type: "generate_stl", part: "accessory",
    kind: document.getElementById("accType").value,
    mount_span: document.getElementById("accSpan").value,
    dim_a: Number(document.getElementById("accDimA").value) || 40,
    dim_b: Number(document.getElementById("accDimB").value) || 2,
    label_lip_45: document.getElementById("accLabel45").checked,
    clearance_mm: Number(document.getElementById("accClearance").value) || 0.10,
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

function triggerStlDownload(filename, b64) {
  try {
    const bin = atob(b64);
    const arr = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
    const blob = new Blob([arr], { type: "application/octet-stream" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = filename;
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  } catch (e) {}
}

if (window.orca && typeof window.orca.onMessage === "function") {
  window.orca.onMessage(msg => {
    if (!msg || typeof msg !== "object") return;
    const d = I18N[curLang] || I18N.en;
    if (msg.type === "host_bed_update") {
      applyHostBedInfo(msg, false);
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
    } else if (msg.type === "stl_ready") {
      const m = msg.metrics || {};
      const info = "✅ " + msg.filename + " (" + m.size_x + "×" + m.size_y + "×" + m.size_z + " mm · " + m.triangles + " tris · ~" + m.est_grams_pla + "g PLA)";
      if (msg.loaded_on_plate) {
        showStatus(info + " — " + d.loadedPlate);
      } else {
        showStatus(info + " — " + d.savedAt + " " + msg.file_path);
        if (msg.stl_b64) triggerStlDownload(msg.filename, msg.stl_b64);
      }
    } else if (msg.type === "config_saved") {
      showStatus(d.saved);
    } else if (msg.type === "error") {
      showStatus("❌ " + msg.message);
    }
  });
}

function applyHostBedInfo(bedInfo, forceRecalc) {
  if (!bedInfo) return;
  const changed = (bedInfo.printer_name !== lastPrinterName) || (Number(bedInfo.bed_w_mm) !== hostBed.w) || (Number(bedInfo.bed_h_mm) !== hostBed.h);
  lastPrinterName = bedInfo.printer_name || lastPrinterName;
  hostBed = { w: Number(bedInfo.bed_w_mm) || 256, h: Number(bedInfo.bed_h_mm) || 256 };
  document.getElementById("printerMeta").textContent = lastPrinterName + " (" + hostBed.w + "×" + hostBed.h + "mm)";
  const optAuto = document.getElementById("oBedHost");
  if (optAuto) {
    const d = I18N[curLang] || I18N.en;
    optAuto.textContent = d.oBedHost + " (" + hostBed.w + "×" + hostBed.h + "mm)";
  }
  detectTheme();
  if ((!INIT_STATE.ui_language || INIT_STATE.ui_language === "auto") && bedInfo.app_lang) {
    const autoL = resolveLang(bedInfo.app_lang);
    if (autoL && autoL !== curLang) applyLang(autoL);
  }
  if (changed || forceRecalc) {
    updateBedFitBadge();
    if (document.getElementById("bedPreset").value === "host") recalcAutoSplit();
  }
}
let lastPrinterName = INIT_STATE.printer_name || "";
function requestPrinterSync() { postHost({ type: "sync_printer" }); }
document.getElementById("btnSyncPrinter").addEventListener("click", () => {
  requestPrinterSync();
  showStatus("🔄 " + (lastPrinterName || "Printer") + " (" + hostBed.w + "×" + hostBed.h + " mm)");
});
window.addEventListener("focus", requestPrinterSync);
document.addEventListener("visibilitychange", () => { if (!document.hidden) requestPrinterSync(); });
setInterval(() => { if (!document.hidden) requestPrinterSync(); }, 2500);

applyLang(curLang);
applyHostBedInfo(INIT_STATE, false);
drawHexPreview();
recalcAutoSplit();
</script>
</body>
</html>
"""


# =============================================================================
# 6. Controller & OrcaSlicer Plugin Registration (Auto-Dock + Visual Config UI)
# =============================================================================
class HSWStudioController:
    _dock_handle: Any = None
    _active_page_cap: Any = None
    _dock_closed_by_user: bool = False
    _shutting_down: bool = False
    _owner_cap: Any = None

    @classmethod
    def push_host_bed_update(cls) -> None:
        bed = detect_host_printer_bed()
        payload = {"type": "host_bed_update", **bed}
        try:
            if cls._dock_handle and hasattr(cls._dock_handle, "post"):
                cls._dock_handle.post(payload)
        except Exception:
            pass
        try:
            if cls._active_page_cap and hasattr(cls._active_page_cap, "post_message"):
                cls._active_page_cap.post_message(payload)
        except Exception:
            pass

    @classmethod
    def render_config_ui(cls, cap: Any = None) -> str:
        cfg = HSWConfigStore.load(cap)
        bed = detect_host_printer_bed()
        cfg["app_lang"] = bed["app_lang"]
        safe_json = json.dumps(cfg, ensure_ascii=False).replace("</", "<\\/")
        return (
            CONFIG_UI_HTML
            .replace("__PLUGIN_VERSION__", PLUGIN_VERSION)
            .replace("__INITIAL_CFG_JSON__", safe_json)
        )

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
            "ui_language": cfg.get("ui_language", "auto"),
            "clearance_mm": cfg.get("clearance_mm", 0.10),
            "anti_elephant_chamfer": cfg.get("anti_elephant_chamfer", 0.40),
            "economy_mode": bool(cfg.get("economy_mode", False)),
        }
        safe_json = json.dumps(init_state, ensure_ascii=False).replace("</", "<\\/")
        return (
            PANEL_HTML_TEMPLATE
            .replace("__PLUGIN_VERSION__", PLUGIN_VERSION)
            .replace("__INITIAL_STATE_JSON__", safe_json)
        )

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
                width=400,
                height=660,
                on_message=_on_msg,
                on_close=_on_close,
                dock="right",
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
                bed = detect_host_printer_bed()
                post_fn({"type": "host_bed_update", **bed})
            elif msg_type == "plan_wall":
                plan = HSWGeometryEngine.plan_wall_auto_split(
                    wall_w_mm=float(data.get("wall_w_mm", 500.0)),
                    wall_h_mm=float(data.get("wall_h_mm", 350.0)),
                    bed_w_mm=float(data.get("bed_w_mm", 256.0)),
                    bed_h_mm=float(data.get("bed_h_mm", 256.0)),
                    economy_mode=bool(data.get("economy_mode", False)),
                )
                post_fn({"type": "wall_plan", "plan": plan})
            elif msg_type == "save_config":
                upd = {}
                for k in ("clearance_mm", "anti_elephant_chamfer", "economy_mode", "ui_language", "ui_access_mode"):
                    if k in data:
                        upd[k] = data[k]
                saved = HSWConfigStore.save(upd, cap=cap)
                post_fn({"type": "config_saved", "clearance_mm": saved["clearance_mm"]})
            elif msg_type == "generate_stl":
                part = str(data.get("part", "panel")).strip()
                clr = float(data.get("clearance_mm", HSWConfigStore._cache.get("clearance_mm", 0.10)))
                chf = float(data.get("anti_elephant_chamfer", HSWConfigStore._cache.get("anti_elephant_chamfer", 0.40)))
                if part == "panel":
                    cols = int(data.get("cols", 7))
                    rows = int(data.get("rows", 6))
                    mb = HSWGeometryEngine.build_panel(
                        cols=cols, rows=rows,
                        economy_mode=bool(data.get("economy_mode", False)),
                        frame_border=bool(data.get("frame_border", False)),
                        front_marker=bool(data.get("front_marker", True)),
                        excluded_cells=data.get("excluded_cells") or [],
                    )
                    fname = f"hsw_panel_{cols}x{rows}.stl"
                elif part == "calibration_strip":
                    mb = HSWGeometryEngine.build_tolerance_calibration_strip(anti_elephant_chamfer=chf)
                    fname = "hsw_tolerance_calibration_strip.stl"
                elif part == "puller_tool":
                    mb = HSWGeometryEngine.build_insert_puller_tool()
                    fname = "hsw_insert_puller_tool.stl"
                elif part == "connector":
                    kind = str(data.get("kind", "2way"))
                    if kind == "clip_hex":
                        mb = HSWGeometryEngine.build_spring_clip_kyz("hex", clr, chf)
                    elif kind == "clip_rect":
                        mb = HSWGeometryEngine.build_spring_clip_kyz("rect", clr, chf)
                    elif kind == "mini_1u":
                        mb = HSWGeometryEngine.build_mini_module(1, True)
                    elif kind == "mini_2u":
                        mb = HSWGeometryEngine.build_mini_module(2, True)
                    else:
                        screw_d = 3.0 if kind == "screw_m3" else 4.0
                        mb = HSWGeometryEngine.build_connector(kind, clr, screw_d, chf)
                    fname = f"hsw_{kind}.stl"
                elif part == "accessory":
                    kind = str(data.get("kind", "hook_single"))
                    span = str(data.get("mount_span", "1"))
                    dim_a = float(data.get("dim_a", 40.0))
                    dim_b = float(data.get("dim_b", 2.0))
                    if kind == "empty_insert":
                        mb = HSWGeometryEngine.build_empty_insert("panel_20mm", clr, chf)
                    elif kind in ("hook_single", "hook_double"):
                        mb = HSWGeometryEngine.build_hook(kind == "hook_double", dim_a, 7.0, span, "panel_20mm", clr, chf)
                    elif kind == "tool_holder":
                        mb = HSWGeometryEngine.build_tool_holder(int(max(1, min(8, dim_b))), max(8.0, min(28.0, dim_a / 3.0)), clr, chf)
                    elif kind == "mini_shelf":
                        mb = HSWGeometryEngine.build_mini_shelf(max(60.0, dim_a), max(40.0, dim_b * 20.0 if dim_b <= 6 else dim_b), bool(data.get("label_lip_45", True)), clr, chf)
                    elif kind == "gridfinity_shelf":
                        mb = HSWGeometryEngine.build_gridfinity_shelf(int(max(1, min(4, dim_b))), 1, clr, chf)
                    elif kind == "skadis_adapter":
                        mb = HSWGeometryEngine.build_skadis_adapter(int(max(1, min(4, dim_b))), clr, chf)
                    else:
                        mb = HSWGeometryEngine.build_empty_insert("panel_20mm", clr, chf)
                    fname = f"hsw_{kind}.stl"
                else:
                    raise ValueError(f"Unknown part type: {part}")

                stl_bytes = mb.to_binary_stl_bytes(f"Orca HSW Studio v{PLUGIN_VERSION} - {fname}")
                metrics = mb.metrics()
                out_dir = HSWConfigStore.get_storage_dir()
                out_path = os.path.join(out_dir, fname)
                with open(out_path, "wb") as f:
                    f.write(stl_bytes)
                loaded, _ = try_load_stl_into_orca_plate(out_path)
                post_fn({
                    "type": "stl_ready",
                    "filename": fname,
                    "file_path": out_path,
                    "loaded_on_plate": loaded,
                    "metrics": metrics,
                    "stl_b64": base64.b64encode(stl_bytes).decode("ascii") if (not loaded and len(stl_bytes) < 6 * 1024 * 1024) else "",
                })
        except Exception as exc:
            post_fn({"type": "error", "message": str(exc)})


_PagesBase = getattr(getattr(orca, "pages", None), "PagesPluginCapabilityBase", object) if orca else object
_ScriptBase = getattr(getattr(orca, "script", None), "ScriptPluginCapabilityBase", object) if orca else object
_PluginBase = getattr(orca, "base", object) if orca else object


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

    def on_lifecycle_event(self, event: Any, ctx: Any = None) -> None:
        HSWStudioController.push_host_bed_update()

    def on_message(self, payload: Any) -> None:
        data = json.loads(payload) if isinstance(payload, str) else (payload or {})
        post_fn = getattr(self, "post_message", lambda _m: None)
        HSWStudioController.handle_message(data, post_fn, cap=self)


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
# 7. Built-in Geometric & Security Self-Test (CLI)
# =============================================================================
def _run_self_test() -> None:
    t0 = time.perf_counter()
    print(f"=== Validation: {PLUGIN_NAME} v{PLUGIN_VERSION} (by {PLUGIN_AUTHOR}) ===")
    plan = HSWGeometryEngine.plan_wall_auto_split(600.0, 400.0, 256.0, 256.0, economy_mode=False)
    assert plan["tile_count"] >= 4 and all(t["fits_bed"] for t in plan["tiles"])
    print(f"1. Auto-Split 600x400mm on 256x256 bed OK: {plan['tiles_x']}x{plan['tiles_y']} tiles (100% fits bed)")

    generators = [
        ("Panel 7x6 Std + Cutout", HSWGeometryEngine.build_panel(7, 6, False, True, True, excluded_cells=[(3, 2), (3, 3)])),
        ("Panel 7x6 Economy", HSWGeometryEngine.build_panel(7, 6, True, False, True)),
        ("Tolerance Calibration Strip", HSWGeometryEngine.build_tolerance_calibration_strip()),
        ("Connector 2-Way", HSWGeometryEngine.build_connector("2way", 0.10)),
        ("Connector 4-Way", HSWGeometryEngine.build_connector("4way", 0.10)),
        ("Screw Mount M4", HSWGeometryEngine.build_connector("screw_m4", 0.10, 4.0)),
        ("KYZ V2 Spring Clip (Hex)", HSWGeometryEngine.build_spring_clip_kyz("hex", 0.10)),
        ("Insert Puller Tool", HSWGeometryEngine.build_insert_puller_tool()),
        ("Mini-Module 2U (13.4mm)", HSWGeometryEngine.build_mini_module(2, True)),
        ("Empty Insert 20->13.4mm", HSWGeometryEngine.build_empty_insert("panel_20mm", 0.10)),
        ("Double Hook 2-Hex (Outward)", HSWGeometryEngine.build_hook(True, 40.0, 7.0, "2h", "panel_20mm", 0.10)),
        ("Tool Holder 4-Slot", HSWGeometryEngine.build_tool_holder(4, 12.0, 0.10)),
        ("Mini Shelf + 45deg Lip", HSWGeometryEngine.build_mini_shelf(100.0, 65.0, True, 0.10)),
        ("Gridfinity-on-HSW 2x1", HSWGeometryEngine.build_gridfinity_shelf(2, 1, 0.10)),
        ("HSW <-> IKEA SKADIS", HSWGeometryEngine.build_skadis_adapter(2, 0.10)),
    ]
    for label, mb in generators:
        stl = mb.to_binary_stl_bytes(label)
        m = mb.metrics()
        assert len(stl) == 84 + 50 * m["triangles"] and m["triangles"] > 0 and m["volume_cm3"] > 0.05
        print(f"   [STL OK] {label:28s} | {m['size_x']:5.1f}x{m['size_y']:5.1f}x{m['size_z']:4.1f} mm | {m['triangles']:4d} tris | ~{m['est_grams_pla']}g")

    rendered = HSWStudioController.render_html()
    cfg_ui = HSWStudioController.render_config_ui()
    assert "__PLUGIN_VERSION__" not in rendered and "__INITIAL_STATE_JSON__" not in rendered
    assert "__PLUGIN_VERSION__" not in cfg_ui and "__INITIAL_CFG_JSON__" not in cfg_ui
    assert _parse_bed_shape_points("0x0,250x0,250x250,0x250") == (250.0, 250.0)
    assert _parse_bed_shape_points(["0x0", "180x0", "180x180", "0x180"]) == (180.0, 180.0)
    assert _parse_bed_shape_points([(0, 0), (350, 0), (350, 350), (0, 350)]) == (350.0, 350.0)
    dt = (time.perf_counter() - t0) * 1000.0
    print(f"Self-test PASSED (15/15 STLs + Visual Config UI + 8-Lang Panel) in {dt:.1f} ms!")


if __name__ == "__main__":
    _run_self_test()
