"""
Declares every main window dock panel in `DOCK_SPECS`, with the factory that builds its content.

- `MainWindow` builds one `PanelDock` per spec, in `DOCK_SPECS` order, and `MainWindow.build_panels` fills each dock
  that has a factory. Adding a panel takes a spec here, its content class and its toggle key definition, if any.
- A spec without a factory gets its content later through `PanelDock.set_content`, as the generator panels do from
  `intrapaint.controller.generator_manager.GeneratorManager`.
- A dock that a restored layout doesn't name is closed in its spec's `DockGroup`
  (`MainWindow._place_unnamed_docks`), so a new panel needs no change to the bundled or saved layouts.
"""
from dataclasses import dataclass
from enum import Enum, StrEnum
from typing import Callable, Optional, TYPE_CHECKING

from PySide6.QtWidgets import QApplication, QWidget

from intrapaint.config.application_config import AppConfig
from intrapaint.config.cache import Cache
from intrapaint.config.key_config import KeyConfig
from intrapaint.help.generated_help_ids import HelpIds
from intrapaint.ui.panel.color_panel import ColorDockPanel
from intrapaint.ui.panel.history_panel import HistoryPanel
from intrapaint.ui.panel.layer_ui.layer_panel import LayerPanel
from intrapaint.ui.panel.tool_panel import ToolPanel
from intrapaint.ui.panel.navigation_panel import NavigationPanel
from intrapaint.util.application_state import AppStateTracker
from intrapaint.util.shared_constants import RESOURCES_DIR

if TYPE_CHECKING:
    from intrapaint.controller.tool_controller import ToolController
    from intrapaint.image.layers.image_stack import ImageStack
    from intrapaint.ui.image_viewer import ImageViewer

# The `QCoreApplication.translate` context for strings in this file
TR_ID = 'ui.dock.dock_registry'


def _tr(key: str, disambiguation: Optional[str] = None, n: int = -1) -> str:
    """Helper to make `QCoreApplication.translate` more concise."""
    return QApplication.translate(TR_ID, key, disambiguation, n)


TOOLS_DOCK_TITLE = _tr('Tools')
GENERATION_DOCK_TITLE = _tr('Image Generation')
CONTROLNET_DOCK_TITLE = _tr('ControlNet')
LAYERS_DOCK_TITLE = _tr('Layers')
COLOR_DOCK_TITLE = _tr('Color')
NAVIGATION_DOCK_TITLE = _tr('Navigation')
HISTORY_DOCK_TITLE = _tr('History')

_ICON_DIR = f'{RESOURCES_DIR}/icons/tabs'


class DockID(StrEnum):
    """The main window's dock object names. `saveState` stores placement by name, so renaming one drops it."""
    TOOLS = 'tools_dock'
    GENERATION = 'generation_dock'
    CONTROLNET = 'controlnet_dock'
    LAYERS = 'layers_dock'
    COLOR = 'color_dock'
    NAVIGATION = 'navigation_dock'
    HISTORY = 'history_dock'


class DockGroup(Enum):
    """The tab groups of the first-run layout. A dock that a restored layout doesn't name joins its group."""
    UPPER = 'upper'
    LOWER = 'lower'


@dataclass(frozen=True)
class PanelContext:
    """What panel factories build content from.

    `show_settings` opens the settings window, on the tab named by its argument if one is given.
    """
    image_stack: 'ImageStack'
    image_viewer: 'ImageViewer'
    tool_controller: 'ToolController'
    show_settings: Callable[[Optional[str]], None]
    app_config: AppConfig
    cache: Cache
    key_config: KeyConfig
    app_state: AppStateTracker


@dataclass(frozen=True)
class DockSpec:
    """One dock panel's declaration.

    `help_id` names the panel's reference entry, which every button or menu entry that opens the panel shares.
    `toggle_key` is the `KeyConfig` key that toggles the dock, if any. `factory` builds the dock's content at startup,
    or is None if other code supplies it with `PanelDock.set_content`. `removable` is whether the user can remove the
    dock (`PanelDock.set_removed`), and `removed_by_default` whether it starts removed, on first run and under a saved
    layout from before the dock existed.
    """
    dock_id: DockID
    title: str
    help_id: str
    icon_path: str
    toggle_key: Optional[str]
    group: DockGroup
    factory: Optional[Callable[[PanelContext], QWidget]]
    removable: bool = True
    removed_by_default: bool = False


def _build_tools_panel(context: PanelContext) -> QWidget:
    """Returns a Tools panel with a button for each of the controller's tools, kept in sync with it."""
    tool_controller = context.tool_controller
    panel = ToolPanel(context.app_config, context.cache, context.key_config)
    for tool in tool_controller.tools:
        panel.add_tool_button(tool)
    panel.tool_selected.connect(tool_controller.set_active_tool)
    panel.settings_requested.connect(context.show_settings)
    tool_controller.active_tool_changed.connect(panel.setup_active_tool)
    tool_controller.tool_added.connect(panel.add_tool_button)
    tool_controller.tool_removed.connect(panel.remove_tool_button)
    panel.setup_active_tool(tool_controller.active_tool)
    return panel


def _build_layers_panel(context: PanelContext) -> QWidget:
    return LayerPanel(context.image_stack, context.cache, context.key_config)


def _build_color_panel(context: PanelContext) -> QWidget:
    return ColorDockPanel(context.app_config, context.cache, context.key_config)


def _build_navigation_panel(context: PanelContext) -> QWidget:
    """Returns a navigation panel that leaves zooming and panning its own view to its controls."""
    panel = NavigationPanel(context.image_stack, context.image_viewer, context.app_config, context.cache,
                             context.key_config, include_zoom_controls=False, use_keybindings=False)
    panel.mouse_navigation_enabled = False
    return panel


def _build_history_panel(context: PanelContext) -> QWidget:
    return HistoryPanel(context.image_stack.undo_stack, context.app_state)


# Every dock, in first-run tab order within each group. `MainWindow.docks` follows this order.
DOCK_SPECS: tuple[DockSpec, ...] = (
    DockSpec(DockID.TOOLS, TOOLS_DOCK_TITLE, HelpIds.PANEL_TOOLS, f'{_ICON_DIR}/wrench.svg',
             KeyConfig.SELECT_TOOL_TAB, DockGroup.UPPER, _build_tools_panel, removable=False),
    DockSpec(DockID.GENERATION, GENERATION_DOCK_TITLE, HelpIds.PANEL_GENERATION, f'{_ICON_DIR}/sparkle.svg',
             KeyConfig.SELECT_GENERATOR_TAB, DockGroup.UPPER, None),
    DockSpec(DockID.CONTROLNET, CONTROLNET_DOCK_TITLE, HelpIds.PANEL_CONTROLNET, f'{_ICON_DIR}/hex.svg',
             KeyConfig.SELECT_CONTROLNET_TAB, DockGroup.UPPER, None),
    DockSpec(DockID.LAYERS, LAYERS_DOCK_TITLE, HelpIds.PANEL_LAYERS, f'{_ICON_DIR}/layers.svg',
             KeyConfig.SHOW_LAYER_MENU_SHORTCUT, DockGroup.LOWER, _build_layers_panel),
    DockSpec(DockID.COLOR, COLOR_DOCK_TITLE, HelpIds.PANEL_COLOR, f'{_ICON_DIR}/colors.svg', None, DockGroup.LOWER,
             _build_color_panel),
    DockSpec(DockID.NAVIGATION, NAVIGATION_DOCK_TITLE, HelpIds.PANEL_NAVIGATION, f'{_ICON_DIR}/navigation.svg',
             KeyConfig.NAVIGATION_WINDOW_SHORTCUT, DockGroup.LOWER, _build_navigation_panel),
    DockSpec(DockID.HISTORY, HISTORY_DOCK_TITLE, HelpIds.PANEL_HISTORY, f'{_ICON_DIR}/history.svg', None,
             DockGroup.LOWER, _build_history_panel, removed_by_default=True),
)
