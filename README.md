# Magic Radar

Ogni ora controlla i risultati **Pauper** su mtgdecks.net e ti dice quando il tuo mazzo fa 5-0.

**App:** https://clausbalducci-ui.github.io/magic-radar/

## Come funziona
1. `.github/workflows/radar.yml` parte da solo ogni ora (minuto 17).
2. `scraper/radar.py` legge le liste dell'archetipo seguito, le ultime MTGO League, il contenuto di ogni lista, le immagini delle carte da Scryfall e i prezzi crypto da CoinGecko.
3. Scrive `docs/data.json`, ricorda cosa ha già visto in `data/state.json` e ripubblica il sito.

## Cambiare mazzo o formato
Modifica `config.json`: `archetypes` usa il nome e lo slug di mtgdecks (es. `https://mtgdecks.net/Pauper/orzhov-blade` → `orzhov-blade`). Si possono seguire più archetipi.

## Avvisi su Telegram (facoltativo)
1. Su Telegram scrivi a @BotFather, `/newbot`, copia il token.
2. Scrivi un messaggio al tuo bot, poi apri `https://api.telegram.org/bot<TOKEN>/getUpdates` e copia `chat.id`.
3. In GitHub: Settings → Secrets and variables → Actions → aggiungi `TELEGRAM_TOKEN` e `TELEGRAM_CHAT_ID`.

Riepilogo alle 8 (ora di Roma) e avviso subito quando un mazzo seguito fa 5-0.

## Se mtgdecks blocca il controllo
Aggiungi il secret `FIRECRAWL_API_KEY`: il programma passa da Firecrawl in automatico.

Dati: mtgdecks.net · immagini: Scryfall · prezzi: CoinGecko. Magic: The Gathering è un marchio di Wizards of the Coast; progetto non affiliato.
