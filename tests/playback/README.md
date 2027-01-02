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

In Safari la pagina non riesce ad ascoltare: si controlla che il film avanzi e quale traccia è attiva. Il Mac va messo in italiano, perché Safari sceglie la traccia nella lingua del dispositivo.

Su GitHub girano da sole a ogni modifica di `services/` (workflow "Riproduzione"), che non pubblica nulla.

## Cosa si controlla

| File | Controlli |
| --- | --- |
| `test_playlist.py` | Tutto ciò che la playlist elenca si apre. Sottotitoli buoni presenti, rotti assenti. Lingue giuste. Immagini e audio identici alla fonte, campione per campione, e mai due tracce nello stesso flusso. Orologi uguali per voce, originale e sottotitoli |
| `test_players.py`, `test_plays` | Parte in italiano, senza un attimo di altro. Si sceglie l'originale, si salta, si torna all'italiano |
| `test_players.py`, `test_sync` | Scarto fra voce italiana e immagini, rispetto a un unico file con le due cose insieme. Ammesso da 45 ms di anticipo a 125 di ritardo: oltre si nota (ITU-R BT.1359) |

## HEVC

I casi `hevc*` valgono per il 4K di Cinejoy. Provato il 2 gennaio 2027, con e senza EasyProxy:

| | fMP4 | MPEG-TS |
| --- | --- | --- |
| Safari, lettore interno | Sì | Sì |
| Safari, hls.js di Stremio (1.5.4) | Sì | No, solo audio |
| Chrome | Solo con una scheda video adatta: qui si salta | Come fMP4, da hls.js 1.6 |

Se la fonte non dichiara il formato, non lo dichiara nemmeno EasyProxy: con un profilo sbagliato i player rifiutano un film che saprebbero leggere.

## Aggiungere un caso

Un problema nuovo diventa una riga in `cases.py`. Da lì vale per tutte le prove e tutti i player. Il risultato atteso si ricava dai campi: per esempio

```python
Case("nome", video="ts", included="spa", separate=(("eng", "en", "English"),), tracks=("ita", "en")),
```

Se il difetto non è ancora corretto, si aggiunge una riga in `KNOWN`: la prova risulta "attesa rossa", e quando il difetto sparisce il banco chiede di toglierla.

## Risultati dell'1 gennaio 2027

Confronto fra la `v2.18.4-h3-beta.32` (commit `158ec8d`) e la versione con le correzioni. Chrome 159, VLC e mpv dei pacchetti di Linux, Safari 27.2 su macOS 15.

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

Negativo = in anticipo sulle immagini. Precisione circa 20 ms: la stessa prova ripetuta cambia di altrettanto.

| Filmato | hls.js di Stremio, prima | hls.js di Stremio | hls.js 1.7.5 | Lettore di Chrome |
| --- | --- | --- | --- | --- |
| `inception`: fMP4, audio incluso | −62 | 0 | +15 | +21 |
| `fmp4-separate`: fMP4, tracce a parte | −70 | +21 | +26 | +19 |
| `fmp4-resume`: ripresa da metà | non misurato | +7 | +11 | +14 |
| `friends`: MPEG-TS, audio incluso e tracce a parte | −66 | +20 | −2 | +26 |
| `ts-separate`: MPEG-TS, tracce a parte | −50 | +21 | +18 | +28 |
| `ts-clock`: orologio che parte da 1,4 s | **−1440** | −2 | −2 | +24 |
| `ts-clock-separate`: lo stesso, italiano spostato di 4 s | non misurato | +18 | +38 | +51 |

Millisecondi. Le colonne "dopo" vengono dal controllo su GitHub.

### Safari con hls.js: l'avvio che resta fermo

È il caso di Stremio Web su iPad. Ogni tanto il film resta sulla prima immagine, senza errori. **Basta pausa e play, o scorrere.** Non si riprende da solo.

La causa è un difetto di Safari, noto a hls.js ([segnalazione 8177](https://github.com/video-dev/hls.js/issues/8177), correzione prevista nella 1.7.6; Stremio Web usa la 1.5.4). Se il video comincia poco dopo lo zero, hls.js salta in avanti prima che il film parta, e Safari a volte si ferma. Non dipende da DUAL: molti fMP4 cominciano a 0,083 s. Con il lettore interno di Safari non succede.

| Prova, Safari 27.2 | Avvii bloccati |
| --- | --- |
| Com'è oggi, il video comincia a 0,083 s | 28 su 110 |
| Ripresa da metà film | 2 su 72 |
| Filmato generato che comincia esattamente da zero | 0 su 24 |
| Con `EXT-X-START` poco dopo l'inizio | 37 su 48 |
| Inizio spostato a 0,01-0,06 s, in tre modi | 29 su 78 |

| Su 17 avvii bloccati | Riparte |
| --- | --- |
| Pausa e play | 9 su 9 |
| Scorrere indietro | 5 su 5 |
| Scorrere avanti | 3 su 4 |

Si è deciso di non correggerlo in EasyProxy. Gli spostamenti non bastano, e partire esattamente da zero fa perdere a Chrome i primi 4 secondi: un arrotondamento di hls.js manda la prima immagine sotto lo zero. Nel banco, se l'avvio si ferma, si fa pausa e play e il film deve ripartire.

### Safari con hls.js: cambio di traccia dopo un salto

Su un dispositivo vero (Safari 26.6) la pagina `/prova` ha dato "Media failed to decode" in 3 cambi su 4, con *Friends* e *Inception*, dopo un salto a 90 secondi. A mano non è successo. Qui non si riproduce: Safari 27.2, filmati di 150 secondi, 203 cambi dopo il salto e 100 senza, nessun errore, né con la `beta.33` né con la `beta.34`. Resta da tenere d'occhio. Il cambio dopo il salto ora fa parte delle prove.

### hls.js di Stremio: tornare indietro verso la fine del film

Se la fine del film è già scaricata e si torna indietro di due pezzi, hls.js 1.5.4 ne scarica uno solo e il film si ferma sul buco. Succede in Safari e in Chrome, anche leggendo la fonte senza EasyProxy, e con o senza cambio di traccia. Con hls.js 1.7.5 no. In un film vero può capitare solo negli ultimi minuti: in un filmato di 150 secondi, tornando indietro da 14 a 4 secondi, non succede. Le prove saltano indietro di un pezzo solo.

### Il server della voce italiana che dà errore

Con *Mamma ho perso l'aereo* la `beta.33` si fermava in Safari, partiva di rado in Stremio Web e perdeva la voce in VLC. Il server di quell'audio (`sc-u4-01`) era guasto: 47 pezzi su 90 davano HTTP 500, sempre gli stessi. Non cambiava nulla riprovando, con altre intestazioni o con una playlist nuova; la macchina è una sola e altri nomi non ce ne sono. Mancavano anche pezzi del video, infatti il film si vedeva male anche da VixSrc senza DUAL. Il server si è ripreso da solo in giornata.

Tre casi riproducono la situazione: `italian-flaky`, un pezzo su due fallisce alla prima richiesta; `italian-broken`, un pezzo fallisce sempre; `italian-ruined`, ne manca sempre circa metà.

| `italian-broken` | `beta.33` | Dopo |
| --- | --- | --- |
| VLC | La voce sparisce dal pezzo guasto fino alla fine | Silenzio di 4 s, poi la voce torna |
| Stremio Web in Chrome | Errore `fragLoadError` | Nessun errore |

La `beta.34` metteva il silenzio solo dopo molti tentativi, e intanto si fermava anche il video. Ora:

- un pezzo si richiede altre due volte (dopo 0,3 e 1 s), in anticipo sul player, poi diventa silenzio e per un minuto non si richiede più;
- dopo tre pezzi persi i successivi si chiedono una volta sola.

| Attesa più lunga per un pezzo | `beta.34` | Dopo |
| --- | --- | --- |
| `italian-broken`, `italian-ruined` | 7,6 e 10,1 s | meno di 2 s |

Finché il server è guasto il film scorre, ma in quei punti la voce tace. Il log scrive `asked again` e `replaced by silence`, con il nome del server.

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
- Safari, su un dispositivo in inglese, parte con la traccia inglese. `AUTOSELECT=NO` non cambia nulla; senza `LANGUAGE` partirebbe in italiano, ma i player perderebbero la lingua dell'originale.
- Scegliendo l'originale incluso nel video, i pezzi si scaricano due volte dalla fonte.
- Video cifrati o con `EXT-X-BYTERANGE`: si lasciano com'erano, quindi con i difetti 1, 2 e 7.
- Chrome e Stremio Web, anche in Safari: l'originale Dolby non si può scegliere. Resta l'italiano.
- VLC: si prova solo la partenza. Scegliere la traccia da riga di comando lo blocca.
- I filmati sono generati: un difetto che dipende da un file particolare va prima riprodotto con un caso nuovo.

## Prospetto

Prove di riproduzione superate (partenza, cambio traccia, salti).

| Player | `beta.32` | Dopo | Note |
| --- | --- | --- | --- |
| Stremio Web: Chrome, hls.js 1.5.4 | 15 su 26 | **29 su 29** | Originale Dolby non selezionabile |
| Stremio Web: Safari, hls.js 1.5.4 | *Inception* non parte | **29 su 29** | In 7 è servito pausa e play all'avvio |
| Safari, lettore interno | non misurato per intero | **30 su 30** | Con il dispositivo in italiano |
| Chrome, hls.js 1.7.5 | 17 su 26 | **29 su 29** | Originale Dolby non selezionabile |
| Chrome, lettore interno | 16 su 26 | **29 su 29** | Non offre la scelta della traccia |
| VLC | 26 su 27 | **30 su 30** | Solo la partenza |
| mpv | 23 su 27 | **30 su 30** | |
| NuvioTV | - | da provare a mano | |

"Dopo" comprende i tre casi del server che dà errore, aggiunti dopo le misure della `beta.32`.

Playlist (`test_playlist.py`): 153 prove su 153; nella `beta.32` ne fallivano 39, senza contare quelle degli orologi. Sincrono: 21 prove su 21, fra −18 e +51 ms.
