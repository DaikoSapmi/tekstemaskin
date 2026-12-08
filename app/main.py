# app/main.py
from __future__ import annotations
import asyncio
import datetime as _dt
import json
import logging
import re
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

import sounddevice as sd
import torchaudio
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .config import settings
from .transcription_worker import TranscriptionSession
from .utils import session_stamp, session_paths
from .summary_llm import summarize_to_markdown
from .offline_asr import transcribe_many_with_progress
from .uploads import (
    MAX_UPLOAD_BYTES,
    UploadError,
    validate_upload_filename,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("tekstemaskin")

BASE_DIR = Path(__file__).resolve().parent
TRANSCRIPTS = Path("data/transcripts")
RECORDINGS = Path("data/recordings")

LANG = settings.default_lang
SESSION: Optional[TranscriptionSession] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Tekstemaskin server starting up ...")
    logger.info("Base directory: %s", BASE_DIR)
    logger.info("Server will be available at: http://localhost:8000")
    logger.info("Control panel: http://localhost:8000/control")
    yield
    logger.info("Tekstemaskin server shutting down ...")


app = FastAPI(
    title="Tekstemaskin",
    description="Real-time Speech-to-Text with Norwegian and Sámi support",
    version="1.1.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")


class WSManager:
    def __init__(self) -> None:
        self.active: set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.active.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self.active.discard(ws)

    async def broadcast_text(self, text: str) -> None:
        stale: list[WebSocket] = []
        for ws in list(self.active):
            try:
                await ws.send_text(text)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self.disconnect(ws)

    async def broadcast_status(self, text: str) -> None:
        await self.broadcast_text(json.dumps({"type": "status", "text": text}))


manager = WSManager()


# ---------------------------------------------------------------- ----------
# Hjelpefunksjoner for økter
# ---------------------------------------------------------------- ----------

def _session_files(session_id: str) -> list[Path]:
    """Filer i en økt, prioritert: session.wav, deretter part_*.wav."""
    rec_dir = RECORDINGS / session_id
    if (rec_dir / "session.wav").exists():
        return [rec_dir / "session.wav"]
    return sorted(rec_dir.glob("part_*.wav"))


def _session_mtime(session_id: str) -> float:
    """Siste endringstidspunkt for en økt (transkripsjon eller opptak)."""
    times = [p.stat().st_mtime for p in (TRANSCRIPTS / session_id, RECORDINGS / session_id) if p.exists()]
    return max(times) if times else 0.0


def _all_session_ids() -> list[str]:
    """Alle økter med transkripsjonsmappe eller opptak, nyeste først."""
    ids: set[str] = set()
    for base in (TRANSCRIPTS, RECORDINGS):
        if base.exists():
            ids.update(p.name for p in base.iterdir() if p.is_dir())
    return sorted(ids, key=_session_mtime, reverse=True)


def _require_session(session_id: str) -> None:
    if not session_id or "/" in session_id or ".." in session_id:
        raise HTTPException(status_code=400, detail="Ugyldig økt-ID.")


# ---------------------------------------------------------------- ----------
# Enkle endepunkter
# ---------------------------------------------------------------- ----------

@app.get("/health")
def health():
    return {
        "status": "healthy",
        "service": "tekstemaskin",
        "version": "1.1.0",
        "endpoints": {
            "control": "/control",
            "live": "/live",
            "chroma": "/chroma",
        },
    }


@app.get("/api/devices")
def get_audio_devices():
    """Returnerer liste over tilgjengelige lydinput-enheter."""
    try:
        devices = sd.query_devices()
        default_device = sd.default.device
        try:
            default_input = default_device.input if hasattr(default_device, "input") else None
        except Exception:
            default_input = None

        input_devices = []
        for i, dev in enumerate(devices):
            channels = int(dev.get("max_input_channels", 0))
            if channels <= 0:
                continue
            input_devices.append({
                "id": i,
                "name": str(dev.get("name", f"Enhet {i}")),
                "channels": channels,
                "default": i == default_input,
                "sample_rate": float(dev.get("default_samplerate", 44100)),
            })
        return JSONResponse({"status": "ok", "devices": input_devices, "default": default_input})
    except Exception as e:
        logger.exception("Kunne ikke hente lydenheter.")
        return JSONResponse({"status": "error", "message": str(e), "devices": [], "default": None})


@app.get("/")
def root():
    return RedirectResponse(url="/control")


@app.get("/control", response_class=HTMLResponse)
def control(request: Request):
    return templates.TemplateResponse("control.html", {"request": request, "lang": LANG})


@app.post("/set_language")
def set_language(lang: str = Form(...)):
    global LANG
    LANG = lang
    return RedirectResponse(url="/control", status_code=303)


# ---------------------------------------------------------------- ----------
# Live-opptak
# ---------------------------------------------------------------- ----------

@app.post("/start")
async def start(device: Optional[int] = Form(None)):
    global SESSION
    if SESSION is not None:
        return {"status": "already_running"}
    sid = session_stamp()
    logger.info("[start] Starting session %s with device: %s", sid, device)
    SESSION = TranscriptionSession(lang=LANG, session_id=sid)
    SESSION.start(device=device)

    async def broadcaster_async():
        while SESSION is not None:
            results = SESSION.poll()
            if results:
                payload = {"type": "segments", "items": [{"id": r.segment_id, "text": r.text} for r in results]}
                await manager.broadcast_text(json.dumps(payload))
            await asyncio.sleep(0.1)

    asyncio.create_task(broadcaster_async())
    return {"status": "started", "session": sid}


@app.post("/stop")
def stop():
    global SESSION
    if SESSION is None:
        return {"status": "not_running"}
    SESSION.stop()
    sid = SESSION.session_id
    SESSION = None
    return {"status": "stopped", "session": sid}


# ---------------------------------------------------------------- ----------
# Øktvalg, opplastning og transkribering
# ---------------------------------------------------------------- ----------

def _session_created(session_id: str) -> str | None:
    """Les av tidspunkt fra økt-ID (YYYYMMDD_HHMMSS), ellers mappe-modifikasjonstid."""
    m = re.match(r"(\d{8})_(\d{6})", session_id)
    if m:
        try:
            return _dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").isoformat()
        except ValueError:
            pass
    for base in (TRANSCRIPTS, RECORDINGS):
        p = base / session_id
        if p.exists():
            return _dt.datetime.fromtimestamp(p.stat().st_mtime).isoformat()
    return None


def _session_duration(session_id: str) -> float | None:
    """Varighet (sekunder) av første lydfil i økten, hvis lesbar."""
    for p in _session_files(session_id):
        try:
            info = torchaudio.info(str(p))
            return round(info.num_frames / info.sample_rate)
        except Exception:
            continue
    return None


@app.get("/api/sessions")
def list_sessions():
    """Lister alle økter med tilgjengelige filer, nyeste først."""
    sessions = []
    for sid in _all_session_ids():
        txt_dir = TRANSCRIPTS / sid
        audio = _session_files(sid)
        sessions.append({
            "id": sid,
            "created": _session_created(sid),
            "duration_seconds": _session_duration(sid),
            "has_final": (txt_dir / "final.txt").exists(),
            "has_live": (txt_dir / "live.txt").exists(),
            "has_md": (txt_dir / "final.md").exists(),
            "audio_files": [p.name for p in audio],
        })
    return {"status": "ok", "sessions": sessions}


@app.post("/api/language")
def set_language_api(lang: str = Form(...)):
    """Sett språk via AJAX uten sideside."""
    global LANG
    if lang not in {"no", "nn", "en", "se"}:
        raise HTTPException(status_code=400, detail="Ugyldig språk.")
    LANG = lang
    return {"status": "ok", "lang": lang}


@app.post("/api/session/{session_id}/delete")
def delete_session(session_id: str):
    """Sletter en økt fullstendig (både opptak og transkripsjon)."""
    _require_session(session_id)
    removed = []
    for base in (RECORDINGS, TRANSCRIPTS):
        p = base / session_id
        if p.is_dir():
            shutil.rmtree(p)
            removed.append(str(p))
    if not removed:
        raise HTTPException(status_code=404, detail=f"Fant ingen økt '{session_id}'.")
    logger.info("[delete] Økt %s slettet: %s", session_id, ", ".join(removed))
    return {"status": "ok", "session": session_id, "removed": removed}


@app.post("/api/upload")
async def upload_audio(file: UploadFile = File(...)):
    """Tar imot en lydfil og lagrer den som en ny økt."""
    try:
        filename = validate_upload_filename(file.filename)
    except UploadError as e:
        raise HTTPException(status_code=400, detail=str(e))

    sid = f"{session_stamp()}_upload"
    rec_dir = RECORDINGS / sid
    rec_dir.mkdir(parents=True, exist_ok=True)
    dest = rec_dir / filename

    size = 0
    try:
        with dest.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    out.close()
                    dest.unlink(missing_ok=True)
                    raise HTTPException(
                        status_code=413,
                        detail=f"Filen er større enn {MAX_UPLOAD_BYTES // (1024 * 1024)} MB og ble avvist.",
                    )
                out.write(chunk)
    except HTTPException:
        raise
    except Exception as e:
        dest.unlink(missing_ok=True)
        logger.exception("Feil under lagring av opplastet fil.")
        raise HTTPException(status_code=500, detail=f"Kunne ikke lagre filen: {e}")

    if size <= 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Den opplastede filen er tom.")

    # Verifiser at filen faktisk er lesbar lyd
    try:
        info = await asyncio.to_thread(torchaudio.info, str(dest))
        duration = info.num_frames / info.sample_rate
    except Exception as e:
        dest.unlink(missing_ok=True)
        logger.warning("Opplastet fil er ikke lesbar lyd: %s", e)
        raise HTTPException(status_code=400, detail="Filen ble ikke gjenkjent som gyldig lyd.")

    await manager.broadcast_status(f"Fil opplastet: {filename} ({duration:.0f} sekunder)")
    logger.info("[upload] %s (%.1f s) lagret som økt %s", filename, duration, sid)
    return {"status": "ok", "session": sid, "filename": filename, "duration_seconds": round(duration)}


@app.post("/api/transcribe/{session_id}")
async def transcribe_session(session_id: str, lang: Optional[str] = Form(None)):
    """Transkriberer lydfilene i en valgt økt (offline, med fremdrift)."""
    _require_session(session_id)
    if SESSION is not None:
        return {"status": "busy", "message": "Stopp live-teksting først."}

    audio_files = _session_files(session_id)
    if not audio_files:
        return {"status": "no_audio", "message": f"Ingen lydfiler funnet i økt {session_id}."}

    use_lang = lang if lang in {"no", "nn", "en", "se"} else LANG
    txt_dir = TRANSCRIPTS / session_id
    txt_dir.mkdir(parents=True, exist_ok=True)

    texts = await transcribe_many_with_progress(
        [str(p) for p in audio_files], lang=use_lang, ws_manager=manager
    )
    final_path = txt_dir / "final.txt"
    final_path.write_text("\n".join(texts).strip(), encoding="utf-8")
    await manager.broadcast_status("Ferdig! Resultatet er klart.")
    return {"status": "ok", "session": session_id, "final": str(final_path)}


@app.post("/after")
async def after():
    """Beholder gammel route for synkronisert 'Transkribér storfil' for nyeste økt."""
    if SESSION is not None:
        return {"status": "busy", "message": "Stopp live-teksting først."}
    ids = _all_session_ids()
    for sid in ids:
        if _session_files(sid):
            return await transcribe_session(sid)
    return {"status": "no_session", "message": "Ingen tidligere økter funnet."}


@app.post("/summarize")
async def summarize(session: Optional[str] = Form(None)):
    if SESSION is not None:
        return {"status": "busy"}
    if session:
        _require_session(session)
        final_path = TRANSCRIPTS / session / "final.txt"
        if not final_path.exists():
            return {"status": "no_transcript", "message": f"Ingen final.txt i økt {session}."}
    else:
        candidates = sorted(TRANSCRIPTS.glob("*/final.txt"), reverse=True)
        if not candidates:
            return {"status": "no_transcript"}
        final_path = candidates[0]

    await manager.broadcast_status(f"Fant transkripsjon. Sender til Ollama for oppsummering ...")
    md = await asyncio.to_thread(summarize_to_markdown, final_path, lang=LANG)
    if md is None:
        await manager.broadcast_status("Feil under oppsummering.")
        return {"status": "error"}
    sid = final_path.parent.name
    await manager.broadcast_status("Referat generert!")
    return {"status": "ok", "md": str(md), "session": sid}


@app.get("/download/{kind}")
def download(kind: str, session: Optional[str] = None):
    if session:
        _require_session(session)
        base = TRANSCRIPTS / session
    else:
        base = TRANSCRIPTS
    if kind not in {"live", "final", "md"}:
        return {"status": "unknown"}
    mapping = {"live": "live.txt", "final": "final.txt", "md": "final.md"}
    target = base / mapping[kind]
    if session:
        latest_path = target if target.exists() else None
    else:
        latest_files = sorted(base.glob(f"*/{mapping[kind]}"), reverse=True)
        latest_path = latest_files[0] if latest_files else None
    if latest_path is None or not latest_path.exists():
        return {"status": "not_found"}
    headers = {"Content-Disposition": f'attachment; filename="{latest_path.name}"'}
    media_types = {"live": "text/plain", "final": "text/plain", "md": "text/markdown"}
    return FileResponse(latest_path, headers=headers, media_type=media_types[kind])


# ---------------------------------------------------------------- ----------
# Visninger og WebSocket
# ---------------------------------------------------------------- ----------

@app.get("/live", response_class=HTMLResponse)
def live(request: Request):
    return templates.TemplateResponse("live.html", {"request": request})


@app.get("/chroma", response_class=HTMLResponse)
def chroma(request: Request):
    return templates.TemplateResponse("chroma.html", {"request": request})


@app.websocket("/ws")
async def ws(ws: WebSocket):
    await manager.connect(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(ws)
    except Exception:
        manager.disconnect(ws)
