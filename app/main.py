# app/main.py
"""FastAPI applikasjon for Tekstemaskin med logging og validering."""
from __future__ import annotations
import os
import asyncio
import json
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect, Form
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .config import settings, ConfigError
from .transcription_worker import TranscriptionSession
from .utils import session_stamp, session_paths
from .summary_llm import summarize_to_markdown
from .offline_asr import transcribe_many_with_progress
from .logger import setup_logging, get_logger
from .security import run_security_check, redact_sensitive_data

# Sett opp logging ved import
log_level = os.getenv("LOG_LEVEL", "INFO")
logger = setup_logging(level=log_level)

# Kjør sikkerhetssjekk umiddelbart
run_security_check()

app = FastAPI(
    title="Tekstemaskin",
    description="Real-time Speech-to-Text with Norwegian and Sámi Support",
    version="1.1.0"
)
BASE_DIR = Path(__file__).resolve().parent

@app.on_event("startup")
async def startup_event():
    """Validerer konfigurasjon ved oppstart."""
    logger.info("🚀 Tekstemaskin server starter...")
    
    # Valider kritiske innstillinger
    try:
        settings.validate_critical()
        logger.info("✓ Konfigurasjon validert")
    except ConfigError as e:
        logger.error(f"Kritisk konfigurasjonsfeil: {e}")
        raise
    
    # Sjekk at data-mappe eksisterer
    data_dir = Path("data")
    data_dir.mkdir(exist_ok=True)
    (data_dir / "transcripts").mkdir(exist_ok=True)
    (data_dir / "recordings").mkdir(exist_ok=True)
    
    logger.info(f"📁 Base directory: {BASE_DIR}")
    logger.info(f"🌐 Server: http://localhost:8000")
    logger.info(f"🎛️  Control panel: http://localhost:8000/control")

@app.on_event("shutdown")
async def shutdown_event():
    """Rydder opp ved nedstenging."""
    logger.info("👋 Tekstemaskin server stenger ned...")
    global SESSION
    if SESSION is not None:
        try:
            SESSION.stop()
            logger.info("Transkripsjonsøkt stoppet")
        except Exception as e:
            logger.warning(f"Feil ved stopping av økt: {e}")

app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")

SESSION: Optional[TranscriptionSession] = None
LANG = settings.default_lang


class WSManager:
    """Håndterer WebSocket-tilkoblinger."""
    
    def __init__(self):
        self.active: set[WebSocket] = set()
        self.logger = get_logger("websocket")
    
    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.active.add(ws)
        self.logger.info(f"WebSocket tilkoblet. Aktive: {len(self.active)}")
    
    def disconnect(self, ws: WebSocket):
        self.active.discard(ws)
        self.logger.info(f"WebSocket frakoblet. Aktive: {len(self.active)}")
    
    async def broadcast_text(self, text: str):
        """Sender tekst til alle tilkoblede klienter."""
        stale: list[WebSocket] = []
        for ws in list(self.active):
            try:
                await ws.send_text(text)
            except Exception as e:
                self.logger.debug(f"Kunne ikke sende til WebSocket: {e}")
                stale.append(ws)
        
        for ws in stale:
            self.disconnect(ws)

manager = WSManager()


@app.get("/health")
def health():
    """Health check endpoint."""
    health_status = {
        "status": "healthy",
        "service": "tekstemaskin",
        "version": "1.1.0",
        "session_active": SESSION is not None,
        "language": LANG,
        "endpoints": {
            "control": "/control",
            "live": "/live",
            "chroma": "/chroma"
        }
    }
    return health_status

@app.get("/")
def root():
    return RedirectResponse(url="/control")


@app.get("/control", response_class=HTMLResponse)
def control(request: Request):
    return templates.TemplateResponse("control.html", {"request": request, "lang": LANG})


@app.post("/set_language")
def set_language(lang: str = Form(...)):
    global LANG
    valid_langs = ["no", "nb", "nn", "en", "sme"]
    if lang not in valid_langs:
        logger.warning(f"Ugyldig språk forsøkt: {lang}")
        return {"status": "error", "message": f"Språk '{lang}' støttes ikke"}
    
    LANG = lang
    logger.info(f"Språk endret til: {lang}")
    return RedirectResponse(url="/control", status_code=303)


@app.post("/start")
async def start(device: Optional[int] = Form(None)):
    global SESSION
    
    if SESSION is not None:
        logger.warning("Forsøk på å starte, men session kjører allerede")
        return {"status": "already_running"}
    
    sid = session_stamp()
    logger.info(f"Starter ny transkripsjonsøkt: {sid}")
    
    try:
        SESSION = TranscriptionSession(lang=LANG, session_id=sid)
        SESSION.start(device=device)
        logger.info(f"✓ Økt {sid} startet")
    except Exception as e:
        logger.error(f"Kunne ikke starte økt: {e}")
        SESSION = None
        return {"status": "error", "message": str(e)}
    
    async def broadcaster_async():
        """Sender transkripsjoner til WebSocket-klienter."""
        while SESSION is not None:
            try:
                results = SESSION.poll()
                if results:
                    payload = {
                        "type": "segments", 
                        "items": [{"id": r.segment_id, "text": r.text} for r in results]
                    }
                    await manager.broadcast_text(json.dumps(payload))
            except Exception as e:
                logger.error(f"Feil i broadcaster: {e}")
            
            await asyncio.sleep(0.1)
    
    asyncio.create_task(broadcaster_async())
    return {"status": "started", "session": sid}


@app.post("/stop")
def stop():
    global SESSION
    
    if SESSION is None:
        return {"status": "not_running"}
    
    try:
        SESSION.stop()
        sid = SESSION.session_id
        SESSION = None
        logger.info(f"✓ Økt {sid} stoppet")
        return {"status": "stopped", "session": sid}
    except Exception as e:
        logger.error(f"Feil ved stopping av økt: {e}")
        return {"status": "error", "message": str(e)}


@app.post("/after")
async def after():
    """Kjør offline-transkribering av opptak."""
    if SESSION is not None:
        return {"status": "busy", "message": "Stopp live-teksting først."}
    
    base = Path("data/transcripts")
    all_sessions = sorted(
        [p for p in base.iterdir() if p.is_dir()], 
        key=os.path.getmtime, 
        reverse=True
    )
    
    if not all_sessions:
        return {"status": "no_session", "message": "Ingen tidligere økter funnet."}
    
    latest_sid = all_sessions[0].name
    logger.info(f"Prosesserer økt: {latest_sid}")
    
    rec_dir, txt_dir = session_paths(latest_sid)
    
    # Finn lydfiler
    audio_files = []
    if (rec_dir / "session.wav").exists():
        audio_files = [rec_dir / "session.wav"]
    else:
        audio_files = sorted(rec_dir.glob("part_*.wav"))
    
    if not audio_files:
        logger.warning("Ingen lydfiler funnet, kopierer live.txt")
        live_path = txt_dir / "live.txt"
        final_text = live_path.read_text(encoding="utf-8") if live_path.exists() else ""
        final_path = txt_dir / "final.txt"
        final_path.write_text(final_text, encoding="utf-8")
        return {"status": "ok", "final": str(final_path), "source": "live_fallback"}
    
    logger.info(f"Transkriberer {len(audio_files)} lydfiler...")
    await manager.broadcast_text(json.dumps({
        "type": "status", 
        "text": f"Transkriberer {len(audio_files)} filer..."
    }))
    
    try:
        texts = await transcribe_many_with_progress(
            [str(p) for p in audio_files], 
            lang=LANG, 
            ws_manager=manager
        )
        final_path = txt_dir / "final.txt"
        final_path.write_text("\n".join(texts).strip(), encoding="utf-8")
        
        await manager.broadcast_text(json.dumps({
            "type": "status", 
            "text": "Ferdig! Resultatet er klart."
        }))
        logger.info(f"✓ Offline-transkribering ferdig: {final_path}")
        return {"status": "ok", "final": str(final_path)}
        
    except Exception as e:
        logger.error(f"Feil under offline-transkribering: {e}")
        return {"status": "error", "message": str(e)}


@app.post("/summarize")
async def summarize():
    """Genererer sammendrag via LLM."""
    if SESSION is not None:
        return {"status": "busy"}
    
    latest = sorted((Path("data/transcripts").glob("*/final.txt")), reverse=True)
    if not latest:
        return {"status": "no_transcript"}
    
    final_path = latest[0]
    logger.info(f"Genererer sammendrag for: {final_path}")
    
    await manager.broadcast_text(json.dumps({
        "type": "status", 
        "text": "Sender til LLM for oppsummering..."
    }))
    
    try:
        md = await asyncio.to_thread(summarize_to_markdown, final_path, lang=LANG)
        if md is None:
            await manager.broadcast_text(json.dumps({
                "type": "status", 
                "text": "Feil under oppsummering."
            }))
            return {"status": "error"}
        
        await manager.broadcast_text(json.dumps({
            "type": "status", 
            "text": "Referat generert!"
        }))
        logger.info(f"✓ Sammendrag generert: {md}")
        return {"status": "ok", "md": str(md)}
        
    except Exception as e:
        logger.error(f"Feil under sammendrag: {e}")
        return {"status": "error", "message": str(e)}


@app.get("/download/{kind}")
def download(kind: str):
    """Nedlasting av transkripsjoner."""
    base = Path("data/transcripts")
    if kind not in {"live", "final", "md"}:
        return {"status": "unknown"}
    
    mapping = {"live": "live.txt", "final": "final.txt", "md": "final.md"}
    media_types = {"live": "text/plain", "final": "text/plain", "md": "text/markdown"}
    
    latest_files = sorted((base.glob(f"*/{mapping[kind]}")), reverse=True)
    if not latest_files:
        return {"status": "not_found"}
    
    latest_path = latest_files[0]
    filename = latest_path.name
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    
    logger.info(f"Nedlasting: {latest_path}")
    return FileResponse(latest_path, headers=headers, media_type=media_types.get(kind))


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
            # Vent på meldinger fra klient (kan brukes til kommandoer senere)
            await ws.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(ws)
    except Exception as e:
        logger.debug(f"WebSocket feil: {e}")
        manager.disconnect(ws)
