"""Step-by-step cookie extraction tutorials rendered through the UI bridge."""
from rich import box
from rich.table import Table

from core.cookie_store.specs import COOKIE_SPECS, normalize_platform_key
from core.ui_bridge import clear_screen, emit


def show_cookie_tutorial(platform: str) -> None:
    """Display cookie retrieval guide for the specified platform."""
    clear_screen()
    plat = normalize_platform_key(platform)
    spec = COOKIE_SPECS.get(plat)
    table = Table(
        title=f"[bold cyan][TUTORIAL] HOW TO GET {platform.upper()} CREDENTIALS[/bold cyan]",
        box=box.ASCII,
        border_style="cyan",
        header_style="bold yellow",
    )
    table.add_column("Step", style="bold white", width=8)
    table.add_column("Instructions", style="dim white")

    if spec:
        for idx, step_text in enumerate(spec.tutorial_steps, 1):
            table.add_row(str(idx), step_text)

    emit()
    emit(table)
    emit()
