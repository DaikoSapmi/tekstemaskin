# Forbedringsplan – Tekstemaskin

## Fase 1: LLM-oppsummering med qwen4 (høy prioritet)

### 1.1 Bytt standard LLM til qwen4 via Ollama
- [x] Sett `OLLAMA_MODEL=qwen4:latest` i `.env` (modell er allerede lastet ned lokalt).
- [x] Oppdater `dot_env.example` tilsvarende, slik at new installasjoner får qwen4 som standard.
- [x] Oppdater README-seksjonen «AI Summarization Setup»: bytt anbefalt modell fra `gpt-oss:20B` til `qwen4:latest`, og skriv en tydelig trinn-for-trinn-guide for lokal Ollama-installasjon:
  - macOS: `brew install ollama` (eller `curl -fsSL https://ollama.ai/install.sh | sh`), `brew services start ollama`, `ollama pull qwen4:latest`.
  - Windows: nedlasting fra ollama.ai/download, kjør installeren, `ollama pull qwen4:latest`.
  - Linux: `curl -fsSL https://ollama.ai/install.sh | sh`, `ollama serve`, `ollama pull qwen4:latest`.
  - Verifisering: `ollama list` og et testkall via `curl http://localhost:11434/api/generate`.
  - Krav: diskplass (qwen4 er ~35 GB) og RAM-anbefaling, samt hvordan starte Ollama som bakgrunnstjeneste.
- [x] Verifiser at `summarize_to_markdown()` fungerer mot qwen4 med en eksisterende `final.txt`.

### 1.2 Opprydding av OpenAI/Azure-konfigurasjon
- [x] `OPENAI_API_KEY` og Azure-nøkler er allerede tomme i `.env` – ingen hemmeligheter å slette.
- [x] Fjern/arkiver OpenAI- og Azure-grenkodene i `summary_llm.py` dersom vi vil beholde kun Ollama som leverandør (enklere kode). Anbefaling: behold OpenAI-koden som ubrukt fallback, men fjern nevning av Azure dersom det ikke er aktuelt.
- [x] Oppdater README-seksjonen om LLM-leverandører etter endringene.

### 1.3 Bedre oppsummering av lange transkripsjoner
- [x] Innfør chunking + mappe-and-reduce: del transkripsjon i bidder under LLM-ens context-vindu, oppsumm hver del, deretter samlet sluttreferat.
- [x] Legg inn konfigurasjonsvariabel `SUMMARY_MAX_CHARS` (f.eks. 24 000 tegn per kall) i `config.py`.

## Fase 2: Opplastning av lydfiler (høy prioritet)

### 2.1 Backend
- [x] Nytt endpoint `POST /api/upload` (multipart) med validering av endelse (`.wav`, `.mp3`, `.m4a`, `.ogg`, `.flac`) og maksstørrelse (f.eks. 500 MB).
- [x] Lagre fil under `data/recordings/<tidtstempel>_upload/` og verifiser at `torchaudio.info()` kan lese den.
- [x] Nytt endpoint `POST /api/transcribe/{session_id}` som kaller `transcribe_many_with_progress` på valgt økt/opplastet fil, med WebSocket-fremdrift (gjenbruk av eksisterende infrastruktur).
- [x] Dokumenter flyten i README: «Last opp lydfil → velg språk → transkribér → last ned final.txt/final.md».

### 2.2 Frontend
- [x] Drag-and-drop-son + «Velg fil»-knapp i `control.html`/`control.js`.
- [x] Status- og fremdriftsvisning under opplastning og transkribering.
- [x] Tydelig navngiving: dagens «Transkribér storfil» endres til noe som gjenspeiler hva den faktisk gjør (offline-gjenopptak av forrige økt), eller bygges inn som «Transkribér valgt fil».

## Fase 3: Møte-/øktvalg i UI (middels prioritet)

- [x] `GET /api/sessions`: list økter i `data/transcripts/` med tidspunkt og filtype.
- [x] Nedtrekksliste i control-UIen: velg økt for «Transkribér», «Oppsummer» og nedlastning i stedet for «alltid nyeste».
- [x] `POST /summarize` og `/after` tar imot valgt økt som parameter.

## Fase 4: Robusthet og vedlikehold (middels/lav prioritet)

### 4.1 Feilhåndtering og logging
- [x] Erstatt `print()` med `logging` modulo.
- [x] Send feilmeldinger fra ASR/LLM til UI via WebSocket i stedet for kun konsoll.
- [x] Vis brukervennlig feilmelding ved utilgjengelig Ollama (service ikke startet / modell ikke lastet).

### 4.2 Offline ASR-kvalitet
- [x] Legg til overlapp ved chunking i `offline_asr.py` (i dag kuttes setninger midt over; live-motoren har overlap, offline har ikke).

### 4.3 Kodeopprydding
- [x] Enkle `get_audio_devices()` (~90 linjer defensiv kode → `sd.query_devices(kind="input")`).
- [x] Bytt deprecated `on_event("startup"/"shutdown")` → `lifespan`-context manager.
- [x] Standardiser `.env.example` (dagens fil heter `dot_env.example`).

### 4.4 Test og CI (lav prioritet)
- [x] Enhetstester for `parse_glossary`-liknende ren logikk, upload-validering og chunking.
- [x] GitHub Actions workflow: `pytest` ved push.

## Leveringsrekkefølge

| Fase | Innhold | Estimert innsats |
|------|---------|------------------|
| 1 | qwen4 + LLM-rydding + chunket oppsummering | ~1–2 timer |
| 2 | Filopplasting (backend + UI) | ~3–4 timer |
| 3 | Øktvalg i UI | ~1–2 timer |
| 4 | Robusthet, logging, tester, CI | løpende |
