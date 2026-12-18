import os
import re
import time
import subprocess
from pathlib import Path
from datetime import datetime

from rich.console import Console
from rich.align import Align
from rich.markup import escape

from core.utils import get_ytdlp_path, FORMATS, extract_info, extract_playlist_info
from core.cover import get_clean_metadata, fallback_cover
from core.paths import resolve_download_dir, safe_dirname
from ui.interface import show_info_panel, confirm_ask
from ui.theme import download_progress
from data import history

console = Console()
DOWNLOAD_DIR = resolve_download_dir()


def _build_cmd(ytdlp, fmt, template, url):
    if fmt["ext"] == "mp4":
        return [ytdlp, "--no-warnings", "--newline",
                "-f", "bestvideo+bestaudio/best",
                "--merge-output-format", "mp4",
                "-o", template, url]
    audio_q = fmt["bitrate"] if fmt["bitrate"] else "0"
    return [ytdlp, "--no-warnings", "--newline",
            "-f", "bestaudio/best",
            "--extract-audio", "--audio-format", fmt["ext"],
            "--audio-quality", audio_q,
            "--embed-thumbnail",
            "--convert-thumbnails", "jpg",
            "--embed-metadata",
            "--parse-metadata", "%(uploader)s:artist",
            "--parse-metadata", "%(playlist_title|YouTube Audio)s:album",
            "--parse-metadata", "%(upload_date>%Y-%m-%d)s:date",
            "-o", template, url]


def _apply_metadata(filepath, info, ext, source=None):
    if ext not in ("mp3", "m4a", "flac", "opus", "ogg"):
        return

    clean_title, clean_artist, clean_album, cover_path = get_clean_metadata(info, source)

    # Red de seguridad: ningún archivo queda sin portada.
    if not cover_path:
        cover_path = fallback_cover(
            filepath, clean_artist, clean_title, info.get("thumbnail"))

    if ext in ("flac", "opus", "ogg"):
        try:
            from core.metadata_fixer import _write_tags
            _write_tags(filepath, clean_artist, clean_title, clean_album, cover_path)
        except Exception as e:
            console.print(f"[yellow]  ⚠ No se pudieron aplicar metadatos: {e}[/yellow]")
        return

    from mutagen.mp4 import MP4, MP4Cover
    from mutagen.mp3 import MP3
    from mutagen.id3 import ID3, APIC, TPE1, TALB, TIT2

    try:
        if ext == "m4a":
            audio = MP4(str(filepath))
            audio["\xa9nam"] = clean_title
            audio["\xa9ART"] = clean_artist
            audio["\xa9alb"] = clean_album
            if cover_path:
                with open(cover_path, "rb") as f:
                    audio["covr"] = [MP4Cover(f.read(), MP4Cover.FORMAT_JPEG)]
            audio.save()

        elif ext == "mp3":
            audio = MP3(str(filepath))
            if audio.tags is None:
                audio.tags = ID3()
            audio.tags["TIT2"] = TIT2(encoding=3, text=clean_title)
            audio.tags["TPE1"] = TPE1(encoding=3, text=clean_artist)
            audio.tags["TALB"] = TALB(encoding=3, text=clean_album)
            if cover_path:
                with open(cover_path, "rb") as f:
                    audio.tags.delall("APIC")
                    audio.tags.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=f.read()))
            audio.save()

        if not cover_path:
            console.print(f"[green]  ✓ Metadatos: {clean_artist} - {clean_title}[/green]")
    except Exception as e:
        console.print(f"[yellow]  ⚠ No se pudieron aplicar metadatos: {e}[/yellow]")


_MEDIA_EXTS = frozenset({
    ".mp3", ".m4a", ".flac", ".opus", ".ogg", ".wav",
    ".mp4", ".webm", ".mkv", ".mov",
})
_IMAGE_EXTS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"})


def _run_ytdlp(cmd, prefix=""):
    """Execute yt-dlp and stream output to a progress bar.
    Returns (returncode, filepath_or_None, error_messages).
    Detects the output filepath from yt-dlp's own output lines.
    Solo acepta rutas de audio/video: nunca una miniatura (.jpg/.webp)."""
    error_msgs = []
    filepath = None

    def _set_path(raw):
        nonlocal filepath
        candidate = Path(raw)
        if candidate.suffix.lower() in _MEDIA_EXTS:
            filepath = candidate

    with download_progress() as progress:
        task = progress.add_task(f"[bold white]{prefix}Descargando...", total=100)
        process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)

        for line in process.stdout or []:
            line = line.strip()
            if not line:
                continue

            if "ERROR" in line:
                error_msgs.append(line)
            elif "WARNING" in line:
                error_msgs.append(line)

            if "[download]" in line:
                m = re.search(r'(\d+\.?\d*)%', line)
                if m:
                    pct = min(float(m.group(1)), 100)
                    progress.update(task, completed=pct, description=f"[bold bright_red]{prefix}Descargando...")
                dest_m = re.search(r'Destination:\s*(.+)', line)
                if not dest_m:
                    dest_m = re.search(r'\[download\]\s+(.+?)\s+has already been downloaded', line)
                if dest_m:
                    _set_path(dest_m.group(1).strip())
            elif "[ExtractAudio]" in line:
                progress.update(task, description=f"[dim white]{prefix}Extrayendo audio...")
                dest_m = re.search(r'Destination:\s*(.+)', line)
                if dest_m:
                    _set_path(dest_m.group(1).strip())
            elif "[Metadata]" in line:
                progress.update(task, description=f"[dim white]{prefix}Imagen y metadata incorporada...")
                dest_m = re.search(r'Destination:\s*(.+)', line)
                if dest_m:
                    _set_path(dest_m.group(1).strip())
            elif "[EmbedThumbnail]" in line:
                progress.update(task, description=f"[dim white]{prefix}Imagen y metadata incorporada...")
                dest_m = re.search(r'Destination:\s*(.+)', line)
                if dest_m:
                    _set_path(dest_m.group(1).strip())
            elif "[Merger]" in line:
                dest_m = re.search(r'into\s+"(.+)"', line)
                if not dest_m:
                    dest_m = re.search(r'Merging formats into "(.+)"', line)
                if not dest_m:
                    dest_m = re.search(r'Destination:\s*(.+)', line)
                if dest_m:
                    _set_path(dest_m.group(1).strip())
            elif "Deleting original file" in line:
                # yt-dlp deleting temp files after merge
                pass

        process.wait()

    return process.returncode, filepath, error_msgs


def _remove_orphan_images(out_dir, before_files):
    """Borra miniaturas sueltas que yt-dlp dejó al fallar la descarga."""
    if before_files is None:
        return
    try:
        leftovers = set(out_dir.iterdir()) - set(before_files)
    except OSError:
        return
    for item in leftovers:
        if item.is_file() and item.suffix.lower() in _IMAGE_EXTS:
            try:
                item.unlink()
            except OSError:
                pass


def _attempt_download(cmd, out_dir, ext, before_files=None):
    """Run _run_ytdlp and locate the output file.
    Returns (success, filepath, error_messages)."""
    retcode, filepath, error_msgs = _run_ytdlp(cmd)
    expected = f".{ext}".lower()

    if before_files is None:
        before_files = set()

    if retcode == 0:
        if filepath and filepath.exists() and filepath.suffix.lower() == expected:
            return True, filepath, error_msgs
        # yt-dlp terminó bien pero no reconocimos la línea de destino:
        # vale el archivo más reciente con la extensión pedida.
        files = [f for f in out_dir.glob(f"*.{ext}") if f.is_file()]
        if files:
            return True, max(files, key=os.path.getctime), error_msgs
        return False, None, error_msgs

    # Falló: solo se acepta un archivo nuevo con la extensión esperada.
    files = [f for f in (set(out_dir.glob(f"*.{ext}")) - before_files) if f.is_file()]
    if files:
        return True, max(files, key=os.path.getctime), error_msgs

    return False, None, error_msgs


def single(url, fmt_key, output_dir=None, source=None):
    fmt = FORMATS.get(fmt_key)
    if not fmt:
        console.print("[red]Formato invalido[/red]")
        return False

    out_dir = Path(output_dir) if output_dir else DOWNLOAD_DIR
    out_dir.mkdir(exist_ok=True)

    info = extract_info(url)
    if info:
        show_info_panel(info)
    else:
        console.print("[yellow]Obteniendo informacion...[/yellow]")

    ytdlp = get_ytdlp_path()
    template = str(out_dir / "%(title)s.%(ext)s")
    cmd = _build_cmd(ytdlp, fmt, template, url)

    prefix = ""
    before = set(out_dir.iterdir()) if out_dir.exists() else set()
    ok, filepath, error_msgs = _attempt_download(cmd, out_dir, fmt["ext"], before)

    if not ok:
        for err in error_msgs:
            console.print(f"[red]  {err}[/red]")
        console.print("[yellow]  [!] Reintentando (mismo formato)...[/yellow]")
        time.sleep(1)
        ok, filepath, error_msgs = _attempt_download(cmd, out_dir, fmt["ext"], before)

        if not ok:
            for err in error_msgs:
                console.print(f"[red]  {err}[/red]")
            _remove_orphan_images(out_dir, before)
            console.print("\n[bold red]✗ Error durante la descarga[/bold red]")
            return False

    console.print(f"\n[bold green]✓ Guardado:[/bold green] {filepath.name}")

    _apply_metadata(filepath, info or {}, fmt["ext"], source=source)

    if info:
        history.save({
            "titulo": info.get("title", "?"),
            "url": url,
            "formato": fmt["name"],
            "fecha": datetime.now().isoformat(),
        })
    return True


def _download_track(url, fmt, out_dir, index, total):
    ytdlp = get_ytdlp_path()
    template = str(out_dir / "%(title)s.%(ext)s")
    cmd = _build_cmd(ytdlp, fmt, template, url)

    prefix = f"[{index}/{total}] "
    before = set(out_dir.iterdir()) if out_dir.exists() else set()
    ok, filepath, error_msgs = _attempt_download(cmd, out_dir, fmt["ext"], before)

    if not ok:
        for err in error_msgs:
            console.print(f"[red]  {err}[/red]")
        console.print(f"[yellow]  [!] Reintentando [{index}/{total}]...[/yellow]")
        time.sleep(1)
        ok, filepath, error_msgs = _attempt_download(cmd, out_dir, fmt["ext"], before)

        if not ok:
            for err in error_msgs:
                console.print(f"[red]  {err}[/red]")
            _remove_orphan_images(out_dir, before)
            return False, None

    return True, filepath


def playlist(url, fmt_key, limit=None, output_dir=None):
    from rich.table import Table
    from rich.panel import Panel
    from rich import box
    from ui.interface import show_playlist_table

    fmt = FORMATS.get(fmt_key)
    if not fmt:
        console.print("[red]Formato invalido[/red]")
        return

    out_dir = Path(output_dir) if output_dir else DOWNLOAD_DIR
    out_dir.mkdir(exist_ok=True)

    with console.status("[bold yellow]Obteniendo informacion de la playlist...[/bold yellow]"):
        playlist_title, entries = extract_playlist_info(url, limit)

    if not entries:
        console.print("[red]No se pudieron obtener los videos de la playlist[/red]")
        return

    playlist_dir = out_dir / safe_dirname(playlist_title, "Playlist")
    playlist_dir.mkdir(exist_ok=True)

    show_playlist_table(playlist_title or "Playlist", entries)

    if not confirm_ask(f"\n  Descargar [cyan]{len(entries)}[/cyan] canciones?"):
        console.print("[yellow]Cancelado[/yellow]")
        return

    successful = 0
    failed = 0
    results = []

    for i, entry in enumerate(entries, 1):
        video_url = f"https://youtube.com/watch?v={entry['id']}"
        entry_title = (entry.get("title") or "?").strip()

        ok, filepath = _download_track(video_url, fmt, playlist_dir, i, len(entries))

        if ok and filepath:
            info = {
                "title": entry.get("title", ""),
                "uploader": entry.get("uploader") or entry.get("channel", "") or "",
                "playlist_title": playlist_title,
            }
            thumbs = entry.get("thumbnails") or []
            if thumbs:
                info["thumbnail"] = thumbs[-1].get("url")
            elif entry.get("thumbnail"):
                info["thumbnail"] = entry["thumbnail"]
            _apply_metadata(filepath, info, fmt["ext"])
            successful += 1
            console.print(f"[bold green]  ✓ {i}/{len(entries)} {entry_title[:50]}[/bold green]")

            history.save({
                "titulo": entry_title,
                "url": video_url,
                "formato": fmt["name"],
                "fecha": datetime.now().isoformat(),
            })
        else:
            failed += 1
            console.print(f"[bold red]  ✗ {i}/{len(entries)} {entry_title[:50]}[/bold red]")

        # Small delay between tracks to avoid rate limiting
        if i < len(entries):
            time.sleep(0.5)

    # Summary
    summary = Table.grid(padding=(0, 2))
    summary.add_column(style="bold", justify="right")
    summary.add_column(style="white")
    summary.add_row("Total:", str(len(entries)))
    summary.add_row("Completadas:", f"[green]{successful}[/green]")
    if failed:
        summary.add_row("Fallidas:", f"[red]{failed}[/red]")
    summary.add_row("Ubicacion:", str(playlist_dir))

    panel = Panel(
        Align.center(summary),
        title="[bold white]Resumen de descarga[/bold white]",
        border_style="bright_red",
        box=box.ROUNDED,
    )
    console.print()
    console.print(panel)

    if failed:
        console.print(f"\n[bold yellow]⚠ {failed} cancion(es) fallaron[/bold yellow]")


def batch(urls, fmt_key, folder_name, output_dir=None, tracks=None, titles=None, confirm=True):
    from rich.table import Table
    from rich.panel import Panel
    from rich import box
    from ui.interface import show_urls_table

    fmt = FORMATS.get(fmt_key)
    if not fmt:
        console.print("[red]Formato invalido[/red]")
        return

    out_dir = Path(output_dir) if output_dir else DOWNLOAD_DIR
    out_dir.mkdir(exist_ok=True)
    batch_dir = out_dir / safe_dirname(folder_name, "Rafaga")
    batch_dir.mkdir(exist_ok=True)

    if confirm:
        show_urls_table(folder_name, urls)
        if not confirm_ask(f"\n  Descargar [cyan]{len(urls)}[/cyan] canciones en '[bold]{escape(str(folder_name))}[/bold]'?"):
            console.print("[yellow]Cancelado[/yellow]")
            return

    successful = 0
    failed = 0

    for i, url in enumerate(urls, 1):
        track = {}
        if tracks and i - 1 < len(tracks):
            track = tracks[i - 1] or {}
        fallback_title = track.get("label") or track.get("title") or \
            (titles[i - 1] if titles and i - 1 < len(titles) else url.strip())
        track_title = str(fallback_title)[:60]

        ok, filepath = _download_track(url, fmt, batch_dir, i, len(urls))

        if ok and filepath:
            if track.get("artist") and track.get("title") and track.get("cover"):
                # Datos exactos de Spotify: no hace falta otra consulta a YouTube.
                meta = {
                    "title": track["title"],
                    "artist": track["artist"],
                    "album": track.get("album") or folder_name,
                    "playlist_title": folder_name,
                }
            else:
                info = extract_info(url)
                meta = info or {
                    "title": track.get("title") or track_title,
                    "uploader": track.get("artist") or "",
                    "playlist_title": folder_name,
                }
                if track.get("artist") and not meta.get("artist"):
                    meta["artist"] = track["artist"]
                if track.get("album") and not meta.get("album"):
                    meta["album"] = track["album"]
            _apply_metadata(filepath, meta, fmt["ext"], source=track or None)
            successful += 1
            console.print(f"[bold green]  \u2713 {i}/{len(urls)} {track_title[:50]}[/bold green]")

            history.save({
                "titulo": meta.get("title", track_title),
                "url": url,
                "formato": fmt["name"],
                "fecha": datetime.now().isoformat(),
            })
        else:
            failed += 1
            console.print(f"[bold red]  \u2717 {i}/{len(urls)} {track_title[:50]}[/bold red]")

        if i < len(urls):
            time.sleep(0.5)

    summary = Table.grid(padding=(0, 2))
    summary.add_column(style="bold", justify="right")
    summary.add_column(style="white")
    summary.add_row("Total:", str(len(urls)))
    summary.add_row("Completadas:", f"[green]{successful}[/green]")
    if failed:
        summary.add_row("Fallidas:", f"[red]{failed}[/red]")
    summary.add_row("Ubicacion:", str(batch_dir))

    panel = Panel(
        Align.center(summary),
        title="[bold white]Resumen de descarga[/bold white]",
        border_style="bright_red",
        box=box.ROUNDED,
    )
    console.print()
    console.print(panel)

    if failed:
        console.print(f"\n[bold yellow]⚠ {failed} cancion(es) fallaron[/bold yellow]")
