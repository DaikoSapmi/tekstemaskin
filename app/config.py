# app/config.py
from dataclasses import dataclass
import os
from dotenv import load_dotenv

load_dotenv()  # Laster .env-filen


@dataclass
class Settings:
    # ASR Innstillinger
    default_lang: str = os.getenv("APP_DEFAULT_LANG", "no")
    asr_model: str = os.getenv("ASR_MODEL", "NbAiLab/nb-whisper-large")
    asr_device: str = os.getenv("ASR_DEVICE", "auto")

    # Audio Innstillinger
    sample_rate: int = int(os.getenv("SAMPLE_RATE", "16000"))
    chunk_seconds: float = float(os.getenv("CHUNK_SECONDS", "4"))
    overlap_seconds: float = float(os.getenv("OVERLAP_SECONDS", "0.5"))

    # Offline transkribering
    offline_chunk_seconds: int = int(os.getenv("OFFLINE_CHUNK_SECONDS", "28"))
    offline_num_beams: int = int(os.getenv("OFFLINE_NUM_BEAMS", "5"))
    # Overlapp mellom offline-biter så setninger ikke kuttes midt over (i sekunder)
    offline_overlap_seconds: float = float(os.getenv("OFFLINE_OVERLAP_SECONDS", "1.0"))

    # --- LLM Oppsummering (lokal Ollama) ---
    ollama_base_url: str | None = os.getenv("OLLAMA_BASE_URL")
    ollama_model: str | None = os.getenv("OLLAMA_MODEL")
    # Maks antall tegn per LLM-kall; lengre transkripsjoner deles i bidder
    summary_max_chars: int = int(os.getenv("SUMMARY_MAX_CHARS", "24000"))


settings = Settings()
