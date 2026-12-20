"""Verify the shipped Simplified and Traditional Chinese catalogs and runtime selection."""

import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from string import Formatter

import pytest
from PySide6.QtCore import QCoreApplication, QLocale, QTranslator
from PySide6.QtWidgets import QLabel, QTabWidget
from scripts.update_translations import extract_catalogs
from tests.iOpenPod.GUI.application_shell_test_support import APPLICATION

from iOpenPod.app.core.settings.definitions import MAX_BACKUPS
from iOpenPod.app.core.settings.service import SettingsService
from iOpenPod.app.core.settings.stores import DeviceSettingsStore, GlobalSettingsStore
from iOpenPod.app.display_text import source_text
from iOpenPod.GUI.pages.settings_page import SettingsPage
from iOpenPod.GUI.presentation.i18n.manager import I18nManager
from iOpenPod.GUI.presentation.i18n.text import photo_count_text, track_count_text
from iOpenPod.GUI.presentation.i18n.workflow import workflow_text
from iOpenPod.GUI.presentation.theme.manager import ThemeManager
from iOpenPod.GUI.widgets.app_combo_box import AppComboBox

TRANSLATIONS = (
    Path(__file__).resolve().parents[4]
    / "src/iOpenPod/GUI/presentation/i18n/translations"
)


def _messages(path: Path) -> dict[tuple[str, str, str], ET.Element]:
    return {
        (
            context.findtext("name", ""),
            message.findtext("source", ""),
            message.findtext("comment", ""),
        ): message
        for context in ET.parse(path).findall("context")
        for message in context.findall("message")
        if (translation := message.find("translation")) is not None
        and translation.get("type") not in {"vanished", "obsolete"}
    }


@pytest.mark.parametrize("language_tag", ["zh_CN", "zh_TW"])
def test_chinese_covers_current_sources_and_plural_metadata(
    language_tag: str, tmp_path: Path
) -> None:
    extracted = tmp_path / f"iopenpod_{language_tag}.ts"
    extract_catalogs([extracted])
    current = _messages(extracted)
    shipped = _messages(TRANSLATIONS / f"iopenpod_{language_tag}.ts")
    assert shipped.keys() == current.keys()
    for key, message in shipped.items():
        assert message.get("numerus") == current[key].get("numerus"), key


@pytest.mark.parametrize("language_tag", ["zh_CN", "zh_TW"])
def test_chinese_is_finished_and_preserves_all_placeholders(language_tag: str) -> None:
    source_path = TRANSLATIONS / f"iopenpod_{language_tag}.ts"
    root = ET.parse(source_path).getroot()
    assert root.get("language") == language_tag
    assert root.get("sourcelanguage") == "en"
    messages = _messages(source_path)
    assert messages
    for key, message in messages.items():
        translation = message.find("translation")
        assert translation is not None and translation.get("type") is None, key
        source = key[1]
        if message.get("numerus") == "yes":
            forms = [form.text or "" for form in translation.findall("numerusform")]
            assert len(forms) == 1, key
        else:
            forms = [translation.text or ""]
        for form in forms:
            assert form.strip(), key
            assert "\ufffd" not in form, key
            assert Counter(re.findall(r"%L?(?:n|[1-9][0-9]*)", form)) == Counter(
                re.findall(r"%L?(?:n|[1-9][0-9]*)", source)
            ), key
            assert Counter(
                (field, spec, conversion)
                for _, field, spec, conversion in Formatter().parse(form)
                if field is not None
            ) == Counter(
                (field, spec, conversion)
                for _, field, spec, conversion in Formatter().parse(source)
                if field is not None
            ), key
            assert Counter(re.findall(r"</?[^>]+>", form)) == Counter(
                re.findall(r"</?[^>]+>", source)
            ), key
            assert Counter(re.findall(r"\*\.[a-z0-9]+", form)) == Counter(
                re.findall(r"\*\.[a-z0-9]+", source)
            ), key
            assert form.count("\n") == source.count("\n"), key
            assert form[:1].isspace() == source[:1].isspace(), key
            assert form[-1:].isspace() == source[-1:].isspace(), key


@pytest.mark.parametrize("language_tag", ["zh_CN", "zh_TW"])
def test_shipped_compiled_chinese_matches_every_source_translation(
    language_tag: str,
) -> None:
    source_path = TRANSLATIONS / f"iopenpod_{language_tag}.ts"
    compiled_path = TRANSLATIONS / f"iopenpod_{language_tag}.qm"
    translator = QTranslator()
    assert translator.load(str(compiled_path))
    for (context, source, comment), message in _messages(source_path).items():
        translation = message.find("translation")
        assert translation is not None
        if message.get("numerus") == "yes":
            forms = translation.findall("numerusform")
            expected = forms[0].text
            for count in (0, 1, 2, 21, 1000):
                assert translator.translate(context, source, comment, count) == expected
        else:
            assert translator.translate(context, source, comment) == translation.text


@pytest.mark.parametrize("language", ["zh", "zh_CN", "zh_SG", "zh_Hans"])
def test_simplified_chinese_regional_fallback_and_runtime_switching(
    language: str,
) -> None:
    original_locale = QLocale()
    settings = SettingsService(GlobalSettingsStore(), DeviceSettingsStore())
    manager = I18nManager(APPLICATION, settings)
    try:
        option = next(
            item
            for item in manager.available_languages()
            if item.language_tag == "zh_CN"
        )
        assert option.label == "简体中文"
        manager.set_language(language)
        assert QLocale().language() == QLocale.Language.Chinese
        assert QCoreApplication.translate("CommonActions", "Cancel") == "取消"
        assert [track_count_text(count) for count in (0, 1, 2)] == [
            "0 首曲目",
            "1 首曲目",
            "2 首曲目",
        ]
        assert [photo_count_text(count) for count in (0, 1, 2)] == [
            "0 张照片",
            "1 张照片",
            "2 张照片",
        ]
        title = "我的 {title} %1 <单集> — 曲.mp3"
        assert workflow_text(source_text("Downloading {title}…", title=title)) == (
            f"正在下载 {title}…"
        )
        assert workflow_text(title) == title
        manager.set_language("en")
        assert QCoreApplication.translate("CommonActions", "Cancel") == "Cancel"
        assert track_count_text(2) == "2 tracks"
    finally:
        manager.close()
        QLocale.setDefault(original_locale)


@pytest.mark.parametrize("language", ["zh_TW", "zh_HK", "zh_MO", "zh_Hant"])
def test_traditional_chinese_regional_fallback_and_runtime_switching(
    language: str,
) -> None:
    original_locale = QLocale()
    settings = SettingsService(GlobalSettingsStore(), DeviceSettingsStore())
    manager = I18nManager(APPLICATION, settings)
    try:
        option = next(
            item
            for item in manager.available_languages()
            if item.language_tag == "zh_TW"
        )
        assert option.label == "繁體中文"
        manager.set_language(language)
        assert QLocale().language() == QLocale.Language.Chinese
        assert QCoreApplication.translate("CommonActions", "Cancel") == "取消"
        assert [track_count_text(count) for count in (0, 1, 2)] == [
            "0 首曲目",
            "1 首曲目",
            "2 首曲目",
        ]
        assert [photo_count_text(count) for count in (0, 1, 2)] == [
            "0 張照片",
            "1 張照片",
            "2 張照片",
        ]
        title = "我的 {title} %1 <單集> — 曲.mp3"
        assert workflow_text(source_text("Downloading {title}…", title=title)) == (
            f"正在下載 {title}…"
        )
        assert workflow_text(title) == title
        manager.set_language("en")
        assert QCoreApplication.translate("CommonActions", "Cancel") == "Cancel"
        assert track_count_text(2) == "2 tracks"
    finally:
        manager.close()
        QLocale.setDefault(original_locale)


def test_settings_language_picker_loads_chinese_and_keeps_pending_settings() -> None:
    original_locale = QLocale()
    settings = SettingsService(GlobalSettingsStore(), DeviceSettingsStore())
    theme = ThemeManager(APPLICATION, settings)
    manager = I18nManager(APPLICATION, settings)
    manager.set_language("en")
    page = SettingsPage(settings, theme, manager)
    try:
        tabs = page.findChild(QTabWidget, "settingsTabs")
        assert tabs is not None
        languages = next(
            combo
            for combo in page.findChildren(AppComboBox)
            if combo.findData("zh_CN") >= 0
        )
        backups = page.findChild(AppComboBox, "maxBackups")
        assert backups is not None
        backups.setCurrentIndex(backups.findData(10))

        languages.setCurrentIndex(languages.findData("zh_CN"))
        APPLICATION.processEvents()
        assert manager.language == "zh_CN"
        assert tabs.tabText(0) == "外观"
        assert tabs.tabText(1) == "资料库"
        assert tabs.tabText(tabs.count() - 1) == "关于"
        assert settings.get(MAX_BACKUPS) == 10
        assert backups.currentData() == 10
        note = page.findChild(QLabel, "pageMeta")
        assert note is not None
        assert note.text() == "更改会自动保存。"

        languages.setCurrentIndex(languages.findData("zh_TW"))
        APPLICATION.processEvents()
        assert manager.language == "zh_TW"
        assert tabs.tabText(0) == "外觀"
        assert tabs.tabText(1) == "資料庫"
        assert tabs.tabText(tabs.count() - 1) == "關於"
        assert settings.get(MAX_BACKUPS) == 10
        assert backups.currentData() == 10
        assert note.text() == "變更會自動儲存。"

        languages.setCurrentIndex(languages.findData("en"))
        APPLICATION.processEvents()
        assert tabs.tabText(0) == "Appearance"
        assert backups.currentData() == 10
    finally:
        page.close()
        theme.close()
        manager.close()
        QLocale.setDefault(original_locale)
