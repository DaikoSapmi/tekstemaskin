# Sikkerhetsretningslinjer for Tekstemaskin

## API-nøkler og sensitiv data

### Oppbevaring av nøkler
- **ALDRI** hardkod API-nøkler i kildekoden
- Bruk alltid `.env`-fil for lokale nøkler
- `.env` er allerede i `.gitignore` – sjekk at den ikke kommenteres ut

### Filrettigheter (Unix/macOS/Linux)
```bash
# Sett strenge rettigheter på .env
chmod 600 .env

# Verifiser
ls -la .env
# Skal vise: -rw------- (kun eier kan lese/skrive)
```

### Hva applikasjonen gjør automatisk

Ved startup sjekker Tekstemaskin:

1. **`.env` filsikkerhet** – advarer hvis filen er lesbar av andre
2. **Git-sikkerhet** – sjekker at `.env` er i `.gitignore`
3. **Hardkodede hemmeligheter** – skanner koden etter mistenkelige mønstre
4. **API-nøkkel-format** – validerer at nøkler ser gyldige ut
5. **Logging** – automatisk redigering av sensitive data i logger

### Logging av sensitive data

Logger inneholder aldri:
- Fullstendige API-nøkler (redigeres til `***REDACTED***`)
- Passord eller tokens

Eksempel på sikker logging:
```
# Istedenfor:
[ERROR] OpenAI API feil: sk-abc123xyz789...

# Logger vi:
[ERROR] OpenAI API feil: ***OPENAI_KEY***
```

## Hvis du mistenker lekkasje

1. **Roter nøkler umiddelbart:**
   - OpenAI: https://platform.openai.com/api-keys → "Revoke"
   - Azure: Azure Portal → Keys and Endpoint → Regenerate

2. **Sjekk git-historikk:**
   ```bash
   git log --all --full-history -- .env
   git log -p --all -S 'sk-'  # Søk etter OpenAI-nøkkel-pattern
   ```

3. **Hvis nøkkel er committet:**
   - Roter nøkkel umiddelbart
- Bruk [BFG Repo-Cleaner](https://rtyley.github.io/bfg-repo-cleaner/) eller git-filter-branch
   - Force-push til remote (advar samarbeidspartnere)

## Rapportering av sikkerhetsproblemer

Hvis du finner en sikkerhetsfeil:
1. Ikke opprett public GitHub-issue
2. Send direkte melding til vedlikeholder
3. Vent med offentlig diskusjon til problemet er løst

## Kjente begrensninger

- LLM-sammendrag sendes til valgt provider (Ollama/ OpenAI / Azure)
- Lydopptak lagres lokalt i `data/recordings/`
- Transkripsjoner lagres i `data/transcripts/`
- Sørg for å sikre disse mappene hvis du kjører på delt server
