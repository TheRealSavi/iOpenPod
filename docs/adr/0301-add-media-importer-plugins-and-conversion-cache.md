# ADR-0301: Add media-importer plugins and persistent conversion cache

- Status: Accepted
- Date: 2026-11-26

iOpenPod needs to import platform-specific local media folders such as NetEase
Cloud Music download directories containing `.ncm` files, convert them into
iPod-compatible formats during Sync, and avoid re-converting unchanged tracks on
later syncs.

## Decision

1. **Lightweight typed plugin boundary in `iOpenPod`**: Define `MediaPlugin`
   and `MediaPluginRegistry` under `src/iOpenPod/app/plugins/` without changing
   dependency direction between Storage, Device Registry, iPodDB, and iOpenPod.
   Plugins declare supported extensions, optionally detect default host download
   folders, read track metadata and embedded cover art natively during Host
   Media Scan, and optionally preprocess source files inside a private Storage
   `MediaWorkspace` during Sync preparation.
2. **NetEase Cloud Music (`.ncm`) as the first plugin**: `NeteaseNcmPlugin`
   parses `.ncm` headers and embedded cover images in Python during Host Media
   Scan using the existing `pycryptodome` dependency. During Sync, it invokes
   the external `ncmdump` CLI inside a private workspace copy (never mutating
   the user's download folder) and hands the decrypted audio to iOpenPod's
   existing FFmpeg media-preparation pipeline.
3. **Optional `ncmdump` tool configuration**: `ncmdump` is registered in
   **Settings > Media Tools** with PATH auto-discovery and a persisted **Path
   Override**, marked optional so its absence does not block startup or trigger
   required media-tool installation prompts.
4. **Persistent final-artifact conversion cache**: `MediaConversionCache`
   persists final iPod-ready converted outputs under the host cache directory,
   keyed by source content SHA-256 (with mtime/size fast-path validation) and
   the full conversion parameter tuple (plugin ID, target format/codec/bitrate/
   lossless policy, video/artwork/Rockbox/online-enrichment flags). Cache hits
   copy the verified artifact into the active Sync workspace and preserve the
   original source file fingerprint for Sync provenance. Users can inspect
   cache usage and clear the cache from **Settings > Media Tools**.
5. **Opt-in offline-safe online metadata enrichment**: When enabled via
   **Settings > Media Tools > Online Metadata Enrichment** (default off),
   `NeteaseNcmPlugin` retains `musicId` and `albumPic` from `.ncm` headers and,
   during Sync preparation before caching, fills only missing cover art,
   unsynchronized lyrics, release year, track/disc numbers, and album artist
   into the prepared audio file via `mutagen`. Bounded HTTP timeouts/sizes and
   exception isolation ensure network failures never block Sync.
