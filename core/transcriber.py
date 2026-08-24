import os
import json
import time
from pathlib import Path
from typing import Optional, List, Dict, Any

from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TimeRemainingColumn, TimeElapsedColumn
from rich.table import Table
from rich.panel import Panel
from rich.align import Align
from rich import box

console = Console()

AUDIO_EXTENSIONS = {".mp3", ".m4a", ".wav", ".flac", ".opus", ".ogg", ".aac", ".webm"}
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv", ".m4v", ".mpg", ".mpeg"}
ALL_EXTENSIONS = AUDIO_EXTENSIONS | VIDEO_EXTENSIONS

WHISPER_MODELS = {
    "tiny": {"size": "39 MB", "speed": "~32x", "accuracy": "Básica", "vram": "~1 GB"},
    "base": {"size": "74 MB", "speed": "~16x", "accuracy": "Buena", "vram": "~1 GB"},
    "small": {"size": "244 MB", "speed": "~6x", "accuracy": "Muy buena", "vram": "~2 GB"},
    "medium": {"size": "769 MB", "speed": "~2x", "accuracy": "Excelente", "vram": "~5 GB"},
    "large-v3": {"size": "1550 MB", "speed": "~1x", "accuracy": "Mejor", "vram": "~10 GB"},
}

SUPPORTED_LANGUAGES = {
    "auto": "Auto-detectar",
    "es": "Español",
    "en": "Inglés",
    "fr": "Francés",
    "de": "Alemán",
    "it": "Italiano",
    "pt": "Portugués",
    "ru": "Ruso",
    "ja": "Japonés",
    "ko": "Coreano",
    "zh": "Chino",
    "ar": "Árabe",
    "hi": "Hindi",
    "tr": "Turco",
    "pl": "Polaco",
    "nl": "Neerlandés",
    "sv": "Sueco",
    "da": "Danés",
    "no": "Noruego",
    "fi": "Finlandés",
}

_model_cache: Dict[str, Any] = {}


def _get_device():
    try:
        import torch
        if torch.cuda.is_available():
            return "cuda"
        if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            return "mps"
    except Exception:
        pass
    return "cpu"


def _get_model(model_size: str, device: str = None):
    if device is None:
        device = _get_device()

    cache_key = f"{model_size}_{device}"
    if cache_key in _model_cache:
        return _model_cache[cache_key]

    from faster_whisper import WhisperModel

    compute_type = "float16" if device == "cuda" else "int8"
    model = WhisperModel(model_size, device=device, compute_type=compute_type)
    _model_cache[cache_key] = model
    return model


def clear_model_cache():
    global _model_cache
    for model in _model_cache.values():
        del model
    _model_cache.clear()


def list_media_files(folder: Path) -> List[Path]:
    files = []
    for ext in ALL_EXTENSIONS:
        files.extend(folder.rglob(f"*{ext}"))
    return sorted(files, key=lambda x: x.stat().st_mtime, reverse=True)


def show_model_table():
    table = Table(box=box.ROUNDED, header_style="bold white", title="Modelos Whisper Disponibles")
    table.add_column("#", style="dim", width=3, justify="right")
    table.add_column("Modelo", style="yellow", width=12)
    table.add_column("Tamaño", style="green", width=10)
    table.add_column("Velocidad", style="cyan", width=10)
    table.add_column("Precisión", style="white", width=12)
    table.add_column("VRAM/RAM", style="magenta", width=10)

    for i, (name, info) in enumerate(WHISPER_MODELS.items(), 1):
        table.add_row(str(i), name, info["size"], info["speed"], info["accuracy"], info["vram"])

    console.print(Panel(Align.center(table), border_style="bright_red", box=box.ROUNDED))


def show_language_table():
    table = Table(box=box.ROUNDED, header_style="bold white", title="Idiomas Soportados")
    table.add_column("Código", style="yellow", width=8)
    table.add_column("Idioma", style="white")

    for code, name in SUPPORTED_LANGUAGES.items():
        table.add_row(code, name)

    console.print(Panel(Align.center(table), border_style="bright_red", box=box.ROUNDED))


def select_model() -> str:
    show_model_table()
    console.print("[dim]Recomendado: [bold]base[/bold] (equilibrio velocidad/precisión)[/dim]")
    choice = console.input("[bright_red]Modelo (tiny/base/small/medium/large-v3) [dim][base]: [/dim]").strip().lower()
    if not choice:
        return "base"
    if choice in WHISPER_MODELS:
        return choice
    console.print("[yellow]Modelo no válido, usando 'base'[/yellow]")
    return "base"


def select_language() -> str:
    show_language_table()
    choice = console.input("[bright_red]Idioma (código o 'auto') [dim][auto]: [/dim]").strip().lower()
    if not choice:
        return "auto"
    if choice in SUPPORTED_LANGUAGES:
        return choice if choice != "auto" else None
    console.print("[yellow]Idioma no válido, usando auto-detección[/yellow]")
    return None


def select_output_format() -> str:
    console.print(Panel(
        "[1] [yellow]TXT[/yellow] - Texto plano\n"
        "[2] [yellow]SRT[/yellow] - Subtítulos con timestamps\n"
        "[3] [yellow]VTT[/yellow] - Subtítulos Web\n"
        "[4] [yellow]JSON[/yellow] - Completo con metadatos",
        title="[bold white]Formato de salida[/bold white]",
        border_style="bright_red",
        box=box.ROUNDED,
    ))
    choice = console.input("[bright_red]Formato [dim][2]: [/dim]").strip()
    if not choice:
        return "srt"
    formats = {"1": "txt", "2": "srt", "3": "vtt", "4": "json"}
    return formats.get(choice, "srt")


def select_source_folder(default_folder: Path) -> Path:
    console.print(Panel(
        f"[1] [yellow]Carpeta por defecto[/yellow] - [cyan]{default_folder}[/cyan]\n"
        "[2] [yellow]Carpeta personalizada[/yellow] - Ingresar ruta\n"
        "[3] [yellow]Archivo específico[/yellow] - Ingresar ruta completa",
        title="[bold white]Seleccionar origen[/bold white]",
        border_style="bright_red",
        box=box.ROUNDED,
    ))
    choice = console.input("[bright_red]Opción [dim][1]: [/dim]").strip()
    if not choice:
        choice = "1"

    if choice == "1":
        return default_folder
    elif choice == "2":
        path = console.input("[bright_red]Ruta de carpeta: [/dim]").strip()
        p = Path(path).expanduser().resolve()
        if p.exists() and p.is_dir():
            return p
        console.print("[red]Carpeta no existe[/red]")
        return select_source_folder(default_folder)
    elif choice == "3":
        path = console.input("[bright_red]Ruta de archivo: [/dim]").strip()
        p = Path(path).expanduser().resolve()
        if p.exists() and p.is_file():
            return p
        console.print("[red]Archivo no existe[/red]")
        return select_source_folder(default_folder)
    else:
        console.print("[yellow]Opción no válida[/yellow]")
        return select_source_folder(default_folder)


def show_file_list(files: List[Path], folder: Path):
    table = Table(box=box.ROUNDED, header_style="bold white", title=f"Archivos en {folder}")
    table.add_column("#", style="dim", width=4, justify="right")
    table.add_column("Archivo", style="white", width=55)
    table.add_column("Tipo", style="green", width=8)
    table.add_column("Tamaño", style="cyan", width=10, justify="right")

    for i, f in enumerate(files, 1):
        rel = f.relative_to(folder) if f.is_relative_to(folder) else f.name
        ext = f.suffix.lower()
        ftype = "Audio" if ext in AUDIO_EXTENSIONS else "Video"
        size = f.stat().st_size
        if size > 1024 * 1024 * 1024:
            size_str = f"{size / (1024**3):.1f} GB"
        elif size > 1024 * 1024:
            size_str = f"{size / (1024**2):.1f} MB"
        else:
            size_str = f"{size / 1024:.1f} KB"
        table.add_row(str(i), str(rel)[:53], ftype, size_str)

    console.print(Panel(Align.center(table), border_style="bright_red", box=box.ROUNDED))


def select_files(files: List[Path]) -> List[Path]:
    if not files:
        console.print("[red]No hay archivos de audio/video en la carpeta[/red]")
        return []

    show_file_list(files, files[0].parent)

    console.print("[dim]Ejemplos: 1 | 1-3 | 1,3,5 | * (todos)[/dim]")
    choice = console.input("[bright_red]Seleccionar [dim][*]: [/dim]").strip()
    if not choice or choice == "*":
        return files

    selected = []
    parts = choice.replace(" ", "").split(",")
    for part in parts:
        if "-" in part:
            try:
                start, end = map(int, part.split("-"))
                for i in range(start - 1, min(end, len(files))):
                    selected.append(files[i])
            except ValueError:
                console.print(f"[red]Rango inválido: {part}[/red]")
        else:
            try:
                idx = int(part) - 1
                if 0 <= idx < len(files):
                    selected.append(files[idx])
                else:
                    console.print(f"[red]Número inválido: {part}[/red]")
            except ValueError:
                console.print(f"[red]Entrada inválida: {part}[/red]")

    return selected


def format_timestamp(seconds: float) -> str:
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    millis = int((seconds - int(seconds)) * 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def format_timestamp_vtt(seconds: float) -> str:
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return f"{hours:02d}:{minutes:02d}:{secs:06.3f}".replace(".", ",")


def save_transcript(segments: List[Dict], output_path: Path, fmt: str, info: Dict = None):
    if fmt == "txt":
        text = "\n".join(seg["text"].strip() for seg in segments)
        output_path.write_text(text, encoding="utf-8")
    elif fmt == "srt":
        lines = []
        for i, seg in enumerate(segments, 1):
            lines.append(str(i))
            lines.append(f"{format_timestamp(seg['start'])} --> {format_timestamp(seg['end'])}")
            lines.append(seg["text"].strip())
            lines.append("")
        output_path.write_text("\n".join(lines), encoding="utf-8")
    elif fmt == "vtt":
        lines = ["WEBVTT", ""]
        for seg in segments:
            lines.append(f"{format_timestamp_vtt(seg['start'])} --> {format_timestamp_vtt(seg['end'])}")
            lines.append(seg["text"].strip())
            lines.append("")
        output_path.write_text("\n".join(lines), encoding="utf-8")
    elif fmt == "json":
        data = {
            "language": info.get("language", "unknown") if info else "unknown",
            "duration": info.get("duration", 0) if info else 0,
            "segments": segments,
        }
        output_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def transcribe_file(
    filepath: Path,
    model_size: str = "base",
    language: Optional[str] = None,
    output_format: str = "srt",
    output_dir: Optional[Path] = None,
) -> Optional[Path]:
    try:
        device = _get_device()
        model = _get_model(model_size, device)

        console.print(f"[cyan]Dispositivo:[/cyan] {device} | [cyan]Modelo:[/cyan] {model_size} | [cyan]Idioma:[/cyan] {language or 'auto'}")

        segments = []
        info = {}

        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(bar_width=40),
            TimeElapsedColumn(),
            TimeRemainingColumn(),
            console=console,
        ) as progress:
            task = progress.add_task("[cyan]Transcribiendo...", total=100)

            segment_generator, info = model.transcribe(
                str(filepath),
                language=language,
                beam_size=5,
                vad_filter=True,
                vad_parameters=dict(min_silence_duration_ms=500),
            )

            for segment in segment_generator:
                segments.append({
                    "start": segment.start,
                    "end": segment.end,
                    "text": segment.text,
                })
                if info.duration:
                    pct = min((segment.end / info.duration) * 100, 100)
                    progress.update(task, completed=pct)

            progress.update(task, completed=100)

        if output_dir is None:
            output_dir = filepath.parent / "transcripts"
        output_dir.mkdir(exist_ok=True)

        stem = filepath.stem
        output_path = output_dir / f"{stem}.{output_format}"

        save_transcript(segments, output_path, output_format, {
            "language": info.language if hasattr(info, 'language') else "unknown",
            "duration": info.duration if hasattr(info, 'duration') else 0,
        })

        console.print(f"[green]✓ Transcripción guardada:[/green] {output_path}")
        return output_path

    except Exception as e:
        console.print(f"[red]Error transcribiendo {filepath.name}: {e}[/red]")
        return None


def transcribe_multiple(
    files: List[Path],
    model_size: str = "base",
    language: Optional[str] = None,
    output_format: str = "srt",
    output_dir: Optional[Path] = None,
) -> List[Path]:
    results = []
    total = len(files)

    for i, filepath in enumerate(files, 1):
        console.print(f"\n[bold cyan][{i}/{total}] Procesando:[/bold cyan] {filepath.name}")
        result = transcribe_file(filepath, model_size, language, output_format, output_dir)
        if result:
            results.append(result)
        if i < total:
            time.sleep(0.5)

    return results


def transcriber_menu(download_dir: Path):
    from ui.interface import clear, press_enter

    while True:
        clear()
        console.print(Panel(
            Align.center("[bold white]🎙️ TRANSCRIPTOR DE AUDIO/VIDEO[/bold white]"),
            border_style="bright_red",
            box=box.HEAVY,
        ))

        console.print(Panel(
            "[1] [yellow]Transcribir desde carpeta por defecto[/yellow]\n"
            "[2] [yellow]Transcribir desde carpeta personalizada[/yellow]\n"
            "[3] [yellow]Transcribir archivo específico[/yellow]\n"
            "[4] [yellow]Configurar modelo/idioma/formato[/yellow]\n"
            "[5] [yellow]Ver modelos disponibles[/yellow]\n"
            "[6] [yellow]Limpiar caché de modelos[/yellow]\n"
            "[7] [yellow]Volver al menú principal[/yellow]",
            title="[bold white]Menú Transcripción[/bold white]",
            border_style="bright_red",
            box=box.ROUNDED,
        ))

        choice = console.input("[bright_red]3L3G1R 0PC10N ⣿ [/bright_red]").strip()

        if choice == "7":
            break

        elif choice == "5":
            clear()
            show_model_table()
            press_enter()
            continue

        elif choice == "6":
            clear()
            clear_model_cache()
            console.print("[green]Caché de modelos limpiada[/green]")
            press_enter()
            continue

        if choice == "4":
            clear()
            model_size = select_model()
            language = select_language()
            output_format = select_output_format()
            console.print(f"[green]Configuración: modelo={model_size}, idioma={language or 'auto'}, formato={output_format}[/green]")
            press_enter()
            continue

        if choice in ("1", "2", "3"):
            clear()
            model_size = select_model()
            language = select_language()
            output_format = select_output_format()

            if choice == "1":
                source = download_dir
                files = list_media_files(source)
            elif choice == "2":
                source = select_source_folder(download_dir)
                if source.is_file():
                    files = [source]
                else:
                    files = list_media_files(source)
            else:
                source = select_source_folder(download_dir)
                if source.is_file():
                    files = [source]
                else:
                    files = list_media_files(source)

            if not files:
                console.print("[red]No se encontraron archivos de audio/video[/red]")
                press_enter()
                continue

            selected = select_files(files)
            if not selected:
                console.print("[yellow]Ningún archivo seleccionado[/yellow]")
                press_enter()
                continue

            console.print(f"\n[bold green]Iniciando transcripción de {len(selected)} archivo(s)...[/bold green]")
            results = transcribe_multiple(selected, model_size, language, output_format)

            if results:
                console.print(f"\n[bold green]✓ Completado: {len(results)}/{len(selected)} transcripciones[/bold green]")
            else:
                console.print("\n[red]No se generaron transcripciones[/red]")

            press_enter()
            continue

        console.print("[yellow]Opción no válida[/yellow]")
        time.sleep(0.5)