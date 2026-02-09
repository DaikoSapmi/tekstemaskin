# app/security.py
"""Sikkerhetssjekker for API-nøkler og sensitiv data."""
from __future__ import annotations
import os
import re
from pathlib import Path
from typing import Optional, List, Set

from .logger import get_logger

logger = get_logger("security")

# Mønstre for å gjenkjenne API-nøkler (for validering og redigering)
SENSITIVE_PATTERNS = {
    "openai": re.compile(r"sk-[a-zA-Z0-9]{20,}"),
    "azure": re.compile(r"[a-f0-9]{32}"),  # Azure keys er ofte 32 hex chars
    "generic_key": re.compile(r"(?:api[_-]?key|key|token)[\s]*[=:]+[\s]*([a-zA-Z0-9_-]{16,})", re.IGNORECASE),
}

REDACTED = "***REDACTED***"


class SecurityError(Exception):
    """Kastes ved kritiske sikkerhetsfeil."""
    pass


def check_env_file_security(env_path: Path = Path(".env")) -> List[str]:
    """
    Sjekker at .env-filen er sikker.
    
    Returns:
        Liste med advarsler (tom hvis alt er OK)
    """
    warnings = []
    
    if not env_path.exists():
        warnings.append(f".env-filen finnes ikke ({env_path})")
        return warnings
    
    # Sjekk filrettigheter (Unix/Linux/macOS)
    try:
        import stat
        file_stat = env_path.stat()
        mode = file_stat.st_mode
        
        # Sjekk om filen er lesbar av andre enn eier
        if mode & stat.S_IRGRP or mode & stat.S_IROTH:
            warnings.append(
                f".env-filen er lesbar av andre (chmod {oct(mode)[-3:]}). "
                "Kjør: chmod 600 .env"
            )
        
        # Sjekk om filen er skrivbar av gruppe/andre
        if mode & stat.S_IWGRP or mode & stat.S_IWOTH:
            warnings.append(
                f".env-filen er skrivbar av andre. Kjør: chmod 600 .env"
            )
            
    except Exception as e:
        logger.debug(f"Kunne ikke sjekke filrettigheter: {e}")
    
    # Sjekk at filen ikke er i git
    git_dir = env_path.parent / ".git"
    if git_dir.exists():
        gitignore = env_path.parent / ".gitignore"
        if gitignore.exists():
            gitignore_content = gitignore.read_text()
            if ".env" not in gitignore_content and "env" not in gitignore_content:
                warnings.append(".env er IKKE i .gitignore! Risiko for å lekke nøkler.")
        else:
            warnings.append("Ingen .gitignore funnet. .env kan ved et uhell committes.")
    
    return warnings


def validate_api_keys() -> List[str]:
    """
    Validerer at API-nøkler ser gyldige ut.
    
    Returns:
        Liste med advarsler
    """
    warnings = []
    
    # Sjekk OpenAI API key
    openai_key = os.getenv("OPENAI_API_KEY")
    if openai_key:
        if not openai_key.startswith("sk-"):
            warnings.append("OPENAI_API_KEY ser ikke ut som en gyldig OpenAI-nøkkel (mangler 'sk-' prefix)")
        if len(openai_key) < 20:
            warnings.append("OPENAI_API_KEY er mistenkelig kort")
        if "placeholder" in openai_key.lower() or "your_key" in openai_key.lower():
            warnings.append("OPENAI_API_KEY ser ut til å være en placeholder")
    
    # Sjekk Azure keys
    azure_key = os.getenv("AZURE_OPENAI_API_KEY")
    if azure_key:
        if len(azure_key) < 16:
            warnings.append("AZURE_OPENAI_API_KEY er mistenkelig kort")
    
    return warnings


def check_for_hardcoded_secrets(code_dir: Path = Path("app")) -> List[str]:
    """
    Skanner koden etter hardkodede hemmeligheter.
    
    Returns:
        Liste med funn
    """
    findings = []
    
    suspicious_patterns = [
        (r"api_key\s*=\s*['\"][^'\"]{10,}['\"]", "Mulig hardkodet API-nøkkel"),
        (r"apikey\s*=\s*['\"][^'\"]{10,}['\"]", "Mulig hardkodet API-nøkkel"),
        (r"token\s*=\s*['\"][^'\"]{10,}['\"]", "Mulig hardkodet token"),
        (r"password\s*=\s*['\"][^'\"]+['\"]", "Mulig hardkodet passord"),
        (r"sk-[a-zA-Z0-9]{20,}", "Hardkodet OpenAI API-nøkkel"),
    ]
    
    for py_file in code_dir.glob("*.py"):
        try:
            content = py_file.read_text()
            for pattern, description in suspicious_patterns:
                matches = re.finditer(pattern, content, re.IGNORECASE)
                for match in matches:
                    # Sjekk at det ikke er en miljøvariabel-henting
                    line = content[max(0, match.start()-20):match.end()]
                    if "os.getenv" not in line and "os.environ" not in line and "environ.get" not in line:
                        findings.append(f"{py_file.name}: Mulig {description}")
                        break  # Kun én advarsel per fil per pattern
        except Exception as e:
            logger.debug(f"Kunne ikke lese {py_file}: {e}")
    
    return findings


def redact_sensitive_data(text: str) -> str:
    """
    Fjerner/redigerer sensitiv data fra tekst (for logging).
    
    Args:
        text: Tekst som kan inneholde sensitiv data
        
    Returns:
        Tekst med sensitive data redigert
    """
    if not text:
        return text
    
    result = text
    
    # Rediger OpenAI keys
    result = SENSITIVE_PATTERNS["openai"].sub(REDACTED, result)
    
    # Rediger generiske key=value patterns
    result = SENSITIVE_PATTERNS["generic_key"].sub(r"\1=" + REDACTED, result)
    
    return result


def run_security_check() -> bool:
    """
    Kjører alle sikkerhetssjekker ved startup.
    
    Returns:
        True hvis ingen kritiske feil, False ellers
    """
    logger.info("🔒 Kjører sikkerhetssjekker...")
    
    all_ok = True
    
    # Sjekk .env-fil
    env_warnings = check_env_file_security()
    if env_warnings:
        for warning in env_warnings:
            logger.warning(f"Sikkerhet: {warning}")
        all_ok = False
    else:
        logger.info("✓ .env-fil ser sikker ut")
    
    # Valider API-nøkler
    key_warnings = validate_api_keys()
    if key_warnings:
        for warning in key_warnings:
            logger.warning(f"API-nøkkel: {warning}")
    
    # Sjekk for hardkodede hemmeligheter
    secrets = check_for_hardcoded_secrets()
    if secrets:
        for finding in secrets:
            logger.error(f"KRITISK: {finding}")
        all_ok = False
    else:
        logger.info("✓ Ingen hardkodede hemmeligheter funnet")
    
    if all_ok:
        logger.info("✓ Alle sikkerhetssjekker bestått")
    else:
        logger.warning("⚠️  Noen sikkerhetssjekker feilet. Se over advarslene over.")
    
    return all_ok


def secure_file_permissions(file_path: Path) -> bool:
    """
    Setter sikre filrettigheter på sensitiv fil (Unix/macOS).
    
    Args:
        file_path: Sti til fil
        
    Returns:
        True hvis vellykket
    """
    try:
        import stat
        # 0o600 = rw------- (kun eier kan lese/skrive)
        os.chmod(file_path, stat.S_IRUSR | stat.S_IWUSR)
        logger.info(f"Satt sikre rettigheter på {file_path}")
        return True
    except Exception as e:
        logger.warning(f"Kunne ikke sette rettigheter på {file_path}: {e}")
        return False
