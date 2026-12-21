"""Tags widgets and actions with help IDs, and gives them their entry's text as What's This text."""
from typing import Optional

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QWidget

from intrapaint.help.help_definitions import HelpEntry, help_entry
from intrapaint.util.rich_text import escape_rich_text

# The Qt property holding a widget's or action's help ID:
HELP_ID_PROPERTY = 'help_id'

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


def set_help_id(target: QWidget | QAction, help_id: str) -> None:
    """Records a help ID on a widget or action, and sets its What's This text from the ID's entry.

    A stub entry clears the What's This text. Raises `KeyError` for an unknown ID.
    """
    entry = help_entry(help_id)
    target.setProperty(HELP_ID_PROPERTY, help_id)
    target.setWhatsThis(whats_this_text(entry))


def get_help_id(target: QWidget | QAction) -> Optional[str]:
    """Returns the help ID recorded on a widget or action, or None."""
    help_id = target.property(HELP_ID_PROPERTY)
    return help_id if isinstance(help_id, str) else None
