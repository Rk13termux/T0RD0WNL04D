import os
import unicodedata
from pathlib import Path
from rich.console import Console
from rich.errors import MarkupError
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.align import Align
from rich import box

from core.utils import FORMATS, VIDEO_FORMATS, format_duration
from ui.theme import ACCENT, FG, MUTED, OK, WARN, ERR, data_table, kv_grid

console = Console()


def _print_safe(text, **kwargs):
    """Imprime tolerando texto ajeno con corchetes (títulos, rutas, nombres)."""
    try:
        console.print(text, **kwargs)
    except MarkupError:
        console.print(str(text), markup=False, **kwargs)


def prompt_ask(prompt_text, default=""):
    """Replacement for Prompt.ask that avoids ^M echo in Termux."""
    _print_safe(prompt_text, end=" ")
    try:
        val = input()
    except (EOFError, KeyboardInterrupt):
        return default
    if not val and default != "":
        return str(default)
    return val if val else default


def press_enter():
    """Wait for Enter key press, avoiding Rich input issues."""
    _print_safe(f"\n[dim]Pulsa [bold {ACCENT}]Enter[/bold {ACCENT}] para continuar…[/dim]", end="")
    try:
        input()
    except (EOFError, KeyboardInterrupt):
        pass


_YES = frozenset({
    "s", "si", "y", "yes", "yeah", "yep", "ok", "okay", "okey",
    "vale", "dale", "claro", "1", "true", "verdadero",
})
_NO = frozenset({"n", "no", "nop", "nel", "0", "false", "falso"})


def _normalize_answer(value):
    """Minúsculas y sin tildes: 'Sí' -> 'si', 'NO' -> 'no'."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text.strip().lower()


def confirm_ask(prompt_text, default=True):
    """Confirmación S/N tolerante a acentos y a respuestas habituales.

    Nunca cancela por una respuesta que no se entiende: vuelve a preguntar.
    """
    suffix = (
        f" [{OK}]S[/{OK}]/[{MUTED}]n[/{MUTED}]"
        if default
        else f" [{MUTED}]s[/{MUTED}]/[{OK}]N[/{OK}]"
    )
    while True:
        _print_safe(f"{prompt_text} {suffix}", end=" ")
        try:
            val = input()
        except (EOFError, KeyboardInterrupt):
            return default

        key = _normalize_answer(val)
        if not key:
            return default
        if key in _YES:
            return True
        if key in _NO:
            return False

        console.print(
            f"[{WARN}]Responde [bold]{'S' if default else 's'}[/bold] o "
            f"[bold]{'n' if default else 'N'}[/bold] "
            f"[dim](Enter = {'S' if default else 'N'})[/dim][/{WARN}]"
        )


def ask_format(valid_keys=None, default="1"):
    """Pide una opción de formato hasta que sea válida."""
    valid = {str(k) for k in (valid_keys or FORMATS.keys())}
    while True:
        key = prompt_ask(
            "  [bright_red]3L3G1R 0PC10N[/bright_red] "
            f"[bright_red]\u28ff[/bright_red] "
            f"[dim](Enter = {default})[/dim]",
            default=default,
        ).strip()
        if key in valid:
            return key
        options = ", ".join(sorted(valid, key=lambda v: (len(v), v)))
        console.print(
            f"[{ERR}]Opción inválida.[/{ERR}] "
            f"[{MUTED}]Elige un número de la tabla: {options}[/{MUTED}]"
        )


def clear():
    os.system('clear')
    print('\033[3J', end='')


def show_section_header(title):
    console.print()
    console.print(Panel(
        f"[bold {FG}]{escape(str(title))}[/bold {FG}]",
        border_style=ACCENT,
        box=box.ROUNDED,
        padding=(0, 2),
        expand=False,
    ))
    console.print()


def show_banner():
    clear()

    initials_bin = "01010011 01001100"

    colored_title = (
        "[bold white]T[/bold white]"
        "[bold bright_red]0[/bold bright_red]"
        "[bold white]RD[/bold white]"
        "[bold bright_red]0[/bold bright_red]"
        "[bold white]WNL[/bold white]"
        "[bold bright_red]0[/bold bright_red]"
        "[bold blue]4[/bold blue]"
        "[bold white]D[/bold white]"
    )

    top = Table.grid(padding=(0, 6))
    top.add_column(justify="left", no_wrap=True)
    top.add_column(justify="right", no_wrap=True)
    top.add_row(colored_title, f"[dim {ACCENT}]{initials_bin}[/dim {ACCENT}]")

    body = Table.grid(padding=(0, 0))
    body.add_column()
    body.add_row(top)
    body.add_row(f"[{ACCENT}]{'─' * 44}[/{ACCENT}]")
    body.add_row(f"[{MUTED}]Descarga música y video desde YouTube[/{MUTED}]")
    body.add_row(
        f"[bold {FG}]By S3B4ST14N L4R4[/bold {FG}]  [{MUTED}]·[/{MUTED}]  "
        f"[dim {MUTED}]v.RK13.1.1[/dim {MUTED}]"
    )

    console.print()
    console.print(Panel(
        body,
        border_style=ACCENT,
        box=box.ROUNDED,
        padding=(1, 4),
    ))
    console.print()


def _menu_group(title, items):
    console.print(f"  [bold dim {MUTED}]{title.upper()}[/bold dim {MUTED}]")
    for key, label in items:
        console.print(f"  [{ACCENT}]{key:>2}[/{ACCENT}]  [{FG}]{label}[/{FG}]")
    console.print()


def show_menu():
    _menu_group("Música", [
        ("1", "🎧  Spotify"),
        ("2", "🔍  Buscar en YouTube"),
        ("3", "🎵  Una canción"),
        ("4", "📋  Lista de audio"),
        ("5", "🔗  Varios audios"),
    ])
    _menu_group("Video", [
        ("6", "🎬  Un video"),
        ("7", "📺  Lista de videos"),
        ("8", "🔗  Varios videos"),
    ])
    _menu_group("Sistema", [
        ("9", "📖  Ver registro"),
        ("10", "🛠️  T00L5RK13"),
        ("11", "⚙️  Ajustes de la app"),
        ("12", "🎙️  Transcribir"),
    ])
    _menu_group("Salir", [
        ("13", "🚪  Cerrar la app"),
    ])


def _meta_panel(title, table, subtitle=None):
    console.print(Panel(
        table,
        title=f"[bold {FG}]{escape(str(title))}[/bold {FG}]",
        title_align="left",
        subtitle=f"[dim {MUTED}]{escape(str(subtitle))}[/dim {MUTED}]" if subtitle else None,
        subtitle_align="right",
        border_style=ACCENT,
        box=box.ROUNDED,
        padding=(0, 1),
    ))


def show_info_panel(info):
    dur = format_duration(info.get("duration", 0))
    upload_date = info.get("upload_date", "")
    if upload_date and len(upload_date) == 8:
        upload_date = f"{upload_date[6:8]}/{upload_date[4:6]}/{upload_date[:4]}"

    grid = kv_grid()
    grid.add_row("Título", f"[bold {FG}]{escape(info.get('title', '?')[:60])}[/bold {FG}]")
    grid.add_row("Canal", f"[{FG}]{escape(str(info.get('uploader', '?')))}[/{FG}]")
    grid.add_row("Duración", f"[{FG}]{dur}[/{FG}]")
    grid.add_row("Fecha", f"[{FG}]{upload_date or '?'}[/{FG}]")
    grid.add_row("Vistas", f"[{FG}]{info.get('view_count', 0):,}[/{FG}]")
    if info.get("like_count"):
        grid.add_row("Likes", f"[{FG}]{info['like_count']:,}[/{FG}]")
    if info.get("playlist_count"):
        grid.add_row("Playlist", f"[{FG}]{escape(str(info['playlist']))}[/{FG}] [{MUTED}]({info['playlist_count']} videos)[/{MUTED}]")

    _meta_panel("Información", grid)


def _formats_table(formats, quality_key):
    table = data_table()
    table.add_column("#", style=f"bold {ACCENT}", width=3, justify="right")
    table.add_column("Formato", style=FG)
    table.add_column("Extensión", style=OK)
    table.add_column("Calidad", style=MUTED, justify="right")
    for key, fmt in formats.items():
        cal = fmt[quality_key] if fmt[quality_key] else ("mejor" if fmt["ext"] != "wav" else "máx")
        table.add_row(key, fmt["name"], fmt["ext"], cal)
    return table


def show_formats_table():
    _meta_panel(
        "Formatos de audio",
        _formats_table(FORMATS, "bitrate"),
        subtitle="elige por número",
    )


def show_video_formats_table():
    _meta_panel(
        "Formatos de video",
        _formats_table(VIDEO_FORMATS, "quality"),
        subtitle="elige por número",
    )


def _inner_width(columns: int) -> int:
    """Ancho útil del panel (bordes + padding) menos separadores de columnas."""
    return max(console.width - 4 - 2 * (columns - 1), 30)


def _plural(n, singular, plural):
    return f"{n} {singular if n == 1 else plural}"


def show_playlist_table(playlist_title, entries):
    w = _inner_width(3)
    title_w = max(16, w - 3 - 8)

    table = data_table()
    table.add_column("#", style=f"bold {ACCENT}", width=3, justify="right")
    table.add_column("Canción", style=FG, width=title_w, no_wrap=True, overflow="ellipsis")
    table.add_column("Duración", style=MUTED, width=8, justify="right")

    for i, entry in enumerate(entries, 1):
        title = (entry.get("title") or "?").strip()
        dur = entry.get("duration")
        dur_str = format_duration(dur) if dur else "?"
        table.add_row(str(i), escape(title), dur_str)

    total = sum(e.get("duration", 0) or 0 for e in entries)
    _meta_panel(
        playlist_title,
        table,
        subtitle=f"{_plural(len(entries), 'canción', 'canciones')} · {format_duration(total)}",
    )
    console.print()


def show_search_results(results):
    w = _inner_width(4)
    chan_w = max(10, (w - 3 - 8 - 3) // 4)
    title_w = max(16, w - 3 - 8 - chan_w - 3)

    table = data_table()
    table.add_column("#", style=f"bold {ACCENT}", width=3, justify="right")
    table.add_column("Título", style=FG, width=title_w, no_wrap=True, overflow="ellipsis")
    table.add_column("Canal", style=MUTED, width=chan_w, no_wrap=True, overflow="ellipsis")
    table.add_column("Duración", style=OK, width=8, justify="right")

    for i, r in enumerate(results, 1):
        title = (r.get("title") or "?").strip()
        channel = (r.get("channel") or r.get("uploader") or "?").strip()
        dur = r.get("duration")
        dur_str = format_duration(dur) if dur else "?"
        table.add_row(str(i), escape(title), escape(channel), dur_str)

    _meta_panel("Resultados de búsqueda", table, subtitle=_plural(len(results), "resultado", "resultados"))
    console.print()


def show_urls_table(folder_name, urls):
    w = _inner_width(2)
    url_w = max(20, w - 3)

    table = data_table()
    table.add_column("#", style=f"bold {ACCENT}", width=3, justify="right")
    table.add_column("URL", style=MUTED, width=url_w, no_wrap=True, overflow="ellipsis")

    for i, url in enumerate(urls, 1):
        table.add_row(str(i), escape(url))

    _meta_panel(folder_name, table, subtitle=_plural(len(urls), "canción", "canciones"))
    console.print()


def config_menu(download_dir):
    from core.metadata_fixer import show_storage_bar
    from core.paths import is_writable_dir, save_config
    console.print(Panel(
        f"[bold {FG}]Ajustes de la aplicación[/bold {FG}]",
        border_style=ACCENT,
        box=box.ROUNDED,
        padding=(0, 2),
        expand=False,
    ))
    grid = kv_grid()
    grid.add_row("Directorio", f"[{FG}]{escape(str(download_dir))}[/{FG}]")
    console.print(grid)
    console.print()
    console.print(f"[bold {MUTED}]Almacenamiento disponible[/bold {MUTED}]")
    show_storage_bar()

    current = str(download_dir)
    new_dir = prompt_ask("Directorio de descargas", default=current)
    if new_dir == current:
        console.print(f"[dim {MUTED}]Sin cambios[/dim {MUTED}]")
        return download_dir

    path = Path(new_dir).expanduser()
    if not path.is_absolute():
        console.print(f"[{ERR}]Usa una ruta absoluta, por ejemplo: /sdcard/Music[/{ERR}]")
        return download_dir
    if not is_writable_dir(path):
        console.print(f"[{ERR}]No se puede escribir en:[/{ERR}] {path}")
        return download_dir

    save_config(download_dir=path)
    console.print(f"[{OK}]Directorio cambiado a:[/{OK}] {path} [dim {MUTED}](guardado en config.json)[/dim {MUTED}]")
    return path
