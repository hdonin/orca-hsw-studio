# 🧱 Orca Honeycomb Storage Wall (HSW) Studio — v2.1.0

> **100% Offline · Pure Python + NumPy (No OpenSCAD) · HSW (23.6 mm) + openGrid (28 mm) + Multiboard (25 mm) + IKEA SKÅDIS (40 mm) · Multicolor `.3MF` Wall Labels (AMS / ACE Pro) · 8 Languages · Dark & Light Mode**

Design complete modular workshop walls and custom accessories directly inside OrcaSlicer `v2.5.0+` — supporting **Honeycomb Storage Wall (RostaP HSW)**, **openGrid (28 mm)**, **Multiboard (25 mm)**, and **IKEA SKÅDIS (40 mm)** with automatic bed-fitting **Auto-Split**, multi-object `.3MF` wall kits, **Multicolor `.3MF` Wall Labels**, and **STL → Wall Accessory** conversion.

![Orca HSW Studio Overview](https://raw.githubusercontent.com/hdonin/orca-hsw-studio/main/img/hsw.png)

## ⚡ Quick Activation (3 Steps)

1. Click **Subscribe** here on Orca Cloud and **restart OrcaSlicer** (`v2.5.0+`).
2. Open the top-left **Menu (☰) → Plugins** and **tick the checkbox** next to **Orca Honeycomb Storage Wall (HSW) Studio**.
3. Open **🧱 HSW Studio** from the **Side Panel** (or top tab, configurable in **Plugins → Configure**).

## 🚀 What's New in v2.1.0

- **⬡ Native Multiboard (25 mm) Support:** Full 25 mm octagonal wall tile generator, Auto-Split wall planner, 1/2/4-way Multiboard snap connectors, and `STL → Multiboard` accessory conversion.
- **📋 Native IKEA SKÅDIS (40 mm) Pegboard Support:** Authentic 40×20 mm staggered slot tiles, Auto-Split planner, dual-hook SKÅDIS tile joiners, and `STL → SKÅDIS` conversion (alongside the HSW ↔ SKÅDIS adapter).
- **🏷️ Multicolor `.3MF` Wall Labels & Batch Plate (AMS / ACE Pro):** Generate 2-color `.3MF` hex badges (HSW), octagonal badges (Multiboard), or rectangular nameplates (openGrid & SKÅDIS) with crisp vector text, 8 workshop icons, and comma-separated batch plates ready for AMS / ACE Pro.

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

### 4. Dark & Light Mode + 8 Languages
- Syncs automatically with OrcaSlicer's theme and language across English, Português (BR), Español, Deutsch, Français, Italiano, 简体中文, and 日本語.

![Settings & Dark Mode](https://raw.githubusercontent.com/hdonin/orca-hsw-studio/main/img/hsw4.png)

## 🧩 More Plugins by `@sevenlabs3d`
- **Orca Gridfinity Studio:** Photo-to-Shadowboard tool bins (up to 4 tools), Smart Bins (42 mm / 21 mm Half-Grid / Custom, Efficient Bottom, 45° & Cullenect rails, HSW connectors), Multicolor `.3MF` Batch Labels, and Auto-Split Baseplates.
- **Orca AI Optimizer Pro:** Offline 3D geometry physics engine + 6 AI providers (including Local AI `Ollama` / `llama.cpp` / LM Studio), G-code Auditor, Filament Doctor, and Pricing Calculator.
- **Orca Customizer Studio:** 7 parametric studios with multicolor PNG/JPG/SVG image importer (Keychains, Signs, Cake Topper 2.0, Cookie Cutters, Paper Embosser, Lightboxes, 3D QR).

## 🔒 Security & Open Source
- **Low-risk compliant:** 100% offline pure Python + NumPy, zero network requests, zero external binaries.
- **Open source (MIT):** Source code, `LICENSE`, and `SECURITY.md` available at [hdonin/orca-hsw-studio](https://github.com/hdonin/orca-hsw-studio).
