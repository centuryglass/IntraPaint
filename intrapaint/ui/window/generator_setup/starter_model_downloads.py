"""The Models section's starter model list: each curated model to download into a launchable install, and progress.

`ModelsSection` builds one from the install manifest's `models` and calls `StarterModelDownloads.show_install` on each
refresh. The list only asks for downloads: `download_requested` and `cancel_requested` go through the backend window to
`GeneratorManager`, which runs them in a `ModelDownloader`, and the row's `RowState` brings progress back here.
"""
from functools import partial
from typing import Optional, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget

from intrapaint.controller.image_generation.backend_install.install_manifest import ModelBase, StarterModel
from intrapaint.controller.image_generation.backend_install.model_downloader import DownloadOutcome, \
    DownloadProgress, DownloadResult, is_downloaded
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.help.help_id import set_help_exempt, set_help_id
from intrapaint.ui.layout.panel_fit import held_weakly
from intrapaint.ui.window.generator_setup.backend_list_widgets import Badge, dim_label, format_size
from intrapaint.util.layout import add_layout

# The QCoreApplication.translate context for strings in this file
TR_ID = 'ui.window.generator_setup.starter_model_downloads'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


LIST_TITLE = _tr('Starter models')
LIST_NOTE = _tr('Downloads into this install\'s checkpoints folder. ComfyUI lists a model once it finishes.')
BASE_LABELS = {
    ModelBase.SD15: _tr('Stable Diffusion 1.5'),
    ModelBase.SDXL: _tr('Stable Diffusion XL'),
}
MODEL_DETAIL = _tr('{base} · {size} · license: {license}')
RECOMMENDED_TEXT = _tr('Works best at {width}x{height}, with the {sampler} sampler and {scheduler} scheduler, '
                       '{min_steps}-{max_steps} steps and guidance scale {cfg_scale}.')
LICENSE_ON_PAGE = _tr('see the model page')
MODEL_PAGE_LINK = _tr('Model page')
DOWNLOAD_BUTTON = _tr('Download')
CANCEL_BUTTON = _tr('Cancel')
DOWNLOADED_BADGE = _tr('Downloaded')
PROGRESS_FORMAT = _tr('{done} of {total}')
NO_SPACE_TEXT = _tr('{model} needs {needed} more free space on this drive, which has {free}. Free some space, then '
                    'download it again.')
CHECKSUM_TEXT = _tr('{model} did not download correctly, so it was deleted. Download it again.')
FAILED_TEXT = _tr('{model} could not be downloaded. Check the internet connection, then download it again. The Log '
                  'shows the error.')


def model_detail(model: StarterModel) -> str:
    """Returns a model's base, download size and license as one line."""
    return MODEL_DETAIL.format(base=BASE_LABELS[model.base], size=format_size(model.file.size),
                               license=LICENSE_ON_PAGE if model.license == 'other' else model.license)


def model_page_link(model: StarterModel) -> str:
    """Returns the rich text link to a model's page."""
    return f'<a href="{model.page_url}">{MODEL_PAGE_LINK}</a>'


def recommended_text(model: StarterModel) -> str:
    """Returns a model's recommended settings as the list shows them."""
    settings = model.recommended
    return RECOMMENDED_TEXT.format(width=settings.width, height=settings.height, sampler=settings.sampler,
                                   scheduler=settings.scheduler, min_steps=settings.min_steps,
                                   max_steps=settings.max_steps, cfg_scale=f'{settings.cfg_scale:g}')


def failure_text(outcome: DownloadOutcome) -> str:
    """Returns why a download failed, and what to do next."""
    name = outcome.model.name
    if outcome.result == DownloadResult.NO_SPACE:
        return NO_SPACE_TEXT.format(model=name, needed=format_size(outcome.required),
                                    free=format_size(outcome.available))
    if outcome.result == DownloadResult.CHECKSUM_MISMATCH:
        return CHECKSUM_TEXT.format(model=name)
    return FAILED_TEXT.format(model=name)


class _ModelRow(QWidget):
    """One model: its name, details and link, its Download button or Downloaded badge, and its progress."""

    def __init__(self, model: StarterModel) -> None:
        super().__init__()
        self.model = model
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        header = QHBoxLayout()
        self.name_label = QLabel(model.name)
        header.addWidget(self.name_label, stretch=1)
        self.downloaded_badge = Badge(DOWNLOADED_BADGE)
        header.addWidget(self.downloaded_badge)
        self.download_button = QPushButton(DOWNLOAD_BUTTON)
        set_help_id(self.download_button, HelpIds.WINDOW_IMAGE_GENERATORS_DOWNLOAD_MODEL)
        header.addWidget(self.download_button)
        add_layout(layout, header)
        for text in (model_detail(model), recommended_text(model)):
            label = dim_label(text)
            label.setWordWrap(True)
            layout.addWidget(label)
        link = QLabel(model_page_link(model))
        link.setTextFormat(Qt.TextFormat.RichText)
        link.setOpenExternalLinks(True)
        layout.addWidget(link)
        progress_row = QHBoxLayout()
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        progress_row.addWidget(self.progress_bar, stretch=1)
        self.cancel_button = QPushButton(CANCEL_BUTTON)
        set_help_exempt(self.cancel_button)
        progress_row.addWidget(self.cancel_button)
        add_layout(layout, progress_row)

    def show_state(self, downloaded: bool, running: Optional[DownloadProgress], any_running: bool) -> None:
        """Shows the model as downloaded, downloading with `running`'s progress, or ready to download, which is
        disabled while `any_running` is set."""
        self.downloaded_badge.set_badge_text(DOWNLOADED_BADGE if downloaded and running is None else '')
        self.download_button.setVisible(not downloaded and running is None)
        self.download_button.setEnabled(not any_running)
        self.progress_bar.setVisible(running is not None)
        self.cancel_button.setVisible(running is not None)
        if running is not None:
            self.progress_bar.setValue(running.percent)
            self.progress_bar.setFormat(PROGRESS_FORMAT.format(done=format_size(running.done),
                                                               total=format_size(running.total)))


class StarterModelDownloads(QWidget):
    """Lists the starter models for a launchable install, and shows its running download or last failure."""

    download_requested = Signal(object)
    """The `StarterModel` the user chose to download."""
    cancel_requested = Signal()

    def __init__(self, models: Sequence[StarterModel]) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 4)
        layout.setSpacing(6)
        title = QLabel(LIST_TITLE)
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        layout.addWidget(title)
        note = dim_label(LIST_NOTE)
        note.setWordWrap(True)
        layout.addWidget(note)
        self._rows: list[_ModelRow] = []
        for model in models:
            row = _ModelRow(model)
            row.download_button.clicked.connect(held_weakly(partial(self._request, model)))
            row.cancel_button.clicked.connect(self.cancel_requested)
            layout.addWidget(row)
            self._rows.append(row)
        self.failure_label = QLabel()
        self.failure_label.setWordWrap(True)
        self.failure_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.failure_label)
        self.setVisible(False)

    def model_row(self, model_id: str) -> _ModelRow:
        """Returns the row of the model with `model_id`."""
        return next(row for row in self._rows if row.model.id == model_id)

    def show_install(self, install_path: Optional[str], download: Optional[DownloadProgress],
                     failure: Optional[DownloadOutcome]) -> None:
        """Shows the models for the launchable install at `install_path`, with its running download or last failure.
        Hides the list without an install path or any models."""
        self.setVisible(install_path is not None and len(self._rows) > 0)
        if install_path is None:
            return
        for row in self._rows:
            running = download if download is not None and download.model.id == row.model.id else None
            row.show_state(is_downloaded(install_path, row.model), running, download is not None)
        self.failure_label.setText('' if failure is None else failure_text(failure))
        self.failure_label.setVisible(failure is not None)

    def _request(self, model: StarterModel, *_args) -> None:
        self.download_requested.emit(model)
