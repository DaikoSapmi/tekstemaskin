# app/config.py
"""Konfigurasjonshåndtering for Tekstemaskin med validering."""
from dataclasses import dataclass, field
import os
from typing import Optional
from dotenv import load_dotenv
from pathlib import Path

from .logger import get_logger

logger = get_logger("config")

class ConfigError(Exception):
    """Exception for konfigurasjonsfeil."""
    pass

@dataclass
class Settings:
    """Applikasjonsinnstillinger med validering."""
    
    # ASR Innstillinger
    default_lang: str = field(default="no")
    asr_model: str = field(default="NbAiLab/nb-whisper-large")
    asr_device: str = field(default="auto")

    # Audio Innstillinger
    sample_rate: int = field(default=16000)
    chunk_seconds: float = field(default=4.0)
    overlap_seconds: float = field(default=0.5)

    # LLM Innstillinger
    ollama_base_url: Optional[str] = field(default=None)
    ollama_model: Optional[str] = field(default=None)
    openai_api_key: Optional[str] = field(default=None)
    openai_base_url: Optional[str] = field(default=None)
    openai_model: str = field(default="gpt-4o-mini")
    azure_endpoint: Optional[str] = field(default=None)
    azure_api_key: Optional[str] = field(default=None)
    azure_deployment: Optional[str] = field(default=None)

    @classmethod
    def from_env(cls) -> "Settings":
        """Laster innstillinger fra miljøvariabler med validering."""
        load_dotenv()
        
        settings = cls()
        errors = []
        
        # Hent verdier fra miljø
        settings.default_lang = os.getenv("APP_DEFAULT_LANG", "no")
        settings.asr_model = os.getenv("ASR_MODEL", "NbAiLab/nb-whisper-large")
        settings.asr_device = os.getenv("ASR_DEVICE", "auto")
        
        # Valider numeriske verdier
        try:
            sample_rate = int(os.getenv("SAMPLE_RATE", "16000"))
            if sample_rate not in [8000, 16000, 22050, 44100, 48000]:
                errors.append(f"SAMPLE_RATE={sample_rate} er uvanlig. Standard er 16000.")
            settings.sample_rate = sample_rate
        except ValueError:
            errors.append("SAMPLE_RATE må være et heltall")
            settings.sample_rate = 16000
        
        try:
            chunk_seconds = float(os.getenv("CHUNK_SECONDS", "4"))
            if not 1 <= chunk_seconds <= 30:
                errors.append(f"CHUNK_SECONDS={chunk_seconds} bør være mellom 1 og 30")
            settings.chunk_seconds = chunk_seconds
        except ValueError:
            errors.append("CHUNK_SECONDS må være et tall")
            settings.chunk_seconds = 4.0
        
        try:
            overlap_seconds = float(os.getenv("OVERLAP_SECONDS", "0.5"))
            if overlap_seconds < 0 or overlap_seconds >= chunk_seconds:
                errors.append(f"OVERLAP_SECONDS={overlap_seconds} må være positivt og mindre enn CHUNK_SECONDS")
            settings.overlap_seconds = overlap_seconds
        except ValueError:
            errors.append("OVERLAP_SECONDS må være et tall")
            settings.overlap_seconds = 0.5
        
        # LLM innstillinger
        settings.ollama_base_url = os.getenv("OLLAMA_BASE_URL")
        settings.ollama_model = os.getenv("OLLAMA_MODEL")
        settings.openai_api_key = os.getenv("OPENAI_API_KEY")
        settings.openai_base_url = os.getenv("OPENAI_BASE_URL")
        settings.openai_model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        settings.azure_endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
        settings.azure_api_key = os.getenv("AZURE_OPENAI_API_KEY")
        settings.azure_deployment = os.getenv("AZURE_OPENAI_DEPLOYMENT")
        
        # Valider språk
        valid_langs = ["no", "nb", "nn", "en", "sme"]  # norsk, nynorsk, engelsk, nordsamisk
        if settings.default_lang not in valid_langs:
            errors.append(f"APP_DEFAULT_LANG='{settings.default_lang}' støttes ikke. Bruk: {valid_langs}")
        
        # Logg eventuelle feil
        if errors:
            for error in errors:
                logger.warning(f"Konfigurasjonsadvarsel: {error}")
        
        # Logg oppsummering
        logger.info(f"✓ Konfigurasjon lastet")
        logger.info(f"  - ASR-modell: {settings.asr_model}")
        logger.info(f"  - Språk: {settings.default_lang}")
        logger.info(f"  - Sample rate: {settings.sample_rate} Hz")
        logger.info(f"  - Chunk: {settings.chunk_seconds}s med {settings.overlap_seconds}s overlapp")
        
        return settings
    
    def validate_critical(self) -> None:
        """Validerer at kritiske innstillinger er korrekte. Kaster exception hvis ikke."""
        errors = []
        
        if self.chunk_seconds <= self.overlap_seconds:
            errors.append(f"CHUNK_SECONDS ({self.chunk_seconds}) må være større enn OVERLAP_SECONDS ({self.overlap_seconds})")
        
        if self.sample_rate < 8000:
            errors.append(f"SAMPLE_RATE ({self.sample_rate}) er for lav. Minimum 8000 Hz.")
        
        if errors:
            raise ConfigError("Kritiske konfigurasjonsfeil: " + "; ".join(errors))

# Global settings-instans
settings = Settings.from_env()
