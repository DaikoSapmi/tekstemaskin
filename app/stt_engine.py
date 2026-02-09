# app/stt_engine.py
"""Tale-til-tekst motor med robust feilhåndtering og logging."""
from __future__ import annotations

import os
import math
import queue
import threading
import time
from dataclasses import dataclass
from typing import Optional

import numpy as np
import sounddevice as sd
import torch
from transformers import WhisperProcessor, WhisperForConditionalGeneration
from scipy.io.wavfile import write as wav_write

from .config import settings
from .utils import session_paths
from .logger import get_logger

logger = get_logger("stt_engine")

# Konfig
SAVE_SEGMENTS = os.getenv("SAVE_SEGMENTS", "0").strip().lower() in {"1", "true", "yes"}
try:
    BIGFILE_ROTATE_MIN = int(os.getenv("BIGFILE_ROTATE_MIN", "0").strip() or "0")
except ValueError:
    logger.warning("BIGFILE_ROTATE_MIN er ugyldig, bruker 0")
    BIGFILE_ROTATE_MIN = 0

@dataclass
class LiveResult:
    text: str
    is_final: bool
    segment_id: int

def pick_device():
    """Velger beste tilgjengelige enhet (cuda, mps, cpu)."""
    if settings.asr_device and settings.asr_device.lower() != "auto":
        d = settings.asr_device.lower()
        if d == "cuda" and torch.cuda.is_available():
            return "cuda:0"
        return d
    try:
        if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            logger.info("Bruker Apple Silicon (MPS) akselerasjon")
            return "mps"
    except Exception:
        pass
    if torch.cuda.is_available():
        logger.info(f"Bruker CUDA: {torch.cuda.get_device_name(0)}")
        return "cuda:0"
    logger.info("Bruker CPU (tregere)")
    return "cpu"

class BigFileWriter:
    """Skriver lyd til fil med valgfri rotasjon."""
    
    def __init__(self, out_dir, sample_rate: int, rotate_minutes: int = 0):
        from wave import open as wave_open
        self.wave_open = wave_open
        self.out_dir = out_dir
        self.sr = sample_rate
        self.rotate_frames = int(sample_rate * 60 * rotate_minutes) if rotate_minutes > 0 else None
        self.q: "queue.Queue[np.ndarray]" = queue.Queue(maxsize=256)
        self._stop = threading.Event()
        self.fh = None
        self.idx = 0
        self.frames_written = 0
        self.thr: Optional[threading.Thread] = None
        self.logger = get_logger("bigfile_writer")

    def _open_new(self):
        if self.fh:
            try:
                self.fh.close()
            except Exception as e:
                self.logger.warning(f"Kunne ikke lukke fil: {e}")
        
        name = "session.wav" if self.rotate_frames is None else f"part_{self.idx:02d}.wav"
        path = (self.out_dir / name).as_posix()
        self.logger.debug(f"Åpner ny lydfil: {path}")
        
        self.fh = self.wave_open(path, "wb")
        self.fh.setnchannels(1)
        self.fh.setsampwidth(2)
        self.fh.setframerate(self.sr)
        self.frames_written = 0

    def start(self):
        self._open_new()
        self.thr = threading.Thread(target=self._worker, daemon=True, name="BigFileWriter")
        self.thr.start()
        self.logger.info("BigFileWriter startet")

    def stop(self):
        self.logger.info("Stopper BigFileWriter...")
        self._stop.set()
        
        # Tøm kø
        try:
            while True:
                f32 = self.q.get_nowait()
                pcm16 = np.clip(f32 * 32767.0, -32768, 32767).astype(np.int16)
                if self.fh:
                    self.fh.writeframes(pcm16.tobytes())
                    self.frames_written += len(pcm16)
        except queue.Empty:
            pass
        
        if self.thr and self.thr.is_alive():
            self.thr.join(timeout=2)
        
        if self.fh:
            try:
                self.fh.close()
            finally:
                self.fh = None
        
        self.logger.info("BigFileWriter stoppet")

    def enqueue_float(self, f32: np.ndarray):
        try:
            self.q.put_nowait(f32.copy())
        except queue.Full:
            self.logger.warning("Lydbuffer full, dropper segment")

    def _worker(self):
        dropped = 0
        while not self._stop.is_set():
            try:
                f32 = self.q.get(timeout=0.2)
            except queue.Empty:
                continue
            
            pcm16 = np.clip(f32 * 32767.0, -32768, 32767).astype(np.int16)
            if self.fh:
                self.fh.writeframes(pcm16.tobytes())
                self.frames_written += len(pcm16)
                
                if self.rotate_frames is not None and self.frames_written >= self.rotate_frames:
                    self.idx += 1
                    self.logger.info(f"Roterer lydfil til part_{self.idx:02d}.wav")
                    self._open_new()

class SpeechToTextEngine:
    """Hovedmotor for tale-til-tekst med Whisper."""
    
    def __init__(self, lang_code: str, session_id: str):
        self.lang_code = "no" if lang_code == "nb" else lang_code
        self.session_id = session_id
        self.rec_dir, self.txt_dir = session_paths(session_id)
        self.sample_rate = settings.sample_rate
        self.chunk_seconds = settings.chunk_seconds
        self.overlap_seconds = settings.overlap_seconds
        self.stream: Optional[sd.InputStream] = None
        self.seg_q: "queue.Queue[np.ndarray]" = queue.Queue()
        self.out_q: "queue.Queue[LiveResult]" = queue.Queue()
        self._stop = threading.Event()
        self._worker_thr: Optional[threading.Thread] = None
        self.big_writer = BigFileWriter(self.rec_dir, self.sample_rate, BIGFILE_ROTATE_MIN)
        self.logger = get_logger("stt_engine")
        
        # Last Whisper-modell
        device = pick_device()
        self.device = device
        self.logger.info(f"Laster modell '{settings.asr_model}' til enhet '{device}'...")
        
        try:
            self.processor = WhisperProcessor.from_pretrained(settings.asr_model)
            self.model = WhisperForConditionalGeneration.from_pretrained(settings.asr_model).to(device)
            self.model.config.forced_decoder_ids = None
            self.logger.info("✓ Modell lastet vellykket")
        except Exception as e:
            self.logger.error(f"Kunne ikke laste Whisper-modell: {e}")
            raise
        
        self._last_level_log = time.time()
        self._segment_errors = 0
        self._max_segment_errors = 10  # Tillat maks 10 på rad før vi gir opp

    def _audio_callback(self, indata, frames, time_info, status):
        if status:
            self.logger.debug(f"Lydstatus: {status}")
        
        mono = indata.mean(axis=1) if indata.ndim > 1 else indata
        self.big_writer.enqueue_float(mono)
        
        try:
            self.seg_q.put_nowait(mono.copy())
        except queue.Full:
            pass
        
        # Logg lydnivå hvert 2. sekund
        now = time.time()
        if now - self._last_level_log > 2.0:
            rms = float(np.sqrt(np.mean(np.square(mono))) + 1e-12)
            dbfs = 20.0 * math.log10(rms) if rms > 0 else -120.0
            self.logger.debug(f"Lydnivå: {dbfs:.1f} dBFS")
            self._last_level_log = now

    def start(self, device: Optional[int] = None):
        """Starter lydinntak og prosessering."""
        self.logger.info(f"Starter STT-motor (enhet: {device or 'default'})")
        
        blocksize = int(self.sample_rate * 0.5)
        try:
            self.stream = sd.InputStream(
                samplerate=self.sample_rate, 
                channels=1, 
                dtype="float32",
                callback=self._audio_callback, 
                blocksize=blocksize, 
                device=device
            )
            self.stream.start()
        except Exception as e:
            self.logger.error(f"Kunne ikke starte lydstrøm: {e}")
            raise
        
        self.big_writer.start()
        self._worker_thr = threading.Thread(target=self._worker, daemon=True, name="STTWorker")
        self._worker_thr.start()
        self.logger.info("✓ STT-motor startet")

    def stop(self):
        """Stopper lydinntak og prosessering."""
        self.logger.info("Stopper STT-motor...")
        self._stop.set()
        
        if self.stream:
            try:
                self.stream.stop()
                self.stream.close()
                self.logger.debug("Lydstrøm stoppet")
            except Exception as e:
                self.logger.warning(f"Feil ved stopping av lydstrøm: {e}")
        
        if self._worker_thr and self._worker_thr.is_alive():
            self._worker_thr.join(timeout=2)
        
        self.big_writer.stop()
        self.logger.info("✓ STT-motor stoppet")
        
        # Logg statistikk
        if self._segment_errors > 0:
            self.logger.warning(f"Totalt {self._segment_errors} segmentfeil under økten")

    def _worker(self):
        """Hovedarbeider som prosesserer lydchunks."""
        chunk_len = int(self.sample_rate * self.chunk_seconds)
        overlap_len = int(self.sample_rate * self.overlap_seconds)
        
        if overlap_len >= chunk_len:
            overlap_len = max(0, chunk_len // 4)
            self.logger.warning(f"Overlap for stor, justert til {overlap_len}")

        buf = np.zeros(0, dtype=np.float32)
        segment_id = 0

        while not self._stop.is_set():
            try:
                inblock = self.seg_q.get(timeout=0.2)
            except queue.Empty:
                continue

            buf = np.concatenate([buf, inblock])

            while len(buf) >= chunk_len:
                segment = buf[:chunk_len]
                buf = buf[chunk_len - overlap_len:]

                if SAVE_SEGMENTS:
                    try:
                        wav_path = self.rec_dir / f"seg_{segment_id:06d}.wav"
                        pcm16 = np.clip(segment * 32767.0, -32768, 32767).astype(np.int16)
                        wav_write(wav_path.as_posix(), self.sample_rate, pcm16)
                    except Exception as e:
                        self.logger.warning(f"Kunne ikke lagre segment: {e}")

                # Transkriber segment
                text = self._transcribe_segment(segment, segment_id)
                
                if text:
                    self.out_q.put(LiveResult(text=text, is_final=True, segment_id=segment_id))
                    self._segment_errors = 0  # Reset feilteller
                else:
                    self._segment_errors += 1
                    if self._segment_errors >= self._max_segment_errors:
                        self.logger.error(f"For mange segmentfeil på rad ({self._segment_errors}), stopper")
                        self._stop.set()
                        break
                
                segment_id += 1
    
    def _transcribe_segment(self, segment: np.ndarray, segment_id: int) -> str:
        """Transkriberer ett lydsegment. Returnerer tom streng hvis feil."""
        try:
            input_features = self.processor(
                segment, 
                sampling_rate=self.sample_rate, 
                return_tensors="pt"
            ).input_features.to(self.device)
            
            with torch.no_grad():  # Ikke lagre gradients (sparer minne)
                predicted_ids = self.model.generate(
                    input_features, 
                    language=self.lang_code, 
                    task="transcribe"
                )
            
            text = self.processor.batch_decode(
                predicted_ids, 
                skip_special_tokens=True
            )[0].strip()
            
            return text
            
        except torch.cuda.OutOfMemoryError:
            self.logger.error(f"GPU minne fullt på segment {segment_id}")
            return ""
        except Exception as e:
            self.logger.warning(f"Transkribering feilet for segment {segment_id}: {e}")
            return ""
