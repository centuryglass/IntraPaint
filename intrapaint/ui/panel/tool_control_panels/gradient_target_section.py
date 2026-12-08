"""A tool panel's Gradient section for two gradient targets: one editor, and a switch that picks the target it edits.

The shape tool's outline and fill, and the text tool's text and background, each have a target. Each target's gradient
is a shared `Cache` key, and the section's target is saved in a `Cache` key of its own. The panel decides which targets
use a gradient and calls `GradientTargetSection.show_target`; the section shows itself only while one does, and the
switch only while both do.
"""
from typing import NamedTuple, Optional

from PySide6.QtWidgets import QApplication, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.config import ConfigRef
from intrapaint.ui.input_fields.segmented_control import DisplayMode, Segment, SegmentedControl
from intrapaint.ui.panel.tool_control_panels.stroke_block import tool_section
from intrapaint.ui.widget.gradient_editor import GradientEditor, GradientSwatch, gradient_summary
from intrapaint.ui.widget.panel_section import PanelSection
from intrapaint.util.signals_blocked import signals_blocked
from intrapaint.util.visual.gradient import Gradient

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.panel.tool_control_panels.gradient_target_section'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


GRADIENT_SECTION_TITLE = _tr('Gradient')
GRADIENT_SUMMARY = _tr('{target}: {gradient}')


class GradientTarget(NamedTuple):
    """One thing a tool paints with a gradient: its saved name, its translated label and its shared gradient key."""
    name: str
    label: str
    key: str


class GradientTargetSection:
    """Builds a Gradient section holding a target switch over a `GradientEditor`, with a `GradientSwatch` in its
    header, and points them at the target the panel shows. The panel places `section` and registers it for popovers.

    Choosing a target with the switch saves it in `target_key`.
    """

    def __init__(self, app_config: AppConfig, cache: Cache, targets: tuple[GradientTarget, GradientTarget],
                 target_key: str, target_tooltip: str, parent: QWidget) -> None:
        self._cache = ConfigRef(cache)
        self._targets = {target.name: target for target in targets}
        self._target_key = target_key
        self.target_control = SegmentedControl([Segment(target.name, target.label, None) for target in targets],
                                               DisplayMode.LABEL, parent=parent)
        self.target_control.setToolTip(target_tooltip)
        self.target_control.valueChanged.connect(self.select)
        self.editor = GradientEditor(app_config, cache, parent)
        self.header_swatch = GradientSwatch(cache)
        self.section: PanelSection = tool_section(GRADIENT_SECTION_TITLE, self.target_control, self.editor)
        self.section.setParent(parent)
        self.section.add_header_widget(self.header_swatch)
        self.section.setVisible(False)

    def select(self, target: str) -> None:
        """Saves a target as the one the editor edits while both targets use a gradient."""
        cache = self._cache()
        if cache.get(self._target_key) != target:
            cache.set(self._target_key, target)

    def saved_target(self) -> str:
        """Returns the saved target, or the first target if the saved value names neither."""
        target = self._cache().get(self._target_key)
        return target if target in self._targets else next(iter(self._targets))

    def show_target(self, target: Optional[str], both: bool) -> bool:
        """Shows the section while `target` is set, with the switch while `both` targets use a gradient, and points the
        editor, header swatch and summary at `target`. Returns whether the section or switch appeared or disappeared,
        which changes the panel's layout."""
        section = self.section
        layout_changed = section.isHidden() != (target is None) or self.target_control.isHidden() == both
        section.setVisible(target is not None)
        self.target_control.setVisible(both)
        if target is not None:
            gradient_target = self._targets[target]
            with signals_blocked(self.target_control):
                self.target_control.set_value(target)
            self.editor.set_key(gradient_target.key)
            self.header_swatch.set_key(gradient_target.key)
            section.set_summary(GRADIENT_SUMMARY.format(target=gradient_target.label, gradient=gradient_summary(
                Gradient.deserialize(self._cache().get(gradient_target.key)))))
        return layout_changed
