"""Choose Track artwork from an online album search the user opened."""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QSize, Qt, QTimer, Slot
from PySide6.QtGui import QIcon, QImage, QKeyEvent, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from iOpenPod.app.artwork_search import (
    ArtworkSearchController,
    ArtworkSearchResult,
    ArtworkSearchSource,
)
from iOpenPod.GUI.presentation.i18n.text import english_count_fallback
from iOpenPod.GUI.widgets.themed_buttons import ActionButton, ActionButtonKind

_ICON_EDGE = 132


class ArtworkSearchDialog(QDialog):
    """Search the prefilled text on open, then return one validated image.

    Choosing Find Artwork Online is the explicit request: a shared Album starts
    the search at once, and empty text waits for the user and sends nothing.
    """

    def __init__(
        self,
        text: str,
        parent: QWidget | None = None,
        *,
        controller: ArtworkSearchController | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("artworkSearchDialog")
        self.setWindowTitle(self.tr("Find Artwork Online"))
        self.resize(720, 600)
        self.setMinimumSize(520, 440)
        self._controller = controller or ArtworkSearchController(self)
        self._results: list[ArtworkSearchResult] = []
        self._searched = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)
        title = QLabel(self.tr("Find Artwork Online"), self)
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        intro = QLabel(
            self.tr(
                "Search iTunes and MusicBrainz for album artwork. "
                "Only the search text is sent."
            ),
            self,
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        row = QHBoxLayout()
        self._query = QLineEdit(text, self)
        self._query.setObjectName("artworkSearchQuery")
        self._query.setClearButtonEnabled(True)
        self._query.setPlaceholderText(self.tr("Album and artist"))
        self._query.setAccessibleName(self.tr("Artwork search text"))
        self._query.returnPressed.connect(self._search_or_stop)
        self._query.textChanged.connect(self._update_buttons)
        row.addWidget(self._query, 1)
        self._search_button = ActionButton(
            self.tr("Search"), self, kind=ActionButtonKind.PRIMARY
        )
        self._search_button.setObjectName("artworkSearchButton")
        self._search_button.setAutoDefault(False)
        self._search_button.clicked.connect(self._search_or_stop)
        row.addWidget(self._search_button)
        layout.addLayout(row)

        self._grid = QListWidget(self)
        self._grid.setObjectName("artworkSearchResults")
        self._grid.setAccessibleName(self.tr("Artwork search results"))
        self._grid.setViewMode(QListWidget.ViewMode.IconMode)
        self._grid.setResizeMode(QListWidget.ResizeMode.Adjust)
        self._grid.setMovement(QListWidget.Movement.Static)
        self._grid.setWrapping(True)
        self._grid.setSpacing(8)
        self._grid.setIconSize(QSize(_ICON_EDGE, _ICON_EDGE))
        self._grid.setGridSize(QSize(168, 184))
        self._grid.itemActivated.connect(self._use_item)
        self._grid.currentItemChanged.connect(self._update_buttons)
        layout.addWidget(self._grid, 1)

        self._status = QLabel(self)
        self._status.setObjectName("artworkSearchStatus")
        self._status.setWordWrap(True)
        layout.addWidget(self._status)

        footer = QHBoxLayout()
        footer.addStretch(1)
        cancel = ActionButton(
            QCoreApplication.translate("CommonActions", "Cancel"), self
        )
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        self._use_button = ActionButton(
            self.tr("Use Artwork"), self, kind=ActionButtonKind.PRIMARY
        )
        self._use_button.setObjectName("useSearchedArtwork")
        self._use_button.setAutoDefault(False)
        self._use_button.clicked.connect(self.accept)
        footer.addWidget(self._use_button)
        layout.addLayout(footer)

        self._controller.busyChanged.connect(self._busy_changed)
        self._controller.resultFound.connect(self._result_found)
        self._controller.finished.connect(self._finished)
        self._status.setText(self.tr("Edit the search text, then choose Search."))
        self._update_buttons()
        if text.strip():
            self._status.setText(self.tr("Searching…"))
            QTimer.singleShot(0, self, self._auto_search)

    @property
    def selected_result(self) -> ArtworkSearchResult | None:
        row = self._grid.currentRow()
        if row < 0 or self.result() != QDialog.DialogCode.Accepted:
            return None
        index = self._grid.item(row).data(Qt.ItemDataRole.UserRole)
        return self._results[index] if isinstance(index, int) else None

    @Slot()
    def _auto_search(self) -> None:
        if not self._searched:
            self._search_or_stop()

    @Slot()
    def _search_or_stop(self) -> None:
        if self._controller.busy:
            self._controller.cancel()
            self._status.setText(self.tr("Search stopped."))
            return
        text = self._query.text().strip()
        if not text:
            return
        self._searched = True
        self._results.clear()
        self._grid.clear()
        self._status.setText(self.tr("Searching…"))
        self._controller.start(text)

    @Slot(bool)
    def _busy_changed(self, busy: bool) -> None:
        self._search_button.setText(self.tr("Stop") if busy else self.tr("Search"))
        self._update_buttons()

    @Slot(object)
    def _result_found(self, result: object) -> None:
        if not isinstance(result, ArtworkSearchResult):
            return
        thumbnail = result.thumbnail
        image = QImage(
            thumbnail.rgb888,
            thumbnail.width,
            thumbnail.height,
            thumbnail.width * 3,
            QImage.Format.Format_RGB888,
        ).copy()
        size = (
            self.tr("%1 × %2 px")  # noqa: RUF001 -- typographic dimensions
            .replace("%1", str(result.width))
            .replace("%2", str(result.height))
        )
        item = QListWidgetItem(
            QIcon(QPixmap.fromImage(image)), f"{size}\n{result.source.value}"
        )
        item.setData(Qt.ItemDataRole.UserRole, len(self._results))
        item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
        names = " — ".join(name for name in (result.title, result.artist) if name)
        item.setToolTip(names)
        item.setData(
            Qt.ItemDataRole.AccessibleTextRole,
            ", ".join(name for name in (names, size, result.source.value) if name),
        )
        self._results.append(result)
        self._grid.addItem(item)
        if self._grid.currentRow() < 0:
            self._grid.setCurrentItem(item)

    @Slot(object)
    def _finished(self, failed: object) -> None:
        sources = tuple(failed) if isinstance(failed, tuple) else ()
        count = len(self._results)
        all_failed = len(sources) == len(ArtworkSearchSource)
        if count:
            message = english_count_fallback(
                "%n result(s) found.", self.tr("%n result(s) found.", "", count), count
            )
        elif all_failed:
            message = self.tr(
                "Artwork search is unavailable. Check your connection and try again."
            )
        else:
            message = self.tr("No artwork found. Try different search text.")
        if sources and (count or not all_failed):
            unavailable = ", ".join(str(source) for source in sources)
            message = " ".join(
                (
                    message,
                    self.tr("%1 could not be reached.").replace("%1", unavailable),
                )
            )
        self._status.setText(message)

    @Slot()
    def _update_buttons(self) -> None:
        self._search_button.setEnabled(
            self._controller.busy or bool(self._query.text().strip())
        )
        self._use_button.setEnabled(self._grid.currentRow() >= 0)

    @Slot(QListWidgetItem)
    def _use_item(self, item: QListWidgetItem) -> None:
        self._grid.setCurrentItem(item)
        self.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        # macOS item views do not activate on Return, so the dialog does.
        if (
            event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and self.focusWidget() is self._grid
            and self._grid.currentRow() >= 0
            and self.isVisible()
        ):
            self.accept()
            return
        super().keyPressEvent(event)

    def done(self, result: int) -> None:
        self._controller.shutdown()
        super().done(result)


__all__ = ["ArtworkSearchDialog"]
