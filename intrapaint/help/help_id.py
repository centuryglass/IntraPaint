"""Tags widgets and actions with help IDs, and gives them their entry's text as What's This text.

`test/ui/help_coverage_test.py` fails on an interactive widget or menu action that has no help ID, isn't inside a widget
tagged with `covers_children`, and isn't marked with `set_help_exempt`.
"""
from typing import Optional

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QWidget

from intrapaint.help.help_definitions import HelpEntry, help_entry
from intrapaint.util.rich_text import escape_rich_text

# The Qt property holding a widget's or action's help ID:
HELP_ID_PROPERTY = 'help_id'
# The Qt property set on a widget whose help ID also covers the widgets inside it:
HELP_COVERS_CHILDREN_PROPERTY = 'help_covers_children'
# The Qt property set on a widget or action that needs no help:
HELP_EXEMPT_PROPERTY = 'help_exempt'

# Colons a label may end with, half-width and full-width:
LABEL_COLONS = ':\uff1a'


def whats_this_text(entry: HelpEntry) -> str:
    """Returns an entry's translated title, summary and body as rich text, or an empty string for a stub.

    The text is plain, so it is escaped. A title's trailing colon, which config labels carry, is dropped.
    """
    if entry.is_stub:
        return ''
    title = entry.translated_title().rstrip().rstrip(LABEL_COLONS)
    paragraphs = [f'<b>{escape_rich_text(title)}</b>']
    summary = entry.translated_summary()
    if summary != '':
        paragraphs.append(escape_rich_text(summary))
    body = entry.translated_body()
    paragraphs += [escape_rich_text(paragraph.strip()) for paragraph in body.split('\n\n') if paragraph.strip() != '']
    return ''.join(f'<p>{paragraph}</p>' for paragraph in paragraphs)


def set_help_id(target: QWidget | QAction, help_id: str, covers_children: bool = False) -> None:
    """Records a help ID on a widget or action, and sets its What's This text from the ID's entry.

    A stub entry clears the What's This text. Raises `KeyError` for an unknown ID.

    Parameters
    ----------
    target: QWidget | QAction
        The widget or action to tag.
    help_id: str
        An explicit or implicit help ID.
    covers_children: bool, default=False
        Whether the entry also describes the widgets inside `target`, so they need no help IDs. Set it on a composite
        control, not on a container of unrelated controls. Qt already shows a parent's What's This text for a child
        that has none, so this only affects help coverage.
    """
    entry = help_entry(help_id)
    target.setProperty(HELP_ID_PROPERTY, help_id)
    target.setProperty(HELP_COVERS_CHILDREN_PROPERTY, covers_children)
    target.setWhatsThis(whats_this_text(entry))


def get_help_id(target: QWidget | QAction) -> Optional[str]:
    """Returns the help ID recorded on a widget or action, or None."""
    help_id = target.property(HELP_ID_PROPERTY)
    return help_id if isinstance(help_id, str) else None


def help_covers_children(widget: QWidget) -> bool:
    """Returns whether a widget's help ID was set with `covers_children`."""
    return widget.property(HELP_COVERS_CHILDREN_PROPERTY) is True


def set_help_exempt(target: QWidget | QAction) -> None:
    """Marks a widget or action as needing no help ID, such as a dialog's Cancel button. The widgets inside it still
    need theirs."""
    target.setProperty(HELP_EXEMPT_PROPERTY, True)


def is_help_exempt(target: QWidget | QAction) -> bool:
    """Returns whether a widget or action was marked with `set_help_exempt`."""
    return target.property(HELP_EXEMPT_PROPERTY) is True
