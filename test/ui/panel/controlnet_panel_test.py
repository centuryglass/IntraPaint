"""Tests the ControlNet panel's use of the library's ControlNet types and the saved unit format."""
from typing import Any, Optional
from unittest import mock

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QMenu, QWidget
from sd_backend_client import CONTROLNET_MODEL_NONE, PREPROCESSOR_NONE, PREPROCESSOR_RES_PARAM_KEY, \
    ControlNetModel, ControlNetPreprocessor, ParameterDef, PreprocessorParams

from intrapaint.config.cache import Cache
from intrapaint.controller.image_generation.sd_adapters.controlnet_adapter import CONTROLNET_REUSE_IMAGE_CODE, \
    SavedControlNetUnit, to_request_unit
from intrapaint.controller.image_generation.variation_sweep import ControlNetTarget, SweepTarget
from intrapaint.ui.input_fields.slider_field import SliderField
from intrapaint.ui.layout.panel_fit import Orientation
from intrapaint.ui.panel.controlnet_panel import (ControlNetPanel, SOURCE_GENERATION_AREA_VALUE,
                                                  SOURCE_IMAGE_FILE_VALUE)
from intrapaint.ui.widget.parameter_def_widget import (create_parameter_field, create_parameter_widget, parameter_label,
                                                       parameter_tooltip)
from intrapaint.util.shared_constants import EDIT_MODE_IMG2IMG, EDIT_MODE_INPAINT
from test.base_test_case import IntraPaintTestCase, TEST_RESOURCE_DIR
from test.ui.panel_capture import PanelHost

CANNY = 'canny'
CANNY_MODEL = 'control_canny'
CANNY_DESCRIPTION = 'Traces sharp edges.'
DEPTH = 'depth'
# A label the server gives both depth preprocessors:
DEPTH_LABEL = 'Depth map'
DEPTH_LERES = 'depth_leres'
DEPTH_MODEL = 'control_depth'
NEW_DEPTH_MODEL = 'control_depth_anything'
INPAINT = 'InpaintPreprocessor'
# A strip with room for the preview's column, the size the strip layout issue showed:
STRIP_SIZE = QSize(1021, 314)
CACHE_KEYS = [Cache.CONTROLNET_ARGS_0_COMFYUI, Cache.CONTROLNET_ARGS_1_COMFYUI, Cache.CONTROLNET_ARGS_2_COMFYUI]
CACHE_KEY = CACHE_KEYS[0]


def _preprocessors() -> list[ControlNetPreprocessor]:
    return [ControlNetPreprocessor(name=PREPROCESSOR_NONE),
            ControlNetPreprocessor(name=CANNY, description=CANNY_DESCRIPTION, parameters=[
                ParameterDef(key=PREPROCESSOR_RES_PARAM_KEY, default_value=512, display_name='Resolution',
                             min_val=64, max_val=2048, step_val=8),
                ParameterDef(key='low_threshold', default_value=100, description='Lower bound',
                             min_val=0, max_val=255, step_val=1)]),
            ControlNetPreprocessor(name=DEPTH, display_name=DEPTH_LABEL),
            ControlNetPreprocessor(name=DEPTH_LERES, display_name=DEPTH_LABEL),
            ControlNetPreprocessor(name=INPAINT, model_free=True)]


def _control_types() -> dict[str, Any]:
    return {'All': {'module_list': [PREPROCESSOR_NONE, CANNY, DEPTH, DEPTH_LERES, INPAINT],
                    'model_list': [CONTROLNET_MODEL_NONE, CANNY_MODEL, DEPTH_MODEL],
                    'default_option': CANNY, 'default_model': CANNY_MODEL},
            'Canny': {'module_list': [PREPROCESSOR_NONE, CANNY], 'model_list': [CONTROLNET_MODEL_NONE, CANNY_MODEL],
                      'default_option': CANNY, 'default_model': CANNY_MODEL, 'description': 'Follows edges.'},
            'Depth': {'module_list': [PREPROCESSOR_NONE, DEPTH, DEPTH_LERES],
                      'model_list': [CONTROLNET_MODEL_NONE, DEPTH_MODEL],
                      'default_option': DEPTH, 'default_model': DEPTH_MODEL, 'description': ''}}


class ControlNetPanelTest(IntraPaintTestCase):
    """Tests ControlNetPanel loading, editing and saving units."""

    def setUp(self) -> None:
        super().setUp()
        for key in CACHE_KEYS:
            self.cache.set(key, '')

    def _panel(self, webui: bool = False) -> ControlNetPanel:
        return ControlNetPanel(_preprocessors(), _control_types(), CACHE_KEYS, webui, self.cache)

    def _saved(self, index: int = 0) -> SavedControlNetUnit:
        return SavedControlNetUnit.from_json(self.cache.get(CACHE_KEYS[index]))

    @staticmethod
    def _parameter_field(panel: ControlNetPanel, key: str) -> SliderField:
        field = next(control for control in panel._dynamic_controls
                     if isinstance(control, SliderField) and control.accessibleName() in (key, 'Resolution'))
        return field

    def _save_off_depth_unit(self, index: int) -> None:
        """Saves a unit that is off and uses Depth with a weight of 0.6 and an image file."""
        panel = self._panel()
        panel.tab_bar.setCurrentIndex(index)
        panel._preprocessor_combobox.setCurrentIndex(panel._preprocessor_index(DEPTH))
        panel._model_combobox.setCurrentIndex(panel._model_combobox.findData(DEPTH_MODEL))
        panel._control_strength_slider.set_value(0.6)
        panel._image_source.set_value(SOURCE_IMAGE_FILE_VALUE)
        panel._image_path_edit.setText('refs/pose.png')
        panel._save_data_to_cache()
        panel.deleteLater()

    def test_empty_cache_starts_with_default_unit(self) -> None:
        """A unit that was never saved is disabled and uses the generation area as its control image."""
        panel = self._panel()
        panel._save_data_to_cache()
        saved = self._saved()
        self.assertFalse(saved.enabled)
        self.assertEqual(saved.image_string, CONTROLNET_REUSE_IMAGE_CODE)

    def test_changes_are_saved_in_the_library_format(self) -> None:
        """Strength, step range, preprocessor values and the enabled flag are saved when edited."""
        panel = self._panel()
        panel._enabled_checkbox.setChecked(True)
        panel._control_strength_slider.set_value(0.5)
        panel._control_start_slider.set_value(0.2)
        panel._control_end_slider.set_value(0.8)
        self._parameter_field(panel, 'low_threshold').set_value(80)
        panel._save_data_to_cache()
        saved = self._saved()
        unit = saved.unit
        self.assertTrue(saved.enabled)
        self.assertEqual((unit.control_strength, unit.control_start, unit.control_end), (0.5, 0.2, 0.8))
        assert unit.preprocessor is not None and unit.model is not None
        self.assertEqual(unit.preprocessor.typedef.name, CANNY)
        self.assertEqual(unit.preprocessor.parameter_values, {PREPROCESSOR_RES_PARAM_KEY: 512, 'low_threshold': 80})
        self.assertEqual(unit.model.full_model_name, CANNY_MODEL)

    def test_set_control_types_adds_models_and_keeps_selection(self) -> None:
        """New control types list their models in the shown unit's model menu, and the unit keeps its control type,
        preprocessor and model."""
        panel = self._panel()
        panel._control_type_combobox.setCurrentText('Depth')
        panel._model_combobox.setCurrentIndex(panel._model_combobox.findData(DEPTH_MODEL))
        panel._save_data_to_cache()
        control_types = _control_types()
        for type_name in ('All', 'Depth'):
            control_types[type_name]['model_list'].append(NEW_DEPTH_MODEL)
        panel.set_control_types(control_types)
        self.assertEqual(panel._control_type_combobox.currentText(), 'Depth')
        self.assertGreaterEqual(panel._model_combobox.findData(NEW_DEPTH_MODEL), 0)
        self.assertEqual(panel._model_combobox.currentData(), DEPTH_MODEL)
        unit = self._saved().unit
        assert unit.preprocessor is not None and unit.model is not None
        self.assertEqual(unit.preprocessor.typedef.name, DEPTH)
        self.assertEqual(unit.model.full_model_name, DEPTH_MODEL)

    def test_set_control_types_replaces_missing_type_and_model(self) -> None:
        """A unit whose control type and model are gone switches to the default type and saves a model it lists."""
        panel = self._panel()
        panel._control_type_combobox.setCurrentText('Depth')
        panel._model_combobox.setCurrentIndex(panel._model_combobox.findData(DEPTH_MODEL))
        panel._save_data_to_cache()
        control_types = _control_types()
        del control_types['Depth']
        control_types['All']['model_list'].remove(DEPTH_MODEL)
        panel.set_control_types(control_types)
        self.assertEqual(panel._control_type_combobox.currentText(), 'All')
        self.assertEqual(panel._control_type_combobox.count(), 2)
        self.assertEqual(panel._model_combobox.findData(DEPTH_MODEL), -1)
        panel._save_data_to_cache()
        unit = self._saved().unit
        self.assertNotEqual(unit.model.full_model_name if unit.model is not None else None, DEPTH_MODEL)

    def test_strength_runs_weight_start_end(self) -> None:
        """Weight comes first in the Strength section, then the start and end pair."""
        panel = self._panel()
        self.assertEqual([field.accessibleName() for field in panel.strength_fields], ['Weight', 'Start', 'End'])
        self.assertEqual(panel._strength_section.widget.summary(), 'weight 1.00, steps 0.00-1.00')

    def test_start_above_end_moves_end(self) -> None:
        """Raising the starting step above the ending step moves the ending step with it."""
        panel = self._panel()
        panel._control_end_slider.set_value(0.4)
        panel._control_start_slider.set_value(0.6)
        self.assertEqual(panel._control_end_slider.value(), 0.6)
        self.assertEqual(panel._control_unit.control_end, 0.6)

    def test_numeric_parameters_are_slider_fields_with_resolution_last(self) -> None:
        """Numeric preprocessor parameters get slider fields, and resolution comes after the others."""
        panel = self._panel()
        self.assertTrue(all(isinstance(control, SliderField) for control in panel._dynamic_controls))
        self.assertEqual([control.accessibleName() for control in panel._dynamic_controls],
                         ['low_threshold', 'Resolution'])

    def test_pixel_perfect_hides_resolution(self) -> None:
        """In the WebUI, Pixel perfect hides the resolution parameter, and turning it off shows it and is saved."""
        panel = self._panel(webui=True)
        resolution = self._parameter_field(panel, 'Resolution')
        assert panel._px_perfect_checkbox is not None
        self.assertTrue(panel._px_perfect_checkbox.isChecked())
        self.assertTrue(resolution.isHidden())
        panel._px_perfect_checkbox.setChecked(False)
        self.assertFalse(resolution.isHidden())
        panel._save_data_to_cache()
        self.assertFalse(self._saved().unit.pixel_perfect)

    def test_comfyui_has_no_webui_options(self) -> None:
        """ComfyUI shows no Pixel perfect or Low VRAM option."""
        panel = self._panel(webui=False)
        self.assertIsNone(panel._px_perfect_checkbox)
        self.assertIsNone(panel._vram_checkbox)

    def test_control_image_choice_maps_to_stored_values(self) -> None:
        """Generation area saves the reuse code, and Image file saves the path, which returns when chosen again."""
        panel = self._panel()
        self.assertEqual(panel._image_source.value(), SOURCE_GENERATION_AREA_VALUE)
        self.assertTrue(panel._image_path_row.isHidden())
        panel._image_source.set_value(SOURCE_IMAGE_FILE_VALUE)
        self.assertFalse(panel._image_path_row.isHidden())
        panel._image_path_edit.setText('control.png')
        panel._save_data_to_cache()
        self.assertEqual(self._saved().image_string, 'control.png')
        panel._image_source.set_value(SOURCE_GENERATION_AREA_VALUE)
        panel._save_data_to_cache()
        self.assertEqual(self._saved().image_string, CONTROLNET_REUSE_IMAGE_CODE)
        self.assertTrue(panel._image_path_row.isHidden())
        panel._image_source.set_value(SOURCE_IMAGE_FILE_VALUE)
        panel._save_data_to_cache()
        self.assertEqual(self._saved().image_string, 'control.png')

    def test_image_path_row_ends_with_the_other_fields(self) -> None:
        """In a wide dock, the image path row stops at the same right edge as the control image choice."""
        panel = self._panel()
        panel._enabled_checkbox.setChecked(True)
        panel._image_source.set_value(SOURCE_IMAGE_FILE_VALUE)
        host = PanelHost(panel)
        host.capture(QSize(700, 700), Orientation.SIDE)
        right_edge = panel._image_source.mapTo(panel, QPoint(panel._image_source.width(), 0)).x()
        row_right_edge = panel._image_path_row.mapTo(panel, QPoint(panel._image_path_row.width(), 0)).x()
        self.assertTrue(panel._image_path_row.isVisible())
        self.assertEqual(row_right_edge, right_edge)
        host.release()

    def test_saved_image_file_loads_as_image_file(self) -> None:
        """A unit saved with an image path opens with Image file chosen and the path shown."""
        self._save_off_depth_unit(0)
        panel = self._panel()
        self.assertEqual(panel._image_source.value(), SOURCE_IMAGE_FILE_VALUE)
        self.assertEqual(panel._image_path_edit.text(), 'refs/pose.png')

    def test_loads_legacy_saved_unit(self) -> None:
        """A unit saved by an older version opens with its values."""
        with open(f'{TEST_RESOURCE_DIR}/controlnet_units/legacy_comfyui_unit.json', encoding='utf-8') as file:
            self.cache.set(CACHE_KEY, file.read())
        saved = SavedControlNetUnit.from_json(self.cache.get(CACHE_KEY))
        panel = self._panel()
        self.assertEqual(panel._saved.enabled, saved.enabled)
        self.assertEqual(panel._control_unit.control_strength, saved.unit.control_strength)

    def test_preview_request_carries_preprocessor_values(self) -> None:
        """The preview button requests the selected preprocessor with its current parameter values."""
        panel = self._panel()
        panel._enabled_checkbox.setChecked(True)
        self._parameter_field(panel, 'low_threshold').set_value(60)
        requests: list[tuple[PreprocessorParams, str]] = []
        panel.request_preview.connect(lambda params, image: requests.append((params, image)))
        panel._preview_button.click()
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0][0].typedef.name, CANNY)
        self.assertEqual(requests[0][0].parameter_values['low_threshold'], 60)
        self.assertEqual(requests[0][1], CONTROLNET_REUSE_IMAGE_CODE)

    def test_no_preprocessor_disables_preview(self) -> None:
        """Choosing the "None" preprocessor leaves the unit without a preprocessor."""
        panel = self._panel()
        panel._enabled_checkbox.setChecked(True)
        index = panel._preprocessor_index(PREPROCESSOR_NONE)
        panel._preprocessor_combobox.setCurrentIndex(index)
        self.assertIsNone(panel._control_unit.preprocessor)
        self.assertFalse(panel._preview_button.isEnabled())

    @staticmethod
    def _preview_image() -> QImage:
        preview = QImage(64, 64, QImage.Format.Format_ARGB32_Premultiplied)
        preview.fill(0xff336699)
        return preview

    def test_preview_image_shows_for_its_unit(self) -> None:
        """A preview shows for the unit it belongs to, and returns with its tab."""
        panel = self._panel()
        panel.set_preview(self._preview_image(), 1)
        preview = panel.preview_image_widget
        self.assertFalse(preview.isVisibleTo(panel))
        panel.tab_bar.setCurrentIndex(1)
        self.assertTrue(preview.isVisibleTo(panel))
        panel.tab_bar.setCurrentIndex(0)
        self.assertFalse(preview.isVisibleTo(panel))

    def test_strip_lists_units_in_place_of_tabs(self) -> None:
        """A strip shows a unit list with the tabs' titles in place of the tabs, and choosing a row loads its unit."""
        self._save_off_depth_unit(1)
        panel = self._panel()
        panel._enabled_checkbox.setChecked(True)
        host = PanelHost(panel)
        host.capture(STRIP_SIZE, Orientation.STRIP)
        unit_list = panel.unit_list
        self.assertTrue(unit_list.isVisible())
        self.assertFalse(panel.tab_bar.isVisible())
        self.assertEqual([unit_list.item(i).text() for i in range(3)], ['1 Canny', '2 Depth', '3'])
        self.assertEqual([unit_list.item(i).toolTip() for i in range(3)], ['Unit 1: on', 'Unit 2: off', 'Unit 3: off'])
        # Every title fits without eliding:
        for row in range(unit_list.count()):
            title_width = unit_list.fontMetrics().horizontalAdvance(unit_list.item(row).text())
            self.assertGreaterEqual(unit_list.visualItemRect(unit_list.item(row)).width(), title_width)
        unit_list.setCurrentRow(1)
        self.assertEqual(panel.unit_index, 1)
        self.assertEqual(panel.tab_bar.currentIndex(), 1)
        self.assertEqual(panel._preprocessor_combobox.currentData().name, DEPTH)
        panel.tab_bar.setCurrentIndex(0)
        self.assertEqual(unit_list.currentRow(), 0)
        host.capture(QSize(STRIP_SIZE.height(), STRIP_SIZE.width()), Orientation.SIDE)
        self.assertTrue(panel.tab_bar.isVisible())
        self.assertFalse(unit_list.isVisible())
        host.release()

    def test_strip_preview_has_its_own_column(self) -> None:
        """A strip shows the preview right of the preprocessor controls, and a side panel puts it back under them."""
        panel = self._panel()
        panel._enabled_checkbox.setChecked(True)
        panel.set_preview(self._preview_image())
        host = PanelHost(panel)
        host.capture(STRIP_SIZE, Orientation.STRIP)
        preview = panel.preview_image_widget
        preprocessor = panel._preprocessor_section.widget
        self.assertTrue(preview.isVisible())
        self.assertFalse(preprocessor.isAncestorOf(preview))
        self.assertGreaterEqual(preview.mapTo(panel, QPoint()).x(),
                                preprocessor.mapTo(panel, QPoint(preprocessor.width(), 0)).x())
        self.assertLessEqual(preview.mapTo(panel, QPoint(0, preview.height())).y(), STRIP_SIZE.height())

        preprocessor.set_expanded(False)
        self.assertFalse(preview.isVisible())
        preprocessor.set_expanded(True)
        self.assertTrue(preview.isVisible())

        host.capture(QSize(STRIP_SIZE.height(), STRIP_SIZE.width()), Orientation.SIDE)
        self.assertTrue(preview.isVisible())
        self.assertTrue(preprocessor.isAncestorOf(preview))
        host.release()

    def test_tabs_show_unit_state(self) -> None:
        """A tab shows its unit's number, its control type once set up or on, and whether it is on."""
        self._save_off_depth_unit(1)
        panel = self._panel()
        self.assertEqual([panel.tab_bar.tabText(i) for i in range(3)], ['1', '2 Depth', '3'])
        panel._enabled_checkbox.setChecked(True)
        self.assertEqual(panel.tab_bar.tabText(0), '1 Canny')
        self.assertEqual(panel.tab_bar.tabToolTip(0), 'Unit 1: on')
        self.assertEqual(panel.tab_bar.tabToolTip(1), 'Unit 2: off')

    def test_inpainting_unit_marked_skipped_outside_inpaint_mode(self) -> None:
        """An inpainting unit that is on gets the skipped tooltip and note while the edit mode isn't Inpaint."""
        panel = self._panel()
        panel._preprocessor_combobox.setCurrentIndex(panel._preprocessor_index(INPAINT))
        panel._enabled_checkbox.setChecked(True)
        self.assertEqual(panel.tab_bar.tabToolTip(0), 'Unit 1: on')
        self.assertTrue(panel._skipped_note.isHidden())
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_IMG2IMG)
        self.assertEqual(panel.tab_bar.tabToolTip(0), 'Unit 1: on, skipped outside Inpaint mode')
        self.assertFalse(panel._skipped_note.isHidden())
        panel.tab_bar.setCurrentIndex(1)
        self.assertTrue(panel._skipped_note.isHidden(), 'The note follows the selected unit')
        panel.tab_bar.setCurrentIndex(0)
        panel._enabled_checkbox.setChecked(False)
        self.assertEqual(panel.tab_bar.tabToolTip(0), 'Unit 1: off')
        self.assertTrue(panel._skipped_note.isHidden())
        panel._enabled_checkbox.setChecked(True)
        self.cache.set(Cache.EDIT_MODE, EDIT_MODE_INPAINT)
        self.assertEqual(panel.tab_bar.tabToolTip(0), 'Unit 1: on')
        self.assertTrue(panel._skipped_note.isHidden())

    def test_switching_tabs_saves_and_loads_units(self) -> None:
        """Choosing another tab saves the first unit's pending edits and loads the other unit's settings."""
        self._save_off_depth_unit(1)
        panel = self._panel()
        panel._control_strength_slider.set_value(1.5)
        panel.tab_bar.setCurrentIndex(1)
        self.assertEqual(self._saved(0).unit.control_strength, 1.5)
        self.assertEqual(panel.unit_index, 1)
        self.assertEqual(panel._control_strength_slider.value(), 0.6)
        self.assertEqual(panel._preprocessor_combobox.currentData().name, DEPTH)
        panel.tab_bar.setCurrentIndex(0)
        self.assertEqual(panel._control_strength_slider.value(), 1.5)

    def test_items_show_descriptions_as_tooltips(self) -> None:
        """Control type, preprocessor and model items show their descriptions as tooltips, and an item with an empty
        description shows none."""
        panel = self._panel()
        tooltip = Qt.ItemDataRole.ToolTipRole
        control_types = panel._control_type_combobox
        self.assertEqual(control_types.itemData(control_types.findText('Canny'), tooltip), 'Follows edges.')
        for type_name in ('All', 'Depth'):
            self.assertIsNone(control_types.itemData(control_types.findText(type_name), tooltip), type_name)
        self.assertEqual(panel._preprocessor_combobox.itemData(panel._preprocessor_index(CANNY), tooltip),
                         CANNY_DESCRIPTION)
        self.assertIsNone(panel._preprocessor_combobox.itemData(panel._preprocessor_index(DEPTH), tooltip))
        models = panel._model_combobox
        canny_model_description = ControlNetModel(CANNY_MODEL).description
        self.assertNotEqual(canny_model_description, '')
        self.assertEqual(models.itemData(models.findData(CANNY_MODEL), tooltip), canny_model_description)
        self.assertIsNone(models.itemData(models.findData(CONTROLNET_MODEL_NONE), tooltip))

    def test_preprocessors_show_the_server_label(self) -> None:
        """A preprocessor is labeled with the server's label, or else its name without a "Preprocessor" suffix, and
        the section summary shows the same label."""
        panel = self._panel()
        preprocessors = panel._preprocessor_combobox
        self.assertEqual(preprocessors.itemText(panel._preprocessor_index(DEPTH)), DEPTH_LABEL)
        self.assertEqual(preprocessors.itemText(panel._preprocessor_index(INPAINT)), 'Inpaint')
        preprocessors.setCurrentIndex(panel._preprocessor_index(DEPTH))
        self.assertTrue(panel._preprocessor_section.widget.summary().startswith(DEPTH_LABEL))

    def test_preprocessors_sharing_a_label_reload(self) -> None:
        """A saved unit using the second of two preprocessors with the same label reloads that preprocessor."""
        panel = self._panel()
        panel._control_type_combobox.setCurrentText('Depth')
        panel._preprocessor_combobox.setCurrentIndex(panel._preprocessor_index(DEPTH_LERES))
        panel._save_data_to_cache()
        panel.deleteLater()
        preprocessor = self._saved().unit.preprocessor
        assert preprocessor is not None
        self.assertEqual(preprocessor.typedef.name, DEPTH_LERES)
        reloaded = self._panel()
        self.assertEqual(reloaded._preprocessor_combobox.currentData().name, DEPTH_LERES)
        self.assertEqual(reloaded._preprocessor_combobox.currentText(), DEPTH_LABEL)

    def test_off_unit_shows_summary_until_edited(self) -> None:
        """An off unit with settings shows a summary in place of its sections, and Edit settings opens them."""
        self._save_off_depth_unit(0)
        panel = self._panel()
        sections = [panel._control_image_section.widget, panel._preprocessor_section.widget,
                    panel._strength_section.widget]
        self.assertFalse(panel._off_summary.isHidden())
        self.assertTrue(all(section.isHidden() for section in sections))
        self.assertEqual([line.full_text for line in panel._off_summary_lines],
                         ['Depth · Depth map', 'depth', 'Weight 0.60, steps 0.00-1.00', 'Image file: pose.png'])
        panel._edit_settings_button.click()
        self.assertTrue(panel._off_summary.isHidden())
        self.assertFalse(any(section.isHidden() for section in sections))
        panel._edit_settings_button.click()
        self.assertTrue(all(section.isHidden() for section in sections))

    def test_unit_never_set_up_shows_its_sections(self) -> None:
        """A unit still at its default settings shows its sections with the switch off, and no Edit settings."""
        panel = self._panel()
        self.assertTrue(panel._off_summary.isHidden())
        self.assertTrue(panel._edit_settings_row.isHidden())
        self.assertFalse(panel._preprocessor_section.widget.isHidden())

    def test_disabled_unit_edits_persist_and_are_not_sent(self) -> None:
        """Settings edited while a unit is off are saved, and the unit still adds nothing to requests."""
        self._save_off_depth_unit(0)
        panel = self._panel()
        panel._edit_settings_button.click()
        panel._control_strength_slider.set_value(0.25)
        panel._save_data_to_cache()
        saved = self._saved()
        self.assertFalse(saved.enabled)
        self.assertEqual(saved.unit.control_strength, 0.25)
        self.assertIsNone(to_request_unit(saved, QImage(), False))

    def test_turning_unit_off_shows_summary(self) -> None:
        """Turning a set-up unit off replaces its sections with the summary."""
        panel = self._panel()
        panel._enabled_checkbox.setChecked(True)
        panel._control_strength_slider.set_value(0.5)
        self.assertTrue(panel._off_summary.isHidden())
        panel._enabled_checkbox.setChecked(False)
        self.assertFalse(panel._off_summary.isHidden())
        self.assertTrue(panel._strength_section.widget.isHidden())

    def test_reset_unit_keeps_enabled_state(self) -> None:
        """Reset returns the selected unit to its default settings and leaves it on."""
        self._save_off_depth_unit(0)
        panel = self._panel()
        panel._enabled_checkbox.setChecked(True)
        panel.header.reset_button.click()
        panel._save_data_to_cache()
        saved = self._saved()
        self.assertTrue(saved.enabled)
        self.assertEqual(saved.image_string, CONTROLNET_REUSE_IMAGE_CODE)
        self.assertEqual(saved.unit.control_strength, 1.0)
        assert saved.unit.preprocessor is not None
        self.assertEqual(saved.unit.preprocessor.typedef.name, CANNY)


LINEART = 'lineart'
VARIATION_HOOK_MODULE = 'intrapaint.ui.panel.generators.variation_hook'


class _ChoosingMenu(QMenu):
    """A context menu that chooses its first entry in place of opening."""

    def exec(self, *_args) -> None:  # type: ignore[override]
        """Triggers the first action."""
        self.actions()[0].trigger()


def _menu_request(panel: ControlNetPanel, field: QWidget) -> Optional[tuple[SweepTarget, str]]:
    """Opens a field's context menu, choosing "Test variations..." if the menu has it, and returns the request it
    emitted, or None if no menu opened."""
    requests: list[tuple[SweepTarget, str]] = []
    panel.variation_hook.requested.connect(lambda *args: requests.append(args))
    with mock.patch(f'{VARIATION_HOOK_MODULE}.QMenu', _ChoosingMenu):
        field.customContextMenuRequested.emit(QPoint())
    panel.variation_hook.requested.disconnect()
    return requests[0] if len(requests) > 0 else None


class ControlNetPanelVariationsTest(IntraPaintTestCase):
    """Tests which ControlNet panel fields offer "Test variations...", and what they ask to sweep."""

    def setUp(self) -> None:
        super().setUp()
        for key in CACHE_KEYS:
            self.cache.set(key, '')

    def _panel(self, webui: bool = False) -> ControlNetPanel:
        preprocessors = _preprocessors()
        preprocessors.append(ControlNetPreprocessor(name=LINEART, parameters=[
            ParameterDef(key='low_threshold', default_value=100, min_val=0, max_val=255, step_val=1),
            ParameterDef(key='mode', default_value='balanced', option_list=['fast', 'balanced']),
            ParameterDef(key='detail', default_value='low', option_list=['low', 'medium', 'high']),
            ParameterDef(key='invert', default_value=False),
            ParameterDef(key='gamma', default_value=1.0, min_val=0.0)]))
        control_types = _control_types()
        control_types['All']['module_list'].append(LINEART)
        panel = ControlNetPanel(preprocessors, control_types, CACHE_KEYS, webui, self.cache)
        panel.variation_hook.available_check = lambda _target: True
        return panel

    def test_menu_targets_the_selected_unit(self) -> None:
        """Weight, start, end and a parameter ask to sweep the unit selected when the menu opens, labeled with its
        tab number."""
        panel = self._panel()
        weight, start, end = panel.strength_fields
        panel.tab_bar.setCurrentIndex(1)
        key = CACHE_KEYS[1]
        self.assertEqual(_menu_request(panel, weight), (ControlNetTarget(key, 'control_strength'), 'ControlNet 2 weight'))
        self.assertEqual(_menu_request(panel, start), (ControlNetTarget(key, 'control_start'), 'ControlNet 2 start'))
        self.assertEqual(_menu_request(panel, end), (ControlNetTarget(key, 'control_end'), 'ControlNet 2 end'))
        threshold = next(control for control in panel.parameter_controls
                         if control.accessibleName() == 'low_threshold')
        self.assertEqual(_menu_request(panel, threshold),
                         (ControlNetTarget(key, 'low_threshold', True), 'ControlNet 2 low_threshold'))
        panel.tab_bar.setCurrentIndex(2)
        self.assertEqual(_menu_request(panel, weight),
                         (ControlNetTarget(CACHE_KEYS[2], 'control_strength'), 'ControlNet 3 weight'))

    def test_menu_follows_the_generator_check(self) -> None:
        """No menu opens while the generator's check rejects the target, such as for a unit that is off."""
        panel = self._panel()
        panel.variation_hook.available_check = lambda _target: False
        self.assertIsNone(_menu_request(panel, panel.strength_fields[0]))

    def test_pending_edit_is_saved_before_the_request(self) -> None:
        """A slider edit still waiting for the save timer is in `Cache` when the menu checks and emits its target."""
        panel = self._panel()
        panel.strength_fields[0].set_value(0.4)
        saved_weights: list[float] = []

        def _record(*_args) -> None:
            saved_weights.append(SavedControlNetUnit.from_json(self.cache.get(CACHE_KEY)).unit.control_strength)

        panel.variation_hook.requested.connect(_record)
        self.assertIsNotNone(_menu_request(panel, panel.strength_fields[0]))
        self.assertEqual(saved_weights, [0.4])

    def test_only_sweepable_parameters_offer_the_menu(self) -> None:
        """Bounded numbers, dropdowns and checkboxes offer the menu. An unbounded number doesn't."""
        panel = self._panel()
        panel._preprocessor_combobox.setCurrentIndex(panel._preprocessor_index(LINEART))
        controls = panel.parameter_controls
        self.assertEqual(len(controls), 5)
        requested = [_menu_request(panel, control) for control in controls]
        targets = {request[0].field for request in requested
                   if request is not None and isinstance(request[0], ControlNetTarget)}
        self.assertEqual(targets, {'low_threshold', 'mode', 'detail', 'invert'})
        self.assertEqual(sum(request is None for request in requested), 1)

    def test_hidden_resolution_offers_no_menu(self) -> None:
        """Resolution has no menu while Pixel perfect hides it, and offers it once shown."""
        panel = self._panel(webui=True)
        resolution = next(control for control in panel.parameter_controls if control.accessibleName() == 'Resolution')
        self.assertIsNone(_menu_request(panel, resolution))
        assert panel._px_perfect_checkbox is not None
        panel._px_perfect_checkbox.setChecked(False)
        self.assertEqual(_menu_request(panel, resolution),
                         (ControlNetTarget(CACHE_KEY, PREPROCESSOR_RES_PARAM_KEY, True), 'ControlNet 1 Resolution'))


class ParameterDefWidgetTest(IntraPaintTestCase):
    """Tests widgets built from ParameterDef values."""

    def test_widget_reports_changes(self) -> None:
        """An int parameter makes a widget limited to its range, and edits are passed to the callback."""
        param = ParameterDef(key='low_threshold', default_value=100, min_val=0, max_val=255, step_val=1)
        values: list[Any] = []
        widget = create_parameter_widget(param, 40, values.append)
        self.assertEqual(widget.value(), 40)  # type: ignore[union-attr]
        widget.setValue(50)  # type: ignore[union-attr]
        self.assertEqual(values[-1], 50)

    def test_invalid_initial_value_uses_default(self) -> None:
        """A value outside the parameter's range is replaced by the default."""
        param = ParameterDef(key='low_threshold', default_value=100, min_val=0, max_val=255, step_val=1)
        widget = create_parameter_widget(param, 999, lambda _: None)
        self.assertEqual(widget.value(), 100)  # type: ignore[union-attr]

    def test_field_reports_changes(self) -> None:
        """A numeric parameter makes a slider field over its range, and edits are passed to the callback."""
        param = ParameterDef(key='threshold', default_value=0.5, min_val=0.0, max_val=1.0, step_val=0.1)
        values: list[Any] = []
        field = create_parameter_field(param, 0.2, values.append)
        self.assertIsInstance(field, SliderField)
        self.assertEqual((field.minimum(), field.maximum(), field.value()), (0.0, 1.0, 0.2))
        field.set_value(0.7)
        self.assertEqual(values[-1], 0.7)
        self.assertEqual(create_parameter_field(param, 5.0, values.append).value(), 0.5)

    def test_label_comes_from_display_name(self) -> None:
        """Parameters are labeled with their display name when they have one and with their key otherwise."""
        webui_param = ParameterDef(key='threshold_a', default_value=1.0, display_name='Low threshold')
        comfy_param = ParameterDef(key='low_threshold', default_value=1, description='Lower bound')
        self.assertEqual((parameter_label(webui_param), parameter_tooltip(webui_param)), ('Low threshold', ''))
        self.assertEqual((parameter_label(comfy_param), parameter_tooltip(comfy_param)),
                         ('low_threshold', 'Lower bound'))
