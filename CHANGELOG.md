# Changelog

Versioni del fork, dalla più recente. Il formato è `vX.Y.Z-hN`: `X.Y.Z` è la versione di EasyProxy su cui si basa, `N` il numero progressivo del fork.

Ogni PR che cambia il comportamento aggiunge la propria voce. Il workflow "Release" legge da qui titolo e note: la sezione deve iniziare con `## vX.Y.Z-hN: titolo`.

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
