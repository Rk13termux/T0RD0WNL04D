"""Rutas de descarga y configuración persistente.

Fuente única de verdad para saber DÓNDE se guardan las descargas.
Se puede cambiar sin tocar código editando config.json o desde el
menú de configuración de la aplicación.
"""
import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_FILE = BASE_DIR / "config.json"

# Destino por defecto en Termux/Android (almacenamiento compartido).
DEFAULT_DOWNLOAD_DIR = Path("/sdcard/Music")

# Se usa solo si la ruta configurada no existe o no se puede escribir.
FALLBACK_DOWNLOAD_DIR = BASE_DIR / "downloads"


def load_config() -> dict:
    """Lee config.json. Devuelve {} si no existe o está corrupto."""
    try:
        data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(**updates) -> dict:
    """Guarda claves en config.json conservando el resto."""
    data = load_config()
    for key, value in updates.items():
        data[key] = str(value) if isinstance(value, Path) else value
    try:
        CONFIG_FILE.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass
    return data


def is_writable_dir(path) -> bool:
    """Comprueba de verdad (creando un archivo) que se puede escribir ahí.

    os.access() no es fiable en el FUSE de Android, así que se prueba
    con una escritura real.
    """
    try:
        target = Path(path)
        target.mkdir(parents=True, exist_ok=True)
        if not target.is_dir():
            return False
        probe = target / ".cx_write_test"
        probe.write_text("", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


# Caracteres problemáticos en nombres de carpeta. El `*` ASCII es especial:
# en el FUSE de Android el directorio se crea pero luego NO deja escribir
# archivos dentro (EPERM), así que se sustituye por el asterisco de ancho
# completo (U+FF0A), igual que hace yt-dlp.
_DIRNAME_TRANSLATE = str.maketrans({
    "*": "\uff0a",
    "/": "-",
    "\\": "-",
    ":": " -",
    "?": "\uff1f",
    '"': "'",
    "<": "\u2039",
    ">": "\u203a",
    "|": "-",
})


def safe_dirname(name, default: str = "Sin nombre") -> str:
    """Convierte un título en un nombre de carpeta seguro para Android."""
    cleaned = str(name or "").translate(_DIRNAME_TRANSLATE)
    cleaned = " ".join(cleaned.split()).strip(" .")
    return cleaned[:120].strip() or default


def resolve_download_dir() -> Path:
    """Resuelve el directorio de descargas: config.json -> /sdcard/Music -> fallback."""
    raw = load_config().get("download_dir")

    if raw and str(raw).strip():
        candidate = Path(str(raw)).expanduser()
        if not candidate.is_absolute():
            # Rutas relativas heredadas ("downloads") se anclan al proyecto.
            candidate = (BASE_DIR / candidate).resolve()
    else:
        candidate = DEFAULT_DOWNLOAD_DIR

    candidate = Path(os.path.normpath(candidate))

    if is_writable_dir(candidate):
        return candidate
    if is_writable_dir(FALLBACK_DOWNLOAD_DIR):
        return FALLBACK_DOWNLOAD_DIR
    return Path.cwd()
