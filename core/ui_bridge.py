"""Optional UI callback bridge so core/ stays headless and UI-agnostic."""
from typing import Any, Callable, Optional

_printer: Optional[Callable[[Any], None]] = None
_selector: Optional[Callable[..., Any]] = None
_prompter: Optional[Callable[..., Any]] = None
_clearer: Optional[Callable[[], None]] = None


def register_ui_handlers(
    printer: Optional[Callable[[Any], None]] = None,
    selector: Optional[Callable[..., Any]] = None,
    prompter: Optional[Callable[..., Any]] = None,
    clearer: Optional[Callable[[], None]] = None,
) -> None:
    """Register interactive UI callbacks for printer, selector, prompter, and clearer."""
    global _printer, _selector, _prompter, _clearer
    if printer is not None:
        _printer = printer
    if selector is not None:
        _selector = selector
    if prompter is not None:
        _prompter = prompter
    if clearer is not None:
        _clearer = clearer


def emit(message: Any = "") -> None:
    """Emit a message or renderable to the registered UI printer if available."""
    if _printer is not None:
        _printer(message)


def select_option(*args: Any, default_value: Any = None, **kwargs: Any) -> Any:
    """Prompt user via registered selector, returning default_value in headless mode."""
    if _selector is not None:
        return _selector(*args, **kwargs)
    return default_value


def ask_text(*args: Any, default_value: str = "", **kwargs: Any) -> str:
    """Prompt user for text via registered prompter, returning default_value in headless mode."""
    if _prompter is not None:
        return _prompter(*args, **kwargs)
    return default_value


def clear_screen() -> None:
    """Clear terminal screen if a UI clearer callback is registered."""
    if _clearer is not None:
        _clearer()
