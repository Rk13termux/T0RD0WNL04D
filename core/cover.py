"""Resolución de carátulas y metadatos.

Cadena de fuentes (gratuitas), de más fiable a menos:

1. overrides manuales (`covers.json`)
2. metadatos exactos de Spotify (cuando el link de origen es Spotify)
3. iTunes validado
4. Deezer validado
5. Spotify (búsqueda anónima) validado
6. MusicBrainz + Cover Art Archive
7. carátula de otro archivo de la misma carpeta (mismo álbum)
8. miniatura del video de YouTube (recortada a cuadrado)
9. portada generada con PIL

Los niveles 1-6 pueden renombrar el track (son datos de catálogo verificados).
Los niveles 7-9 **nunca** cambian título ni artista: solo ponen imagen.
"""
import hashlib
import io
import json
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

CACHE_DIR = Path(__file__).parent.parent / ".cover_cache"
CACHE_DIR.mkdir(exist_ok=True)
BASE_DIR = Path(__file__).parent.parent
COVERS_FILE = BASE_DIR / "covers.json"
_RESOLVE_CACHE = {}

HTTP_TIMEOUT = 12
_HEADERS = {"User-Agent": "T0RD0WNL04D/1.0 ( metadata resolver )"}

_STOPWORDS = frozenset({
    "el", "la", "los", "las", "lo", "de", "del", "en", "un", "una", "unos",
    "unas", "y", "e", "o", "a", "con", "por", "para", "que", "es", "no",
    "se", "su", "le", "me", "te", "nos", "os", "al", "este", "esta", "estos",
    "estas", "como", "más", "muy", "sin", "entre", "desde", "hasta", "pero",
    "si", "tu", "mi", "ya", "solo", "cuando", "donde", "quien", "todo",
    "the", "a", "an", "and", "of", "to", "in", "it", "is", "on", "at",
    "for", "with", "feat", "ft",
})

# Palabras que indican una versión distinta del tema original.
_VERSION_WORDS = frozenset({
    "live", "remix", "acoustic", "instrumental", "karaoke", "demo", "remaster",
    "remastered", "edit", "extended", "version", "sped", "slowed", "nightcore",
    "cover", "tribute",
})


# ── Texto ──────────────────────────────────────────────────────────────────
def _clean_title(title, artist=None):
    remove = re.compile(
        r'[\[\(][^\]\)]*(?:video|music|lyric|lyrics|official|oficial|'
        r'audio|4K|HD|1080p|60fps|letra|letras|sub[ -]?espa[ñn]ol|'
        r'video[ -]?oficial|official[ -]?video|lyric[ -]?video|'
        r'audio[ -]?oficial|cover|remix|live|en[ -]?vivo|'
        r'versión|version|acústica|acoustic|instrumental|'
        r'prod[ -]?by|visualizer|visualizador)[^\]\)]*[\]\)]',
        re.I,
    )
    title = remove.sub('', title)
    title = re.sub(r'\s*[｜|;]\s*.*$', '', title)
    title = re.sub(r'\s+[fF]eat\.?\s+.*$', ' ft', title)
    title = re.sub(r'\s+[fF]t\.?\s+.*$', ' ft', title)
    title = re.sub(r'\s+[xX×]\s+.*$', '', title)
    title = title.strip().rstrip('-–.:; ').strip()
    title = re.sub(r'\s{2,}', ' ', title)
    if artist:
        prefix = re.escape(artist.strip()) + r'\s*[-–:]\s*'
        title = re.sub(prefix, '', title, flags=re.I)
    return title.strip()


def _extract_keywords(text, max_words=3):
    """Keep significant words (≥3 chars, no stopwords)."""
    words = re.findall(r"[A-Za-zÁáÉéÍíÓóÚúÜüÑñ]+", text)
    significant = [w for w in words if w.lower() not in _STOPWORDS and len(w) >= 3]
    return significant[:max_words]


def _norm_text(value):
    """Normaliza para comparar: sin acentos, minúsculas, solo palabras."""
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = re.sub(r"[^a-z0-9]+", " ", value.lower())
    return " ".join(value.split())


def _norm_artist(value):
    """Quita ruido típico de YouTube: ' - Topic', 'VEVO', 'Official'."""
    v = _norm_text(value)
    v = re.sub(r"\b(vevo|topic|official|oficial|records|music|musica)\b", " ", v)
    v = re.sub(r"(vevo|topic)$", "", v)
    return " ".join(v.split())


def _similarity(a, b):
    """0..1 — igualdad, contención o Jaccard de palabras."""
    na, nb = _norm_text(a), _norm_text(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta, tb = set(na.split()), set(nb.split())
    inter = ta & tb
    if not inter:
        return 0.0
    jacc = len(inter) / len(ta | tb)
    if na in nb or nb in na:
        return max(jacc, 0.9)
    return jacc


def _candidate_score(c_artist, c_track, artist, title):
    """Puntúa una coincidencia candidata. 0.0 = descartada."""
    s_title = _similarity(title, c_track)
    if s_title < 0.55:
        return 0.0
    # Rechaza versiones distintas a la pedida (live, remix, karaoke, cover...).
    c_words = set(_norm_text(c_track).split())
    q_words = set(_norm_text(title).split())
    if (c_words & _VERSION_WORDS) - q_words:
        return 0.0
    if _norm_artist(artist):
        s_artist = _similarity(_norm_artist(artist), _norm_artist(c_artist))
        if s_artist < 0.45:
            return 0.0
        return 0.55 * s_artist + 0.45 * s_title
    # Sin artista no hay forma de verificar: exigir título casi exacto.
    if s_title < 0.9:
        return 0.0
    return s_title


def _pick_match(results, artist, title, min_score=0.62):
    """Mejor coincidencia que supere el umbral, o None."""
    best = None
    best_score = 0.0
    for res in results or []:
        if not (res.get("artworkUrl100") or ""):
            continue
        score = _candidate_score(res.get("artistName"), res.get("trackName"), artist, title)
        if score > best_score:
            best_score = score
            best = res
    return best if best and best_score >= min_score else None


# ── HTTP ───────────────────────────────────────────────────────────────────
def _fetch_bytes(url, timeout=HTTP_TIMEOUT):
    try:
        req = urllib.request.Request(url, headers=_HEADERS)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except Exception:
        return None


def _fetch_json(url, timeout=HTTP_TIMEOUT):
    raw = _fetch_bytes(url, timeout=timeout)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


# ── iTunes ─────────────────────────────────────────────────────────────────
def _search_itunes_raw(term):
    url = ("https://itunes.apple.com/search?term=" + urllib.parse.quote(term) +
           "&limit=8&media=music&entity=song")
    data = _fetch_json(url)
    return (data or {}).get("results")


def _search_itunes_multistage(artist, title):
    """Búsqueda multi-etapa en iTunes, siempre validada."""
    stages = []
    if artist and title:
        stages.append(f"{artist} {title}")
    if title:
        stages.append(title)
    keywords = _extract_keywords(title, 3)
    if keywords:
        stages.append(" ".join(keywords))
    if keywords and artist:
        stages.append(f"{artist} {' '.join(keywords[:2])}")

    for q in stages:
        match = _pick_match(_search_itunes_raw(q), artist, title)
        if not match:
            continue
        art_url = (match.get("artworkUrl100") or "").replace("100x100", "600x600")
        if not art_url:
            continue
        return {
            "artist": match.get("artistName", artist),
            "track": match.get("trackName", title),
            "album": match.get("collectionName", ""),
            "art_url": art_url,
            "source": "itunes",
        }
    return None


# ── Deezer ─────────────────────────────────────────────────────────────────
def _search_deezer(artist, title):
    query = urllib.parse.quote(f"{artist} {title}".strip())
    data = _fetch_json(f"https://api.deezer.com/search?q={query}&limit=8&output=json")
    best = None
    best_score = 0.0
    for item in ((data or {}).get("data") or [])[:8]:
        album = item.get("album", {}) or {}
        cover = album.get("cover_xl") or album.get("cover_big")
        if not cover:
            continue
        score = _candidate_score(
            (item.get("artist") or {}).get("name", ""),
            item.get("title", ""),
            artist, title,
        )
        if score > best_score:
            best_score = score
            best = (item, cover)
    if best and best_score >= 0.62:
        item, cover = best
        return {
            "artist": (item.get("artist") or {}).get("name", artist),
            "track": item.get("title", title),
            "album": (item.get("album") or {}).get("title", ""),
            "art_url": cover,
            "source": "deezer",
        }
    return None


# ── Spotify (búsqueda anónima, ya es dependencia) ──────────────────────────
def _spotify_cover(cover_art):
    sources = (cover_art or {}).get("sources") or []
    best_url, best_size = "", -1
    for source in sources:
        url = (source or {}).get("url") or ""
        size = ((source.get("width") or 0) * (source.get("height") or 0))
        if url and size > best_size:
            best_url, best_size = url, size
    return best_url


def _search_spotify(artist, title):
    try:
        from spotapi import Public
    except ImportError:
        return None

    query = f"{artist} {title}".strip()
    try:
        best, best_score, seen = None, 0.0, 0
        for page in Public().song_search(query):
            for entry in page:
                data = (entry.get("item") or {}).get("data") or {}
                name = (data.get("name") or "").strip()
                artists = (data.get("artists") or {}).get("items") or []
                c_artist = ""
                if artists:
                    c_artist = ((artists[0] or {}).get("profile") or {}).get("name", "").strip()
                score = _candidate_score(c_artist, name, artist, title)
                album = data.get("albumOfTrack") or {}
                cover = _spotify_cover(album.get("coverArt"))
                if cover and score > best_score:
                    best_score = score
                    best = {
                        "artist": c_artist or artist,
                        "track": name or title,
                        "album": (album.get("name") or "").strip(),
                        "art_url": cover,
                        "source": "spotify",
                    }
                seen += 1
                if seen >= 15:
                    break
            if seen >= 15:
                break
        return best if best and best_score >= 0.62 else None
    except Exception:
        return None


# ── MusicBrainz + Cover Art Archive ────────────────────────────────────────
def _caa_front(release_id=None, release_group_id=None, size=500):
    """URL de portada en Cover Art Archive, o None si no existe."""
    candidates = []
    if release_id:
        candidates.append(f"https://coverartarchive.org/release/{release_id}/front-{size}")
    if release_group_id:
        candidates.append(f"https://coverartarchive.org/release-group/{release_group_id}/front-{size}")
    for url in candidates:
        try:
            req = urllib.request.Request(url, method="HEAD", headers=_HEADERS)
            with urllib.request.urlopen(req, timeout=5) as r:
                if r.status in (200, 301, 302, 307):
                    return url
        except Exception:
            continue
    return None


def _search_musicbrainz(artist, title):
    query = f'recording:"{title}"'
    if artist:
        query += f' AND artist:"{artist}"'
    url = ("https://musicbrainz.org/ws/2/recording?fmt=json&limit=5&query=" +
           urllib.parse.quote(query))
    data = _fetch_json(url, timeout=5)
    if not data:
        # MusicBrainz devuelve 503 con frecuencia; un reintento corto basta.
        time.sleep(1.2)
        data = _fetch_json(url, timeout=5)
    if not data:
        return None

    scored = []
    for rec in data.get("recordings", [])[:5]:
        credit = "".join((c.get("name") or "") for c in (rec.get("artist-credit") or []))
        score = _candidate_score(credit, rec.get("title", ""), artist, title)
        if score >= 0.62:
            scored.append((score, rec, credit))

    if not scored:
        return None

    scored.sort(key=lambda item: item[0], reverse=True)

    def _priority(release):
        rg_type = ((release.get("release-group") or {}).get("primary-type") or "").lower()
        return 0 if rg_type in ("album", "single", "ep") else 1

    attempts = 0
    for _score, rec, credit in scored:
        releases = sorted(rec.get("releases") or [], key=_priority)
        for rel in releases[:3]:
            if attempts >= 4:
                break
            attempts += 1
            cover = _caa_front(rel.get("id"), (rel.get("release-group") or {}).get("id"))
            if cover:
                return {
                    "artist": credit or artist,
                    "track": rec.get("title", title),
                    "album": rel.get("title", ""),
                    "art_url": cover,
                    "source": "musicbrainz",
                }
        if attempts >= 4:
            break
    return None


# ── Overrides manuales (covers.json) ───────────────────────────────────────
def _override_key(artist, title):
    return f"{_norm_text(artist)}|{_norm_text(title)}"


def load_overrides():
    try:
        data = json.loads(COVERS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_override(artist, title, ref):
    data = load_overrides()
    data[_override_key(artist, title)] = str(ref)
    _RESOLVE_CACHE.pop((_norm_text(artist), _norm_text(title)), None)
    try:
        COVERS_FILE.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return True
    except OSError:
        return False


def _lookup_override(artist, title):
    ref = load_overrides().get(_override_key(artist, title))
    if not ref:
        return None
    if ref.startswith(("http://", "https://")):
        return {"artist": artist, "track": title, "album": "", "art_url": ref,
                "source": "covers.json"}
    path = Path(ref).expanduser()
    if path.exists():
        return {"artist": artist, "track": title, "album": "", "local_path": path,
                "source": "covers.json"}
    return None


# ── Imagen ─────────────────────────────────────────────────────────────────
def _pil():
    try:
        from PIL import Image, ImageDraw, ImageFont
        return Image, ImageDraw, ImageFont
    except ImportError:
        return None


def _to_square_jpeg(data, size=640):
    """Recorta al centro y escala a cuadrado (para miniaturas 16:9)."""
    pil = _pil()
    if not pil or not data:
        return None
    Image, _, _ = pil
    try:
        img = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        return None
    w, h = img.size
    side = min(w, h)
    left, top = (w - side) // 2, (h - side) // 2
    img = img.crop((left, top, left + side, top + side)).resize((size, size))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=90)
    return out.getvalue()


def _font(size):
    pil = _pil()
    if not pil:
        return None
    _, _, ImageFont = pil
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _wrap(draw, text, font, max_width, max_lines=3):
    words = str(text or "").split()
    lines, current = [], ""
    for word in words:
        test = f"{current} {word}".strip()
        if not current or draw.textlength(test, font=font) <= max_width:
            current = test
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines[:max_lines]


def _make_placeholder(artist, title, key):
    """Portada generada; garantiza imagen aunque no exista en ningún catálogo."""
    path = CACHE_DIR / f"{key}_placeholder.jpg"
    if path.exists():
        return path

    pil = _pil()
    if not pil:
        return None
    Image, ImageDraw, _ = pil

    size = 640
    img = Image.new("RGB", (size, size), (16, 16, 18))
    draw = ImageDraw.Draw(img)

    # Degradado vertical sutil
    for y in range(size):
        shade = 16 + int(30 * (y / size))
        draw.line([(0, y), (size, y)], fill=(shade, shade, shade + 2))

    accent = (230, 45, 70)
    draw.rectangle([0, size - 8, size, size], fill=accent)

    initial = (artist or title or "?").strip()[:1].upper()
    f_initial = _font(230)
    f_title = _font(44)
    f_artist = _font(30)
    f_brand = _font(22)

    draw.text((52, 40), initial, font=f_initial, fill=(255, 255, 255))
    draw.rectangle([52, 320, 128, 326], fill=accent)

    y = 360
    for line in _wrap(draw, title, f_title, size - 104, max_lines=3):
        draw.text((52, y), line, font=f_title, fill=(240, 240, 240))
        y += 52
    draw.text((52, y + 8), str(artist or "")[:38], font=f_artist, fill=(170, 170, 170))
    draw.text((52, size - 62), "T0RD0WNL04D", font=f_brand, fill=(120, 120, 120))

    try:
        img.save(path, format="JPEG", quality=90)
        return path
    except OSError:
        return None


def _download_cover(art_url, cache_key):
    """Descarga (o reutiliza) una portada en caché."""
    if not art_url:
        return None
    ext = ".jpg"
    safe_key = re.sub(r"[^A-Za-z0-9_.-]", "_", str(cache_key))[:80]
    cache_path = CACHE_DIR / f"{safe_key}{ext}"
    if cache_path.exists():
        return cache_path

    data = _fetch_bytes(art_url)
    if not data:
        return None
    # Normaliza a JPEG cuadrado: sirve igual para miniaturas y evita webp/png raros.
    square = _to_square_jpeg(data)
    if square:
        payload = square
    elif data[:2] == b"\xff\xd8":  # ya es JPEG (PIL no disponible)
        payload = data
    else:
        return None
    try:
        cache_path.write_bytes(payload)
    except OSError:
        return None
    return cache_path


def _cover_from_thumbnail(url, key):
    path = CACHE_DIR / f"{key}_thumb.jpg"
    if path.exists():
        return path
    data = _fetch_bytes(url)
    square = _to_square_jpeg(data)
    if not square:
        return None
    try:
        path.write_bytes(square)
    except OSError:
        return None
    return path


def _read_embedded_cover(path):
    ext = path.suffix.lower()
    try:
        if ext == ".mp3":
            from mutagen.id3 import ID3
            tags = ID3(str(path))
            for frame_id in tags.keys():
                if frame_id.startswith("APIC"):
                    return tags[frame_id].data
        elif ext == ".m4a":
            from mutagen.mp4 import MP4
            covr = MP4(str(path)).tags.get("covr")
            if covr:
                return bytes(covr[0])
        elif ext == ".flac":
            from mutagen.flac import FLAC
            pictures = FLAC(str(path)).pictures
            if pictures:
                return pictures[0].data
    except Exception:
        return None
    return None


def _cover_from_siblings(filepath):
    """Reutiliza la portada de otro archivo de la misma carpeta (mismo álbum)."""
    filepath = Path(filepath)
    folder = filepath.parent
    exts = {".mp3", ".m4a", ".flac"}
    try:
        entries = list(folder.iterdir())[:60]
    except OSError:
        return None
    for candidate in entries:
        if candidate == filepath or candidate.suffix.lower() not in exts:
            continue
        data = _read_embedded_cover(candidate)
        if not data:
            continue
        square = _to_square_jpeg(data)
        if square:
            payload = square
        elif data[:2] == b"\xff\xd8":
            payload = data
        else:
            continue
        key = "album_" + hashlib.sha1(payload).hexdigest()[:16]
        path = CACHE_DIR / f"{key}.jpg"
        if not path.exists():
            try:
                path.write_bytes(payload)
            except OSError:
                return None
        return path
    return None


# ── API pública ────────────────────────────────────────────────────────────
def _resolve_cover_url(artist, title, album=""):
    """Cadena de catálogos: overrides → iTunes → Deezer → Spotify → MusicBrainz."""
    cache_key = (_norm_text(artist), _norm_text(title))
    if cache_key in _RESOLVE_CACHE:
        cached = _RESOLVE_CACHE[cache_key]
        if not cached:
            return None
        result = dict(cached)
        if album and not result.get("album"):
            result["album"] = album
        return result

    override = _lookup_override(artist, title)
    if override:
        _RESOLVE_CACHE[cache_key] = dict(override)
        return override
    result = None
    for search in (_search_itunes_multistage, _search_deezer,
                   _search_spotify, _search_musicbrainz):
        result = search(artist, title)
        if result and (result.get("art_url") or result.get("local_path")):
            if album and not result.get("album"):
                result["album"] = album
            break
        result = None

    _RESOLVE_CACHE[cache_key] = dict(result) if result else None
    return result


def materialize_cover(result, cache_key=None):
    """Convierte un resultado de resolución en un Path local (JPEG cuadrado)."""
    if not result:
        return None
    if result.get("local_path"):
        return normalize_image(result["local_path"])
    url = result.get("art_url")
    if not url:
        return None
    key = cache_key or f"{result.get('artist', '')}_{result.get('track', '')}"
    return _download_cover(url, key)


def normalize_image(path):
    """Convierte cualquier imagen local a JPEG cuadrado listo para incrustar."""
    try:
        data = Path(path).expanduser().read_bytes()
    except OSError:
        return None
    square = _to_square_jpeg(data)
    if not square:
        return None
    out = CACHE_DIR / f"local_{hashlib.sha1(square).hexdigest()[:16]}.jpg"
    if not out.exists():
        try:
            out.write_bytes(square)
        except OSError:
            return None
    return out


def generate_placeholder(artist, title):
    """Portada temática generada (último recurso, nunca falla)."""
    key = re.sub(r"[^A-Za-z0-9_.-]", "_", f"{artist}_{title}")[:80]
    return _make_placeholder(artist, title, key)


def fallback_cover(filepath, artist, title, thumb_url=None):
    """Niveles 7-9: carpeta → miniatura de YouTube → portada generada."""
    key = re.sub(r"[^A-Za-z0-9_.-]", "_", f"{artist}_{title}")[:80]

    sibling = _cover_from_siblings(filepath)
    if sibling:
        return sibling

    if thumb_url:
        thumb = _cover_from_thumbnail(thumb_url, key)
        if thumb:
            return thumb

    return _make_placeholder(artist, title, key)


def get_clean_metadata(info, source=None):
    """Devuelve (title, artist, album, cover_path|None).

    `source` son metadatos exactos de Spotify:
    {"artist", "title", "album", "cover"}. Tienen prioridad absoluta.
    """
    raw_artist = info.get("artist") or info.get("creator") or info.get("uploader") or ""
    artist = re.sub(r"\s*-\s*Topic$", "", str(raw_artist), flags=re.I).strip()
    title = _clean_title(info.get("title", ""), artist)
    album = info.get("album") or info.get("playlist_title") or "YouTube Audio"

    if source and source.get("cover"):
        final_artist = source.get("artist") or artist
        final_title = source.get("title") or title
        final_album = source.get("album") or album
        cover_path = _download_cover(
            source["cover"], f"{final_artist}_{final_title}")
        if cover_path:
            return (final_title, final_artist, final_album, cover_path)

    result = _resolve_cover_url(artist, title, album)
    if result:
        cover_path = materialize_cover(result, f"{result.get('artist')}_{result.get('track')}")
        if cover_path:
            return (
                result.get("track") or title,
                result.get("artist") or artist,
                result.get("album") or album,
                cover_path,
            )

    return (title, artist, album, None)


def get_cover(info):
    artist = info.get("uploader", "")
    title = _clean_title(info.get("title", ""))
    if not artist or not title:
        return None
    result = _resolve_cover_url(artist, title)
    cover_path = materialize_cover(result)
    if cover_path:
        return {
            "path": cover_path,
            "artist": result.get("artist"),
            "track": result.get("track"),
            "album": result.get("album"),
        }
    return None


def list_candidates(artist, title, limit=6):
    """Candidatos para el selector manual: [(fuente, artista, track, álbum, url)]."""
    out = []
    seen = set()

    def _add(source, c_artist, c_track, c_album, url):
        key = (_norm_text(c_artist), _norm_text(c_track), _norm_text(c_album))
        if not url or key in seen:
            return
        seen.add(key)
        out.append((source, c_artist, c_track, c_album, url))

    for res in (_search_itunes_raw(f"{artist} {title}") or [])[:limit]:
        art = (res.get("artworkUrl100") or "").replace("100x100", "600x600")
        _add("iTunes", res.get("artistName", ""), res.get("trackName", ""),
             res.get("collectionName", ""), art)

    data = _fetch_json(
        "https://api.deezer.com/search?q=" +
        urllib.parse.quote(f"{artist} {title}".strip()) + "&limit=6&output=json")
    for item in ((data or {}).get("data") or [])[:limit]:
        album = item.get("album", {}) or {}
        cover = album.get("cover_xl") or album.get("cover_big")
        _add("Deezer", (item.get("artist") or {}).get("name", ""),
             item.get("title", ""), album.get("title", ""), cover)

    # Los más parecidos primero; si nada se parece, se muestran igual.
    scored = [(_candidate_score(e[1], e[2], artist, title), e) for e in out]
    scored.sort(key=lambda pair: pair[0], reverse=True)
    relevant = [entry for score, entry in scored if score > 0]
    return (relevant or [entry for _score, entry in scored])[:limit * 2]
