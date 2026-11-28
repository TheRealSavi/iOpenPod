"""Installed-launch and build-resource contracts for desktop distribution."""

import hashlib
import importlib
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import textwrap
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from PIL import Image
from scripts import check_windows_bundle, package_app

import iopenpod_launcher as entrypoint
from iOpenPod.app.core import runtime


def test_smoke_test_reports_missing_gui_startup_dependency(tmp_path: Path) -> None:
    report = tmp_path / "smoke.txt"
    script = textwrap.dedent("""\
        import importlib.abc
        import sys

        sys.path.insert(0, sys.argv[1])

        class MissingCredentials(importlib.abc.MetaPathFinder):
            def find_spec(self, fullname, path, target=None):
                if fullname == "iOpenPod.app.scrobbling.credentials":
                    raise ModuleNotFoundError(f"No module named '{fullname}'")

        sys.meta_path.insert(0, MissingCredentials())
        import iopenpod_launcher
        raise SystemExit(iopenpod_launcher.main([
            "--smoke-test", "--smoke-test-report", sys.argv[2],
        ]))
        """)
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            script,
            str(package_app.ROOT / "src"),
            str(report),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1, result.stderr
    assert "No module named 'iOpenPod.app.scrobbling.credentials'" in report.read_text(
        encoding="utf-8"
    )


def test_version_and_smoke_test_do_not_initialize_settings_or_devices(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_initialization() -> None:
        pytest.fail("Informational commands must not initialize application state")

    monkeypatch.setattr(entrypoint, "initialize_application", unexpected_initialization)
    with pytest.raises(SystemExit) as result:
        entrypoint.main(["--version"])
    assert result.value.code == 0
    calls: list[bool] = []
    monkeypatch.setattr(entrypoint, "check_runtime", lambda: calls.append(True))
    assert entrypoint.main(["--smoke-test"]) == 0
    assert calls == [True]


def test_usb_permission_helper_dispatch_skips_application_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_initialization() -> None:
        pytest.fail("The USB permission helper must not initialize the application")

    received: list[list[str]] = []

    def helper(arguments: list[str]) -> int:
        received.append(arguments)
        return 2

    monkeypatch.setattr(entrypoint, "initialize_application", unexpected_initialization)
    monkeypatch.setattr("storage.platform.linux_usb_access.main", helper)
    assert (
        entrypoint.main(["--storage-usb-access", "device", "generation", "socket"]) == 2
    )
    assert received == [["device", "generation", "socket"]]


def test_usb_rule_helper_dispatch_skips_application_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unexpected_initialization() -> None:
        pytest.fail("The USB rule helper must not initialize the application")

    received: list[list[str]] = []

    def helper(arguments: list[str]) -> int:
        received.append(arguments)
        return 2

    monkeypatch.setattr(entrypoint, "initialize_application", unexpected_initialization)
    monkeypatch.setattr("storage.platform.linux_usb_rules.main", helper)
    assert entrypoint.main(["--storage-usb-permissions", "05ac", "1223"]) == 2
    assert received == [["05ac", "1223"]]


def test_linux_native_staging_includes_host_dfu_permission_rule(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rule = "70-iopenpod-usb-05ac-1223.rules"
    resources = {
        "dist/iOpenPod/iOpenPod": b"executable",
        f"packaging/linux/{package_app.APP_ID}.desktop": b"desktop",
        f"packaging/linux/{package_app.APP_ID}.metainfo.xml": b"metadata",
        "src/iOpenPod/assets/icons/icon-256.png": b"icon",
        f"src/iOpenPod/assets/linux/{rule}": (
            package_app.ROOT / "src/iOpenPod/assets/linux" / rule
        ).read_bytes(),
    }
    for relative, content in resources.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    monkeypatch.setattr(package_app, "ROOT", tmp_path)
    monkeypatch.setattr(package_app, "project_version", lambda: "2.1.4")
    with monkeypatch.context() as context:
        context.setattr(sys, "platform", "linux")
        staged = package_app.stage_linux()
    assert (staged / "lib/udev/rules.d" / rule).read_bytes() == resources[
        f"src/iOpenPod/assets/linux/{rule}"
    ]


def _appimage_inputs(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Stage a minimal Linux tree plus stand-ins for appimagetool and the runtime."""
    staged = tmp_path / "build/linux-root"
    for relative, content in {
        "lib/iopenpod/iOpenPod": '#!/bin/sh\nprintf "%s\\n" "$@"\n',
        f"share/applications/{package_app.APP_ID}.desktop": "desktop",
        f"share/icons/hicolor/256x256/apps/{package_app.APP_ID}.png": "icon",
        "version.txt": "2.1.4\n",
    }.items():
        path = staged / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    (staged / "lib/iopenpod/iOpenPod").chmod(0o755)
    runtime = tmp_path / "runtime-x86_64"
    runtime.write_bytes(b"runtime")
    received = tmp_path / "received.txt"
    tool = tmp_path / "appimagetool"
    tool.write_text(
        "#!/bin/sh\n"
        f'printf "%s\\n" "$ARCH" "$VERSION" "$@" > "{received}"\n'
        'printf appimage > "$4"\n',
        encoding="utf-8",
    )
    tool.chmod(0o755)
    return tool, runtime, received


@pytest.mark.skipif(sys.platform != "linux", reason="AppImage builds are Linux-only")
def test_linux_appimage_wraps_staged_tree_with_pinned_runtime(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool, runtime, received = _appimage_inputs(tmp_path)
    monkeypatch.setattr(package_app, "ROOT", tmp_path)
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")

    output = package_app.linux_appimage(tool, runtime)

    appdir = tmp_path / "build/iOpenPod.AppDir"
    assert output == tmp_path / "dist/iOpenPod-2.1.4-Linux-x86_64.AppImage"
    assert received.read_text(encoding="utf-8").splitlines() == [
        "x86_64",
        "2.1.4",
        "--runtime-file",
        str(runtime),
        str(appdir),
        str(output),
    ]
    assert (appdir / f"{package_app.APP_ID}.desktop").read_text(
        encoding="utf-8"
    ) == "desktop"
    assert os.readlink(appdir / ".DirIcon") == f"{package_app.APP_ID}.png"
    assert (appdir / ".DirIcon").read_text(encoding="utf-8") == "icon"
    digest = hashlib.sha256(b"appimage").hexdigest()
    assert output.with_name(output.name + ".sha256").read_text(encoding="utf-8") == (
        f"{digest}  {output.name}\n"
    )


@pytest.mark.skipif(sys.platform != "linux", reason="AppImage builds are Linux-only")
def test_linux_appimage_apprun_forwards_arguments_through_a_symlink(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool, runtime, _ = _appimage_inputs(tmp_path)
    monkeypatch.setattr(package_app, "ROOT", tmp_path)
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    package_app.linux_appimage(tool, runtime)
    link = tmp_path / "elsewhere/iopenpod"
    link.parent.mkdir()
    link.symlink_to(tmp_path / "build/iOpenPod.AppDir/AppRun")

    result = subprocess.run(
        [str(link), "--smoke-test", "two words"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.splitlines() == ["--smoke-test", "two words"]


@pytest.mark.skipif(sys.platform != "linux", reason="AppImage builds are Linux-only")
def test_linux_appimage_replaces_a_leftover_appdir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool, runtime, _ = _appimage_inputs(tmp_path)
    monkeypatch.setattr(package_app, "ROOT", tmp_path)
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    stale = tmp_path / "build/iOpenPod.AppDir/stale.txt"
    stale.parent.mkdir(parents=True)
    stale.write_text("from an earlier run", encoding="utf-8")

    package_app.linux_appimage(tool, runtime)
    package_app.linux_appimage(tool, runtime)

    assert not stale.exists()
    assert (tmp_path / "build/iOpenPod.AppDir/AppRun").is_file()


def test_linux_appimage_requires_staged_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(package_app, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    with pytest.raises(ValueError, match="linux-stage"):
        package_app.linux_appimage(tmp_path / "tool", tmp_path / "runtime")


def test_linux_appimage_requires_build_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, runtime, _ = _appimage_inputs(tmp_path)
    monkeypatch.setattr(package_app, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    with pytest.raises(ValueError, match="Missing AppImage build input"):
        package_app.linux_appimage(tmp_path / "missing-tool", runtime)


def test_linux_appimage_rejects_other_architectures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(package_app, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(platform, "machine", lambda: "aarch64")
    with pytest.raises(ValueError, match="x86_64"):
        package_app.linux_appimage(tmp_path / "tool", tmp_path / "runtime")


@pytest.mark.parametrize(
    ("resource_lookup", "filename"),
    [
        ("iOpenPod.app.firmware.shared_bootloader.files", "manifest.json"),
        ("iOpenPod.app.firmware.shared_release.files", "firmware.zlib"),
    ],
)
def test_smoke_test_reports_missing_firmware_assets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, resource_lookup: str, filename: str
) -> None:
    def missing_assets(_package: object) -> Path:
        return tmp_path

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr(resource_lookup, missing_assets)
    report = tmp_path / "smoke.txt"
    assert entrypoint.main(["--smoke-test", "--smoke-test-report", str(report)]) == 1
    diagnostic = report.read_text(encoding="utf-8")
    assert "FileNotFoundError" in diagnostic and filename in diagnostic


def test_optional_runtime_check_requires_an_explicit_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checked: list[Path] = []
    monkeypatch.setattr(entrypoint, "check_runtime", lambda: None)
    monkeypatch.setattr(entrypoint, "check_phase_worker", checked.append)
    assert entrypoint.main(["--smoke-test"]) == 0
    assert checked == []
    assert (
        entrypoint.main(["--smoke-test", "--smoke-test-phase-runtime", str(tmp_path)])
        == 0
    )
    assert checked == [tmp_path]


def test_frozen_launch_preserves_user_path_even_with_old_private_tools(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def load_playback_libraries(_root: Path) -> tuple[()]:
        return ()

    bundle = tmp_path / "bundle"
    module = bundle / "iOpenPod/app/core/runtime.py"
    module.parent.mkdir(parents=True)
    module.touch()
    tools = bundle / "media-tools"
    tools.mkdir()
    monkeypatch.setattr(runtime, "__file__", str(module))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setattr(
        runtime, "_load_windows_playback_libraries", load_playback_libraries
    )
    monkeypatch.setenv("PATH", "existing")
    monkeypatch.delenv("NUMBA_CACHE_LOCATOR_CLASSES", raising=False)
    monkeypatch.chdir(tmp_path)
    runtime.configure_frozen_runtime()
    assert os.environ["PATH"] == "existing"
    assert os.environ["NUMBA_CACHE_LOCATOR_CLASSES"] == "UserWideCacheLocator"


def test_unfrozen_launch_preserves_user_runtime_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setenv("PATH", "existing")
    monkeypatch.delenv("NUMBA_CACHE_LOCATOR_CLASSES", raising=False)
    runtime.configure_frozen_runtime()
    assert os.environ["PATH"] == "existing"
    assert "NUMBA_CACHE_LOCATOR_CLASSES" not in os.environ


def test_legacy_runtime_configuration_name_delegates_to_current_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep an already-installed launcher from failing during an environment refresh."""
    calls: list[bool] = []
    monkeypatch.setattr(
        runtime,
        "configure_frozen_runtime",
        lambda: calls.append(True),
    )

    runtime.configure_bundled_tools()

    assert calls == [True]


def test_original_icon_is_retained_and_store_assets_have_required_sizes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = package_app.ROOT / "src/iOpenPod/assets/icons/icon-256.png"
    assert hashlib.sha256(source.read_bytes()).hexdigest() == (
        "3cdc1d8d98c707209e415e4824793f71ed1a1c53c541161abee3def3f63a6dbe"
    )
    monkeypatch.setattr(package_app, "GENERATED", tmp_path)
    package_app.generate_assets()
    for name, size in (
        ("StoreLogo", 50),
        ("Square44x44Logo", 44),
        ("Square150x150Logo", 150),
    ):
        with Image.open(tmp_path / "Assets" / f"{name}.png") as image:
            assert image.size == (size, size)
    for size in (16, 20, 24, 30, 32, 36, 40, 48, 60, 64, 72, 80, 96, 256):
        path = (
            tmp_path
            / "Assets"
            / f"Square44x44Logo.targetsize-{size}_altform-unplated.png"
        )
        with Image.open(path) as image:
            assert image.size == (size, size)
            assert image.mode == "RGBA"
    with Image.open(tmp_path / "iOpenPod.icns") as image:
        assert image.size == (1024, 1024)


def test_freeze_cli_needs_no_media_tools_or_special_flag(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts import build_windows_access, package_updates

    commands: list[list[str]] = []

    def build(
        command: list[str], *, cwd: Path, env: dict[str, str], check: bool
    ) -> subprocess.CompletedProcess[bytes]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(package_app, "GENERATED", tmp_path)
    monkeypatch.setattr(subprocess, "run", build)
    embedded: list[Path] = []

    def embed_sparkle(root: Path, _generated: Path, _minimum: str) -> None:
        embedded.append(root)

    monkeypatch.setattr(package_updates, "embed_sparkle", embed_sparkle)
    monkeypatch.setattr(build_windows_access, "build", lambda: tmp_path / "helper.exe")
    monkeypatch.setattr(sys, "argv", ["package_app.py", "freeze"])
    monkeypatch.setenv("PATH", "")
    package_app.main()
    assert len(commands) == (1 if sys.platform == "darwin" else 2)
    assert bool(embedded) == (sys.platform == "darwin")
    if sys.platform != "darwin":
        assert commands[0][-1].endswith("update-helper.spec")
    assert commands[-1][-1].endswith("iOpenPod.spec")
    assert commands[0][:3] == [sys.executable, "-m", "PyInstaller"]
    assert (tmp_path / "licenses/ACKNOWLEDGEMENTS.md").is_file()


@pytest.mark.parametrize(
    "name,message",
    [
        ("ffmpeg.exe", "User-installed media tool"),
        ("tools/FFprobe.EXE", "User-installed media tool"),
        ("fpcalc.exe", "User-installed media tool"),
        ("sklearn/datasets/data/sample.csv", "sample datasets"),
        ("sklearn/cluster/tests/test_example.py", "test fixtures"),
        ("_tcl_data/auto.tcl", "Tcl/Tk"),
        ("_tkinter.pyd", "Tcl/Tk"),
        ("media-tools/obsolete.txt", "Obsolete bundled"),
        ("PySide6/plugins/imageformats/qpdf.dll", "Unused Qt component"),
        ("PySide6/Qt6VirtualKeyboard.dll", "Unused Qt component"),
    ],
)
def test_windows_embedded_payload_rejects_unwanted_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, message: str
) -> None:
    writers = pytest.importorskip("PyInstaller.archive.writers")
    from scripts import build_windows_access

    def check_helper(_data: bytes) -> None:
        pass

    monkeypatch.setattr(build_windows_access, "check_helper", check_helper)

    def read_manifest(_path: str) -> bytes:
        return (
            package_app.ROOT / "packaging/windows/iOpenPod.manifest.xml"
        ).read_bytes()

    def resource_reader(name: str) -> ModuleType | SimpleNamespace:
        if name == "PyInstaller.utils.win32.winmanifest":
            return SimpleNamespace(read_manifest_from_executable=read_manifest)
        return importlib.import_module(name)

    monkeypatch.setattr(check_windows_bundle, "import_module", resource_reader)
    monkeypatch.setattr(sys, "platform", "win32")
    executable = tmp_path / "iOpenPod.exe"
    source = tmp_path / "payload"
    source.write_bytes(b"embedded payload")
    entries = [
        ("python312.dll", str(source), True, "b"),
        ("PySide6/avcodec-61.dll", str(source), True, "b"),
        ("Splash-00.res", str(source), False, "l"),
        ("_tcl_data/init.tcl", str(source), True, "x"),
        ("storage-access/iOpenPod-storage-access.exe", str(source), True, "x"),
    ]
    # Qt's FFmpeg playback libraries are allowed; user-installed executables are not.
    writers.CArchiveWriter(str(executable), entries, "python312.dll")
    check_windows_bundle.check_windows_bundle(executable)
    writers.CArchiveWriter(
        str(executable),
        [entry for entry in entries if entry[3] != "l"],
        "python312.dll",
    )
    with pytest.raises(ValueError, match="startup splash"):
        check_windows_bundle.check_windows_bundle(executable)
    writers.CArchiveWriter(
        str(executable), [*entries, (name, str(source), True, "x")], "python312.dll"
    )
    with pytest.raises(ValueError, match=message):
        check_windows_bundle.check_windows_bundle(executable)
    writers.CArchiveWriter(str(executable), [], "python312.dll")
    with pytest.raises(ValueError, match="does not embed the Python runtime"):
        check_windows_bundle.check_windows_bundle(executable)
    writers.CArchiveWriter(str(executable), entries[:-1], "python312.dll")
    with pytest.raises(ValueError, match="native Storage access helper"):
        check_windows_bundle.check_windows_bundle(executable)


@pytest.mark.parametrize("exit_code", [0, 1, 2])
def test_linux_frozen_permission_entry_points_are_checked_without_authority(
    monkeypatch: pytest.MonkeyPatch,
    exit_code: int,
) -> None:
    calls: list[list[str]] = []

    def run(
        command: list[str], **options: object
    ) -> subprocess.CompletedProcess[bytes]:
        calls.append(command)
        environment = options["env"]
        assert isinstance(environment, dict) and "PKEXEC_UID" not in environment
        assert command[0] == sys.executable
        assert all(value == "invalid" for value in command[2:])
        assert options["timeout"] == 30
        return subprocess.CompletedProcess(command, exit_code, stderr=b"diagnostic")

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("PKEXEC_UID", "1000")
    monkeypatch.setattr(subprocess, "run", run)
    if exit_code == 2:
        entrypoint.check_linux_firmware_helpers()
        assert [command[1] for command in calls] == [
            "--storage-usb-permissions",
            "--storage-usb-access",
            "--storage-scsi-access",
        ]
    else:
        with pytest.raises(RuntimeError, match="Frozen Linux firmware helper failed"):
            entrypoint.check_linux_firmware_helpers()
        assert len(calls) == 1


def test_native_notices_keep_license_grant_and_credits(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(package_app, "GENERATED", tmp_path)
    package_app.collect_notices()
    notices = tmp_path / "licenses"
    for relative in (
        "LICENSE",
        "COPYING.md",
        "ACKNOWLEDGEMENTS.md",
    ):
        assert (notices / relative).read_bytes() == (
            package_app.ROOT / relative
        ).read_bytes()
    assert (notices / "calcHashAB.NOTICE").read_bytes() == (
        package_app.ROOT / "src/iPodDB/iTunesDB/writer/calcHashAB.NOTICE"
    ).read_bytes()
    assert (notices / "upstream/sources.json").read_bytes() == (
        package_app.ROOT / "packaging/third-party/sources.json"
    ).read_bytes()
    assert list((notices / "upstream/notices").glob("*-NOTICES.txt"))
    (notices / "obsolete.txt").write_text("stale material")
    package_app.collect_notices()
    assert not (notices / "obsolete.txt").exists()


@pytest.mark.parametrize(
    "arguments,expected",
    [
        (
            [],
            (
                "TheRealSavi.iOpenPod",
                "CN=FB5CD908-9397-4B6A-B014-49E83AB6CE1A",
                "TheRealSavi",
            ),
        ),
        (
            [
                "--identity",
                "Example.Test",
                "--publisher",
                "CN=Example & Co",
                "--publisher-display-name",
                "Example & Co",
            ],
            ("Example.Test", "CN=Example & Co", "Example & Co"),
        ),
    ],
)
def test_msix_cli_stages_saved_identity_and_explicit_overrides(
    arguments: list[str],
    expected: tuple[str, str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for relative in (
        "pyproject.toml",
        "packaging/windows/store-identity.toml",
        "packaging/windows/AppxManifest.xml.in",
        "src/iOpenPod/assets/icons/icon-256.png",
    ):
        destination = tmp_path / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(package_app.ROOT / relative, destination)
    executable = tmp_path / "dist/iOpenPod.exe"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"test bundle payload")
    stale = tmp_path / "dist/iOpenPod/_internal/obsolete.dll"
    stale.parent.mkdir(parents=True)
    stale.touch()
    monkeypatch.setattr(package_app, "ROOT", tmp_path)
    monkeypatch.setattr(package_app, "GENERATED", tmp_path / "build/packaging")
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(platform, "machine", lambda: "AMD64")
    monkeypatch.setattr(sys, "argv", ["package_app.py", "msix-stage", *arguments])

    package_app.main()

    staged = tmp_path / "build/msix"
    manifest = ET.parse(staged / "AppxManifest.xml").getroot()
    namespace = {"m": "http://schemas.microsoft.com/appx/manifest/foundation/windows10"}
    identity = manifest.find("m:Identity", namespace)
    assert identity is not None
    assert identity.attrib == {
        "Name": expected[0],
        "Publisher": expected[1],
        "Version": package_app.project_version() + ".0",
        "ProcessorArchitecture": "x64",
    }
    assert (
        manifest.findtext("m:Properties/m:PublisherDisplayName", namespaces=namespace)
        == expected[2]
    )
    assert (staged / "app/iOpenPod.exe").read_bytes() == executable.read_bytes()
    assert list((staged / "app").iterdir()) == [staged / "app/iOpenPod.exe"]
    assert (staged / "Assets/Square150x150Logo.png").is_file()
    with pytest.raises(FileExistsError):
        package_app.main()


@pytest.mark.parametrize("machine", ["AMD64", "amd64", "x86_64"])
def test_windows_archive_contains_only_the_standalone_executable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, machine: str
) -> None:
    shutil.copy2(package_app.ROOT / "pyproject.toml", tmp_path / "pyproject.toml")
    executable = tmp_path / "dist/iOpenPod.exe"
    executable.parent.mkdir()
    member = "iOpenPod/assets/firmware/classic-shared/firmware.zlib"
    source = tmp_path / "src" / member
    source.parent.mkdir(parents=True)
    source.write_bytes(b"current firmware")
    writers = pytest.importorskip("PyInstaller.archive.writers")
    writers.CArchiveWriter(
        str(executable), [(member, str(source), True, "x")], "python312.dll"
    )
    stale = tmp_path / "dist/iOpenPod/_internal/obsolete.dll"
    stale.parent.mkdir(parents=True)
    stale.touch()
    monkeypatch.setattr(package_app, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(platform, "machine", lambda: machine)

    archive = package_app.archive()

    assert (
        archive.name == f"iOpenPod-{package_app.project_version()}-Windows-x86_64.zip"
    )
    with zipfile.ZipFile(archive) as zipped:
        assert zipped.namelist() == ["iOpenPod.exe"]
        assert zipped.read("iOpenPod.exe") == executable.read_bytes()
    assert archive.with_name(archive.name + ".sha256").read_text() == (
        f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n"
    )


@pytest.mark.parametrize(
    ("platform_name", "bundled_root"),
    [
        ("linux", "dist/iOpenPod/_internal"),
        ("darwin", "dist/iOpenPod.app/Contents/Resources"),
    ],
)
def test_stale_native_firmware_is_rejected_before_archiving(
    tmp_path: Path, platform_name: str, bundled_root: str
) -> None:
    member = "iOpenPod/assets/firmware/classic-shared/firmware.zlib"
    current = tmp_path / "src" / member
    current.parent.mkdir(parents=True)
    current.write_bytes(b"current release")
    packaged = tmp_path / bundled_root / member
    packaged.parent.mkdir(parents=True)
    with pytest.raises(FileNotFoundError):
        package_app.check_frozen_firmware(tmp_path, platform_name)
    packaged.write_bytes(b"earlier release")
    with pytest.raises(ValueError, match="differs from the release source"):
        package_app.check_frozen_firmware(tmp_path, platform_name)
    packaged.write_bytes(current.read_bytes())
    package_app.check_frozen_firmware(tmp_path, platform_name)


def test_macos_dmg_background_preserves_logical_layout_size() -> None:
    artwork = package_app.ROOT / "packaging/macos"
    source = ET.parse(artwork / "dmg-background.svg").getroot()
    _, _, width, height = map(float, source.attrib["viewBox"].split())
    with Image.open(artwork / "dmg-background.png") as background:
        dpi_x, dpi_y = background.info["dpi"]
        # Finder uses physical image size in 72-point coordinates, not pixels.
        # A 2x raster accidentally saved at 96 dpi displaces the central arrow.
        assert background.width * 72 / dpi_x == pytest.approx(width, abs=0.1)
        assert background.height * 72 / dpi_y == pytest.approx(height, abs=0.1)


def test_macos_dmg_arrow_stays_between_the_finder_icons() -> None:
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtWidgets import QApplication

    application = QApplication.instance() or QApplication([])
    artwork = package_app.ROOT / "packaging/macos"
    layout = (artwork / "dmg-layout.applescript").read_text()
    positions = {
        name: (int(x), int(y))
        for name, x, y in re.findall(
            r'set position of item "([^"]+)" to \{(\d+), (\d+)\}', layout
        )
    }
    icon_size = re.search(r"set icon size to (\d+)", layout)
    assert icon_size is not None
    radius = int(icon_size[1]) / 2
    renderer = QSvgRenderer(str(artwork / "dmg-background.svg"), application)
    assert renderer.elementExists("arrow-shape")
    arrow = renderer.boundsOnElement("arrow-shape")
    with Image.open(artwork / "dmg-background.png") as background:
        dpi_x, dpi_y = background.info["dpi"]
        scale_x = background.width * 72 / dpi_x / renderer.viewBoxF().width()
        scale_y = background.height * 72 / dpi_y / renderer.viewBoxF().height()
    app_x, app_y = positions["iOpenPod.app"]
    folder_x, folder_y = positions["Applications"]
    assert app_y == folder_y
    assert app_x + radius < arrow.left() * scale_x
    assert arrow.right() * scale_x < folder_x - radius
    assert arrow.center().y() * scale_y == pytest.approx(app_y, abs=1)


@pytest.mark.parametrize("architecture", ["arm64", "x86_64"])
@pytest.mark.parametrize(
    "finder_state", ["ready", "late", "missing", "denied", "timeout", "detach-race"]
)
def test_macos_archive_adds_a_drag_to_applications_disk_image(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    architecture: str,
    finder_state: str,
) -> None:
    # Load the archive dependency before simulating a different host platform.
    importlib.import_module("scripts.package_updates")
    shutil.copy2(package_app.ROOT / "pyproject.toml", tmp_path / "pyproject.toml")
    artwork = tmp_path / "packaging/macos"
    artwork.mkdir(parents=True)
    for name in ("dmg-background.png", "dmg-layout.applescript"):
        shutil.copy2(package_app.ROOT / "packaging/macos" / name, artwork / name)
    app = tmp_path / "dist/iOpenPod.app"
    executable = app / "Contents/MacOS/iOpenPod"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"signed app executable")
    member = "iOpenPod/assets/firmware/classic-shared/firmware.zlib"
    for directory in (app / "Contents/Resources", tmp_path / "src"):
        asset = directory / member
        asset.parent.mkdir(parents=True)
        asset.write_bytes(b"current firmware")
    monkeypatch.setattr(package_app, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(platform, "machine", lambda: architecture)
    calls: list[list[str]] = []
    waits: list[float] = []
    monkeypatch.setattr(time, "sleep", waits.append)

    def fake_symlink(path: Path, target: str, *, target_is_directory: bool) -> None:
        assert target_is_directory and target == "/Applications"
        path.write_text(target)

    def fake_run(
        command: list[str],
        *,
        check: bool,
        capture_output: bool = False,
        text: bool = False,
        timeout: float | None = None,
    ) -> subprocess.CompletedProcess[bytes] | None:
        assert check
        calls.append(command)
        if command[:2] == ["ditto", "-c"]:
            Path(command[-1]).write_bytes(b"sparkle update archive")
        elif command[0] == "ditto":
            shutil.copytree(command[1], command[2])
        elif command[:2] == ["hdiutil", "create"]:
            staging = Path(command[command.index("-srcfolder") + 1])
            assert (staging / "iOpenPod.app/Contents/MacOS/iOpenPod").read_bytes() == (
                executable.read_bytes()
            )
            assert (staging / "Applications").read_text() == "/Applications"
            assert (staging / ".background/background.png").read_bytes() == (
                artwork / "dmg-background.png"
            ).read_bytes()
            assert command[command.index("-format") + 1] == "UDRW"
            Path(command[-1]).write_bytes(b"disk image")
        elif command[:2] == ["hdiutil", "attach"]:
            assert command[command.index("-readwrite") + 1] == "-noverify"
        elif command[:2] == ["hdiutil", "resize"]:
            assert command[command.index("-size") + 1] == "21m"
        elif command[0] == "osascript":
            assert capture_output and text and timeout == 60
            assert command[1] == str(artwork / "dmg-layout.applescript")
            attach = next(call for call in calls if call[:2] == ["hdiutil", "attach"])
            assert command[2:] == [attach[attach.index("-mountpoint") + 1]]
            if finder_state == "timeout":
                raise subprocess.TimeoutExpired(command, 60)
            if finder_state == "denied":
                raise subprocess.CalledProcessError(
                    1,
                    command,
                    stderr="Not authorized to send Apple events to Finder. (-1743)",
                )
            if finder_state == "missing" or (
                finder_state == "late"
                and sum(call[0] == "osascript" for call in calls) == 1
            ):
                raise subprocess.CalledProcessError(
                    1,
                    command,
                    stderr=f'Finder got an error: Can\u2019t get disk "iOpenPod {package_app.project_version()}". (-1728)',
                )
            Path(command[2], ".DS_Store").write_bytes(b"Finder layout")
        elif command[:2] == ["hdiutil", "detach"]:
            if Path(command[2], ".DS_Store").exists():
                assert Path(command[2], ".DS_Store").read_bytes() == b"Finder layout"
            if finder_state == "detach-race":
                if sum(call[:2] == ["hdiutil", "detach"] for call in calls) == 1:
                    raise subprocess.CalledProcessError(16, command)
                raise subprocess.CalledProcessError(1, command)
        elif command[:2] == ["hdiutil", "info"]:
            assert finder_state == "detach-race" and capture_output and timeout == 30
            writable = next(
                call[-1] for call in calls if call[:2] == ["hdiutil", "attach"]
            )
            images = (
                [
                    {
                        "image-path": writable,
                        "system-entities": [{"dev-entry": "/dev/disk4"}],
                    }
                ]
                if sum(call[:2] == ["hdiutil", "info"] for call in calls) == 1
                else []
            )
            return subprocess.CompletedProcess(
                command, 0, stdout=plistlib.dumps({"images": images})
            )
        elif command[:2] == ["hdiutil", "convert"]:
            assert command[command.index("-format") + 1] == "UDZO"
            Path(command[-1]).write_bytes(b"compressed disk image")
        else:
            assert command[:2] == ["hdiutil", "verify"]
            assert Path(command[-1]).is_file()
        return None

    monkeypatch.setattr(Path, "symlink_to", fake_symlink)
    monkeypatch.setattr(subprocess, "run", fake_run)
    if finder_state in {"missing", "denied", "timeout"}:
        error_type = (
            subprocess.TimeoutExpired
            if finder_state == "timeout"
            else subprocess.CalledProcessError
        )
        with pytest.raises(error_type):
            package_app.archive()
        assert calls[-1][:2] == ["hdiutil", "detach"]
        assert not any(command[:2] == ["hdiutil", "convert"] for command in calls)
        assert not list((tmp_path / "dist").glob("*.dmg*"))
        assert sum(command[0] == "osascript" for command in calls) == (
            10 if finder_state == "missing" else 1
        )
        assert waits == ([2] * 9 if finder_state == "missing" else [])
        return
    archive = package_app.archive()
    version = package_app.project_version()
    assert archive.name == f"iOpenPod-{version}-sparkle-update-macOS-{architecture}.zip"
    dmg = archive.parent / f"iOpenPod-{version}-macOS-{architecture}.dmg"

    assert archive.is_file() and dmg.is_file()
    assert waits == (
        [2] if finder_state == "late" else [1] if finder_state == "detach-race" else []
    )
    assert [command[:2] for command in calls] == [
        ["ditto", "-c"],
        ["ditto", str(app)],
        ["hdiutil", "create"],
        ["hdiutil", "resize"],
        ["hdiutil", "attach"],
        *(
            [["osascript", str(artwork / "dmg-layout.applescript")]]
            * (2 if finder_state == "late" else 1)
        ),
        ["hdiutil", "detach"],
        *(
            [
                ["hdiutil", "info"],
                ["hdiutil", "detach"],
                ["hdiutil", "info"],
            ]
            if finder_state == "detach-race"
            else []
        ),
        ["hdiutil", "convert"],
        ["hdiutil", "verify"],
    ]
    assert dmg.with_name(dmg.name + ".sha256").read_text() == (
        f"{hashlib.sha256(dmg.read_bytes()).hexdigest()}  {dmg.name}\n"
    )


@pytest.mark.parametrize(
    "failures,returncode,expected_attempts",
    [(0, 16, 1), (1, 16, 2), (5, 16, 5), (1, 1, 1)],
)
def test_macos_detach_retries_only_busy_images(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failures: int,
    returncode: int,
    expected_attempts: int,
) -> None:
    calls: list[list[str]] = []
    waits: list[float] = []

    def detach(command: list[str], *, check: bool, timeout: int) -> None:
        assert check and timeout == 30
        assert command == ["hdiutil", "detach", str(tmp_path)]
        calls.append(command)
        if len(calls) <= failures:
            raise subprocess.CalledProcessError(returncode, command)

    monkeypatch.setattr(subprocess, "run", detach)
    monkeypatch.setattr(time, "sleep", waits.append)
    if failures >= expected_attempts:
        with pytest.raises(subprocess.CalledProcessError):
            package_app.detach_macos_image(tmp_path)
    else:
        package_app.detach_macos_image(tmp_path)
    assert len(calls) == expected_attempts
    assert waits == [2**attempt for attempt in range(expected_attempts - 1)]


@pytest.mark.parametrize("still_attached", [False, True])
def test_macos_detach_handles_mountpoint_disappearing_after_busy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, still_attached: bool
) -> None:
    image = tmp_path / "writable.dmg"
    mountpoint = tmp_path / "mounted"
    commands: list[list[str]] = []
    waits: list[float] = []

    def fake_run(
        command: list[str],
        *,
        check: bool,
        timeout: int | None = None,
        capture_output: bool = False,
    ) -> subprocess.CompletedProcess[bytes] | None:
        commands.append(command)
        if command[:2] == ["hdiutil", "detach"]:
            assert check and timeout == 30
            if sum(call[:2] == ["hdiutil", "detach"] for call in commands) == 1:
                raise subprocess.CalledProcessError(
                    16, command, stderr=b"Resource busy"
                )
            raise subprocess.CalledProcessError(
                1, command, stderr=b"No such file or directory"
            )
        assert command == ["hdiutil", "info", "-plist"]
        assert check and capture_output
        images = (
            [
                {
                    "image-path": str(image),
                    "system-entities": [{"dev-entry": "/dev/disk4"}],
                }
            ]
            if sum(call[:2] == ["hdiutil", "info"] for call in commands) == 1
            or still_attached
            else []
        )
        return subprocess.CompletedProcess(
            command, 0, stdout=plistlib.dumps({"images": images})
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(time, "sleep", waits.append)
    if still_attached:
        with pytest.raises(subprocess.CalledProcessError):
            package_app.detach_macos_image(mountpoint, image)
    else:
        package_app.detach_macos_image(mountpoint, image)
    assert commands == [
        ["hdiutil", "detach", str(mountpoint)],
        ["hdiutil", "info", "-plist"],
        ["hdiutil", "detach", "/dev/disk4"],
        ["hdiutil", "info", "-plist"],
    ]
    assert waits == [1]


@pytest.mark.parametrize("status,expected_calls", [(15700, 1), (122, 0), (5, 0)])
def test_windows_store_identity_is_not_replaced(
    status: int,
    expected_calls: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ctypes

    from iOpenPod.app import app

    calls: list[str] = []

    def set_identity(value: str) -> int:
        calls.append(value)
        return 0

    def get_package_name_status(_length: object, _buffer: object) -> int:
        return status

    fake = SimpleNamespace(
        kernel32=SimpleNamespace(GetCurrentPackageFullName=get_package_name_status),
        shell32=SimpleNamespace(SetCurrentProcessExplicitAppUserModelID=set_identity),
    )
    monkeypatch.setattr(ctypes, "windll", fake, raising=False)
    monkeypatch.setattr(app, "sys", SimpleNamespace(platform="win32"))
    app._set_windows_app_user_model_id()  # pyright: ignore[reportPrivateUsage]
    assert len(calls) == expected_calls


@pytest.mark.parametrize(
    "option", ["--smoke-test-report", "--smoke-test-phase-runtime"]
)
def test_smoke_report_requires_smoke_mode(option: str) -> None:
    with pytest.raises(SystemExit) as result:
        entrypoint.main([option, "unused.txt"])
    assert result.value.code == 2
