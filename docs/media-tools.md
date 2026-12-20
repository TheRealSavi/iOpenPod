# Media-tool setup

FFmpeg, FFprobe and Chromaprint's fpcalc are required dependencies. Every supported
installation channel must provide a working route for all three without bundling
their executables. See [ADR-0264](adr/0264-require-fpcalc-in-supported-installations.md).

iOpenPod checks FFmpeg, FFprobe, and Chromaprint's fpcalc at startup. A missing or
unusable tool opens **Set Up Media Tools**. Close the popup to continue browsing.
**Settings > Media Tools** shows each tool's status and executable path. Its FFmpeg
status also lists availability of `aac`, `aac_at`, `libfdk_aac`, and LAME
(`libmp3lame`) from the installed build's encoder list. **Check Again** refreshes
these results. **Set Up Media Tools** appears in this tab only when at least one
executable is missing; unavailable encoders do not trigger the setup button.

Each tool has a **Path Override** field in **Settings > Media Tools**. Enter the
absolute path to its executable or choose **Browse…**. Paths containing spaces
need no quotes. The choice is saved on this Host and takes effect on subsequent
tool lookups without restarting iOpenPod; already running processes continue with
their selected executable. **Clear** restores automatic discovery for that tool.
FFmpeg and FFprobe have independent overrides, so set both when using a custom
FFmpeg installation whose executables are outside the search locations.

Saving an override refreshes tool and encoder status. An inaccessible, missing,
or unusable override reports **Needs attention** with its path and diagnostic;
iOpenPod does not silently substitute a different executable or install a package
to replace that choice. Repair or clear the override, then retry the affected
scan or Sync. In Flatpak and other sandboxes, select an executable that the
application can access and run inside the sandbox. An override does not grant
access to Host files or libraries outside it.

**Install Missing Tools** runs the selected native package manager, shows its
output, and verifies that the executables can run afterward. A successful check
does not prove that every optional FFmpeg encoder is present; Sync retains its
operation-specific encoder checks. A previously failed scan or Sync must be retried.
FFprobe supports inspection, FFmpeg prepares incoming media, and fpcalc supplies
acoustic matching. Current code still allows explicit Adds and proven Sync
relationships when fpcalc is missing. This reduced-operation behavior predates
ADR-0264 and does not make fpcalc an optional dependency.

| Host | Channel | Packages |
| --- | --- | --- |
| Windows x64 / ARM64 with x64 emulation | WinGet, user scope | `Gyan.FFmpeg`, `AcoustID.Chromaprint` |
| macOS Apple Silicon | Homebrew at `/opt/homebrew`, `arch -arm64` | `ffmpeg`, `chromaprint` |
| macOS Intel | Homebrew at `/usr/local`, `arch -x86_64` | `ffmpeg`, `chromaprint` |
| Debian, Ubuntu and derivatives | APT | `ffmpeg`, `libchromaprint-tools` |
| Fedora | DNF | `ffmpeg-free`, `chromaprint-tools` |
| Arch, Manjaro and derivatives | Pacman | `ffmpeg`, `chromaprint` |
| openSUSE Tumbleweed | Zypper | `ffmpeg`, `chromaprint-fpcalc` |

Only packages needed by absent executables are requested; FFmpeg and FFprobe are
one package. Dependencies are managed by the package manager. WinGet's Install
action accepts the displayed package/source agreement notice. Linux may show a
polkit administrator prompt; iOpenPod never sees the password. No repository is
added, no signature/hash check is bypassed, and no full system upgrade is requested.

Install [WinGet/App Installer](https://learn.microsoft.com/windows/package-manager/winget/)
or [Homebrew](https://brew.sh/) first if missing, then use **Check Again**.
Linux automatic setup needs `pkexec` and a desktop polkit authentication agent.
On other distributions or confined Flatpak, Snap, and macOS App Sandbox builds,
use the package-specific setup instructions; installing tools on the Host alone
does not make them accessible inside a sandbox. An existing executable that fails
its version check needs repair through its original installation channel.

Homebrew support differs from iOpenPod's macOS 12.3 baseline. Current formulae may
build from source or fail on older Intel/macOS systems. Fedora's official FFmpeg
build may not contain every conversion codec. The helper preserves these failures
and points to setup help instead of claiming compatibility.

**Stop After Current Package** waits for the running package-manager invocation
to finish, then skips remaining invocations. A manager may install several packages
in one invocation. Completed installations remain installed. The app keeps the
window open while installation is running. For a stalled system package manager,
follow that manager's recovery instructions; the helper deliberately does not kill
it midway through writes.

Without an override, executable discovery prefers the current PATH and then searches WinGet aliases,
the standard Homebrew prefixes, or native Linux executable directories. Installation
does not change iOpenPod's process PATH or write tools into the application bundle.

Frozen Linux builds restore the original `LD_LIBRARY_PATH` for external media
processes (or unset it when no original value exists). iOpenPod retains its bundled
libraries for its own use. This prevents installed FFmpeg, FFprobe, and fpcalc from
loading incompatible application libraries, which can otherwise cause startup
errors such as `undefined symbol: mpg123_open_handle64`. The same child environment
is used for version checks, file inspection, and media processing.

## Optional ncmdump (NetEase Cloud Music) and conversion cache

`ncmdump` is an optional external CLI tool used by the NetEase Cloud Music
plugin to decrypt `.ncm` files during Sync. Scanning a NetEase Cloud Music
download folder reads `.ncm` track metadata and embedded cover art natively
without invoking `ncmdump`. Because `ncmdump` is optional, its absence does not
block startup or show **Set Up Media Tools**; **Settings > Media Tools** reports
**Not installed (optional)** until `ncmdump` is available on PATH or configured
via its **Path Override**.

Final iPod-ready files produced by plugin decryption or FFmpeg transcoding are
cached in the Host cache directory and keyed by source content SHA-256 plus the
active conversion policy (including whether online enrichment is enabled).
Unchanged files reuse the cached output on future syncs without re-running
`ncmdump` or FFmpeg. **Settings > Media Tools** shows the current cache entry
count and disk usage with a **Clear Cache** action, plus an opt-in **Online
Metadata Enrichment** toggle that fetches missing cover art, lyrics, release
year, and track/disc metadata for `.ncm` files during Sync without failing when
offline.

## Optional Phase analysis

**Settings > Media Tools > Set Up Phase Analysis > Download and Install** installs
an optional instrument-analysis runtime in iOpenPod's Host user-data folder.
It downloads private Python, libraries and a model; allow several gigabytes.
Nothing is downloaded merely by opening the dialog. The standard app already
includes acoustic analysis, which remains available if setup is skipped or fails.

Setup chooses packages for the Host platform and tests actual inference before
activating them. Available acceleration can retry on CPU, then use acoustic
analysis if the optional provider fails. The next Phase save or Sync sees a
successful installation without restarting iOpenPod. FFmpeg remains independently
selected through its Path Override and automatic discovery. See
[Phase analysis](phase-audio-analysis.md) for behavior and validation limits.

## Channel evidence and validation

Channel names and package contents were checked on 2026-10-01 against the
[WinGet manifests](https://github.com/microsoft/winget-pkgs),
[Homebrew FFmpeg](https://formulae.brew.sh/formula/ffmpeg),
[Homebrew Chromaprint](https://formulae.brew.sh/formula/chromaprint),
[Debian package](https://packages.debian.org/stable/sound/libchromaprint-tools),
[Fedora packages](https://packages.fedoraproject.org/pkgs/chromaprint/chromaprint-tools/),
[Arch package](https://archlinux.org/packages/extra/x86_64/chromaprint/), and
[openSUSE package](https://software.opensuse.org/package/chromaprint-fpcalc).
Homebrew's [installation requirements](https://docs.brew.sh/Installation) describe
its architecture prefixes and current OS support.

Automated tests simulate platform observations and run harmless local processes
through the actual Qt controller to cover success, failure, retry, and safe stop.
They do not install system packages. Native installation acceptance is still
required on clean Windows, both Mac architectures, each Linux family, and any
intended Store/sandbox distribution. Store disclosures must describe the installer
before submitting a build with this feature.
