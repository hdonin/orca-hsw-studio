# Orca HSW Studio — v1.0.0

> **100% Offline · Pure Python + NumPy (No OpenSCAD) · Low Risk · 8 Languages**

Parametric **Honeycomb Storage Wall (HSW)** generator built natively for OrcaSlicer 2.5+. Generate watertight binary STL panels (official RostaP `20.0 mm` / `23.6 mm` pitch), auto-split large walls to fit your active printer's real build plate, punch out space for wall outlets or switches in an interactive 2D preview, and generate calibrated connectors, spring clips, hooks, shelves, Gridfinity-on-HSW shelves, and IKEA SKÅDIS adapters in 1 click.

## ⚡ Quick Activation (3 Steps)

1. Click **Subscribe** on Orca Cloud and **restart OrcaSlicer** (`v2.5.0+`).
2. Open **Menu (☰) → Plugins** and **tick the checkbox** next to **Orca HSW Studio**.
3. The **Orca HSW Studio** side panel opens automatically (or switch to the top **HSW Studio** tab in **Plugins → Configure**).

## 🚀 What's Included in v1.0.0

- **✂️ Wall Planner + Live Printer-Bed Auto-Split:** Automatically reads your currently selected printer and real `printable_area` from OrcaSlicer, splits large walls (e.g., `600 × 400 mm`) into bed-safe tiles, and computes an exact **Connector BOM & PLA weight estimate**.
- **🔌 Interactive Obstacle Cutouts:** Click hexagons in the live 2D preview to cut out wall outlets, light switches, or L-shaped corners.
- **📏 1-Click Tolerance Calibration Strip:** Print a fast 5-slot test strip (`-0.10` to `+0.22 mm`) with clean 10 mm bed separation and built-in **anti-elephant's-foot chamfer**, then save your printer's ideal clearance.
- **🔗 Complete Connectors, Clips & Mini-Modules:** `1-Way`, `2-Way`, `4-Way`, `M3/M4` countersunk wall mounts, **KYZ V2-style one-way spring clips**, **Insert Puller Tool**, and `1U / 2U` direct `13.4 mm` mini-modules.
- **🪝 Hooks, 45° Label Shelves & Ecosystem Bridges:** Empty inserts (`20 mm → 13.4 mm`), outward-oriented single/double multi-hex hooks (`40.88 × 23.6 mm`), multi-slot tool/pliers holder, mini shelf with **45° angled label lip**, **Gridfinity-on-HSW shelves (42 mm grid)**, and **HSW ↔ IKEA SKÅDIS (40 mm)** adapters.
- **Native Light/Dark Theme & 8 Languages:** Syncs live with OrcaSlicer's Light/Dark mode and auto-detects language (EN, PT-BR, ES, DE, FR, IT, ZH-CN, JA) with a visual HTML Configuration screen.
