# Orca HSW Studio — v2.0.0

> **100% Offline · HSW (23.6 mm) + openGrid (28.0 mm) · Pure Python + NumPy · Low Risk**

Parametric wall-storage studio built natively for OrcaSlicer 2.5+. Generate watertight binary STLs and **multi-object `.3MF` full wall kits** for both **Honeycomb Storage Wall (HSW)** and **openGrid**, convert any 3D model on your OrcaSlicer build plate into a snap-in wall accessory, and design calibrated connectors, spring clips, magnetic hex bit holders, snap-in cable organizers, hooks, 45° shelves, Gridfinity-on-HSW shelves, and IKEA SKÅDIS adapters.

![Orca HSW Studio Overview](https://raw.githubusercontent.com/hdonin/orca-hsw-studio/main/img/hsw.png)

## ⚡ Quick Activation (3 Steps)

1. Click **Subscribe** on Orca Cloud and **restart OrcaSlicer** (`v2.5.0+`).
2. Open **Menu (☰) → Plugins** and **tick the checkbox** next to **Orca HSW Studio**.
3. The **Orca HSW Studio** side panel opens automatically (or switch to the top **HSW Studio** tab in **Plugins → Configure**).

## ✨ What's New in v2.0.0

- **🔄 Convert Any Plate Model → Wall Accessory:** Reads any 3D object on your OrcaSlicer plate via NumPy zero-copy and welds pitch-aligned HSW (`40.88 mm`) or openGrid (`28.0 mm`) mounting plugs (or KYZ V2 spring clips) onto the back or bottom face.
- **🔲 Second Open Standard — `openGrid` (28.0 mm):** Switch globally between **HSW (23.6 mm)** and **openGrid (28.0 mm)** panels, Auto-Split, obstacle cutouts, and snap connectors.
- **📦 Multi-Object `.3MF` Full Wall Kit Export:** Export all Auto-Split panels plus the full connector kit in a single standards-compliant `.3MF` file ready for multi-plate slicing.
- **🧲 Magnetic Hex Bit Holder (`1/4"` & `4 mm`):** Parametric hex bit organizer with bottom neodymium magnet pockets (`6–15 mm`) mounted directly on HSW/openGrid pitch.
- **🔌 Snap-In Cable Organizer:** Multi-channel (`1–6` channels, `4–18 mm` diameter) front-entry cable clips — route USB and power cables without unplugging.

![Wall Planner & Auto-Split](https://raw.githubusercontent.com/hdonin/orca-hsw-studio/main/img/hsw1.png)

![Connectors, Clips & Calibration](https://raw.githubusercontent.com/hdonin/orca-hsw-studio/main/img/hsw2.png)

![Accessories & Bridges](https://raw.githubusercontent.com/hdonin/orca-hsw-studio/main/img/hsw3.png)

![Settings & Dark Mode](https://raw.githubusercontent.com/hdonin/orca-hsw-studio/main/img/hsw4.png)

---

## 🔒 Privacy & Security
- **100% Offline:** Zero network calls (`0 urllib`), zero external binaries (no OpenSCAD), and **Low risk** verified.
- **Open Source (MIT):** [hdonin/orca-hsw-studio](https://github.com/hdonin/orca-hsw-studio).
