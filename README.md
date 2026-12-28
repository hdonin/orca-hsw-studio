# 🧱 Orca Honeycomb Storage Wall (HSW) Studio — v2.4.0

> **100% Offline · Pure Python + NumPy + built-in MaxRects-BSSF (No OpenSCAD) · HSW (23.6 mm) + openGrid (28 mm) + Multiboard (25 mm) + IKEA SKÅDIS (40 mm) · Multicolor `.3MF` Wall Labels (AMS / ACE Pro) · EN & PT-BR · Adaptive Light & Dark Mode**

Design complete modular workshop walls and custom accessories directly inside OrcaSlicer `v2.5.0+` — supporting **Honeycomb Storage Wall (RostaP HSW)**, **openGrid (28 mm)**, **Multiboard (25 mm)**, and **IKEA SKÅDIS (40 mm)** with automatic bed-fitting **Auto-Split**, multi-object `.3MF` wall kits, **Multicolor `.3MF` Wall Labels**, and **STL → Wall Accessory** conversion.

![Orca HSW Studio Overview](https://raw.githubusercontent.com/hdonin/orca-hsw-studio/main/img/hsw.png)

## ⚡ Quick Activation (3 Steps)

1. Click **Subscribe** here on Orca Cloud and **restart OrcaSlicer** (`v2.5.0+`).
2. Open the top-left **Menu (☰) → Plugins** and **tick the checkbox** next to **Orca Honeycomb Storage Wall (HSW) Studio**.
3. Open **🧱 HSW Studio** from the **Side Panel** (or top tab, configurable in **Plugins → Configure**).

## 🚀 What's New in v2.4.0

- **🔩 Official RostaP Pointy-Top HSW & Hollow Connectors:** True pointy-top hex grid (`23.6 mm` horizontal / `40.88 mm` vertical), beveled retention lip, hollow `13.4 mm`-bore 1/2/4-way connectors, and true pass-through countersunk `M3`/`M4` screw mounts.
- **🧰 Support-Free Wall Accessories & Face-Down Labels:** All shelves, hooks, tool racks, bit holders, and cable organizers now use perpendicular rear dovetail rails + matching hollow wall plugs printed flat on `Z=0`; multicolor wall labels print face-down with real rising wall plugs.
- **✅ Upgraded openGrid, Multiboard & IKEA SKÅDIS:** Hollow snap connectors, Multiboard corner peg holes, and true rounded `5×15 mm` SKÅDIS slots with flat-printed dual-hook clips.

### Previous Highlights

- **⚡ Zero-Popup Direct Exports:** Streams `.3MF` and `.STL` files directly without temporary disk writes or OS permission dialogs.
- **🎨 Adaptive Auto Light & Dark Theme:** Crisp high-contrast Light and Dark themes that follow OrcaSlicer automatically, plus a manual theme toggle.
- **🌐 Complete EN & PT-BR Localization:** 100% English and Brazilian Portuguese coverage across all 6 studio tabs, controls, and dropdown options.
- **✅ Verified 4-System Watertight Kits:** Validated across all 4 wall standards (**HSW**, **openGrid**, **Multiboard**, and **IKEA SKÅDIS**), Auto-Split multi-plate `.3MF` kits, accessories, and multicolor labels.

## 🛠️ Core Capabilities

### 1. Multi-System Wall Planner, Auto-Split & Multi-Object `.3MF` Kit
- Auto-detects your active OrcaSlicer printer and build plate (`printable_area`), splits any wall dimension into bed-fitting tiles, computes connector BOM, and supports interactive 2D obstacle/outlet cutouts.

![Wall Planner & Auto-Split](https://raw.githubusercontent.com/hdonin/orca-hsw-studio/main/img/hsw1.png)

### 2. Connectors, KYZ V2 Spring Clips & 1-Click Calibration Strip
- Includes 1/2/4-way and M3/M4 connectors, **KYZ V2** spring clips, insert puller tool, 1U/2U mini-modules, and a 5-slot **Tolerance Calibration Strip** with anti-elephant's-foot chamfer.

![Connectors, Clips & Calibration](https://raw.githubusercontent.com/hdonin/orca-hsw-studio/main/img/hsw2.png)

### 3. Workshop Accessories, `STL → Wall` Converter & Bridges
- **STL → Wall Converter:** Turns any model currently on your OrcaSlicer build plate into a snap-in HSW, openGrid, Multiboard, or SKÅDIS accessory.
- **Built-In Accessories:** Magnetic hex bit holders, snap-in cable organizers, double/multi-hex hooks, tool holders, 45° label shelves, **Gridfinity-on-HSW** shelves, and **HSW ↔ IKEA SKÅDIS** adapters.

![Accessories & Bridges](https://raw.githubusercontent.com/hdonin/orca-hsw-studio/main/img/hsw3.png)

### 4. Adaptive Light & Dark Mode + EN & PT-BR
- Syncs automatically with OrcaSlicer's theme with full English and Português (BR) interface support across all tabs.

![Settings & Dark Mode](https://raw.githubusercontent.com/hdonin/orca-hsw-studio/main/img/hsw4.png)

## 🧩 More Plugins by `@sevenlabs3d`
- **Orca Gridfinity Studio:** Photo-to-Shadowboard tool bins (up to 4 tools), Smart Bins (42 mm / 21 mm Half-Grid / Custom, Efficient Bottom, 45° & Cullenect rails, HSW connectors), Multicolor `.3MF` Batch Labels, and Auto-Split Baseplates.
- **Orca AI Optimizer Pro:** Offline 3D geometry physics engine + 6 AI providers (including Local AI `Ollama` / `llama.cpp` / LM Studio), G-code Auditor, Filament Doctor, and Pricing Calculator.
- **Orca Customizer Studio:** 7 parametric studios with multicolor PNG/JPG/SVG image importer (Keychains, Signs, Cake Topper 2.0, Cookie Cutters, Paper Embosser, Lightboxes, 3D QR).

## 🔒 Security & Open Source
- **Low-risk compliant:** 100% offline pure Python + NumPy + `built-in MaxRects-BSSF`, zero network requests, zero external binaries, zero temp-file permission popups.
- **Open source (MIT):** Source code, `LICENSE`, and `SECURITY.md` available at [hdonin/orca-hsw-studio](https://github.com/hdonin/orca-hsw-studio).
- Free & open-source (MIT) — if this plugin saved you time, you can support future updates on [Ko-fi](https://ko-fi.com/sevenlabs3d) ☕
