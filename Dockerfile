# Monolithic Dockerfile for EasyProxy
# Optimized EasyProxy runtime
# Compatible with AMD64 and ARM64 (Oracle VPS)

# Immagini base fissate: Dependabot propone le nuove ogni mese. Cambiarle
# rinnova anche i pacchetti Debian installati qui sotto.
FROM node:26-bookworm-slim@sha256:91800df00693b328158b9ed5ed77eb28d63afdba500fed37789eed57dc17e214 AS nodebin

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

# 1. Environment Settings
WORKDIR /app
ENV PYTHONUNBUFFERED=1

RUN apt-get -o Acquire::Retries=5 update && apt-get -o Acquire::Retries=5 install -y --no-install-recommends \
    curl \
    git \
    jq \
    wireguard-tools \
    tor \
    tor-geoipdb \
    tar \
    nodejs \
    node-undici \
    netcat-openbsd \
    procps \
    ffmpeg \
    fonts-dejavu \
    chromium \
    chromium-common \
    chromium-driver \
    xvfb \
    xauth \
    dumb-init \
    ca-certificates \
    libatomic1 \
    && rm -rf /var/lib/apt/lists/*

# Debian bookworm ships Node 18; the runners rely on modern ESM behaviour. Use the official Node 26 binary (Node 22 is
# also blocked by some providers' TLS fingerprint checks).
COPY --from=nodebin /usr/local/bin/node /usr/local/bin/node
RUN node --version

# FlareSolverr is part of this image, but EasyProxy starts it only on-demand
# when VixSrc returns a Cloudflare challenge. The commit is the v3.5.2 tag;
# its libraries are pinned in docker/flaresolverr/requirements.txt.
ARG FLARESOLVERR_COMMIT=93125d6ea6956906c8dfa29e169b2dc67d993dc3
COPY docker/flaresolverr/requirements.txt /tmp/flaresolverr-requirements.txt
RUN set -eux; \
    git init -q /opt/flaresolverr; \
    cd /opt/flaresolverr; \
    for attempt in 1 2 3 4 5; do \
        git fetch -q --depth 1 https://github.com/FlareSolverr/FlareSolverr.git "${FLARESOLVERR_COMMIT}" && break; \
        test "$attempt" -lt 5; \
        sleep $((attempt * 5)); \
    done; \
    git checkout -q FETCH_HEAD; \
    test "$(git rev-parse HEAD)" = "${FLARESOLVERR_COMMIT}"; \
    rm -rf .git; \
    pip install --no-cache-dir --retries 10 --require-hashes -r /tmp/flaresolverr-requirements.txt; \
    rm /tmp/flaresolverr-requirements.txt

# WARP config generator and stable userspace SOCKS5 relay.
# The generator is used only on first startup when /data/warp.conf does not
# exist. Checksums live here: change them together with the versions.
ARG WARP_GENERATOR_COMMIT=d4616f154d654d5c159c193432159240c96614bb
ARG WARP_GENERATOR_SHA256=3ce92049edd8b709e157893cd1ebee2b534cdd5a9f07f8b66811881379e31268
ARG WIREPROXY_VERSION=1.1.3
RUN set -eux; \
    arch="$(dpkg --print-architecture)"; \
    case "$arch" in \
        amd64) wireproxy_arch="amd64"; wireproxy_sha256="e88c1d090740373fc606c1bafd81d9a5eadc642cce5667616e20e9d7a444f51c" ;; \
        arm64) wireproxy_arch="arm64"; wireproxy_sha256="370e00bd2167960d1ecd1c3c1439715bbaa94a0a110a2040468670c9af6021b6" ;; \
        armhf) wireproxy_arch="arm"; wireproxy_sha256="19bbc5571f8f7a00e35f6f0d653201f25de2ce1a25659e4a45fb9e00929c954c" ;; \
        *) echo "Unsupported architecture for wireproxy: $arch" >&2; exit 1 ;; \
    esac; \
    download() { curl -fL --retry 5 --retry-delay 5 --retry-all-errors --connect-timeout 20 "$1" -o "$2"; echo "$3  $2" | sha256sum -c -; }; \
    download "https://raw.githubusercontent.com/lanrat/wireguard-warp-generator/${WARP_GENERATOR_COMMIT}/scripts/warp-register.sh" /usr/local/bin/warp-register "${WARP_GENERATOR_SHA256}"; \
    chmod 700 /usr/local/bin/warp-register; \
    download "https://github.com/windtf/wireproxy/releases/download/v${WIREPROXY_VERSION}/wireproxy_linux_${wireproxy_arch}.tar.gz" /tmp/wireproxy.tar.gz "${wireproxy_sha256}"; \
    tar -xzf /tmp/wireproxy.tar.gz -C /usr/local/bin wireproxy; \
    chmod +x /usr/local/bin/wireproxy; \
    rm -f /tmp/wireproxy.tar.gz; \
    mkdir -p /etc/wireguard

# 2. EasyProxy Dependencies
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --retries 10 --require-hashes -r requirements.txt
# 3. Environment Settings
ENV PYTHONPATH=/app
ENV FLARESOLVERR_DIR=/opt/flaresolverr
ENV FLARESOLVERR_LOG_LEVEL=error

# Copia esplicita
COPY . .

# Windows checkouts may carry CRLF into shell scripts; Linux must execute LF.
RUN sed -i 's/\r$//' entrypoint.sh scripts/wireproxy_ctl.sh

# Node's ESM resolver does not search Debian's global module directory for a
# bare import. Expose the apt-installed undici package from the app module
# tree so the Cinejoy runner can use HTTP ProxyAgent when WARP is selected.
RUN mkdir -p /app/node_modules \
    && ln -s /usr/share/nodejs/undici /app/node_modules/undici

# FlareSolverr uses this Docker marker to avoid downloading an
# undetected_chromedriver binary for the wrong CPU architecture. Debian's
# chromedriver comes from the same package set as Chromium above.
RUN ln -sf "$(command -v chromedriver)" /app/chromedriver

RUN chmod +x entrypoint.sh scripts/wireproxy_ctl.sh

# 5. Metadata & Ports
LABEL org.opencontainers.image.title="EasyProxy Monolith"
LABEL org.opencontainers.image.description="All-in-one HLS Proxy with integrated CF Turnstile Solver"
# Fork release, e.g. v2.15.21-h4. Set by the publishing workflows.
ARG FORK_VERSION=""
ENV EASYPROXY_FORK_VERSION=${FORK_VERSION}
EXPOSE 7860
VOLUME ["/data"]
# Only the server itself: WARP restarts on its own, and a broken site is not a broken
# EasyProxy. When WARP does not connect, the start can take about three minutes.
HEALTHCHECK --interval=30s --timeout=10s --retries=3 --start-period=4m --start-interval=5s \
    CMD curl -fsS -o /dev/null --max-time 5 "http://127.0.0.1:${PORT:-7860}/health"

# 6. Execution
ENTRYPOINT ["/bin/bash", "/app/entrypoint.sh"]
