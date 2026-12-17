"""Compatibility namespace for directory listing and lifecycle operations."""

PUBLIC_NAMES = ("list_folder", "create_directory", "copy_directory", "move_directory", "delete_directory")


def __getattr__(name):
    if name not in PUBLIC_NAMES:
        raise AttributeError(name)
    from app.tools import file_tools
    return getattr(file_tools, name)
