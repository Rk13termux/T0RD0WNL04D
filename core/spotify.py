import re
import subprocess
from pathlib import Path

from spotapi import PublicPlaylist, Podcast

from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn

console = Console()

SPOTIFY_RE = re.compile(r'(?:open\.spotify\.com|spotify)[/:](playlist|episode|track|album|artist)/([a-zA-Z0-9]+)')
SPOTIFY_URI_RE = re.compile(r'^spotify:(playlist|episode|track|album|artist):([a-zA-Z0-9]+)$')


def detect_link_type(url):
    m = SPOTIFY_RE.search(url)
    if m:
        return m.group(1), m.group(2)
    m = SPOTIFY_URI_RE.match(url.strip())
    if m:
        return m.group(1), m.group(2)
    return None, None


def _cover_url(cover_art):
    """Extrae la mejor URL de un nodo coverArt de Spotify."""
    sources = (cover_art or {}).get("sources") or []
    best_url, best_size = "", -1
    for source in sources:
        url = (source or {}).get("url") or ""
        if not url:
            continue
        size = ((source.get("width") or 0) * (source.get("height") or 0))
        if size > best_size:
            best_url, best_size = url, size
    if best_url:
        # Spotify sirve la misma imagen en 300 y 640 px variando el prefijo.
        return best_url.replace("ab67616d00001e02", "ab67616d0000b273")
    return ""


def extract_tracks_from_page(content):
    tracks = []
    items = content.get("items", [])
    for item in items:
        data = item.get("itemV2", {}).get("data", {})
        if not data:
            continue
        name = data.get("name", "").strip()
        artists_list = data.get("artists", {}).get("items", [])
        artist = artists_list[0].get("profile", {}).get("name", "").strip() if artists_list else ""
        cover = _cover_url((data.get("albumOfTrack") or {}).get("coverArt"))
        if name and artist:
            tracks.append((artist, name, cover))
    return tracks


def search_youtube(query):
    from core.utils import get_ytdlp_path
    ytdlp = get_ytdlp_path()
    cmd = [ytdlp, "--no-warnings", "--dump-json", "--no-download",
           "--playlist-items", "1", f"ytsearch:{query}"]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            return None
        data = __import__("json").loads(result.stdout.strip().split("\n")[0])
        return data.get("webpage_url") or data.get("url")
    except Exception:
        return None


def _resolve_and_print(tracks, content_label, album=""):
    console.print(f"  [green]{len(tracks)} {content_label} encontrados[/green]")
    console.print("[yellow]Buscando en YouTube...[/yellow]")

    results = []
    not_found = 0

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        task = progress.add_task("[cyan]Buscando...", total=len(tracks))

        for i, entry in enumerate(tracks, 1):
            artist = entry[0] if len(entry) > 0 else ""
            title = entry[1] if len(entry) > 1 else ""
            cover = entry[2] if len(entry) > 2 else ""
            track_album = entry[3] if len(entry) > 3 else album
            query = f"{artist} - {title}"
            progress.update(task, description=f"[cyan]{artist} - {title[:35]}[/cyan]")

            yt_url = search_youtube(query)
            if yt_url:
                results.append({
                    "label": f"{artist} - {title}",
                    "url": yt_url,
                    "artist": artist,
                    "title": title,
                    "album": track_album or album,
                    "cover": cover,
                })
                console.print(f"  [green]\u2713[/green] {i}/{len(tracks)} {artist} - {title[:40]}")
            else:
                not_found += 1
                console.print(f"  [red]\u2717[/red] {i}/{len(tracks)} {artist} - {title[:40]} [dim](no encontrado)[/dim]")

            progress.advance(task)

    if not_found:
        console.print(f"\n[yellow]\u26a0 {not_found} track(s) no encontrados en YouTube[/yellow]")

    return results


def import_from_spotify(url):
    link_type, item_id = detect_link_type(url)
    if not link_type:
        console.print("[red]URL de Spotify invalida[/red]")
        console.print("Usa: [dim]https://open.spotify.com/playlist/...[/dim]")
        console.print("     [dim]https://open.spotify.com/album/...[/dim]")
        console.print("     [dim]https://open.spotify.com/artist/...[/dim]")
        console.print("     [dim]https://open.spotify.com/episode/...[/dim]")
        console.print("     [dim]https://open.spotify.com/track/...[/dim]")
        return None, None

    if link_type == "playlist":
        return _import_playlist(item_id)
    elif link_type == "artist":
        return _import_artist(item_id)
    elif link_type == "episode":
        return _import_episode(item_id)
    elif link_type == "track":
        return _import_track(item_id)
    elif link_type == "album":
        return _import_album(item_id)

    console.print(f"[red]Tipo no soportado: {link_type}[/red]")
    return None, None


def _import_playlist(playlist_id):
    with console.status("[bold yellow]Obteniendo informacion de la playlist...[/bold yellow]"):
        try:
            pp = PublicPlaylist(playlist_id)
        except Exception as e:
            console.print(f"[red]Error al conectar con Spotify: {e}[/red]")
            return None, None

    try:
        first = pp.get_playlist_info(limit=1)
        playlist_name = (first.get("data", {})
                         .get("playlistV2", {})
                         .get("name", "Spotify Playlist"))
    except Exception:
        playlist_name = "Spotify Playlist"

    with console.status(f"[bold yellow]Extrayendo tracks de: {playlist_name}...[/bold yellow]"):
        try:
            raw_tracks = []
            for content in pp.paginate_playlist():
                raw_tracks.extend(extract_tracks_from_page(content))
        except Exception as e:
            console.print(f"[red]Error al extraer tracks: {e}[/red]")
            return None, None

    if not raw_tracks:
        console.print("[red]No se encontraron tracks en la playlist[/red]")
        return None, None

    results = _resolve_and_print(raw_tracks, "tracks", album=playlist_name)
    return playlist_name, results


def _import_episode(episode_id):
    with console.status("[bold yellow]Obteniendo informacion del episodio...[/bold yellow]"):
        try:
            ep = Podcast()
            result = ep.get_episode(episode_id)
            data = result.get("data", {}).get("episodeUnionV2", {})
        except Exception as e:
            console.print(f"[red]Error al obtener episodio: {e}[/red]")
            return None, None

    episode_name = data.get("name", "").strip()
    podcast_data = data.get("podcastV2", {}).get("data", {})
    podcast_name = podcast_data.get("name", "").strip()

    if not episode_name or not podcast_name:
        console.print("[red]No se pudo obtener informacion del episodio[/red]")
        return None, None

    name = f"{podcast_name} - {episode_name}"
    cover = _cover_url(data.get("coverArt")) or _cover_url(podcast_data.get("coverArt"))
    console.print(f"  [green]Episodio: {name}[/green]")
    console.print("[yellow]Buscando en YouTube...[/yellow]")

    yt_url = search_youtube(name)
    if yt_url:
        console.print(f"  [green]\u2713[/green] Encontrado en YouTube")
        return name, [{
            "label": name, "url": yt_url,
            "artist": podcast_name, "title": episode_name, "cover": cover,
        }]
    else:
        console.print(f"  [red]\u2717[/red] No encontrado en YouTube")
        return name, []


def _import_track(track_id):
    with console.status("[bold yellow]Obteniendo informacion del track...[/bold yellow]"):
        try:
            from spotapi import PublicPlaylist
            # For single tracks we need a different approach
            # Use the same internal API pattern
            result = _fetch_track_info(track_id)
        except Exception as e:
            console.print(f"[red]Error al obtener track: {e}[/red]")
            return None, None

    if not result:
        console.print("[red]No se pudo obtener informacion del track[/red]")
        return None, None

    artist = result.get("artist", "")
    title = result.get("title", "")
    if not artist or not title:
        console.print("[red]Track invalido[/red]")
        return None, None

    name = f"{artist} - {title}"
    console.print(f"  [green]Track: {name}[/green]")
    console.print("[yellow]Buscando en YouTube...[/yellow]")

    yt_url = search_youtube(name)
    if yt_url:
        console.print(f"  [green]\u2713[/green] Encontrado en YouTube")
        return name, [{
            "label": name, "url": yt_url,
            "artist": artist, "title": title,
            "album": result.get("album", ""),
            "cover": result.get("cover", ""),
        }]
    else:
        console.print(f"  [red]\u2717[/red] No encontrado en YouTube")
        return name, []


def _fetch_track_info(track_id):
    """Fetch single track info via spotapi."""
    from spotapi import Public
    base = Public()
    resp = base.song_info(track_id)
    data = resp.get("data", {}).get("trackUnion", {})
    if not data:
        return None
    name = data.get("name", "").strip()
    artist = ""
    first = data.get("firstArtist", {}).get("items", [])
    if first:
        artist = first[0].get("profile", {}).get("name", "").strip()
    album_of_track = data.get("albumOfTrack") or {}
    cover = _cover_url(album_of_track.get("coverArt"))
    album = (album_of_track.get("name") or "").strip()
    return {"artist": artist, "title": name, "cover": cover, "album": album}


def _tracks_from_album_union(union, fallback_artist=""):
    """Extrae (artista, título, portada) de un nodo albumUnion de cualquier versión de spotapi."""
    if not union:
        return []
    album_cover = _cover_url(union.get("coverArt"))
    album_name = (union.get("name") or "").strip()
    items = (union.get("tracksV2", {}) or {}).get("items") or \
            (union.get("tracks", {}) or {}).get("items") or []
    tracks = []
    for item in items:
        track = item.get("track", {}) or {}
        name = (track.get("name") or "").strip()
        artists_list = (track.get("artists", {}) or {}).get("items", []) or []
        artist = ""
        if artists_list:
            artist = (artists_list[0].get("profile", {}) or {}).get("name", "").strip()
        album_of_track = track.get("albumOfTrack") or {}
        cover = _cover_url(album_of_track.get("coverArt")) or album_cover
        track_album = (album_of_track.get("name") or album_name).strip()
        if name:
            tracks.append((artist or fallback_artist, name, cover, track_album))
    return tracks


def _dedupe_tracks(tracks):
    """Quita duplicados por título conservando el orden."""
    seen = set()
    unique = []
    for entry in tracks:
        artist, name = entry[0], entry[1]
        cover = entry[2] if len(entry) > 2 else ""
        album = entry[3] if len(entry) > 3 else ""
        key = " ".join(name.casefold().split())
        if key and key not in seen:
            seen.add(key)
            unique.append((artist, name, cover, album))
    return unique


def _import_album(album_id):
    with console.status("[bold yellow]Obteniendo informacion del album...[/bold yellow]"):
        try:
            from spotapi import PublicAlbum
            info = PublicAlbum(album_id).get_album_info(limit=343)
        except Exception as e:
            console.print(f"[red]Error al obtener album: {e}[/red]")
            return None, None

    union = (info.get("data", {}) or {}).get("albumUnion", {}) or {}
    album_name = (union.get("name") or "Album").strip()

    raw_tracks = _tracks_from_album_union(union)

    if not raw_tracks:
        console.print("[red]No se encontraron tracks en el album[/red]")
        return None, None

    results = _resolve_and_print(raw_tracks, "tracks", album=album_name)
    return album_name, results


def _get_artist_overview(artist_id):
    from spotapi import Artist
    return Artist().get_artist(artist_id)


def _artist_releases(artist, artist_id, section):
    """Lista de (release_id, nombre) de una sección de la discografía."""
    releases = []
    try:
        for page in artist.paginate_artist_discography(artist_id, section=section):
            for item in page:
                for rel in (item.get("releases", {}) or {}).get("items", []) or []:
                    release_id = rel.get("id")
                    if release_id:
                        releases.append((release_id, (rel.get("name") or "").strip()))
    except Exception:
        pass
    return releases


def _artist_discography_tracks(artist, artist_id, artist_name, max_releases=60):
    """Recorre los lanzamientos del artista y devuelve todos sus tracks."""
    from spotapi import PublicAlbum

    releases = _artist_releases(artist, artist_id, "singles") + \
               _artist_releases(artist, artist_id, "albums")

    # Sin ids duplicados (un single puede aparecer también como álbum)
    seen_ids = set()
    unique_releases = []
    for release_id, name in releases:
        if release_id not in seen_ids:
            seen_ids.add(release_id)
            unique_releases.append((release_id, name))

    if len(unique_releases) > max_releases:
        console.print(f"  [yellow]⚠ {len(unique_releases)} lanzamientos, se procesarán {max_releases}[/yellow]")
        unique_releases = unique_releases[:max_releases]

    tracks = []
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        task = progress.add_task("[cyan]Leyendo lanzamientos...", total=len(unique_releases))
        for release_id, release_name in unique_releases:
            progress.update(task, description=f"[cyan]{release_name[:40]}[/cyan]")
            try:
                info = PublicAlbum(release_id).get_album_info(limit=343)
                union = (info.get("data", {}) or {}).get("albumUnion", {}) or {}
                tracks.extend(_tracks_from_album_union(union, artist_name))
            except Exception:
                # Un lanzamiento bloqueado por región no debe romper todo
                pass
            progress.advance(task)

    return tracks


def _import_artist(artist_id):
    from ui.interface import prompt_ask

    with console.status("[bold yellow]Obteniendo informacion del artista...[/bold yellow]"):
        try:
            overview = _get_artist_overview(artist_id)
        except Exception as e:
            console.print(f"[red]Error al obtener artista: {e}[/red]")
            return None, None

    union = (overview.get("data", {}) or {}).get("artistUnion", {}) or {}
    artist_name = ((union.get("profile", {}) or {}).get("name") or "Artista").strip()

    discography = union.get("discography", {}) or {}
    top_items = (discography.get("topTracks", {}) or {}).get("items", []) or []

    top_tracks = []
    for item in top_items:
        track = item.get("track", {}) or {}
        name = (track.get("name") or "").strip()
        artists_list = (track.get("artists", {}) or {}).get("items", []) or []
        artist = artist_name
        if artists_list:
            artist = (artists_list[0].get("profile", {}) or {}).get("name", "").strip() or artist_name
        album_of_track = track.get("albumOfTrack") or {}
        cover = _cover_url(album_of_track.get("coverArt"))
        album = (album_of_track.get("name") or "").strip()
        if name:
            top_tracks.append((artist, name, cover, album))
    top_tracks = _dedupe_tracks(top_tracks)

    release_count = ((discography.get("singles", {}) or {}).get("totalCount") or 0) + \
                    ((discography.get("albums", {}) or {}).get("totalCount") or 0)

    console.print(f"  [green]Artista:[/green] [bold]{artist_name}[/bold]")

    if not top_tracks and not release_count:
        console.print("[red]El artista no tiene canciones públicas[/red]")
        return None, None

    raw_tracks = top_tracks
    if release_count:
        console.print(f"  [dim]Top canciones: {len(top_tracks)} | Lanzamientos: {release_count}[/dim]")
        console.print("  [1] [yellow]Top canciones[/yellow] [dim](rápido)[/dim]")
        console.print(f"  [2] [yellow]Discografía completa[/yellow] [dim]({release_count} lanzamientos, más lento)[/dim]")
        choice = prompt_ask("  [bright_red]Opción[/bright_red]", default="1").strip()
        if choice == "2":
            from spotapi import Artist
            raw_tracks = _artist_discography_tracks(Artist(), artist_id, artist_name)

    if not raw_tracks:
        console.print("[red]No se encontraron canciones del artista[/red]")
        return None, None

    results = _resolve_and_print(raw_tracks, "canciones")
    return artist_name, results
