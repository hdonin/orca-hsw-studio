# Security Policy — Orca HSW Studio

## Supported Versions

| Version | Supported |
| :--- | :---: |
| `1.0.x` | ✅ Active |

## Security Architecture & Guarantees

- **100% Offline & Zero Network Calls:** Orca HSW Studio does not import `urllib`, `requests`, `http`, or `socket`, and never connects to the internet.
- **Zero External Binaries:** All watertight binary STL meshes are generated mathematically in pure Python + NumPy (no OpenSCAD, no `subprocess`, no `os.system`, no `ctypes`).
- **Scoped Storage:** Exported STL files and user calibration preferences are saved strictly inside OrcaSlicer's isolated plugin storage (`orca.host.plugin.storage()`).
- **Zero Dynamic Execution & Zero XSS:** No `eval()`, `exec()`, `pickle`, or `.innerHTML`.

## Reporting a Vulnerability

Please report security issues privately via **GitHub Security Advisories**:
https://github.com/hdonin/orca-hsw-studio/security/advisories/new
