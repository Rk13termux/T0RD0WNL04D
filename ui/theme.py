"""Sistema visual compartido de T0RD0WNL04D.

Centraliza paleta, tablas y barras de progreso para que toda la app se
vea igual. Solo afecta la presentación: no cambia ninguna lógica.
"""
from rich import box
from rich.console import Console
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
)
from rich.table import Column, Table

# --- Paleta ---------------------------------------------------------------
ACCENT = "bright_red"
ACCENT_SOFT = "dark_red"
FG = "white"
MUTED = "grey58"
OK = "green3"
WARN = "yellow3"
ERR = "red1"
BAR_BG = "grey23"

SPINNER = "dots12"

console = Console()


# --- Tablas ---------------------------------------------------------------
def data_table(**kwargs) -> Table:
    """Tabla de datos estándar: sin borde exterior, cabecera en acento."""
    options = dict(
        box=box.SIMPLE_HEAD,
        header_style=f"bold {ACCENT}",
        border_style=MUTED,
        row_styles=["", "dim"],
        padding=(0, 1),
        show_edge=False,
        expand=True,
        pad_edge=False,
    )
    options.update(kwargs)
    return Table(**options)


def kv_grid(label_style: str = f"bold {MUTED}", value_style: str = FG) -> Table:
    """Rejilla de dos columnas para pares etiqueta/valor."""
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style=label_style, justify="left", no_wrap=True)
    grid.add_column(style=value_style)
    return grid


def section_title(title: str, count: int | None = None) -> str:
    """Título de sección con contador opcional."""
    line = f"[bold {FG}]{title}[/bold {FG}]"
    if count is not None:
        line += f"  [dim {MUTED}]{count}[/dim {MUTED}]"
    return line


# --- Barras de progreso ---------------------------------------------------
def _bar() -> BarColumn:
    return BarColumn(
        bar_width=None,
        style=BAR_BG,
        complete_style=ACCENT,
        finished_style=OK,
        pulse_style=ACCENT,
    )


def _description(width: int | None = None) -> TextColumn:
    # Ancho estable y recorte limpio para que la barra no "baile" ni salte de
    # línea con títulos largos.
    if width is None:
        width = max(16, min(28, console.width // 3))
    return TextColumn(
        "{task.description}",
        table_column=Column(width=width, no_wrap=True, overflow="ellipsis"),
    )


def download_progress() -> Progress:
    """Progreso por porcentaje (yt-dlp informa % durante la descarga)."""
    columns = [
        SpinnerColumn(SPINNER, style=ACCENT),
        _description(),
        _bar(),
        TaskProgressColumn(style=FG),
    ]
    if console.width >= 70:
        columns.append(TimeElapsedColumn())
    return Progress(*columns, console=console, expand=True)


def steps_progress() -> Progress:
    """Progreso por elementos (n/total) con tiempos cuando hay espacio."""
    columns = [
        SpinnerColumn(SPINNER, style=ACCENT),
        _description(),
        _bar(),
        MofNCompleteColumn(),
        TaskProgressColumn(),
    ]
    if console.width >= 84:
        columns += [TimeElapsedColumn(), TimeRemainingColumn()]
    return Progress(*columns, console=console, expand=True)


def percent_progress() -> Progress:
    """Alias semántico para tareas que reportan porcentaje (ej. transcripción)."""
    return download_progress()
