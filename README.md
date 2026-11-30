# Orca HSW Studio

100% offline parametric **Honeycomb Storage Wall (HSW)** generator for **OrcaSlicer 2.5+** — written in pure Python + NumPy (zero OpenSCAD, zero network calls, **Low risk**).

## Features (v1.0.0)

- **Official RostaP HSW Geometry:** `20.0 mm` inner hex flat-to-flat, `23.6 mm` vertical pitch (`40.88 mm` alternate column pitch), `8.0 mm` depth, plus **Economy/Lite mode** (~20% less filament), closed frame border, and `FRONT ↑` orientation marker.
- **Live Printer-Bed Auto-Split:** Reads your active printer's real `printable_area` directly from OrcaSlicer, splits large walls into printable tiles, and calculates an exact connector BOM and PLA estimate.
- **Interactive 2D Obstacle Cutouts:** Click hexagons in the preview to cut out wall outlets, switches, or L-shaped corners.
- **1-Click Tolerance Calibration Strip:** 5-slot test strip (`-0.10` to `+0.22 mm`) with anti-elephant's-foot chamfer.
- **15 Built-in Watertight STL Generators:** Panels, calibration strip, 1/2/4-way & M3/M4 connectors, KYZ V2 spring clips, insert puller tool, 1U/2U mini-modules, empty inserts, single/double multi-hex hooks, tool holder, 45° label shelf, **Gridfinity-on-HSW** shelf (`42 mm`), and **HSW ↔ IKEA SKÅDIS** adapter (`40 mm`).
- **Native UX:** Auto-open side dock panel + top tab, visual HTML Settings UI, live Light/Dark mode sync, and 8 languages.

## Self-Test

```bash
python3 orca_hsw_studio_any.py
```

## License

MIT License — see [LICENSE](LICENSE). Security details in [SECURITY.md](SECURITY.md).
