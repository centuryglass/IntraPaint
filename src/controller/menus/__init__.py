"""The main window's top-level menus, one `MenuBuilder` class per menu.

Each module owns its menu's `MenuPath` and the `@menu_action` methods it holds. A menu class takes the collaborators
its actions use, never `AppController`, which constructs and builds the menus and keeps the wiring between them.
"""
