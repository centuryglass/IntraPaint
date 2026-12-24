"""Tests ImageStack's layer selection rules and the bulk commands in `layer_selection_ops`."""
from unittest.mock import patch

from PySide6.QtCore import QPoint, QSize

from intrapaint.image.composite_mode import CompositeMode
from intrapaint.image.layers import layer_selection_ops
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.image.layers.layer_content_ops import select_layers_content
from intrapaint.image.layers.layer_selection_ops import delete_selected_layers, duplicate_selected_layers, \
    extend_layer_selection, group_selected_layers, merge_selected_layers, move_selected_layers, select_all_layers, \
    set_selected_layers_composition_mode, set_selected_layers_opacity, ungroup_layer
from test.image.layers.image_stack_state import ImageStackOpTestCase

CONFIRMATION = 'intrapaint.image.layers.layer_selection_ops.request_confirmation'
MERGE_GOLDEN = 'test/resources/test_images/layer_selection/merge_selected.png'


class LayerSelectionTest(ImageStackOpTestCase):
    """Builds [top, group [inner a, inner b], bottom], with top active."""

    def setUp(self) -> None:
        super().setUp()
        self.top, self.group, self.inner_a, self.inner_b, self.bottom = self.add_nested_layers()
        self.image_stack.active_layer = self.top
        self.stack = self.image_stack.layer_stack
        self.undo_stack.clear()

    def assert_selection(self, expected: list, active) -> None:
        """Checks the selected layers in stack order, and the active layer."""
        self.assertEqual([layer.name for layer in expected],
                         [layer.name for layer in self.image_stack.selected_layers_in_order()])
        self.assertIs(active, self.image_stack.active_layer)

    # Selection model:

    def test_selection_holds_the_active_layer(self) -> None:
        """The selection starts as the active layer, and follows it when the active layer changes."""
        self.assert_selection([self.top], self.top)
        self.image_stack.active_layer = self.inner_b
        self.assert_selection([self.inner_b], self.inner_b)

    def test_select_layers_keeps_the_active_layer_selected(self) -> None:
        """An active layer missing from the requested set joins it, and the default active layer is the current one
        when selected, and otherwise the topmost."""
        self.image_stack.select_layers([self.bottom], self.inner_a)
        self.assert_selection([self.inner_a, self.bottom], self.inner_a)
        self.image_stack.select_layers([self.top, self.inner_a])
        self.assert_selection([self.top, self.inner_a], self.inner_a)
        self.image_stack.select_layers([self.bottom, self.inner_b])
        self.assert_selection([self.inner_b, self.bottom], self.inner_b)

    def test_selection_changes_are_not_undo_steps(self) -> None:
        """Selecting layers and changing the active layer record nothing, so undo leaves the selection alone."""
        self.image_stack.create_layer('new', layer_parent=self.stack, layer_index=0)
        self.undo_stack.clear()
        self.image_stack.active_layer = self.bottom
        self.image_stack.select_layers([self.top, self.bottom], self.top)
        self.image_stack.select_layers([self.top, self.inner_a, self.bottom], self.bottom)
        self.image_stack.offset_active_selection(-1)
        select_all_layers(self.image_stack)
        extend_layer_selection(self.image_stack, 1)
        self.assertEqual(0, self.undo_stack.undo_count())
        self.image_stack.select_layers([self.top, self.inner_a, self.bottom], self.inner_a)
        self.image_stack.create_layer('undone', layer_parent=self.stack, layer_index=0)
        self.undo_stack.undo()
        self.assert_selection([self.top, self.inner_a, self.bottom], self.inner_a)

    def test_selection_changes_keep_redo(self) -> None:
        """Changing the active layer or selection between an undo and a redo leaves the redo available."""
        new_layer = self.image_stack.create_layer('new', layer_parent=self.stack, layer_index=0)
        self.undo_stack.undo()
        self.image_stack.active_layer = self.bottom
        self.image_stack.offset_active_selection(-1)
        self.image_stack.select_layers([self.top, self.bottom], self.top)
        self.assertEqual(1, self.undo_stack.redo_count())
        self.undo_stack.redo()
        self.assertIn(new_layer, self.image_stack.all_layers())

    def test_setting_the_active_layer_collapses_the_selection(self) -> None:
        """Setting the active layer from anywhere else, even to the layer already active, selects it alone."""
        self.image_stack.select_layers([self.top, self.inner_a, self.bottom], self.inner_a)
        self.image_stack.offset_active_selection(1)
        self.assert_selection([self.inner_b], self.inner_b)
        self.image_stack.select_layers([self.top, self.inner_b], self.inner_b)
        self.image_stack.active_layer = self.inner_b
        self.assert_selection([self.inner_b], self.inner_b)

    def test_removal_prunes_the_selection(self) -> None:
        """Removing a selected layer, or a group holding one, drops it from the selection, also by undo and redo."""
        self.image_stack.select_layers([self.top, self.inner_a, self.bottom], self.top)
        self.image_stack.remove_layer(self.group)
        self.assert_selection([self.top, self.bottom], self.top)
        self.undo_stack.undo()
        new_layer = self.image_stack.create_layer('new', layer_parent=self.stack, layer_index=0)
        self.image_stack.select_layers([new_layer, self.top], new_layer)
        self.undo_stack.undo()
        self.assertFalse(self.image_stack.is_layer_selected(new_layer))
        self.assertTrue(self.image_stack.is_layer_selected(self.top))

    def test_root_is_selected_only_alone(self) -> None:
        """The root drops out of a multi-selection, and making it active collapses the selection to it."""
        self.image_stack.select_layers([self.stack, self.top, self.bottom], self.top)
        self.assert_selection([self.top, self.bottom], self.top)
        self.image_stack.active_layer = self.stack
        self.assert_selection([self.stack], self.stack)

    def test_effective_selection_skips_descendants_of_selected_groups(self) -> None:
        """A layer inside a selected group is left out of the set bulk commands act on."""
        self.image_stack.select_layers([self.group, self.inner_b, self.bottom], self.inner_b)
        self.assertEqual([self.group, self.bottom], self.image_stack.effective_selected_layers())

    def test_selection_signal(self) -> None:
        """`selected_layers_changed` fires once per change, and not for a request that changes nothing."""
        emitted: list[None] = []
        self.image_stack.selected_layers_changed.connect(lambda: emitted.append(None))
        self.image_stack.select_layers([self.top, self.bottom])
        self.image_stack.select_layers([self.top, self.bottom])
        self.assertEqual(1, len(emitted))

    # Duplicate:

    def test_duplicate_one_layer_matches_copy_layer(self) -> None:
        """With one layer selected, duplicating copies it above itself and keeps it active."""
        duplicate_selected_layers(self.image_stack)
        self.assertEqual(['top copy', 'top', 'group', 'bottom'], [layer.name for layer in self.stack.child_layers])
        self.assert_selection([self.top], self.top)

    def test_duplicate_selection(self) -> None:
        """Each selected layer is copied just above its original, and the copies become the selection with the topmost
        active. Undo restores the selection it acted on."""
        self.image_stack.select_layers([self.top, self.inner_b, self.bottom], self.inner_b)
        self.assert_undo_redo(lambda: duplicate_selected_layers(self.image_stack))
        self.assertEqual(['top copy', 'top', 'group', 'bottom copy', 'bottom'],
                         [layer.name for layer in self.stack.child_layers])
        self.assertEqual(['inner a', 'inner b copy', 'inner b'], [layer.name for layer in self.group.child_layers])
        copies = [self.stack.child_layers[0], self.group.child_layers[1], self.stack.child_layers[3]]
        self.assert_selection(copies, copies[0])
        self.undo_stack.undo()
        self.assert_selection([self.top, self.inner_b, self.bottom], self.inner_b)

    def test_duplicate_selected_group_copies_it_once(self) -> None:
        """A group selected with a layer inside it is copied once, with its contents."""
        self.image_stack.select_layers([self.top, self.group, self.inner_a], self.top)
        duplicate_selected_layers(self.image_stack)
        self.assertEqual(['top copy', 'top', 'group copy', 'group', 'bottom'],
                         [layer.name for layer in self.stack.child_layers])
        self.assertEqual(2, self.stack.child_layers[2].count)

    # Group:

    def test_group_layers_from_one_parent(self) -> None:
        """The group takes the topmost layer's place, holds the layers in order, and is the only selected layer."""
        self.image_stack.select_layers([self.top, self.bottom], self.top)
        self.assert_undo_redo(lambda: group_selected_layers(self.image_stack))
        new_group = self.stack.child_layers[0]
        self.assertEqual(['top', 'bottom'], [layer.name for layer in new_group.child_layers])
        self.assertEqual([new_group, self.group], self.stack.child_layers)
        self.assert_selection([new_group], new_group)

    def test_group_layers_from_different_parents(self) -> None:
        """Layers from different groups all move in, and the group lands in the topmost layer's parent."""
        self.image_stack.select_layers([self.inner_b, self.bottom, self.inner_a], self.inner_a)
        self.assert_undo_redo(lambda: group_selected_layers(self.image_stack))
        new_group = self.group.child_layers[0]
        self.assertEqual(['inner a', 'inner b', 'bottom'], [layer.name for layer in new_group.child_layers])
        self.assertEqual([self.top, self.group], self.stack.child_layers)
        self.assert_selection([new_group], new_group)

    def test_group_one_layer_wraps_it(self) -> None:
        """With one layer selected, the layer goes into a new group in its place."""
        group_selected_layers(self.image_stack)
        new_group = self.stack.child_layers[0]
        self.assertEqual([self.top], new_group.child_layers)
        self.assert_selection([new_group], new_group)

    def test_group_ignores_layers_inside_selected_groups(self) -> None:
        """A group selected with a layer inside it is wrapped whole, once."""
        self.image_stack.select_layers([self.group, self.inner_a], self.inner_a)
        group_selected_layers(self.image_stack)
        new_group = self.stack.child_layers[1]
        self.assertEqual([self.group], new_group.child_layers)
        self.assertEqual(2, self.group.count)

    def test_undo_group_restores_selection(self) -> None:
        """Undo restores the selection and active layer the command acted on."""
        self.image_stack.select_layers([self.top, self.inner_b, self.bottom], self.inner_b)
        group_selected_layers(self.image_stack)
        self.undo_stack.undo()
        self.assert_selection([self.top, self.inner_b, self.bottom], self.inner_b)

    # Ungroup:

    def test_ungroup_active_group(self) -> None:
        """The group's layers take its place in order, and the topmost one becomes active, in one undo step that
        restores the group and selection."""
        self.image_stack.active_layer = self.group
        self.assert_undo_redo(lambda: ungroup_layer(self.image_stack, self.group))
        self.assertEqual([self.top, self.inner_a, self.inner_b, self.bottom], self.stack.child_layers)
        self.assert_selection([self.inner_a], self.inner_a)
        self.undo_stack.undo()
        self.assertEqual([self.top, self.group, self.bottom], self.stack.child_layers)
        self.assertEqual([self.inner_a, self.inner_b], self.group.child_layers)
        self.assert_selection([self.group], self.group)
        self.undo_stack.redo()
        self.assert_selection([self.inner_a], self.inner_a)

    def test_ungroup_keeps_other_selected_layers(self) -> None:
        """Ungrouping a group that isn't active leaves the selection alone, including selected layers it held."""
        selected = [self.top, self.inner_a, self.inner_b]
        self.image_stack.select_layers(selected, self.inner_b)
        ungroup_layer(self.image_stack, self.group)
        self.assert_selection(selected, self.inner_b)
        self.undo_stack.undo()
        self.assert_selection(selected, self.inner_b)

    def test_ungroup_nested_group(self) -> None:
        """A nested group's layers move into the group that held it, and nested groups move whole."""
        self.image_stack.select_layers([self.inner_a], self.inner_a)
        nested = group_selected_layers(self.image_stack)
        assert nested is not None
        ungroup_layer(self.image_stack, nested)
        self.assertEqual([self.inner_a, self.inner_b], self.group.child_layers)
        self.undo_stack.undo()
        ungroup_layer(self.image_stack, self.group)
        self.assertEqual([self.top, nested, self.inner_b, self.bottom], self.stack.child_layers)
        self.assertEqual([self.inner_a], nested.child_layers)

    def test_ungroup_discards_group_compositing(self) -> None:
        """The group's opacity and blend mode aren't applied to its layers."""
        self.group.opacity = 0.5
        self.group.composition_mode = CompositeMode.MULTIPLY
        ungroup_layer(self.image_stack, self.group)
        for layer in (self.inner_a, self.inner_b):
            self.assertEqual(1.0, layer.opacity)
            self.assertEqual(CompositeMode.NORMAL, layer.composition_mode)

    def test_ungroup_hidden_group_hides_its_layers(self) -> None:
        """Layers from a hidden group stay out of the image, and undo restores each one's own visibility."""
        self.inner_b.visible = False
        self.group.visible = False
        self.image_stack.flush_render()
        before = self.image_stack.qimage()
        self.assert_undo_redo(lambda: ungroup_layer(self.image_stack, self.group))
        self.image_stack.flush_render()
        self.assertEqual(before, self.image_stack.qimage())
        self.assertFalse(self.inner_a.visible or self.inner_b.visible)
        self.undo_stack.undo()
        self.assertTrue(self.inner_a.visible)
        self.assertFalse(self.inner_b.visible or self.group.visible)

    def test_ungroup_moves_locked_layers(self) -> None:
        """A locked layer moves out of the group and stays locked, hidden group or not."""
        self.inner_a.locked = True
        self.group.visible = False
        ungroup_layer(self.image_stack, self.group)
        self.assertIs(self.stack, self.inner_a.layer_parent)
        self.assertTrue(self.inner_a.locked)
        self.assertFalse(self.inner_a.visible)

    def test_ungroup_refuses_locked_and_empty_groups(self) -> None:
        """A locked group shows the lock error, an empty one does nothing, and neither records an undo step."""
        empty = self.image_stack.create_layer_group(layer_parent=self.stack, layer_index=0)
        self.group.locked = True
        self.undo_stack.clear()
        with patch('intrapaint.image.layers.layer_stack.show_error_dialog') as error:
            ungroup_layer(self.image_stack, empty)
            error.assert_not_called()
            ungroup_layer(self.image_stack, self.group)
            error.assert_called_once()
        self.assertEqual([empty, self.top, self.group, self.bottom], self.stack.child_layers)
        self.assertEqual(0, self.undo_stack.undo_count())

    # Delete:

    def test_delete_selection(self) -> None:
        """The selected layers go in one undo step, the layer below the lowest one becomes active, and undo restores
        the selection."""
        self.image_stack.select_layers([self.top, self.inner_a], self.inner_a)
        self.assert_undo_redo(lambda: delete_selected_layers(self.image_stack))
        self.assertEqual(['group', 'bottom'], [layer.name for layer in self.stack.child_layers])
        self.assertEqual([self.inner_b], self.group.child_layers)
        self.assert_selection([self.inner_b], self.inner_b)
        self.undo_stack.undo()
        self.assert_selection([self.top, self.inner_a], self.inner_a)

    def test_delete_at_the_bottom_activates_the_layer_above(self) -> None:
        """With nothing below the deleted layers, the one above the topmost becomes active, and then the root."""
        self.image_stack.select_layers([self.inner_b, self.bottom], self.bottom)
        delete_selected_layers(self.image_stack)
        self.assert_selection([self.inner_a], self.inner_a)
        self.image_stack.select_layers(self.stack.recursive_child_layers, self.top)
        delete_selected_layers(self.image_stack)
        self.assertEqual(0, self.stack.count)
        self.assert_selection([self.stack], self.stack)

    def test_delete_with_a_locked_layer_changes_nothing(self) -> None:
        """A locked layer in the selection refuses the whole delete and shows the locked-layer error."""
        self.inner_a.locked = True
        self.undo_stack.clear()
        self.image_stack.select_layers([self.top, self.inner_a], self.top)
        before = self.capture()
        with patch('intrapaint.image.layers.layer_stack.show_error_dialog') as error_dialog:
            delete_selected_layers(self.image_stack)
        error_dialog.assert_called_once()
        self.capture().assert_matches(before, 'refused delete')
        self.assertEqual(0, self.undo_stack.undo_count())
        self.assert_selection([self.top, self.inner_a], self.top)

    # Merge:

    def merged_result(self) -> ImageLayer:
        """Merges the selection, and returns the result after checking that it is the only selected layer and active,
        at full opacity and normal blend."""
        merged = merge_selected_layers(self.image_stack)
        assert merged is not None
        self.assert_selection([merged], merged)
        self.assertEqual(1.0, merged.opacity)
        self.assertEqual(CompositeMode.NORMAL, merged.composition_mode)
        return merged

    def test_merge_composite(self) -> None:
        """The result draws each selected layer with its own opacity and blend mode, leaves out the unselected layer
        between them, and discards a hidden selected layer after a prompt naming it."""
        self.top.opacity = 0.6
        self.inner_b.composition_mode = CompositeMode.MULTIPLY
        hidden = self.add_layer('hidden', 5, QSize(8, 8), QPoint(1, 12))
        hidden.visible = False
        self.image_stack.select_layers([self.top, self.inner_b, self.bottom, hidden], self.inner_b)
        with patch(CONFIRMATION, return_value=True) as confirmation:
            merged = self.merged_result()
        confirmation.assert_called_once()
        self.assertIn('&quot;hidden&quot;', confirmation.call_args.args[2])
        self.assertEqual([merged, self.group], self.stack.child_layers)
        self.assertEqual(QPoint(), merged.transformed_bounds.topLeft())
        self.assert_image_matches_golden(merged.image, MERGE_GOLDEN)

    def test_merge_structure(self) -> None:
        """The result takes the topmost selected layer's place and name, and the unselected layer between the selected
        ones sits just below it."""
        self.image_stack.select_layers([self.top, self.bottom], self.bottom)
        merged = self.merged_result()
        self.assertEqual('top', merged.name)
        self.assertEqual([merged, self.group], self.stack.child_layers)
        self.assertEqual([self.inner_a, self.inner_b], self.group.child_layers)

    def test_merge_across_groups_ignores_parent_opacity(self) -> None:
        """A selection from two groups lands in the topmost layer's parent, and that parent's opacity and blend mode
        don't change the result."""
        self.image_stack.select_layers([self.inner_a, self.bottom], self.inner_a)
        full_opacity = self.merged_result().image
        self.undo_stack.undo()
        self.group.opacity = 0.5
        self.group.composition_mode = CompositeMode.SCREEN
        self.image_stack.select_layers([self.inner_a, self.bottom], self.inner_a)
        merged = self.merged_result()
        self.assertIs(self.group, merged.layer_parent)
        self.assertEqual(['inner a', 'inner b'], [layer.name for layer in self.group.child_layers])
        self.assertEqual([self.top, self.group], self.stack.child_layers)
        self.assert_images_equal(merged.image, full_opacity)

    def test_merge_selected_group_applies_its_opacity(self) -> None:
        """A group selected with one of its children is drawn once, with its own opacity, so with nothing else shown
        the image is unchanged."""
        self.top.visible = False
        self.group.opacity = 0.5
        self.inner_a.composition_mode = CompositeMode.MULTIPLY
        before = self.image_stack.qimage()
        self.image_stack.select_layers([self.group, self.inner_a, self.bottom], self.inner_a)
        merged = self.merged_result()
        self.assertEqual([self.top, merged], self.stack.child_layers)
        self.assertEqual('group', merged.name)
        self.assert_images_equal(self.image_stack.qimage(), before)

    def test_undo_merge_restores_selection(self) -> None:
        """The merge is one undo step, and undo restores the selection and active layer."""
        self.image_stack.select_layers([self.top, self.inner_a, self.bottom], self.inner_a)
        self.assert_undo_redo(lambda: merge_selected_layers(self.image_stack))
        self.undo_stack.undo()
        self.assert_selection([self.top, self.inner_a, self.bottom], self.inner_a)

    def test_merge_with_a_locked_layer_changes_nothing(self) -> None:
        """A locked layer in the selection refuses the whole merge and shows the locked-layer error."""
        self.inner_a.locked = True
        self.undo_stack.clear()
        self.image_stack.select_layers([self.top, self.inner_a], self.top)
        before = self.capture()
        with patch('intrapaint.image.layers.layer_stack.show_error_dialog') as error_dialog:
            self.assertIsNone(merge_selected_layers(self.image_stack))
        error_dialog.assert_called_once()
        self.capture().assert_matches(before, 'refused merge')
        self.assertEqual(0, self.undo_stack.undo_count())

    def test_cancelled_hidden_layer_prompt_changes_nothing(self) -> None:
        """Cancelling the prompt about deleting hidden layers changes nothing."""
        self.bottom.visible = False
        self.undo_stack.clear()
        self.image_stack.select_layers([self.top, self.bottom], self.top)
        before = self.capture()
        with patch(CONFIRMATION, return_value=False) as confirmation:
            self.assertIsNone(merge_selected_layers(self.image_stack))
        confirmation.assert_called_once()
        self.capture().assert_matches(before, 'cancelled merge')
        self.assertEqual(0, self.undo_stack.undo_count())
        self.assert_selection([self.top, self.bottom], self.top)

    def test_hidden_layer_prompt_lists_hidden_layers_in_selected_groups(self) -> None:
        """The prompt names hidden layers inside a selected group, and a hidden group without the layers in it."""
        self.inner_a.visible = False
        self.image_stack.select_layers([self.top, self.group], self.top)
        with patch(CONFIRMATION, return_value=True) as confirmation:
            self.merged_result()
        self.assertIn('&quot;inner a&quot;', confirmation.call_args.args[2])
        self.undo_stack.undo()
        self.group.visible = False
        self.image_stack.select_layers([self.top, self.group], self.top)
        with patch(CONFIRMATION, return_value=True) as confirmation:
            self.merged_result()
        message = confirmation.call_args.args[2]
        self.assertIn('&quot;group&quot;', message)
        self.assertNotIn('&quot;inner a&quot;', message)

    def test_cancelled_non_destructive_merge_changes_nothing(self) -> None:
        """Merging a text layer asks once for the whole selection, and cancelling changes nothing."""
        text_layer = self.image_stack.create_text_layer(layer_parent=self.group, layer_index=0)
        self.undo_stack.clear()
        self.image_stack.select_layers([self.top, text_layer, self.bottom], self.top)
        before = self.capture()
        with patch('intrapaint.image.layers.non_destructive_layer.request_confirmation',
                   return_value=False) as confirmation:
            self.assertIsNone(merge_selected_layers(self.image_stack))
        confirmation.assert_called_once()
        self.capture().assert_matches(before, 'cancelled merge')
        self.assertEqual(0, self.undo_stack.undo_count())

    def test_merge_one_layer_merges_down(self) -> None:
        """With one layer selected, merge selected is merge down."""
        self.image_stack.active_layer = self.inner_a
        with patch('intrapaint.image.layers.layer_selection_ops.merge_layer_down') as merge_down:
            self.assertIsNone(merge_selected_layers(self.image_stack))
        merge_down.assert_called_once_with(self.image_stack, self.inner_a)

    # Move:

    def test_move_selection_keeps_its_order(self) -> None:
        """The selected layers move together to the drop spot in stack order, as one undo step, and stay selected."""
        self.image_stack.select_layers([self.top, self.inner_b], self.inner_b)
        self.assert_undo_redo(lambda: move_selected_layers(self.image_stack, self.stack, self.stack.count))
        self.assertEqual(['group', 'bottom', 'top', 'inner b'], [layer.name for layer in self.stack.child_layers])
        self.assert_selection([self.top, self.inner_b], self.inner_b)
        self.undo_stack.undo()
        self.assert_selection([self.top, self.inner_b], self.inner_b)

    def test_move_selection_into_a_group(self) -> None:
        """Layers from different parents land together inside a group, at an index counted before the move."""
        self.image_stack.select_layers([self.top, self.bottom], self.top)
        move_selected_layers(self.image_stack, self.group, 1)
        self.assertEqual(['inner a', 'top', 'bottom', 'inner b'], [layer.name for layer in self.group.child_layers])
        self.assertEqual([self.group], self.stack.child_layers)

    def test_move_within_a_group_counts_moved_siblings(self) -> None:
        """Moving siblings down past each other lands them above the layer at the drop index."""
        middle = self.add_layer('middle', 5, QSize(4, 4), QPoint(), self.stack)
        self.stack.move_layer(middle, 1)
        # [top, middle, group, bottom]: move top and group below bottom's slot, above nothing.
        self.image_stack.select_layers([self.top, self.group], self.top)
        move_selected_layers(self.image_stack, self.stack, 3)
        self.assertEqual(['middle', 'top', 'group', 'bottom'], [layer.name for layer in self.stack.child_layers])

    def test_move_in_place_does_nothing(self) -> None:
        """A drop that leaves the layers where they are adds no undo step."""
        self.image_stack.select_layers([self.inner_a, self.inner_b], self.inner_a)
        self.undo_stack.clear()
        move_selected_layers(self.image_stack, self.group, 2)
        move_selected_layers(self.image_stack, self.group, 0)
        self.assertEqual(0, self.undo_stack.undo_count())

    def test_drop_into_a_dragged_group_is_refused(self) -> None:
        """Dragged groups and the groups inside them can't take the drop."""
        inner_group = self.add_group('inner group', self.group)
        self.image_stack.select_layers([self.top, self.group], self.top)
        for target in (self.group, inner_group):
            self.assertFalse(layer_selection_ops.selected_layers_can_move_into(self.image_stack, self.top, target))
        self.assertTrue(layer_selection_ops.selected_layers_can_move_into(self.image_stack, self.top, self.stack))

    # Opacity and mode:

    def test_set_opacity_changes_every_selected_layer(self) -> None:
        """Opacity reaches a selected group and its selected child alike, skips an unselected child, leaves mode
        alone, and undoes in one step that restores the selection."""
        self.inner_a.opacity = 0.25
        self.group.composition_mode = CompositeMode.MULTIPLY
        self.undo_stack.clear()
        self.image_stack.select_layers([self.group, self.inner_a, self.bottom], self.bottom)
        set_selected_layers_opacity(self.image_stack, 0.5)
        for layer in (self.group, self.inner_a, self.bottom):
            self.assertEqual(0.5, layer.opacity, layer.name)
        self.assertEqual(1.0, self.inner_b.opacity)
        self.assertEqual(1.0, self.top.opacity)
        self.assertEqual(CompositeMode.MULTIPLY, self.group.composition_mode)
        self.assertEqual(1, self.undo_stack.undo_count())
        self.image_stack.active_layer = self.top
        self.undo_stack.undo()
        self.assertEqual([1.0, 0.25, 1.0], [self.group.opacity, self.inner_a.opacity, self.bottom.opacity])
        self.assert_selection([self.group, self.inner_a, self.bottom], self.bottom)

    def test_set_mode_changes_every_selected_layer(self) -> None:
        """Blend mode reaches every selected layer, leaves opacity alone, and undoes in one step."""
        self.top.opacity = 0.5
        self.undo_stack.clear()
        self.image_stack.select_layers([self.top, self.group, self.inner_b], self.top)
        set_selected_layers_composition_mode(self.image_stack, CompositeMode.SCREEN)
        for layer in (self.top, self.group, self.inner_b):
            self.assertEqual(CompositeMode.SCREEN, layer.composition_mode, layer.name)
        self.assertEqual(CompositeMode.NORMAL, self.inner_a.composition_mode)
        self.assertEqual(0.5, self.top.opacity)
        self.assertEqual(1, self.undo_stack.undo_count())
        self.undo_stack.undo()
        for layer in (self.top, self.group, self.inner_b):
            self.assertEqual(CompositeMode.NORMAL, layer.composition_mode, layer.name)

    def test_set_property_with_one_layer_selected(self) -> None:
        """With one layer selected, opacity and mode act as the layer's own setters, and an unchanged value records
        nothing."""
        set_selected_layers_opacity(self.image_stack, 1.0)
        set_selected_layers_composition_mode(self.image_stack, CompositeMode.NORMAL)
        self.assertEqual(0, self.undo_stack.undo_count())
        set_selected_layers_opacity(self.image_stack, 0.3)
        set_selected_layers_composition_mode(self.image_stack, CompositeMode.DARKEN)
        self.assertEqual(0.3, self.top.opacity)
        self.assertEqual(CompositeMode.DARKEN, self.top.composition_mode)
        self.assertEqual(2, self.undo_stack.undo_count())

    # Select all and extend:

    def test_select_all_layers(self) -> None:
        """Every layer under the root is selected, and the active layer stays active."""
        self.image_stack.active_layer = self.inner_a
        select_all_layers(self.image_stack)
        self.assert_selection(self.stack.recursive_child_layers, self.inner_a)
        self.image_stack.active_layer = self.stack
        select_all_layers(self.image_stack)
        self.assert_selection(self.stack.recursive_child_layers, self.top)

    def test_extend_selection(self) -> None:
        """Extending adds the next layer up or down and makes it active, and stops at the root."""
        extend_layer_selection(self.image_stack, 1)
        self.assert_selection([self.top, self.group], self.group)
        extend_layer_selection(self.image_stack, 1)
        self.assert_selection([self.top, self.group, self.inner_a], self.inner_a)
        self.image_stack.active_layer = self.top
        extend_layer_selection(self.image_stack, -1)
        self.assert_selection([self.top], self.top)

    def test_select_contents_of_several_layers(self) -> None:
        """Selecting several layers' contents selects their union."""
        select_layers_content(self.image_stack, [self.top, self.inner_b])
        image = self.image_stack.selection_layer.image
        self.assertGreater(image.pixelColor(3, 3).alpha(), 0)
        self.assertGreater(image.pixelColor(20, 15).alpha(), 0)
        self.assertEqual(image.pixelColor(30, 1).alpha(), 0)
