# ADR-0311: Give Cocoa one large application icon raster

- Status: Accepted
- Date: 2026-12-13

## Context

The application sets its window icon from the packaged PNG sizes 16 to 256 px so
every platform can choose a hand-made raster. On macOS that icon replaces the
bundle's ICNS in the Dock while iOpenPod runs.

Inspected with PySide6 6.9.3 on macOS: after `QApplication.setWindowIcon` with the
multi-size `QIcon`, `NSApp.applicationIconImage` holds one 16 x 16 pt
representation of 16 x 16 px. The Dock therefore upscaled a 16 px tile and the
running application showed a blocky icon. A `QIcon` built from `icon-256.png`
alone produced one 256 x 256 px representation.

## Decision

On the `cocoa` platform, `application_icon()` returns a `QIcon` of the largest
packaged raster only. Other platforms keep every packaged size, and the Wayland
compensation is unchanged. `application_pixmap()` for in-window rendering keeps
the multi-size source.

## Consequences

- The Dock shows the 256 px artwork, downsampled by AppKit, instead of an upscaled
  16 px tile.
- On macOS the hand-made small rasters are no longer used for the window icon;
  macOS does not draw per-window title-bar icons, so no visible surface loses them.
- 256 px is still below the 1024 px a Retina Dock can request. The packaged ICNS
  is also upscaled from 256 px. A larger original from the artwork's creator would
  improve both; it is outside this decision.
- Recheck when upgrading Qt: if Cocoa begins converting every representation, the
  multi-size icon can return.
