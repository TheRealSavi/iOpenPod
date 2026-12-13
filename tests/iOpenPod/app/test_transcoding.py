"""Device policy and real media conversion run before any device publication."""

from __future__ import annotations

import base64
import io
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

import mutagen
import pytest
from mutagen.mp3 import MP3
from PIL import Image

from device_registry import DEFAULT_DEVICE_REGISTRY
from device_registry.data.catalog import DEFAULT_CATALOG
from iOpenPod.app.artwork_policy import rockbox_artwork
from iOpenPod.app.media import MediaInspectionError, MediaInspector, MediaTag
from iOpenPod.app.media.progress import MediaPreparationPhase, MediaPreparationProgress
from iOpenPod.app.media.stream_selection import MediaStreamSelection
from iOpenPod.app.media.transcoding import (
    BitrateMode,
    LossyEncoder,
    MediaTranscoder,
    TranscodeQuality,
    TranscodeSettings,
    VideoEncoding,
    compatible_audio,
    compatible_video,
    enrich_source_metadata,
    resolve_transcode,
)
from iPodDB.library import ArtworkPixels, AudioEncoding, MediaKind, Track, TrackMetadata
from storage import HostPath, capture_host_file
from storage.host_tools import find_host_executable
from storage.media_processing import MediaToolError, MediaWorkspace

if TYPE_CHECKING:
    from collections.abc import Callable

    from device_registry import DeviceProfile
    from storage import CapturedHostFile

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "media"


class _MutagenReader(Protocol):
    """The file-like read operation used from Mutagen's untyped API."""

    def File(self, filething: io.BytesIO) -> Any: ...


@pytest.fixture
def profile() -> DeviceProfile:
    return next(
        p for p in DEFAULT_CATALOG.profiles if p.capabilities.audio.supports_alac
    )


@pytest.fixture(
    params=sorted(
        {
            p.display_name
            for p in DEFAULT_CATALOG.profiles
            if p.capabilities.video.supported
        }
    )
)
def video_profile(request: pytest.FixtureRequest) -> DeviceProfile:
    return next(p for p in DEFAULT_CATALOG.profiles if p.display_name == request.param)


def source(tmp_path: Path, filename: str) -> HostPath:
    path = tmp_path / filename
    path.write_bytes(base64.decodebytes((FIXTURES / f"{filename}.b64").read_bytes()))
    return HostPath(path)


@pytest.fixture
def transcoder() -> MediaTranscoder:
    if any(shutil.which(tool) is None for tool in ("ffmpeg", "ffprobe", "fpcalc")):
        pytest.skip("Actual media preparation needs FFmpeg, FFprobe and fpcalc")
    return MediaTranscoder()


def test_all_missing_tools_are_reported_together(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing_tool(_name: str) -> None:
        return None

    monkeypatch.setattr("storage.media_processing.find_host_executable", missing_tool)
    with pytest.raises(MediaToolError, match="ffmpeg, ffprobe") as error:
        MediaTranscoder().preflight(checkpoint=lambda: None)
    assert error.value.code == "media.tools_missing"
    assert "PATH" in str(error.value)
    assert "No device changes" in str(error.value)


def test_fpcalc_is_not_a_dependency_of_media_preparation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    native = find_host_executable
    if not native("ffmpeg") or not native("ffprobe"):
        pytest.skip("FFmpeg and FFprobe are required")

    def without_fpcalc(name: str) -> str | None:
        return None if name == "fpcalc" else native(name)

    monkeypatch.setattr("storage.media_processing.find_host_executable", without_fpcalc)
    assert MediaTranscoder().preflight(checkpoint=lambda: None).fpcalc is None


def test_multiple_audio_editions_select_default_and_remux_compatible_audio(
    tmp_path: Path, profile: DeviceProfile
) -> None:
    observed = MediaInspector().inspect(
        source(tmp_path, "tone.m4a"), checkpoint=lambda: None
    )
    audio = observed.audio_streams[0]
    observed = replace(
        observed,
        streams=(
            replace(audio, index=4, default=False),
            replace(audio, index=8, default=True),
        ),
    )
    assert compatible_audio(observed, profile) is None
    plan = resolve_transcode(observed, profile, TranscodeSettings(), frozenset())
    assert plan.output_arguments == (
        "-map",
        "0:8",
        "-c:a",
        "copy",
        "-vn",
        "-map_metadata:s:0",
        "0:s:8",
        "-disposition:a:0",
        "default",
    )
    assert "default" in plan.warnings[0]


@pytest.mark.parametrize("filename", ["tone.mp3", "tone.m4a", "lossless.m4a"])
def test_compatible_copy_preserves_exact_bytes_and_cleans_temporary_files(
    tmp_path: Path, profile: DeviceProfile, transcoder: MediaTranscoder, filename: str
) -> None:
    original = source(tmp_path, filename)
    with transcoder.prepare(
        original, profile, TranscodeSettings(), checkpoint=lambda: None
    ) as result:
        captured = Path(result.source)
        assert captured.read_bytes() == Path(original).read_bytes()
        assert not result.was_transcoded
        assert compatible_audio(result.inspection, profile) is result.encoding
        with capture_host_file(result.source, checkpoint=lambda: None) as recaptured:
            assert recaptured.fingerprint == result.inspection.fingerprint
    assert not captured.exists()
    assert Path(original).exists()


def test_high_resolution_surround_lossless_becomes_verified_stereo_alac(
    tmp_path: Path, profile: DeviceProfile, transcoder: MediaTranscoder
) -> None:
    with transcoder.prepare(
        source(tmp_path, "surround.flac"),
        profile,
        TranscodeSettings(normalize_44100=True),
        checkpoint=lambda: None,
    ) as result:
        assert result.was_transcoded
        assert result.encoding is AudioEncoding.ALAC
        audio = result.inspection.audio_streams[0]
        assert (audio.sample_rate_hz, audio.channels, audio.bits_per_raw_sample) == (
            44100,
            2,
            16,
        )
        assert len(result.warnings) == 3


def test_preparation_reports_ffmpeg_time_for_conversion_and_verification(
    tmp_path: Path, profile: DeviceProfile, transcoder: MediaTranscoder
) -> None:
    updates: list[MediaPreparationProgress] = []
    with transcoder.prepare(
        source(tmp_path, "surround.flac"),
        profile,
        TranscodeSettings(normalize_44100=True),
        checkpoint=lambda: None,
        progress=updates.append,
    ):
        pass
    measured = [event for event in updates if event.processed_seconds is not None]
    assert measured, "FFmpeg progress must reach callers before preparation completes"
    assert {event.phase for event in measured} == {
        MediaPreparationPhase.CONVERTING,
        MediaPreparationPhase.VERIFYING,
    }
    assert all(
        event.duration_seconds is not None and event.duration_seconds > 0
        for event in measured
    )


def test_conversion_and_verification_request_low_priority(
    tmp_path: Path,
    profile: DeviceProfile,
    transcoder: MediaTranscoder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from iOpenPod.app.media import transcoding
    from storage import media_processing

    requested: list[bool] = []
    real = media_processing.run_media_tool

    def record(*args: Any, **kwargs: Any) -> Any:
        requested.append(kwargs.get("low_priority", False))
        return real(*args, **kwargs)

    monkeypatch.setattr(transcoding, "run_media_tool", record)
    with transcoder.prepare(
        source(tmp_path, "surround.flac"),
        profile,
        TranscodeSettings(normalize_44100=True),
        checkpoint=lambda: None,
    ):
        pass
    assert len(requested) >= 2 and all(requested)


def test_spoken_word_overrides_lossless_and_encodes_mono_at_selected_bitrate(
    tmp_path: Path, profile: DeviceProfile, transcoder: MediaTranscoder
) -> None:
    settings = TranscodeSettings(
        lossy_encoder=LossyEncoder.MP3,
        bitrate_mode=BitrateMode.CBR,
        spoken_word_bitrate_kbps=48,
    )
    with transcoder.prepare(
        source(tmp_path, "lossless.m4a"),
        profile,
        settings,
        spoken_word=True,
        checkpoint=lambda: None,
    ) as result:
        assert result.encoding is AudioEncoding.MP3
        assert result.inspection.audio_streams[0].channels == 1
        assert result.inspection.audio_streams[0].bitrate_bps == 48000


@pytest.mark.parametrize("spoken_word", [False, True])
def test_lossy_reencoding_does_not_generate_a_routine_warning(
    tmp_path: Path, profile: DeviceProfile, spoken_word: bool
) -> None:
    inspection = MediaInspector().inspect(
        source(tmp_path, "tone.mp3"), checkpoint=lambda: None
    )
    plan = resolve_transcode(
        inspection,
        profile,
        TranscodeSettings(retranscode_lossy=not spoken_word),
        frozenset(("aac",)),
        spoken_word=spoken_word,
    )
    assert plan.requires_transcode
    assert plan.warnings == ()


def test_encoder_options_and_auto_policy_use_only_available_encoders(
    tmp_path: Path, profile: DeviceProfile, transcoder: MediaTranscoder
) -> None:
    inspection = MediaInspector().inspect(
        source(tmp_path, "tone.wav"), checkpoint=lambda: None
    )
    auto = resolve_transcode(
        inspection,
        profile,
        TranscodeSettings(lossless_to_lossy=True),
        frozenset(("aac", "libmp3lame", "libfdk_aac")),
    )
    assert "libfdk_aac" in auto.output_arguments
    assert "aac_low" in auto.output_arguments
    manual = resolve_transcode(
        inspection,
        profile,
        TranscodeSettings(
            lossless_to_lossy=True,
            lossy_encoder=LossyEncoder.MP3,
            bitrate_mode=BitrateMode.ABR,
            bitrate_kbps=128,
        ),
        frozenset(("libmp3lame",)),
    )
    assert manual.output_arguments[manual.output_arguments.index("-abr") + 1] == "1"
    with pytest.raises(MediaToolError, match="selected encoder"):
        resolve_transcode(
            inspection,
            profile,
            TranscodeSettings(
                lossless_to_lossy=True, lossy_encoder=LossyEncoder.FDK_AAC
            ),
            frozenset(("aac",)),
        )


def test_audio_toolbox_aac_does_not_receive_native_aac_profile_option(
    tmp_path: Path, profile: DeviceProfile
) -> None:
    inspection = MediaInspector().inspect(
        source(tmp_path, "tone.wav"), checkpoint=lambda: None
    )

    plan = resolve_transcode(
        inspection,
        profile,
        TranscodeSettings(
            lossless_to_lossy=True,
            lossy_encoder=LossyEncoder.AAC_AT,
            bitrate_mode=BitrateMode.CBR,
        ),
        frozenset(("aac_at",)),
    )

    assert "aac_at" in plan.output_arguments
    assert "-aac_at_mode" in plan.output_arguments
    assert "-profile:a" not in plan.output_arguments


def test_normalization_only_downsamples_above_44100_and_wav_setting_controls_passthrough(
    tmp_path: Path, profile: DeviceProfile, transcoder: MediaTranscoder
) -> None:
    inspection = MediaInspector().inspect(
        source(tmp_path, "tone.wav"), checkpoint=lambda: None
    )
    lower = replace(
        inspection,
        streams=(replace(inspection.audio_streams[0], sample_rate_hz=22050),),
    )
    plan = resolve_transcode(
        lower,
        profile,
        TranscodeSettings(wav_aiff_to_alac=False, normalize_44100=True),
        frozenset(("alac",)),
    )
    assert not plan.requires_transcode
    assert plan.sample_rate_hz == 22050


def test_failure_inside_output_context_always_removes_host_staging(
    tmp_path: Path, profile: DeviceProfile, transcoder: MediaTranscoder
) -> None:
    prepared: Path | None = None
    with (
        pytest.raises(RuntimeError, match="cancelled"),
        transcoder.prepare(
            source(tmp_path, "tone.wav"),
            profile,
            TranscodeSettings(),
            checkpoint=lambda: None,
        ) as result,
    ):
        prepared = Path(result.source)
        assert prepared.exists()
        raise RuntimeError("cancelled")
    assert prepared is not None
    assert not prepared.exists()


def test_settings_reject_unsupported_bitrate_modes() -> None:
    with pytest.raises(ValueError, match="does not support"):
        TranscodeSettings(
            lossy_encoder=LossyEncoder.FDK_AAC, bitrate_mode=BitrateMode.ABR
        )


@pytest.mark.parametrize("filename", ["silent.mp4", "source.mkv"])
def test_video_output_is_verified_against_model_specific_limits(
    tmp_path: Path, transcoder: MediaTranscoder, filename: str
) -> None:
    profile = next(
        p for p in DEFAULT_CATALOG.profiles if p.capabilities.video.supported
    )
    with transcoder.prepare(
        source(tmp_path, filename),
        profile,
        TranscodeSettings(),
        checkpoint=lambda: None,
    ) as prepared:
        assert prepared.encoding is VideoEncoding.MP4
        assert compatible_video(prepared.inspection, profile)
        assert prepared.inspection.audio_streams == ()


def test_lossless_preference_is_preserved_when_device_cannot_play_alac(
    tmp_path: Path, profile: DeviceProfile, transcoder: MediaTranscoder
) -> None:
    profile = replace(
        profile,
        capabilities=replace(
            profile.capabilities,
            audio=replace(profile.capabilities.audio, supports_alac=False),
        ),
    )
    with transcoder.prepare(
        source(tmp_path, "surround.flac"),
        profile,
        TranscodeSettings(),
        checkpoint=lambda: None,
    ) as prepared:
        assert prepared.encoding is AudioEncoding.WAV
        assert any("Preserved lossless" in message for message in prepared.warnings)


def test_rockbox_tags_and_lyrics_are_written_to_private_copy_and_reverified(
    tmp_path: Path, profile: DeviceProfile, transcoder: MediaTranscoder
) -> None:
    original = source(tmp_path, "tone.mp3")
    before = Path(original).read_bytes()
    track = Track(
        1,
        "Reviewed title",
        "Reviewed artist",
        "Reviewed album",
        250,
        metadata=TrackMetadata(lyrics="Reviewed lyrics", composer="Composer"),
    )
    with transcoder.prepare(
        original,
        profile,
        TranscodeSettings(),
        metadata=track,
        rockbox_metadata=True,
        checkpoint=lambda: None,
    ) as prepared:
        tagged = cast("Callable[[io.BytesIO], Any]", MP3)(
            io.BytesIO(Path(prepared.source).read_bytes())
        )
        assert tagged.tags is not None
        assert str(tagged.tags["TIT2"]) == "Reviewed title"
        assert str(tagged.tags["TCOM"]) == "Composer"
        assert str(tagged.tags.getall("USLT")[0].text) == "Reviewed lyrics"
        assert (
            prepared.inspection.fingerprint.sha256
            != prepared.original_fingerprint.sha256
        )
    assert Path(original).read_bytes() == before


@pytest.mark.parametrize("filename", ("tone.mp3", "tone.m4a"))
def test_rockbox_artwork_is_added_after_media_preparation(
    tmp_path: Path, transcoder: MediaTranscoder, filename: str
) -> None:
    mini = DEFAULT_DEVICE_REGISTRY.profile_for_model_number("M9802")
    assert mini is not None
    track = Track(1, "Reviewed title", "Reviewed artist", "Reviewed album", 250)
    compact = rockbox_artwork(
        mini,
        ArtworkPixels(240, 240, bytes((30, 80, 140)) * (240 * 240)),
    )

    with transcoder.prepare(
        source(tmp_path, filename),
        mini,
        TranscodeSettings(),
        metadata=track,
        rockbox_metadata=True,
        checkpoint=lambda: None,
    ) as prepared:
        tagged = transcoder.embed_artwork(
            prepared, track, compact, checkpoint=lambda: None
        )
        tags = cast("_MutagenReader", mutagen).File(
            io.BytesIO(Path(tagged.source).read_bytes())
        )
        assert tags.tags is not None
        cover = (
            tags.tags.getall("APIC")[0].data
            if filename.endswith(".mp3")
            else tags.tags["covr"][0]
        )
        with Image.open(io.BytesIO(cover)) as image:
            assert image.size == (120, 120)
            assert image.mode == "L"
        assert tagged.inspection.fingerprint.size == Path(tagged.source).stat().st_size


def test_video_and_audio_are_converted_together_and_fully_decoded(
    tmp_path: Path, transcoder: MediaTranscoder, video_profile: DeviceProfile
) -> None:
    path = tmp_path / "high-profile.mkv"
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg is not None
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=640x480:r=60",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=1000:sample_rate=48000",
            "-t",
            "1",
            "-c:v",
            "libx264",
            "-profile:v",
            "high",
            "-c:a",
            "libmp3lame",
            str(path),
        ],
        check=True,
        capture_output=True,
    )
    observed = MediaInspector().inspect(HostPath(path), checkpoint=lambda: None)
    caps = video_profile.capabilities.video
    for quality in TranscodeQuality:
        plan = resolve_transcode(
            observed,
            video_profile,
            TranscodeSettings(quality=quality),
            frozenset(("libx264", "aac")),
        )
        args = plan.output_arguments
        assert args[args.index("-preset") + 1] == "medium"
        assert args[args.index("-crf") + 1] == "23"
        assert "-b:v" not in args
        assert args[args.index("-level:v") + 1] == caps.h264_level
        assert args[args.index("-maxrate") + 1] == f"{caps.max_bitrate_kbps}k"
        assert args[args.index("-bufsize") + 1] == f"{caps.max_bitrate_kbps * 2}k"
        assert not any(
            "Prepared H.264 Baseline video" in warning for warning in plan.warnings
        )
    with transcoder.prepare(
        HostPath(path),
        video_profile,
        TranscodeSettings(normalize_44100=True),
        checkpoint=lambda: None,
    ) as prepared:
        assert compatible_video(prepared.inspection, video_profile)
        assert prepared.inspection.audio_streams[0].codec == "aac"
        assert prepared.inspection.audio_streams[0].sample_rate_hz == 44100
        assert prepared.inspection.video_streams[0].frame_rate == caps.max_fps
        assert prepared.was_transcoded
        # A compatible result can be copied on the next Sync without an encoder.
        assert not resolve_transcode(
            prepared.inspection,
            video_profile,
            TranscodeSettings(),
            frozenset(),
        ).requires_transcode


def test_video_with_multiple_streams_selects_marked_defaults(
    tmp_path: Path, video_profile: DeviceProfile
) -> None:
    video_inspection = MediaInspector().inspect(
        source(tmp_path, "source.mkv"), checkpoint=lambda: None
    )
    audio_inspection = MediaInspector().inspect(
        source(tmp_path, "tone.wav"), checkpoint=lambda: None
    )
    video = video_inspection.video_streams[0]
    audio = audio_inspection.audio_streams[0]
    observed = replace(
        video_inspection,
        streams=(
            replace(video, index=10, default=False),
            replace(video, index=11, default=True),
            replace(audio, index=12, default=False),
            replace(audio, index=13, default=True),
        ),
    )

    plan = resolve_transcode(
        observed,
        video_profile,
        TranscodeSettings(),
        frozenset(("libx264", "aac")),
    )

    assert plan.output_arguments[:2] == ("-map", "0:11")
    assert "0:13" in plan.output_arguments
    assert any("selected the default video stream" in w for w in plan.warnings)
    assert any("selected the default audio stream" in w for w in plan.warnings)


def test_video_is_rejected_for_an_ipod_without_video_support(
    tmp_path: Path, profile: DeviceProfile, transcoder: MediaTranscoder
) -> None:
    assert not profile.capabilities.video.supported
    observed = MediaInspector().inspect(
        source(tmp_path, "source.mkv"), checkpoint=lambda: None
    )
    with pytest.raises(MediaInspectionError, match="cannot play video"):
        resolve_transcode(
            observed,
            profile,
            TranscodeSettings(),
            frozenset(("libx264", "aac")),
        )


def test_source_metadata_enrichment_preserves_reviewed_core_and_carries_lyrics_chapters(
    tmp_path: Path, transcoder: MediaTranscoder
) -> None:
    observed = MediaInspector().inspect(
        source(tmp_path, "chapters-cover.m4a"), checkpoint=lambda: None
    )
    observed = replace(
        observed,
        tags=(
            *observed.tags,
            MediaTag("lyrics-eng", "Source lyrics"),
            MediaTag("composer", "Source composer"),
        ),
    )
    reviewed = Track(
        1, "Normalized title", "Normalized artist", "Normalized album", 250
    )
    enriched = enrich_source_metadata(reviewed, observed)
    assert enriched.title == reviewed.title
    assert enriched.artist == reviewed.artist
    assert enriched.metadata.lyrics == "Source lyrics"
    assert enriched.metadata.composer == "Source composer"
    assert [chapter.start_ms for chapter in enriched.metadata.chapters] == [0, 100]


def test_m4b_content_activates_spoken_settings_before_transcoding(
    tmp_path: Path, profile: DeviceProfile, transcoder: MediaTranscoder
) -> None:
    original = source(tmp_path, "lossless.m4a")
    book = Path(original).with_suffix(".m4b")
    Path(original).rename(book)
    host = Track(1, "Book", "Author", "Book", 250)
    with transcoder.prepare(
        HostPath(book),
        profile,
        TranscodeSettings(),
        metadata=host,
        checkpoint=lambda: None,
    ) as prepared:
        assert prepared.metadata is not None
        assert prepared.metadata.media_kind is MediaKind.AUDIOBOOK
        assert prepared.encoding in (AudioEncoding.AAC, AudioEncoding.MP3)
        assert prepared.inspection.audio_streams[0].channels == 1
        assert prepared.was_transcoded


def damaged_source(
    tmp_path: Path, filename: str, *, fraction: float = 0.12
) -> HostPath:
    """Overwrite a stretch of frames so packets fail to decode, as a scratched
    rip or a bad copy does. Players skip the damage; so must preparation."""
    host = source(tmp_path, filename)
    path = Path(host.path)
    data = bytearray(path.read_bytes())
    start = int(len(data) * 0.6)
    length = int(len(data) * fraction)
    data[start : start + length] = bytes(length)
    path.write_bytes(bytes(data))
    return host


@pytest.mark.parametrize("retranscode_lossy", [False, True])
@pytest.mark.parametrize("select_audio", [False, True])
def test_damaged_source_packet_is_skipped_with_a_warning(
    tmp_path: Path,
    profile: DeviceProfile,
    transcoder: MediaTranscoder,
    retranscode_lossy: bool,
    select_audio: bool,
) -> None:
    original = damaged_source(tmp_path, "tone.mp3")
    observed = MediaInspector().inspect(original, checkpoint=lambda: None)
    selection = (
        MediaStreamSelection(None, observed.audio_streams[0]) if select_audio else None
    )
    with transcoder.prepare(
        original,
        profile,
        TranscodeSettings(retranscode_lossy=retranscode_lossy),
        checkpoint=lambda: None,
        stream_selection=selection,
    ) as result:
        assert result.was_transcoded is (retranscode_lossy or select_audio)
        if not retranscode_lossy and not select_audio:
            assert Path(result.source).read_bytes() == Path(original).read_bytes()
    damage = [warning for warning in result.warnings if "damaged" in warning]
    assert len(damage) == 1
    assert damage[0].startswith("Skipped ")
    assert "damaged packet" in damage[0]


def test_heavily_damaged_copy_is_refused_rather_than_written(
    tmp_path: Path, profile: DeviceProfile, transcoder: MediaTranscoder
) -> None:
    # The bundled fixtures last 0.25 s, inside the duration tolerance, so a longer
    # Track is encoded here and 40% of its frames are destroyed.
    path = tmp_path / "long.mp3"
    encoded = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=44100:duration=6",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "128k",
            str(path),
        ],
        check=False,
        capture_output=True,
    )
    if encoded.returncode != 0:
        pytest.skip("This FFmpeg build has no MP3 encoder for the damaged fixture")
    data = bytearray(path.read_bytes())
    start = len(data) // 2
    length = int(len(data) * 0.4)
    data[start : start + length] = bytes(length)
    path.write_bytes(bytes(data))

    with (
        pytest.raises(MediaInspectionError) as error,
        transcoder.prepare(
            HostPath(path), profile, TranscodeSettings(), checkpoint=lambda: None
        ),
    ):
        pass
    assert error.value.code == "media.source_damaged"
    assert "too damaged" in str(error.value)


def test_undamaged_source_reports_no_skipped_packets(
    tmp_path: Path, profile: DeviceProfile, transcoder: MediaTranscoder
) -> None:
    with transcoder.prepare(
        source(tmp_path, "tone.mp3"),
        profile,
        TranscodeSettings(retranscode_lossy=True),
        checkpoint=lambda: None,
    ) as result:
        assert result.was_transcoded
    assert not any("damaged" in warning for warning in result.warnings)


def test_damaged_encoder_output_is_never_retried_leniently(
    tmp_path: Path,
    profile: DeviceProfile,
    transcoder: MediaTranscoder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tools = transcoder.preflight(checkpoint=lambda: None)
    if "libmp3lame" not in tools.encoders:
        pytest.skip("This FFmpeg build has no MP3 encoder")
    damaged = damaged_source(tmp_path, "tone.mp3")
    damaged_bytes = Path(damaged).read_bytes()
    original_inspect = MediaWorkspace.inspect_output

    def corrupt_output(workspace: MediaWorkspace, output: HostPath) -> CapturedHostFile:
        # Simulate a successful encoder emitting the same bad packet that source
        # recovery accepts. Verification must still reject our own encoded output.
        Path(output).write_bytes(damaged_bytes)
        return original_inspect(workspace, output)

    monkeypatch.setattr(MediaWorkspace, "inspect_output", corrupt_output)
    original = source(tmp_path, "tone.mp3")
    with (
        pytest.raises(MediaToolError, match="Header missing"),
        transcoder.prepare(
            original,
            profile,
            TranscodeSettings(retranscode_lossy=True, lossy_encoder=LossyEncoder.MP3),
            checkpoint=lambda: None,
            tools=tools,
        ),
    ):
        pass
