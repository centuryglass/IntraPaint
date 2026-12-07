"""The saved gradient list, `AppConfig.SAVED_GRADIENTS`, shared by every gradient editor.

The list holds `Gradient.serialize` strings in the order the user arranged them, at most MAX_SAVED_GRADIENTS. Gradients
compare by their serialized string, so a gradient that follows the color pair stays distinct from the same colors fixed
in its stops. Unreadable entries and entries past the cap in a hand-edited config are skipped when read, and the next
change to the list drops them.
"""
from intrapaint.config.application_config import AppConfig
from intrapaint.util.visual.gradient import Gradient

MAX_SAVED_GRADIENTS = 32


def saved_gradients(app_config: AppConfig) -> list[Gradient]:
    """Returns the first MAX_SAVED_GRADIENTS readable saved gradients, in order."""
    gradients = []
    for serialized in app_config.get(AppConfig.SAVED_GRADIENTS):
        gradient = Gradient.try_deserialize(serialized) if isinstance(serialized, str) else None
        if gradient is not None:
            gradients.append(gradient)
    return gradients[:MAX_SAVED_GRADIENTS]


def _set_saved_gradients(app_config: AppConfig, gradients: list[Gradient]) -> None:
    app_config.set(AppConfig.SAVED_GRADIENTS, [gradient.serialize() for gradient in gradients])


def saved_gradient_index(app_config: AppConfig, gradient: Gradient) -> int:
    """Returns a gradient's index in `saved_gradients()`, or -1 if it isn't saved."""
    serialized = gradient.serialize()
    for index, saved in enumerate(saved_gradients(app_config)):
        if saved.serialize() == serialized:
            return index
    return -1


def saved_gradients_full(app_config: AppConfig) -> bool:
    """Returns whether the saved gradients hold MAX_SAVED_GRADIENTS, so no new gradient can be saved."""
    return len(saved_gradients(app_config)) >= MAX_SAVED_GRADIENTS


def save_gradient(app_config: AppConfig, gradient: Gradient) -> bool:
    """Adds a gradient to the end of the saved gradients. Returns false if it was already saved or the list is full."""
    if saved_gradient_index(app_config, gradient) >= 0 or saved_gradients_full(app_config):
        return False
    _set_saved_gradients(app_config, [*saved_gradients(app_config), gradient])
    return True


def insert_saved_gradient(app_config: AppConfig, gradient: Gradient, index: int) -> bool:
    """Puts a gradient into the saved gradients before an index into `saved_gradients()`, moving it there if it is
    already saved. Returns false, changing nothing, if it is a new gradient and the list is full."""
    gradients = saved_gradients(app_config)
    saved_index = saved_gradient_index(app_config, gradient)
    if saved_index >= 0:
        del gradients[saved_index]
        if saved_index < index:
            index -= 1
    elif len(gradients) >= MAX_SAVED_GRADIENTS:
        return False
    gradients.insert(max(0, min(index, len(gradients))), gradient)
    _set_saved_gradients(app_config, gradients)
    return True


def remove_saved_gradient(app_config: AppConfig, index: int) -> None:
    """Removes the saved gradient at an index into `saved_gradients()`."""
    gradients = saved_gradients(app_config)
    if 0 <= index < len(gradients):
        del gradients[index]
        _set_saved_gradients(app_config, gradients)
