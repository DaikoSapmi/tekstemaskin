# app/uploads.py
from __future__ import annotations
from pathlib import Path

# Filtyper torchaudio/soundfile trygt kan lese
ALLOWED_EXTENSIONS = {".wav", ".mp3", ".m4a", ".ogg", ".flac", ".aac", ".opus", ".wma", ".aiff"}

# Maks opplastningsstørrelse (500 MB)
MAX_UPLOAD_BYTES = 500 * 1024 * 1024


class UploadError(Exception):
    """Brukervennlig feil for opplastning (endelse, størrelse, tom fil)."""


def validate_upload_filename(filename: str | None) -> str:
    """
    Kontrollerer at filnavn og endelse er tillatt.
    Returnerer et trygt, renset filnavn. Kaster UploadError ved avvik.
    """
    if not filename or not filename.strip():
        raise UploadError("Manglende filnavn.")
    # Behold kun selve filnavnet (avvis stier fra klienten)
    safe_name = Path(filename.replace("\\", "/")).name.strip()
    if not safe_name or safe_name in {".", ".."}:
        raise UploadError("Ugyldig filnavn.")
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise UploadError(
            f"Filtypen '{ext or '(ingen)'}' er ikke støttet. "
            f"Tillatte typer: {', '.join(sorted(ALLOWED_EXTENSIONS))}."
        )
    return safe_name


def validate_upload_size(size: int | None) -> None:
    """Kontrollerer filstørrelse. Kaster UploadError ved avvik."""
    if size is None:
        return
    if size <= 0:
        raise UploadError("Den opplastede filen er tom.")
    if size > MAX_UPLOAD_BYTES:
        raise UploadError(
            f"Filen er større enn {MAX_UPLOAD_BYTES // (1024 * 1024)} MB og ble avvist."
        )
