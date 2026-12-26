# Changelog — Orca Honeycomb Storage Wall (HSW) Studio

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

