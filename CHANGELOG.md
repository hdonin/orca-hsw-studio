# Changelog

## v2.3.0 (2026-12-22)
- Eliminated all temporary file writes (`0 open()` calls) so exporting `.3MF` kits, multicolor labels, and `.STL` parts triggers zero permission popups.
- Fixed Adaptive Light/Dark theme contrast and removed conflicting `@media` overrides.
- Standardized `.github/workflows/publish-orca-cloud.yml` OIDC release workflow.
