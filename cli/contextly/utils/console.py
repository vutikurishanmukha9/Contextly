import os

from rich.console import Console

console = Console(record=True)
error_console = Console(stderr=True)


def clipboard_allowed(disabled: bool) -> bool:
    ci = os.environ.get("CI", "").strip().lower()
    return not disabled and ci in {"", "0", "false", "no", "off"}
