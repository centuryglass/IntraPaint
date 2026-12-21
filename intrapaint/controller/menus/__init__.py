"""The main window's top-level menus, one `CommandSet` class per menu.

Each module owns its menu's `MenuPath` and the `@menu_action` methods it holds. A menu class takes the collaborators
its actions use, never `AppController`, which constructs the menus, shows them through its `MenuBuilder` and keeps the
wiring between them.
"""
