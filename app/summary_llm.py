# app/summary_llm.py
from __future__ import annotations
import logging
from pathlib import Path
from typing import Optional
from datetime import datetime

from .config import settings

logger = logging.getLogger("tekstemaskin.summary")

try:
    from openai import OpenAI
except ImportError:
    OpenAI = None


def split_text_for_summary(text: str, max_chars: int) -> list[str]:
    """
    Deler tekst i bidder under max_chars, prioritert ved avsnittsgrenser.
    Returnerer en liste av tekstdeler (ren funktion, ingen eksterne avhengigheter).
    """
    text = text.strip()
    if not text:
        return []
    if len(text) <= max_chars:
        return [text]

    parts: list[str] = []
    remaining = text
    while len(remaining) > max_chars:
        # Finn siste avsnitts-/linjegrense innenfor vinduet
        window = remaining[:max_chars]
        cut = max(window.rfind("\n\n"), window.rfind("\n"))
        if cut < max_chars // 2:
            # Ingen god grense: fall tilbake til siste mellomrom
            cut = window.rfind(" ")
        if cut <= 0:
            cut = max_chars
        parts.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    if remaining:
        parts.append(remaining)
    return parts


def summarize_to_markdown(transcript_path: Path, lang: str = "no") -> Optional[Path]:
    """
    Sender transkripsjon til lokal LLM via Ollama og returnerer en Markdown-fil.
    Lange transkripsjoner deles i bidder (map-and-reduce) før oppsummering.
    """
    if not transcript_path.exists():
        logger.error("Transkripsjonsfilen '%s' finnes ikke.", transcript_path)
        return None
    text = transcript_path.read_text(encoding="utf-8")
    if not text.strip():
        logger.info("Transkripsjonsfilen er tom, ingenting å oppsummere.")
        return None

    if OpenAI is None or not settings.ollama_base_url or not settings.ollama_model:
        logger.info("Ingen Ollama konfigurert. Lager enkel Markdown-rapport.")
        md_content = (
            "# Møtereferat\n\n"
            "> LLM ikke konfigurert – genererer enkel oppsummering basert på råtekst.\n"
            "> Installer Ollama og last ned en modell (se README) for ekte oppsummering.\n\n---\n\n"
            f"{text}\n"
        )
        out_path = transcript_path.with_suffix(".md")
        out_path.write_text(md_content, encoding="utf-8")
        return out_path

    logger.info("Bruker lokal LLM via Ollama: %s", settings.ollama_model)
    client = OpenAI(base_url=settings.ollama_base_url, api_key="ollama")

    now_str = datetime.now().strftime("%d. %B %Y, kl. %H:%M")
    referat_struktur = (
        "Struktur for referatet:\n"
        "1. Start med en hovedtittel (`#`) som oppsummerer møtets hovedtema.\n"
        f"2. Rett under tittelen, legg inn en undertittel (`##`) med nøyaktig denne datoen og tiden: **{now_str}**\n"
        "3. Deretter skal referatet inneholde følgende punkter med klare overskrifter (`###`):\n"
        "    - **Deltakere:** (List opp deltakere hvis de nevnes)\n"
        "    - **Saksliste/Hovedtemaer:** En kort oversikt over hva møtet handlet om.\n"
        "    - **Viktige Diskusjonspunkter:** Oppsummer de sentrale samtalene og synspunktene.\n"
        "    - **Beslutninger:** En nummerert liste over alle konkrete vedtak som ble gjort.\n"
        "    - **Aksjonspunkter:** En tabell eller en punktliste med 'Oppgave', 'Ansvarlig' og 'Frist'.\n\n"
        "Sørg for at språket er renskrevet og profesjonelt. Vær objektiv og hold deg til "
        "informasjonen fra transkripsjonen."
    )

    try:
        deler = split_text_for_summary(text, settings.summary_max_chars)
        if len(deler) == 1:
            md_content = _kall_ollama(
                client,
                system_prompt=f"Du er en dyktig og presis assistent som lager møtereferater. "
                               f"Analyser følgende transkripsjon fra et møte og skriv et profesjonelt, "
                               f"velstrukturert og konsist møtereferat i Markdown-format.\n\n{referat_struktur}",
                user_text=f"Her er transkripsjonen:\n\n---\n\n{text}",
            )
        else:
            # Map-and-reduce: oppsumm hver del, der samlet sluttreferat
            logger.info("Deler transkripsjonen i %d bidder for oppsummering.", len(deler))
            delnotater: list[str] = []
            for i, del_tekst in enumerate(deler, start=1):
                logger.info("Behandler del %d av %d ...", i, len(deler))
                notat = _kall_ollama(
                    client,
                    system_prompt="Du er en presis assistent. Oppsummer følgende utdrag av et "
                                  "møte til en konsist punktliste på norsk: fasthold deltakere, "
                                  "beslutninger, diskusjonspunkter og aksjonspunkter uten å legge "
                                  "til informasjon som ikke står i utdraget.",
                    user_text=f"Utdrag {i} av {len(deler)}:\n\n---\n\n{del_tekst}",
                )
                delnotater.append(f"### Utdrag {i}\n\n{notat}")
            md_content = _kall_ollama(
                client,
                system_prompt="Du er en dyktig og presis assistent som lager møtereferater. "
                              f"Lag ett samlet, profesjonelt møtereferat i Markdown ut fra de "
                              f"følgende notatene fra møtet. Fjern overlapp mellom utdragene.\n\n"
                              f"{referat_struktur}",
                user_text="Notater fra møtet:\n\n---\n\n" + "\n\n".join(delnotater),
            )
    except Exception as e:
        logger.exception("Feil under kall til Ollama.")
        md_content = (
            "# Feil ved generering av referat\n\n"
            "Kunne ikke koble til Ollama, eller en feil oppstod.\n\n"
            "**Sjekk at Ollama kjører** (`ollama serve`) og at modellen er lastet ned "
            "(`ollama pull <modell>`).\n\n"
            f"**Feilmelding:**\n`{e}`\n\n**Rå-transkripsjon:**\n{text}"
        )

    out_path = transcript_path.with_suffix(".md")
    out_path.write_text(md_content, encoding="utf-8")
    return out_path


def _kall_ollama(client, system_prompt: str, user_text: str) -> str:
    """Ett blokkerende Ollama-kall via OpenAI-kompatibelt SDK."""
    logger.info("[llm] Kaller Ollama (%s). Dette kan ta litt tid ...", settings.ollama_model)
    response = client.chat.completions.create(
        model=settings.ollama_model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_text},
        ],
        temperature=0.1,
    )
    return response.choices[0].message.content
