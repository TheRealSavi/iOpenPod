"""Online artwork search feeds the ordinary crop and apply path."""

from collections.abc import Callable
from io import BytesIO

import pytest
from PIL import Image
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
)
from tests.iOpenPod.app.test_library_write_controller import wait_for
from tests.iOpenPod.GUI.application_shell_test_support import APPLICATION

from iOpenPod.app.artwork_search import (
    ArtworkSearchController,
    ArtworkSearchError,
    ArtworkSearchResult,
    ArtworkSearchSource,
    MusicBrainzRateLimit,
    inspect_artwork_bytes,
)
from iOpenPod.GUI.dialogs import artwork_editor
from iOpenPod.GUI.dialogs.artwork_editor import ArtworkCropDialog, ArtworkEditor
from iOpenPod.GUI.dialogs.artwork_search import ArtworkSearchDialog
from iPodDB.library import Track, TrackChapter

_ART100 = "https://is1-ssl.mzstatic.com/image/thumb/a/100x100bb.jpg"
_TRACKS = (
    Track(1, "One", "Artist", "Album", 30_000, album_artist="Band"),
    Track(2, "Two", "Guest", "Album", 30_000, album_artist="Band"),
)


def _jpeg(width: int, height: int) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (width, height), (200, 10, 10)).save(buffer, "JPEG")
    return buffer.getvalue()


def _fetch(
    *, musicbrainz: bool = True
) -> Callable[[str, int, str, Callable[[], None]], bytes]:
    def fetch(
        url: str, limit: int, accept: str, checkpoint: Callable[[], None]
    ) -> bytes:
        del limit, accept
        checkpoint()
        if url.startswith("https://itunes.apple.com/search"):
            return (
                b'{"results": [{"collectionName": "Album", "artistName": "Band", '
                b'"artworkUrl100": "' + _ART100.encode() + b'"}]}'
            )
        if url.startswith("https://musicbrainz.org/") and musicbrainz:
            return b'{"releases": []}'
        if "1200x1200bb" in url:
            return _jpeg(1200, 1000)
        raise ArtworkSearchError("unavailable")

    return fetch


def _dialog(
    text: str = "Album Band", **options: bool
) -> tuple[ArtworkSearchDialog, ArtworkSearchController]:
    controller = ArtworkSearchController(
        fetch=_fetch(**options), rate_limit=MusicBrainzRateLimit(0)
    )
    return ArtworkSearchDialog(text, controller=controller), controller


def _children(
    dialog: ArtworkSearchDialog,
) -> tuple[QLineEdit, QPushButton, QListWidget, QLabel, QPushButton]:
    query = dialog.findChild(QLineEdit, "artworkSearchQuery")
    search = dialog.findChild(QPushButton, "artworkSearchButton")
    grid = dialog.findChild(QListWidget, "artworkSearchResults")
    status = dialog.findChild(QLabel, "artworkSearchStatus")
    use = dialog.findChild(QPushButton, "useSearchedArtwork")
    assert query and search and grid and status and use
    return query, search, grid, status, use


def test_prefilled_dialog_searches_on_open_and_keyboard_picks_a_result() -> None:
    dialog, controller = _dialog(musicbrainz=False)
    query, search, grid, status, use = _children(dialog)
    try:
        assert query.text() == "Album Band"
        assert status.text() == "Searching…"
        assert not use.isEnabled()
        dialog.show()
        APPLICATION.processEvents()
        assert controller.busy
        assert search.text() == "Stop"
        wait_for(lambda: not controller.busy)
        APPLICATION.processEvents()

        assert grid.count() == 1
        assert grid.item(0).text() == "1200 × 1000 px\niTunes"  # noqa: RUF001
        assert grid.item(0).toolTip() == "Album — Band"
        assert status.text() == "1 result found. MusicBrainz could not be reached."
        assert use.isEnabled()
        assert dialog.selected_result is None

        grid.setFocus()
        QTest.keyClick(grid, Qt.Key.Key_Return)
        assert dialog.result() == QDialog.DialogCode.Accepted
        result = dialog.selected_result
        assert result is not None
        assert (result.width, result.height) == (1200, 1000)
    finally:
        dialog.close()


def test_empty_prefill_sends_nothing_until_the_user_searches() -> None:
    requests: list[str] = []

    def fetch(
        url: str, limit: int, accept: str, checkpoint: Callable[[], None]
    ) -> bytes:
        requests.append(url)
        raise ArtworkSearchError("offline")

    controller = ArtworkSearchController(
        fetch=fetch, rate_limit=MusicBrainzRateLimit(0)
    )
    dialog = ArtworkSearchDialog("", controller=controller)
    query, search, _grid, status, _use = _children(dialog)
    try:
        dialog.show()
        for _ in range(5):
            APPLICATION.processEvents()
        assert not controller.busy
        assert requests == []
        assert not search.isEnabled()
        assert status.text() == "Edit the search text, then choose Search."
        query.setText("Album")
        QTest.keyClick(query, Qt.Key.Key_Return)
        assert controller.busy
        wait_for(lambda: not controller.busy)
        assert requests[0].startswith("https://itunes.apple.com/search?")
    finally:
        dialog.reject()


def test_dialog_reports_empty_and_unavailable_searches() -> None:
    dialog, controller = _dialog("")
    _query, _search, grid, status, _use = _children(dialog)
    try:
        dialog._finished(())
        assert status.text() == "No artwork found. Try different search text."
        dialog._finished(tuple(ArtworkSearchSource))
        assert status.text() == (
            "Artwork search is unavailable. Check your connection and try again."
        )
        dialog._finished((ArtworkSearchSource.ITUNES,))
        assert status.text() == (
            "No artwork found. Try different search text. iTunes could not be reached."
        )
        assert grid.count() == 0
    finally:
        dialog.reject()
    assert controller._closed


def test_stop_cancels_and_closing_shuts_down_the_search() -> None:
    dialog, controller = _dialog()
    _query, search, _grid, status, _use = _children(dialog)
    try:
        search.click()
        assert controller.busy
        search.click()
        assert not controller.busy
        assert status.text() == "Search stopped."
        assert search.text() == "Search"
        APPLICATION.processEvents()
        assert not controller.busy, "the pending auto-search must not restart"
    finally:
        dialog.reject()
    assert controller._closed


def test_find_online_button_follows_choose_rules() -> None:
    editor = ArtworkEditor(_TRACKS, ())
    try:
        find = editor.findChild(QPushButton, "findTrackArtworkOnline")
        choose = editor.findChild(QPushButton, "chooseTrackArtwork")
        assert find is not None and choose is not None
        assert find.text() == "Find Artwork Online…"
        assert find.isEnabled() and choose.isEnabled()
        editor._import_busy_changed(True)
        assert not find.isEnabled()
        editor._import_busy_changed(False)
        assert find.isEnabled()
        editor.set_chapters((TrackChapter("First section", 5_000),))
        assert editor.select_chapter(5_000)
        assert not find.isEnabled() and not choose.isEnabled()
    finally:
        editor.shutdown()


def test_picked_result_reaches_the_crop_and_apply_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _jpeg(1600, 1200)
    width, height, thumbnail = inspect_artwork_bytes(payload)
    result = ArtworkSearchResult(
        ArtworkSearchSource.MUSICBRAINZ,
        "Album",
        "Band",
        width,
        height,
        payload,
        thumbnail,
    )
    opened: list[str] = []

    class _PickingDialog:
        def __init__(self, text: str, parent: object) -> None:
            opened.append(text)
            self.selected_result = result

        def exec(self) -> int:
            return QDialog.DialogCode.Accepted.value

        def deleteLater(self) -> None:
            opened.append("deleted")

    cropped: list[tuple[int, int]] = []

    def accept_crop(dialog: ArtworkCropDialog) -> int:
        cropped.append((dialog._canvas._image.width(), dialog._canvas._image.height()))
        return QDialog.DialogCode.Accepted.value

    monkeypatch.setattr(artwork_editor, "ArtworkSearchDialog", _PickingDialog)
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda *args: warnings.append(str(args[-1])),
    )
    monkeypatch.setattr(ArtworkCropDialog, "exec", accept_crop)
    editor = ArtworkEditor(_TRACKS, ())
    try:
        find = editor.findChild(QPushButton, "findTrackArtworkOnline")
        assert find is not None
        find.click()
        assert opened == ["Album Band", "deleted"]
        wait_for(lambda: not editor.busy)
        assert warnings == []
        assert cropped == [(1600, 1200)]
        edit = editor.edit()
        assert edit is not None and edit.pixels is not None
        assert (edit.pixels.width, edit.pixels.height) == (1200, 1200)
        assert editor._source_label == "MusicBrainz: Album"
    finally:
        editor.shutdown()


def test_each_search_dialog_is_deleted_after_use(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started: list[str] = []
    monkeypatch.setattr(
        ArtworkSearchController, "start", lambda _c, t: started.append(t)
    )
    monkeypatch.setattr(
        ArtworkSearchDialog, "exec", lambda _d: QDialog.DialogCode.Rejected.value
    )
    editor = ArtworkEditor(_TRACKS, ())
    try:
        find = editor.findChild(QPushButton, "findTrackArtworkOnline")
        assert find is not None
        find.click()
        find.click()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert editor.findChildren(ArtworkSearchDialog) == []
    finally:
        editor.shutdown()
