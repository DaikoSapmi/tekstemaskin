# transcription_worker.py
"""Håndtering av transkripsjonsøkter med logging."""
from __future__ import annotations
import json
from pathlib import Path
from typing import Optional, List

from .stt_engine import SpeechToTextEngine, LiveResult
from .utils import session_paths
from .offline_asr import transcribe_many
from .logger import get_logger

logger = get_logger("transcription_worker")


class TranscriptionSession:
    """Håndterer én transkripsjonsøkt."""
    
    def __init__(self, lang: str, session_id: str):
        self.lang = lang
        self.session_id = session_id
        self.rec_dir, self.txt_dir = session_paths(session_id)
        self.engine: Optional[SpeechToTextEngine] = None
        self.live_buffer: list[dict] = []
        logger.info(f"TranscriptionSession opprettet: {session_id} (språk: {lang})")

    def start(self, device: Optional[int] = None):
        """Starter transkripsjonsmotoren."""
        try:
            self.engine = SpeechToTextEngine(self.lang, self.session_id)
            self.engine.start(device=device)
            logger.info(f"✓ Transkripsjonsøkt startet: {self.session_id}")
        except Exception as e:
            logger.error(f"Kunne ikke starte transkripsjonsøkt: {e}")
            raise

    def stop(self):
        """Stopper transkripsjonsmotoren og lagrer resultater."""
        if self.engine:
            try:
                self.engine.stop()
                self._persist_live()
                logger.info(f"✓ Transkripsjonsøkt stoppet: {self.session_id}")
            except Exception as e:
                logger.error(f"Feil ved stopping av økt: {e}")
                raise

    def poll(self) -> list[LiveResult]:
        """Henter nye transkripsjonsresultater."""
        results: list[LiveResult] = []
        if not self.engine:
            return results
        
        while not self.engine.out_q.empty():
            try:
                r = self.engine.out_q.get()
                self.live_buffer.append({"id": r.segment_id, "text": r.text})
                results.append(r)
            except Exception as e:
                logger.warning(f"Feil ved henting fra kø: {e}")
        
        return results

    def _persist_live(self):
        """Lagrer live-tekst til fil."""
        try:
            out_json = Path(self.txt_dir) / "live_segments.json"
            out_txt = Path(self.txt_dir) / "live.txt"
            
            out_json.write_text(
                json.dumps(self.live_buffer, ensure_ascii=False, indent=2), 
                encoding="utf-8"
            )
            
            # Live-tekst skjøtes sammen uten linjeskift
            out_txt.write_text(
                " ".join(s.get("text", "").strip() for s in self.live_buffer), 
                encoding="utf-8"
            )
            
            logger.debug(f"Live-tekst lagret ({len(self.live_buffer)} segmenter)")
            
        except Exception as e:
            logger.error(f"Kunne ikke lagre live-tekst: {e}")

    def after_the_fact(self) -> Path:
        """
        Transkriberer opptak med offline-ASR for høyere nøyaktighet.
        """
        final_path = Path(self.txt_dir) / "final.txt"
        
        # Finn storfil(er)
        audio_files: List[Path] = []
        session_wav = self.rec_dir / "session.wav"
        
        if session_wav.exists():
            audio_files = [session_wav]
            logger.info(f"Fant session.wav: {session_wav}")
        else:
            audio_files = sorted(self.rec_dir.glob("part_*.wav"))
            logger.info(f"Fant {len(audio_files)} part-filer")

        if not audio_files:
            logger.warning("Ingen lydfil funnet, kopierer live.txt som fallback")
            live_path = Path(self.txt_dir) / "live.txt"
            final_text = live_path.read_text(encoding="utf-8") if live_path.exists() else ""
            final_path.write_text(final_text, encoding="utf-8")
            return final_path

        # Kjør grundig transkribering
        try:
            logger.info(f"Starter offline-transkribering av {len(audio_files)} filer...")
            texts = transcribe_many([str(p) for p in audio_files], lang=self.lang)
            final_path.write_text("\n".join(texts).strip(), encoding="utf-8")
            logger.info(f"✓ Offline-transkribering ferdig: {final_path}")
            return final_path
            
        except Exception as e:
            logger.error(f"Offline-transkribering feilet: {e}")
            raise
