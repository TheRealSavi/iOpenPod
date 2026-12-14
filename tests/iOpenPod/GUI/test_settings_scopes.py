"""Exercise settings scopes with user controls, including the moving selector."""

from collections.abc import Iterator
from types import TracebackType

import pytest
from PySide6.QtCore import QAbstractAnimation, QEvent, QPropertyAnimation, Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QLabel, QPushButton, QScrollArea, QTabWidget, QWidget
from tests.iOpenPod.GUI.application_shell_test_support import APPLICATION, build_context

from iOpenPod.app.context import AppContext
from iOpenPod.app.core.settings.definitions import (
    COMPUTE_SOUND_CHECK,
    LOSSY_ENCODER,
    MAX_BACKUPS,
    TRANSCODE_LOSSLESS_TO_LOSSY,
    AppearanceMode,
)
from iOpenPod.app.core.settings.service import SettingSource, SettingsService
from iOpenPod.app.core.settings.stores import DeviceSettingsStore, GlobalSettingsStore
from iOpenPod.app.core.settings.transcoding import encoder_bitrate_mode
from iOpenPod.app.media.transcoding import LossyEncoder
from iOpenPod.GUI.pages.settings_page import SettingsPage
from iOpenPod.GUI.widgets.app_combo_box import AppComboBox
from iOpenPod.GUI.widgets.browser_chrome import PageHeader
from iOpenPod.GUI.widgets.setting_group import SettingRow
from iOpenPod.GUI.widgets.settings_scope import SettingsScopeSwitcher
from iOpenPod.GUI.widgets.toggle_switch import ToggleSwitch


@pytest.fixture
def context() -> Iterator[AppContext]:
    context = build_context()
    yield context
    context.shutdown()


def _tabs(page: SettingsPage) -> QTabWidget:
    tabs = page.findChild(QTabWidget, "settingsTabs")
    assert tabs is not None
    return tabs


def _switch(page: SettingsPage, device: bool) -> None:
    button = page.findChild(
        QPushButton, "ipodSettingsButton" if device else "hostSettingsButton"
    )
    assert button is not None
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    APPLICATION.processEvents()


def _category(page: SettingsPage, name: str) -> None:
    scroll = page.findChild(QScrollArea, name)
    assert scroll is not None
    _tabs(page).setCurrentWidget(scroll)


def test_switcher_animates_both_directions_and_supports_keyboard() -> None:
    switcher = SettingsScopeSwitcher()
    switcher.show()
    APPLICATION.processEvents()
    host = switcher.findChild(QPushButton, "hostSettingsButton")
    device = switcher.findChild(QPushButton, "ipodSettingsButton")
    selector = switcher.findChild(QWidget, "settingsScopeSelector")
    animation = switcher.findChild(QPropertyAnimation)
    assert (
        host is not None
        and device is not None
        and selector is not None
        and animation is not None
    )
    try:
        start = selector.x()
        QTest.mouseClick(device, Qt.MouseButton.LeftButton)
        assert animation.state() is QAbstractAnimation.State.Running
        animation.setCurrentTime(animation.duration() // 2)
        assert start < selector.x() < device.x()
        # Reverse mid-animation; start at the current position without jumping.
        middle = selector.geometry()
        QTest.mouseClick(host, Qt.MouseButton.LeftButton)
        assert animation.startValue() == middle
        animation.setCurrentTime(animation.duration())
        assert selector.geometry() == host.geometry()
        QTest.keyClick(host, Qt.Key.Key_Right)
        assert device.isChecked() and device.hasFocus()
        animation.setCurrentTime(animation.duration())
        assert selector.geometry() == device.geometry()
        QTest.keyClick(device, Qt.Key.Key_Left)
        assert host.isChecked()
    finally:
        switcher.close()


def test_scope_changes_and_retranslation_never_write_settings(
    context: AppContext,
) -> None:
    context.settings.load_device("one", {})
    page = SettingsPage(context.settings, context.theme_manager, context.i18n_manager)
    page.resize(940, 620)
    page.show()
    changes = QSignalSpy(context.settings.settingChanged)
    try:
        for device in (True, False, True):
            _switch(page, device)
            APPLICATION.sendEvent(page, QEvent(QEvent.Type.LanguageChange))
        assert changes.count() == 0
        tabs = _tabs(page)
        assert [
            tabs.tabText(index)
            for index in range(tabs.count())
            if tabs.isTabVisible(index)
        ] == ["Library", "Transcoding", "Sync", "Backups", "iPod Preferences"]
        for name in ("draftAllChangesSwitch", "navigationStyleCombo", "backupLocation"):
            control = page.findChild(QWidget, name)
            assert control is not None and not control.isVisible()
    finally:
        page.close()


def test_scope_notice_only_appears_when_an_ipod_needs_to_be_chosen(
    context: AppContext,
) -> None:
    page = SettingsPage(context.settings, context.theme_manager, context.i18n_manager)
    page.resize(940, 620)
    page.show()
    header = page.findChild(PageHeader)
    note = page.findChild(QLabel, "settingsScopeDescription")
    choose = page.findChild(QPushButton, "settingsChooseIPod")
    assert header is not None and note is not None and choose is not None
    tabs = _tabs(page)
    try:
        APPLICATION.processEvents()
        assert not note.isVisible()
        assert tabs.geometry().top() == header.geometry().bottom() + 1
        _switch(page, True)
        assert note.isVisible() and choose.isVisible()
        assert note.text().startswith("Choose an iPod to customize its settings.")
        context.settings.load_device("one", {})
        APPLICATION.processEvents()
        for category in ("librarySettingsScroll", "ipodPreferencesScroll"):
            _category(page, category)
            APPLICATION.processEvents()
            assert not note.isVisible() and not choose.isVisible()
            assert tabs.isVisible()
            assert tabs.geometry().top() == header.geometry().bottom() + 1
        _switch(page, False)
        assert not note.isVisible()
        assert tabs.geometry().top() == header.geometry().bottom() + 1
    finally:
        page.close()


def test_host_values_are_separate_and_unset_tracks_future_host_changes(
    context: AppContext,
) -> None:
    context.settings.set_global(COMPUTE_SOUND_CHECK, True)
    context.settings.load_device("one", {COMPUTE_SOUND_CHECK.key: False})
    page = SettingsPage(context.settings, context.theme_manager, context.i18n_manager)
    page.show()
    switch = page.findChild(ToggleSwitch, "computeSoundCheck")
    combo = page.findChild(AppComboBox, "computeSoundCheckCombo")
    assert switch is not None and combo is not None
    try:
        _category(page, "syncSettingsScroll")
        assert switch.isVisible() and switch.isChecked() and combo.isHidden()
        controls = switch.parentWidget()
        assert controls is not None
        row = controls.parentWidget()
        assert isinstance(row, SettingRow)
        assert switch.accessibleName() == combo.accessibleName() == row.title
        hint = next(
            label
            for label in row.findChildren(QLabel)
            if label.text() == "The Active iPod has its own override. Set to: Off."
        )
        for mode in (AppearanceMode.LIGHT, AppearanceMode.DARK):
            context.theme_manager.set_mode(mode)
            APPLICATION.processEvents()
            assert hint.font().bold()
            assert hint.palette().color(QPalette.ColorRole.WindowText) == QColor(
                context.theme_manager.tokens.warning
            )
        _switch(page, True)
        assert hint.isHidden() and hint.text() == ""
        assert not hint.font().bold()
        assert hint.palette().color(QPalette.ColorRole.WindowText) == QColor(
            context.theme_manager.tokens.text_secondary
        )
        assert switch.isHidden() and combo.isVisible()
        assert [combo.itemText(index) for index in range(combo.count())] == [
            "Use Host · On",
            "On",
            "Off",
        ]
        assert combo.currentData() is False
        combo.setCurrentIndex(0)
        assert hint.isVisible()
        assert hint.text() == "Following Host changes automatically"
        assert context.settings.source(COMPUTE_SOUND_CHECK) is SettingSource.GLOBAL
        assert context.settings.get(COMPUTE_SOUND_CHECK) is True
        assert combo.currentData() is None
        _switch(page, False)
        assert switch.isVisible() and switch.isChecked() and combo.isHidden()
        switch.setChecked(False)
        _switch(page, True)
        assert combo.currentData() is None and combo.currentText() == "Use Host · Off"
        combo.setCurrentIndex(combo.findData(False))
        assert context.settings.source(COMPUTE_SOUND_CHECK) is SettingSource.DEVICE
        _switch(page, False)
        switch.setChecked(True)
        assert context.settings.get(COMPUTE_SOUND_CHECK) is False
        assert context.settings.get_global(COMPUTE_SOUND_CHECK) is True
        assert hint.text() == "The Active iPod has its own override. Set to: Off."
        context.settings.set_device(COMPUTE_SOUND_CHECK, True)
        assert hint.text() == "The Active iPod has its own override. Set to: On."
    finally:
        page.close()


def test_encoder_dependencies_follow_the_edited_scope(context: AppContext) -> None:
    context.settings.load_device("one", {LOSSY_ENCODER.key: "libmp3lame"})
    page = SettingsPage(context.settings, context.theme_manager, context.i18n_manager)
    page.show()
    try:
        _category(page, "transcodingSettingsScroll")
        mode = page.findChild(AppComboBox, "bitrateMode")
        quality = page.findChild(AppComboBox, "lossyQuality")
        vbr = page.findChild(AppComboBox, "vbrQuality")
        assert mode is not None and quality is not None and vbr is not None
        assert quality.isVisible() and not mode.isVisible()
        _switch(page, True)
        assert mode.isVisible() and not quality.isVisible() and vbr.isVisible()
        assert (
            mode.currentData() is None
        )  # Inherit Host VBR; dependencies use effective VBR.
        mode.setCurrentIndex(mode.findData("cbr"))
        assert not vbr.isVisible()
        mode.setCurrentIndex(0)
        assert vbr.isVisible()
        assert (
            context.settings.source(encoder_bitrate_mode(LossyEncoder.MP3))
            is SettingSource.DEFAULT
        )
    finally:
        page.close()


def test_disconnect_and_read_only_states_do_not_allow_accidental_host_edits(
    context: AppContext,
) -> None:
    page = SettingsPage(context.settings, context.theme_manager, context.i18n_manager)
    page.show()
    try:
        _switch(page, True)
        assert not _tabs(page).isVisible()
        choose = page.findChild(QPushButton, "settingsChooseIPod")
        assert choose is not None and choose.isVisible()
        requested = QSignalSpy(page.chooseIPodRequested)
        choose.click()
        assert requested.count() == 1
        context.settings.load_device("one", {MAX_BACKUPS.key: 3}, writable=False)
        _category(page, "backupSettingsScroll")
        control = page.findChild(AppComboBox, "maxBackups")
        note = page.findChild(QLabel, "pageMeta")
        assert control is not None and note is not None
        assert _tabs(page).isVisible() and not control.isEnabled()
        assert "read-only" in note.text()
        context.settings.unload_device()
        assert not _tabs(page).isVisible() and choose.isVisible()
        _switch(page, False)
        assert control.isEnabled() and control.currentData() == 0
        context.theme_manager.set_mode(AppearanceMode.DARK)
        assert context.settings.get_global(MAX_BACKUPS) == 0
    finally:
        page.close()


def test_pending_edit_stays_visible_then_reverts_on_failure(
    context: AppContext,
) -> None:
    settings = SettingsService(GlobalSettingsStore(), DeviceSettingsStore())
    settings.load_device("one", {}, managed=True)
    page = SettingsPage(settings, context.theme_manager, context.i18n_manager)
    page.show()
    try:
        _switch(page, True)
        _category(page, "backupSettingsScroll")
        control = page.findChild(AppComboBox, "maxBackups")
        assert control is not None
        control.setCurrentIndex(control.findData(3))
        assert settings.device_busy and settings.get(MAX_BACKUPS) == 0
        assert control.currentData() == 3 and not control.isEnabled()
        _switch(page, False)
        assert control.currentData() == 0 and control.isEnabled()
        _switch(page, True)
        assert control.currentData() == 3 and not control.isEnabled()
        settings.complete_device_save(None, "Save failed")
        assert control.currentData() is None
        assert settings.get(MAX_BACKUPS) == 0
    finally:
        page.close()


@pytest.mark.parametrize(
    ("category", "name", "key"),
    (
        ("syncSettingsScroll", "computeSoundCheck", COMPUTE_SOUND_CHECK.key),
        (
            "transcodingSettingsScroll",
            "transcodeLosslessToLossy",
            TRANSCODE_LOSSLESS_TO_LOSSY.key,
        ),
    ),
)
@pytest.mark.parametrize("interaction", ("keyboard", "mouse"))
def test_device_save_preserves_scroll_and_keyboard_focus(
    context: AppContext, category: str, name: str, key: str, interaction: str
) -> None:
    settings = SettingsService(GlobalSettingsStore(), DeviceSettingsStore())
    settings.load_device("one", {}, managed=True)
    page = SettingsPage(settings, context.theme_manager, context.i18n_manager)
    page.resize(940, 500)
    page.show()
    try:
        _switch(page, True)
        _category(page, category)
        APPLICATION.processEvents()
        scroll = page.findChild(QScrollArea, category)
        control = page.findChild(AppComboBox, f"{name}Combo")
        assert scroll is not None and control is not None
        control.setFocus()
        scroll.ensureWidgetVisible(control)
        APPLICATION.processEvents()
        bar = scroll.verticalScrollBar()
        before = bar.value()
        assert before < bar.maximum()
        assert control.hasFocus()

        if interaction == "keyboard":
            QTest.keyClick(control, Qt.Key.Key_Down)
        else:
            # Move the system cursor off any popup position left by another case.
            QTest.mouseMove(control, control.rect().center())
            QTest.mouseClick(control, Qt.MouseButton.LeftButton)
            APPLICATION.processEvents()
            view = control.view()
            choice = view.model().index(control.findData(True), 0)
            point = view.visualRect(choice).center()
            QTest.mouseMove(view.viewport(), point)
            QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=point)
            # Desktop window systems reactivate the window under a closed popup;
            # Qt's offscreen platform leaves no window active.
            page.activateWindow()
            APPLICATION.processEvents()
        # The controller keeps writes reserved until its worker has finished,
        # after publication has cleared the service's pending value.
        settings.set_device_available(False)
        APPLICATION.processEvents()
        assert settings.device_busy
        assert control.currentData() is True
        assert bar.value() == before

        settings.complete_device_save({key: True})
        APPLICATION.processEvents()
        assert not control.isEnabled()
        assert bar.value() == before
        settings.set_device_available(True)
        APPLICATION.processEvents()
        assert bar.value() == before
        assert control.hasFocus()
    finally:
        page.close()


def test_save_completion_does_not_take_focus_from_scope_switcher(
    context: AppContext,
) -> None:
    settings = SettingsService(GlobalSettingsStore(), DeviceSettingsStore())
    settings.load_device("one", {}, managed=True)
    page = SettingsPage(settings, context.theme_manager, context.i18n_manager)
    page.show()
    try:
        _switch(page, True)
        _category(page, "backupSettingsScroll")
        APPLICATION.processEvents()
        control = page.findChild(AppComboBox, "maxBackups")
        host = page.findChild(QPushButton, "hostSettingsButton")
        assert control is not None and host is not None
        control.setFocus()
        control.setCurrentIndex(control.findData(3))
        assert settings.device_busy
        settings.set_device_available(False)

        _switch(page, False)
        assert host.hasFocus()
        settings.complete_device_save({MAX_BACKUPS.key: 3})
        settings.set_device_available(True)
        APPLICATION.processEvents()
        assert host.hasFocus()
        assert control.currentData() == 0
    finally:
        page.close()


@pytest.mark.parametrize("save_started", (False, True))
def test_device_save_after_page_deletion_has_no_stale_signal_callbacks(
    context: AppContext, monkeypatch: pytest.MonkeyPatch, save_started: bool
) -> None:
    errors: list[BaseException] = []

    def capture_error(
        _kind: type[BaseException],
        error: BaseException,
        _traceback: TracebackType | None,
    ) -> None:
        errors.append(error)

    monkeypatch.setattr("sys.excepthook", capture_error)
    settings = SettingsService(GlobalSettingsStore(), DeviceSettingsStore())
    settings.load_device("one", {}, managed=True)
    page = SettingsPage(settings, context.theme_manager, context.i18n_manager)
    if save_started:
        settings.set_device(MAX_BACKUPS, 3)
    page.deleteLater()
    APPLICATION.sendPostedEvents(page, QEvent.Type.DeferredDelete)

    if not save_started:
        settings.set_device(MAX_BACKUPS, 3)
    settings.complete_device_save({MAX_BACKUPS.key: 3})
    APPLICATION.processEvents()

    assert not errors, [str(error) for error in errors]
