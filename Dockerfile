# Stage 1: build the gba2cia command-line tool from a pinned upstream commit.
FROM rust:1-trixie AS tool
ARG GBA2CIA_REPO=https://github.com/lxwiq/gba-to-3ds-cia
ARG GBA2CIA_REF=189f34752d83aaa386b621781d024e0e7b6df94d
WORKDIR /src
RUN git init -q . && git remote add origin "$GBA2CIA_REPO" \
    && git fetch -q --depth 1 origin "$GBA2CIA_REF" && git checkout -q FETCH_HEAD
RUN cargo build --release --locked -p gba2cia

# Stage 2: the vcinject engine (Virtual Console banners and the other consoles) and the two 3DS
# tools it drives (makerom and bannertool), built from the revisions vcinject pins.
FROM python:3.13-slim-trixie AS vc
ARG VCINJECT_REPO=https://github.com/DeltaGemini/vcinject
ARG VCINJECT_REF=80f9f9c20a0fefd13d5d2086e67f5f97b5e39dd0
RUN apt-get update && apt-get install -y --no-install-recommends git build-essential ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN git init -q . && git remote add origin "$VCINJECT_REPO" \
    && git fetch -q --depth 1 origin "$VCINJECT_REF" && git checkout -q FETCH_HEAD
RUN VCINJECT_BIN_DIR=/out/bin bash scripts/build-tools.sh \
    && pip wheel --no-deps -w /out/wheels .

# Stage 3: the web app.
FROM python:3.13-slim-trixie

# Pick up Debian security fixes released after the base image was built.
# fonts-dejavu-core: vcinject draws the Virtual Console plate text with it.
# sox (with its MP3 reader): banner sounds given as .mp3, .ogg or .flac are converted with it.
RUN apt-get update && apt-get -y upgrade && apt-get install -y --no-install-recommends fonts-dejavu-core \
       sox libsox-fmt-base libsox-fmt-mp3 \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    VCINJECT_DATA_DIR=/data/vcinject RETRO_DATA_DIR=/data RETRO_INSTALL_KIND=docker

WORKDIR /app
COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY --from=tool /src/target/release/gba2cia /usr/local/bin/gba2cia
# Upstream's licence and third-party notices travel with its binary.
COPY --from=tool /src/LICENSE /usr/share/licenses/gba2cia/LICENSE
COPY --from=tool /src/NOTICE.md /usr/share/licenses/gba2cia/NOTICE.md

COPY --from=vc /out/bin/makerom /out/bin/bannertool /usr/local/bin/
COPY --from=vc /out/wheels /tmp/wheels
RUN pip install /tmp/wheels/vcinject-*.whl && rm -rf /tmp/wheels

COPY pyproject.toml README.md LICENSE NOTICE.md ./
COPY nsui ./nsui
RUN pip install --no-deps . \
    && rm -rf build nsui.egg-info \
    && pip uninstall -y setuptools wheel pip \
    && useradd --system --uid 10001 --home /app nsui \
    && mkdir -p /data && chown nsui /data

USER nsui
EXPOSE 8080
HEALTHCHECK --interval=60s --timeout=5s --start-period=10s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4)"
CMD ["python", "-m", "nsui"]
