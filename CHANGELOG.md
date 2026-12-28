# Changelog — Orca Honeycomb Storage Wall (HSW) Studio

## [2.4.0] - 2026-12-28

- **Mechanical Hardening Pass (v2.4.0 R2):**
  - **HSW Economy Mode Connectivity:** Preserved full cell wall overlap (`23.72 mm` outer flat on `23.6 mm` pitch) so Economy Mode prints as one solid piece while saving filament via `6.4 mm` depth.
  - **Gravity-Locked Dovetail + Shelf Anti-Tip Bar:** Added a closed `2.6 mm` bottom stop wall in dovetail wall plugs (`4.2 mm` engagement) so accessories drop in from the top and lock under gravity, plus a lower rear stabilizer bar on Mini Shelf and Gridfinity Shelf.
  - **True Gridfinity 42 mm Sockets:** Replaced blocking grid bars with 45°-chamfered `41.75 mm` rounded sockets (`+0.24 mm` radial clearance for `41.5 mm` R3.75 bins).
  - **4-System Mesh Converter & Compliant Spring Clips:** Added native Multiboard and IKEA SKÅDIS branches to `convert_mesh_to_wall_accessory` and true `2.8 mm` cantilever spring arms (`0.20 mm` barb, reducing PLA creep).
  - **SKÅDIS Adapter & Auto-Split Accuracy:** Rebuilt HSW ↔ SKÅDIS adapter with true `5.2 × 15.5 mm` front SKÅDIS slots (`40 mm` pitch) + rear HSW dovetail, and updated SKÅDIS auto-split to account for `+20 mm` stagger + `8 mm` frame.
  - **Multi-System Mesh Hygiene:** Added `+0.12 mm` solid cell overlap across HSW, openGrid, Multiboard, and SKÅDIS; enlarged Multiboard corner webs (`12.2 mm`); rounded openGrid square corners (`R=1.8 mm`) and circular screw countersinks; flush `7.8 mm` HSW connector plugs; 45° prism label lip; front-face orientation marker; and aligned calibration strip clearances (`-0.10` to `+0.22 mm`).

### Fixed & Rebuilt (Complete Mechanical Geometry Overhaul)
- **Official RostaP Pointy-Top HSW Panels:** Rebuilt `build_panel()` and the 2D interactive preview in true **pointy-top** hex orientation (`23.6 mm` horizontal pitch, `40.88 mm` 2-row vertical pitch) with a smooth 45-degree beveled snap-in retention lip (`20.30 -> 19.75 -> 20.00 mm`) compatible with standard RostaP inserts.
- **Functional Hollow HSW Connectors & Pass-Through Screw Mounts:** Replaced solid-block connectors with true **hollow `13.4 mm` bore pointy-top hex sleeves** joined by narrow bridge straps (keeping wall cells usable for hooks/inserts). Fixed `screw_m3` and `screw_m4` connectors with full **pass-through countersunk screw bores** from front to back.
- **Support-Free Wall Accessories with Correct Mounting Axis:** Rebuilt `Mini Shelf`, `Gridfinity Shelf`, `Tool Holder`, `Magnetic Bit Holder`, `Cable Organizer`, `J-Hook`, and `HSW <-> SKADIS Adapter` so plugs mount **perpendicular to the back wall** using vertical 0-degree-overhang rear dovetail rails paired with matching hollow wall plugs printed flat on `Z=0` (zero floating flanges, zero supports).
- **Functional Face-Down Multicolor Wall Labels:** Fixed the zero-height rear plug bug across all 4 wall systems. Labels now print **face-down** (`0.6 mm` flush bed-side mirrored text/icon) with real hollow wall plugs rising straight up on the back (`Z=2.0..10.0 mm`, zero supports).
- **Compliant KYZ Spring Clip:** Removed the rigid center crossbar and rebuilt the dual-arm cantilever spring clip with an open `5.2 mm` flex gap and ramped retention barbs.
- **openGrid, Multiboard & IKEA SKADIS Upgrades:** Replaced blocking inner cliffs with smooth beveled snap ridges and hollow through-bore connectors on openGrid/Multiboard; added `6.0 mm` corner peg holes to Multiboard panels; rebuilt IKEA SKADIS panels with true **rounded `5 x 15 mm` oblong slots** and flat-on-side support-free dual-hook clips.

## [2.3.1] - 2026-12-26
### Fixed & Improved
- **Optional Custom Export Folder:** Added the same **Export Destination** setting from Orca Gridfinity Studio (available in both Plugin Settings and the Calibration tab) — defaults to **Instant Download** with zero pop-ups, or saves `.3MF`/`.STL` exports directly into a user-specified folder with automatic fallback.
- **Complete Multi-Language UI Localization:** Expanded the main studio interface and all dropdown options from 2 languages (`EN`, `PT-BR`) to 8 languages (`EN`, `PT-BR`, `ES`, `DE`, `FR`, `IT`, `ZH-CN`, `JA`) with automatic OrcaSlicer language detection.
- **Windows 11 / OrcaSlicer 2.5.4 Activation Reliability:** Replaced the legacy `rectpack` sdist-only dependency with a built-in pure-Python **MaxRects-BSSF** 2D plate nesting engine. The plugin now depends solely on `numpy` with prebuilt wheels on all platforms.

## [2.3.0] - 2026-12-22
### Added
- **Adaptive Auto Light & Dark Theme** matching OrcaSlicer automatically, plus a manual theme switcher.
- **Complete EN & PT-BR Localization** covering all 6 studio tabs, labels, buttons, hints, and dropdown options.

### Fixed
- **Zero Permission Popups:** Replaced temporary disk writes with direct in-memory `.3MF` and `.STL` downloads (0 `open()` calls in source).
- **CSS Theme Overrides:** Removed conflicting `@media (prefers-color-scheme: light) !important` rules so manual Light/Dark switching works cleanly.
- **Tab 5 Button Styling:** Aligned primary action button styling with all other tabs.

## v2.2.0 (2026-12-13)
- **Native Connectors Fix & `rectpack` Auto-Nest Multi-Bed `.3MF` Kits:** Fixed `build_wall_kit_3mf()` so Multiboard and IKEA SKÅDIS kits now bundle their own native connectors (instead of HSW connectors), and added `rectpack` automatic multi-bed plate nesting with zero XY collisions.
- **Native 4-System Live Preview + Ultrawide/HiDPI Fix:** Added native octagon preview for Multiboard and vertical slot preview for IKEA SKÅDIS inside `#hexCanvas`, wrapped the UI in a centered `max-width: 1120px` `.app-shell`, and added `devicePixelRatio` + `ResizeObserver` `syncHexCanvas()` for crisp 21:9 rendering and pixel-accurate obstacle clicking.
- **1-Click Starter Kits, `localStorage` Presets & OrcaSlicer 2.5 Pages Compatibility:** Added 4 instant starter kit buttons (*HSW 220×220 Desk*, *openGrid 28mm Wall*, *Multiboard 25mm Shop*, *IKEA SKÅDIS 40mm*), `Save`/`Load` local preset persistence, cleaned Windows-tofu emojis in `<select>`/`<option>`, trimmed Short Description (`287/350` chars), and exposed both `get_ui()` + `get_html()`.

