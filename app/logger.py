# app/logger.py
"""Sentral logging-konfigurasjon for Tekstemaskin."""
import logging
import re
import sys
from pathlib import Path
from datetime import datetime


class SensitiveDataFilter(logging.Filter):
    """Filter som fjerner/redigerer sensitiv data fra loggmeldinger."""
    
    # Mønstre for sensitiv data
    PATTERNS = [
        (re.compile(r"sk-[a-zA-Z0-9]{20,}"), "***OPENAI_KEY***"),
        (re.compile(r"[a-f0-9]{32}"), "***AZURE_KEY***"),  # Azure-like keys
        (re.compile(r"api[_-]?key[=:]\s*[a-zA-Z0-9_-]{10,}", re.I), "api_key=***REDACTED***"),
    ]
    
    def filter(self, record: logging.LogRecord) -> bool:
        """Redigerer sensitiv data fra loggmelding."""
        msg = str(record.getMessage())
        
        for pattern, replacement in self.PATTERNS:
            msg = pattern.sub(replacement, msg)
        
        # Oppdater record med redigert melding
        record.msg = msg
        record.args = ()  # Fjern format-args siden vi har formatert strengen
        
        return True


def setup_logging(
    level: str = "INFO",
    log_to_file: bool = True,
    log_dir: Path = None
) -> logging.Logger:
    """
    Setter opp logging for hele applikasjonen.
    
    Args:
        level: Loggnivå (DEBUG, INFO, WARNING, ERROR, CRITICAL)
        log_to_file: Om logg skal skrives til fil
        log_dir: Mappe for loggfiler (default: data/logs)
    
    Returns:
        Root logger for 'tekstemaskin'
    """
    # Konverter string til logging level
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    
    # Opprett logger
    logger = logging.getLogger("tekstemaskin")
    logger.setLevel(numeric_level)
    logger.handlers = []  # Fjern eksisterende handlers
    
    # Format
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    
    # Sensitive data filter
    sensitive_filter = SensitiveDataFilter()
    
    # Console handler (alltid på)
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(numeric_level)
    console_handler.setFormatter(formatter)
    console_handler.addFilter(sensitive_filter)
    logger.addHandler(console_handler)
    
    # File handler (hvis aktivert)
    if log_to_file:
        if log_dir is None:
            log_dir = Path("data/logs")
        log_dir.mkdir(parents=True, exist_ok=True)
        
        timestamp = datetime.now().strftime("%Y-%m-%d")
        log_file = log_dir / f"tekstemaskin_{timestamp}.log"
        
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setLevel(numeric_level)
        file_handler.setFormatter(formatter)
        file_handler.addFilter(sensitive_filter)
        logger.addHandler(file_handler)
    
    return logger

# Hjelpefunksjon for å hente logger
def get_logger(name: str = None) -> logging.Logger:
    """Henter logger for spesifikk modul."""
    if name:
        return logging.getLogger(f"tekstemaskin.{name}")
    return logging.getLogger("tekstemaskin")
