# Banco di prova della riproduzione DUAL

Filmati generati passano da un EasyProxy vero e finiscono in player veri, **ascoltando quale lingua esce**. Serve a sapere se DUAL funziona in ogni ambiente senza pubblicare una beta e provarla a mano. Le prove su un dispositivo reale restano l'ultimo controllo, non il primo.

Ogni lingua è un tono: italiano 1200 Hz, inglese 300, spagnolo 700, coreano 2100. Ogni 4 secondi lo schermo diventa bianco e la voce tace nello stesso istante: così si misura anche il sincrono.

## Uso

Servono `ffmpeg` con `libx264` e le librerie di `requirements.txt`, più `pytest`.

```bash
# Senza player: che cosa riceve chi apre un filmato. Circa 20 secondi, sempre attive
python -m pytest tests/playback

# Con i player: si scelgono con PLAYERS
PLAYERS=chrome-stremio,vlc python -m pytest tests/playback/test_players.py -k inception

# Un'altra copia di EasyProxy, per esempio una versione già pubblicata
PLAYBACK_EASYPROXY=/percorso/copia python -m pytest tests/playback
```

| `PLAYERS` | Che cos'è | Dove |
| --- | --- | --- |
| `chrome-stremio` | Chrome con l'hls.js esatto di Stremio Web (1.5.4-patch2) e le sue impostazioni | Linux, Mac |
| `chrome-hlsjs` | Chrome con hls.js 1.7.5 | Linux, Mac |
| `chrome-native` | Lettore interno di Chrome | Linux, Mac |
| `vlc`, `mpv` | I programmi, con l'audio scritto in un file | Linux |
| `safari-native`, `safari-stremio` | Safari, lettore interno o hls.js di Stremio | Mac |

- `PLAYBACK_WORK=/cartella` conserva filmati e librerie da una volta all'altra.
- `CHROME` e `CHROMEWEBDRIVER` indicano un Chrome diverso da quello di sistema.
- Con `pytest-xdist`, `-n 4` le fa girare insieme. Le prove del sincrono vogliono al massimo `-n 2`.

Su GitHub girano da sole a ogni modifica di `services/` (workflow "Riproduzione"), che non pubblica nulla.

## Cosa si controlla

| File | Controlli |
| --- | --- |
| `test_playlist.py` | Tutto ciò che la playlist elenca si apre. Sottotitoli buoni presenti, rotti assenti. Lingue giuste. Immagini e audio identici alla fonte, campione per campione, e mai due tracce nello stesso flusso. Orologi uguali per voce, originale e sottotitoli |
| `test_players.py`, `test_plays` | Parte in italiano, senza un attimo di altro. Si sceglie l'originale, si salta, si torna all'italiano |
| `test_players.py`, `test_sync` | Scarto fra voce italiana e immagini, rispetto a un unico file con le due cose insieme. Ammesso da 45 ms di anticipo a 125 di ritardo: oltre si nota (ITU-R BT.1359) |

## Aggiungere un caso

Un problema nuovo diventa una riga in `cases.py`. Da lì vale per tutte le prove e tutti i player. Il risultato atteso si ricava dai campi: per esempio

```python
Case("nome", video="ts", included="spa", separate=(("eng", "en", "English"),), tracks=("ita", "en")),
```

Se il difetto non è ancora corretto, si aggiunge una riga in `KNOWN`: la prova risulta "attesa rossa", e quando il difetto sparisce il banco chiede di toglierla.

## Risultati dell'1 gennaio 2027

Confronto fra la `v2.18.4-h3-beta.32` (commit `158ec8d`) e la versione con le correzioni. Linux: Chrome 159, VLC e mpv di Debian.

### I difetti trovati e la correzione

| | Difetto nella `beta.32` | Correzione |
| --- | --- | --- |
| 1 | fMP4 con l'audio incluso (*Inception*): hls.js si ferma con `bufferAppendError` | Immagini e audio incluso in due flussi, per tutti i player |
| 2 | MPEG-TS con l'audio incluso (*Friends*): può partire in un'altra lingua, in modo casuale | Lo stesso |
| 3 | Originale in Dolby: Chrome rifiuta tutto il film | Una seconda variante, con lo stesso video, senza le tracce Dolby |
| 4 | Un sottotitolo che non si apre resta in elenco: VLC aspetta 11 s, Safari rinuncia | Si aprono tutti durante la preparazione; se uno si guasta dopo, risulta vuoto |
| 5 | Lingue confuse: "French" per inglese, "British English" per italiano | Confronto su codici e parole intere |
| 6 | Compaiono tutte le lingue della fonte | Con `original_lang` restano italiano e originale |
| 7 | **Voce italiana in anticipo di 60-80 ms; di 1,4 s se l'orologio del video parte da 1,4** (valore normale per `ffmpeg`) | L'italiano e i sottotitoli partono dall'ora segnata dal video |

Il difetto 7 non era noto: lo ha trovato la prova del sincrono.

### Sincrono: scarto della voce italiana

Negativo = in anticipo sulle immagini. Precisione circa 20 ms.

| Filmato | hls.js di Stremio, prima | hls.js di Stremio, dopo | Lettore di Chrome, dopo |
| --- | --- | --- | --- |
| fMP4, audio incluso (`inception`) | −62 ms | +3 ms | +25 ms |
| MPEG-TS, audio incluso (`friends`) | −66 ms | da −20 a +20 ms | +28 ms |
| MPEG-TS, orologio da 1,4 s (`ts-clock`) | −1440 ms | +13 ms | +29 ms |
| Lo stesso, con italiano spostato di 4 s | non misurato | +37 ms | +57 ms |

### Prestazioni

Pezzi da 6 secondi, livello 4K. Fonte sulla stessa macchina, quindi si vede solo il lavoro di EasyProxy.

| | `beta.32` | Dopo |
| --- | --- | --- |
| Avvio (playlist principale) | 0,14 s | 0,10 s |
| fMP4 da 39 MB: primo byte, totale | 15 ms, 51 ms | 15 ms, 55 ms |
| MPEG-TS da 41 MB: primo byte, totale | 65 ms, 99 ms | 135 ms, 161 ms |
| Lavoro della separazione | - | 7 ms di CPU (fMP4), 35 ms (MPEG-TS) |
| Memoria della separazione | - | 0,26 MB, qualunque sia il pezzo |

Gli MPEG-TS oltre 1,5 MB EasyProxy li scarica in tre parti insieme e poi li invia: la separazione avviene lì, per questo il primo byte arriva dopo. Sono 70 ms ogni 6 secondi di filmato.

### Esiti precedenti, su un iPad vero (31 dicembre 2026)

Safari 26.6, nove confezioni dello stesso filmato. Restano utili perché spiegano la forma scelta.

| Confezione | Safari |
| --- | --- |
| Audio incluso, cancellato solo dall'indice (vecchio filtro), anche rifatto lasciando i campioni nei pezzi | ❌ "Media failed to decode" |
| Audio incluso e dichiarato | ✅ |
| Video senza audio, italiano a parte | ✅ |
| Video, italiano e originale in tre flussi: **la forma scelta** | ✅ |

### Limiti

- **NuvioTV (ExoPlayer) non si prova qui.** Va provato a mano, come il primo avvio su iPad con video veri.
- Scegliendo l'originale incluso nel video, i pezzi si scaricano due volte dalla fonte.
- Video cifrati o con `EXT-X-BYTERANGE`: si lasciano com'erano, quindi con i difetti 1, 2 e 7.
- Chrome non decodifica il Dolby: lì l'originale Dolby non si può scegliere.
- VLC: si prova solo la partenza. Scegliere la traccia da riga di comando lo blocca.
- I filmati sono generati: un difetto che dipende da un file particolare va prima riprodotto con un caso nuovo.

## Prospetto

Prove di riproduzione superate (partenza, cambio traccia, salti).

| Player | `beta.32` | Dopo | Note |
| --- | --- | --- | --- |
@PROSPETTO@
