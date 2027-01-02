# Changelog

Versioni del fork, dalla più recente. Il formato è `vX.Y.Z-hN`: `X.Y.Z` è l'ultima versione di EasyProxy esaminata, `N` il numero progressivo del fork.

Ogni PR che cambia il comportamento aggiunge la propria voce. Il workflow "Release" legge da qui titolo e note: la sezione deve iniziare con `## vX.Y.Z-hN: titolo`.

## v2.18.4-h5: 4K in HEVC

### Correzioni
- DUAL: se la fonte non dichiara il formato delle immagini, un video HEVC non è più annunciato come H.264, che i player rifiutano.

## v2.18.4-h4: misure di DUAL in casa

### Novità
- Gli sfasamenti misurati da DUAL restano su questo server, in `/data/dual/offsets.db`. Prima ogni ricerca e ogni misura passavano da un server dell'autore originale: ora non riceve più nulla. I titoli che erano già nel suo archivio vanno misurati di nuovo, una volta sola.
- Chi vuole può ancora usare un archivio esterno come riserva, con la variabile `DUAL_OFFSET_URL`. Si interroga solo per ciò che manca qui, e non riceve le nostre misure.
- Una misura non riuscita si ricorda per 10 minuti: un player che insiste riceve subito l'errore, senza rifare tutto il lavoro. Chi prepara il titolo in anticipo lo misura sempre di nuovo.
- Cinejoy: `/extractor` riporta la pagina con il server che ha risposto (`source_page`), e `?server=nome` ne fissa uno, come per Movy. In DUAL serve sempre lo stesso file.
- L'immagine contiene il controllo di stato: Docker mostra "healthy" o "unhealthy" senza scrivere nulla nel compose. Un blocco `healthcheck` nel compose ha la precedenza.

### Correzioni
- Cinejoy: il programma che esegue il codice del sito non riceve più le password di EasyProxy.
- FlareSolverr: `certifi` aggiornato.

### Note
- La cartella `recordings/dual_data` non si usa più: se c'è, è vuota e si può eliminare.

## v2.18.4-h3: doppia traccia in DUAL

### Novità
- DUAL offre due tracce: l'italiano, predefinito, e l'audio originale, da scegliere nel player.
- Se il video ha già l'audio originale al suo interno, immagini e audio arrivano al player come due flussi. Niente si ricodifica e la qualità non cambia. È la forma che accettano tutti: Safari, Stremio Web, Chrome, VLC. Si può spegnere in Settings, DUAL.
- Con `original_lang` nel link (codice di TMDB) accanto all'italiano resta solo la lingua originale, se la fonte ce l'ha.
- I formati audio sono dichiarati per quello che sono (AAC, AC-3, E-AC-3). Chi non legge il Dolby riceve comunque il film in italiano.

### Correzioni
- La voce italiana era in anticipo sulle immagini di 60-80 millesimi di secondo, e di più con i video il cui orologio non parte da zero. Ora segue il video.
- Un sottotitolo che non si apre non impedisce più al film di partire.
- Se il server della voce italiana dà errore su un pezzo, si riprova due volte. Se non basta, quel pezzo diventa silenzio e il film continua senza aspettare: prima si fermava, o la voce spariva fino alla fine. Se i pezzi mancano davvero, in quei punti la voce non c'è. Il log dice quale server ha sbagliato.
- L'audio scelto può essere anche in Dolby: prima falliva sempre.
- Le lingue si riconoscono per intero: "French" non passa più per inglese, né "British English" per italiano.

### Note
- In Stremio Web su Safari l'avvio può restare fermo sulla prima immagine: basta pausa e play. È un difetto di Safari con hls.js.
- Scegliendo l'audio originale contenuto nel video, i pezzi si scaricano due volte dalla fonte.
- Banco di prova con player veri in `tests/playback`, con i risultati.

## v2.18.4-h2: DUAL più affidabile

### Correzioni
- I sottotitoli italiani e inglesi della fonte audio non si perdono più: si cercano fra tutti, non solo fra i primi 12, e si chiedono solo quelli. Se mancano entrambi, restano gli altri.
- Prima l'audio, poi i sottotitoli, due alla volta: una fonte sovraccarica non fa più fallire la preparazione.
- Se la fonte è occupata (429, 503) si riprova due volte, anche durante la visione per i file dei sottotitoli.
- Titoli lenti a prepararsi: DUAL risponde al player dopo 8 secondi, non più 45. Se il player si stacca la preparazione continua, e il tentativo dopo è più rapido. Richieste uguali ne condividono una sola. Dopo gli 8 secondi un errore si vede solo nel log.
- Se il server del video rifiuta la playlist (403) si riprova una volta.
- `vixcloud` segue le impostazioni di `vixsrc`, WARP Off compreso.

### Note
- Immagine: `ghcr.io/lightwalker01/easyproxy:v2.18.4-h2`, solo `linux/amd64`.
- Provato su CasaOS: Health Check con WARP, StreamViX con StreamingCommunity, DUAL con un titolo già noto e uno mai misurato, sottotitoli italiani e inglesi.
- Con alcuni video l'audio originale compare come traccia senza nome: si sistemerà con la doppia traccia.

## v2.18.4-h1: build stabile, Movy su più server, WARP

Da qui il numero di base è l'ultima versione dell'originale esaminata, anche quando se ne prende solo una parte. Cosa è rimasto fuori è scritto sotto.

### Novità
- Movy: se il server principale non ha un titolo in almeno 1080p, si interrogano insieme gli altri 15 del sito e si usa la qualità migliore, da 720p in su. La scelta si ricorda per 6 ore. `?server=nome` nel link della pagina ne fissa uno.
- `/extractor` riporta per Movy la pagina con il server che ha risposto (`source_page`): file di server diversi possono avere tempi diversi, e in DUAL serve sempre lo stesso.
- Librerie Python, immagini base, action e programmi scaricati hanno versioni fisse, controllate con l'impronta: l'immagine rilasciata usa le stesse librerie della beta provata.
- Una volta al mese Dependabot propone gli aggiornamenti patch e minor. Major, `curl_cffi` e FlareSolverr si aggiornano a mano.
- L'avviso di nuova versione guarda i rilasci di questo fork. Le pagine mostrano la versione completa, per esempio `v2.18.4-h1`.

### Correzioni
- VixSrc funziona di nuovo: ora rifiuta le richieste fatte con `curl_cffi`, quindi si usa prima `aiohttp`. Di norma il browser non serve. Se l'IP è bloccato, l'errore lo dice.
- Cinejoy: i dati oltre 64 KB non vengono più troncati.
- WARP: se una porta non risponde si passa subito alla successiva; il tunnel si riavvia solo se non si raggiungono due siti diversi.
- Playlist scadute: il rinnovo non entra più in un ciclo di reindirizzamenti.
- Health Check: rispetta le esclusioni WARP e i proxy scelti per ogni estrattore.
- Memoria: i flussi audio senza fine non si accumulano più, i download si fermano quando il player si scollega e le connessioni SOCKS, WARP compreso, non restano bloccate in chiusura.
- Un errore passeggero durante i download non ferma più la build.

### Non incluso, dalla 2.15.22 alla 2.18.4 dell'originale
- Trawl al posto di FlareSolverr.
- Estrattori nuovi o modificati per sport e TV in diretta; correzioni di `voe`, `htsport`, `tvizle` e `dlstreams`.
- Prova dei singoli estrattori fino al primo segmento e nuova grafica del pannello.
- Percorso Tor e NordVPN in DUAL con WARP spento.

### Note
- Immagine: `ghcr.io/lightwalker01/easyproxy:v2.18.4-h1`, solo `linux/amd64`.
- Provato in GitHub Codespaces insieme a JanuSync, con siti veri: installazione, avvio, Movy e DUAL. Su CasaOS, con una beta precedente: avvio, avviso di nuova versione, WARP e DUAL.
- Dopo il rilascio: Health Check con e senza WARP, `vixsrc` e `cinejoy` compresi; StreamViX con StreamingCommunity e VidXgo.
- I pacchetti Debian (FFmpeg, Chromium, Tor) non hanno una versione fissa: si aggiornano con le immagini base.

## v2.15.21-h3: funzioni attive

### Novità
- Settings → Active Features: si sceglie quali estrattori e servizi sono attivi. Ciò che è spento non si può usare e sparisce da elenchi, pagine e menu; le sue impostazioni restano salvate.
- Di partenza sono attivi solo gli estrattori per film e serie: `ads`, `cinejoy`, `mixdrop`, `movy`, `partite`, `raiplay`, `streamhg`, `streamtape`, `uqload`, `vidxgo`, `vixsrc`. I link diretti funzionano sempre.
- Tor, NordVPN e WireGuard sono spenti, a meno che non fossero già in uso.
- Il browser che risolve le verifiche Cloudflare (Chromium e FlareSolverr) è spento. Se un estrattore ne ha bisogno, il log lo dice: si accende dal pannello.

### Rimosso
- Estrattori `ppv`, `ntv`, `embedst` e `timstreams`, con la libreria `happy-dom`: chi li chiede riceve un errore chiaro. I link `vidfast` passano da `movy`, che ha lo stesso catalogo.
- Tunnel Cloudflare. Fuori casa si usa una VPN. La cartella `/data/cloudflared`, se esiste, si può cancellare.
- `npm` dall'immagine.
- `easyproxy.apk` e i file per Windows, Termux e Hugging Face: questo fork si usa solo con Docker.
- Aggiornamento automatico del programma. Resta l'avviso di nuova versione.

### Aggiornamento
- Un estrattore spento risponde 403 con un messaggio che lo dice. Se ne usavi uno fuori dall'elenco, accendilo dal pannello.

### Note
- Immagine: `ghcr.io/lightwalker01/easyproxy:v2.15.21-h3`, solo `linux/amd64`.
- Provato su CasaOS: Active Features, Health Check con e senza WARP, StreamViX (StreamingCommunity, VidXgo, MixDrop), DUAL. Non provato `uqload`.

## v2.15.21-h2: rete, accessi e log

### Correzioni
- Gli stessi controlli di rete valgono per tutte le connessioni degli estrattori e dei flussi, redirect compresi.
- Le rotte di riproduzione accettano solo indirizzi `http` e `https`.
- Limite ai tentativi: dietro un reverse proxy l'IP del client si legge dalla parte affidabile di `X-Forwarded-For`.
- Log: nascosti anche cookie, chiavi e indirizzi codificati; le intestazioni delle richieste non vengono più scritte.
- Tunnel: ignorati gli indirizzi non locali di una configurazione importata.
- `secret.key` vuoto o rovinato viene ricreato.

### Novità
- L'avviso sulle password segnala anche `ADMIN_PASSWORD` assente, uguale a `API_PASSWORD` o lasciata al valore d'esempio.

### Aggiornamento
- `TRUSTED_PROXIES`: indicare solo i reverse proxy, non tutta la rete di casa. Il proxy deve aggiungere l'IP del client a `X-Forwarded-For`.
- Il `docker-compose.yml` di esempio richiede anche `ADMIN_PASSWORD`.
- `curl_cffi` ha una versione fissa, la 0.17.1.

### Note
- Immagine: `ghcr.io/lightwalker01/easyproxy:v2.15.21-h2`, solo `linux/amd64`.
- Provato su CasaOS: Health Check con e senza WARP, StreamViX, URL Generator con DUAL, pannello. Non provati `dlstreams` e `sportsonline`.

## v2.15.21-h1: aggiornamento da EasyProxy v2.15.21

Porta nel fork la versione 2.15.21 dell'originale.

### Novità
- VidXgo: nuovo protocollo dei token.

### Note
- Immagine: `ghcr.io/lightwalker01/easyproxy:v2.15.21-h1`, solo `linux/amd64`.
- Il file `easyproxy.apk` resta alla versione precedente: il server non lo usa.
- Provato su CasaOS: VidXgo e altre fonti da StreamViX.

## v2.15.20-h2: pannello, dati e log

### Novità
- `/api/info` richiede la password API. `/health` resta libero per i controlli di stato.
- Password e token nascosti nei log.
- Avviso nel log e nel pannello se `API_PASSWORD` manca o ha meno di 8 caratteri.
- I log di Tor, cloudflared, wireproxy e Chromium non superano più 2 MB.
- Script di `/docs`, `/redoc` e URL Generator a versione fissa e con controllo d'integrità.
- `config.json` leggibile solo dal proprietario.
- Immagini beta dai rami di lavoro, da provare prima del rilascio.

### Correzioni
- Registratore: dopo un riavvio le registrazioni rimaste aperte vengono chiuse e lo stesso canale si può registrare di nuovo.
- Registratore: arresto regolare di ffmpeg e meno memoria usata nelle registrazioni lunghe.
- Manifest XML con dichiarazioni di entità o troppo grandi rifiutati.

### Aggiornamento
- Chi legge `/api/info` da script o monitor deve aggiungere `api_password`, oppure usare `/health`.
- `/record`, `/record/stop` e `/api/recordings/<id>/delete` in GET richiedono la password nella richiesta: il solo accesso al pannello non basta.
- Il `docker-compose.yml` di esempio richiede di impostare `API_PASSWORD` e limita i log del container.

### Note
- Immagine: `ghcr.io/lightwalker01/easyproxy:v2.15.20-h2`, solo `linux/amd64`.
- Provato su CasaOS: documentazione API, URL Generator con DUAL, pannello, StreamViX. Registratore provato solo in sviluppo.

## v2.15.20-h1: aggiornamento da EasyProxy v2.15.20

Porta nel fork le versioni 2.15.19 e 2.15.20 dell'originale.

### Novità
- PaCC: supporto al nuovo dominio `partite-diretta.cc`.
- VidXgo: la pagina del player non risponde più 403 in connessione diretta.
- Workflow "Release" e changelog del fork.

### Note
- Immagine: `ghcr.io/lightwalker01/easyproxy:v2.15.20-h1`, solo `linux/amd64`.
- VidXgo non è ancora utilizzabile: il server della playlist risponde 404. Con WARP va escluso.
- Il file `easyproxy.apk` resta alla versione precedente: il server non lo usa.
- Provato su CasaOS: estrattori, DUAL, StreamViX su Stremio Web e NuvioTV.

## v2.15.18-h1: accessi, rete e robustezza

Prima versione del fork, basata su EasyProxy v2.15.18.

### Novità
- Tutte le rotte di riproduzione richiedono la password API.
- Le fonti sulla rete locale vanno ammesse in modo esplicito.
- Riviste le sessioni del pannello, i link `?sx=` e il conteggio dei tentativi. Il formato dei link non cambia.
- Convalida dei profili e degli indirizzi dei tunnel.

### Correzioni
- `/license` e `/key`: risolti errori che interrompevano la richiesta.
- Cache DNS: porta corretta e nomi locali `.home` risolti dal DNS di casa.

### Aggiornamento
- Serve un nuovo accesso al pannello.
- Variabili nuove, facoltative: `TRUSTED_PROXIES`, `ALLOWED_PRIVATE_HOSTS`, `ALLOW_PRIVATE_NETWORKS` (vedi `.env.example`).

### Note
- Immagine: `ghcr.io/lightwalker01/easyproxy:v2.15.18-h1`, solo `linux/amd64`.
- VidxGo risponde 403, come nella versione originale.
- NuvioTV non ancora provato.
