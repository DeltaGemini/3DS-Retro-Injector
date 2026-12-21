# Stage 1: build the gba2cia command-line tool from a pinned upstream commit.
FROM rust:1-bookworm AS tool
ARG GBA2CIA_REPO=https://github.com/lxwiq/gba-to-3ds-cia
ARG GBA2CIA_REF=189f34752d83aaa386b621781d024e0e7b6df94d
WORKDIR /src
RUN git init -q . && git remote add origin "$GBA2CIA_REPO" \
    && git fetch -q --depth 1 origin "$GBA2CIA_REF" && git checkout -q FETCH_HEAD
RUN cargo build --release --locked -p gba2cia

# Stage 2: the web app.
FROM python:3.13-slim-bookworm

# Pick up Debian security fixes released after the base image was built.
RUN apt-get update && apt-get -y upgrade && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY --from=tool /src/target/release/gba2cia /usr/local/bin/gba2cia
# Upstream's licence and third-party notices travel with its binary.
COPY --from=tool /src/LICENSE /usr/share/licenses/gba2cia/LICENSE
COPY --from=tool /src/NOTICE.md /usr/share/licenses/gba2cia/NOTICE.md

COPY pyproject.toml README.md LICENSE NOTICE.md ./
COPY nsui ./nsui
RUN pip install --no-deps . \
    && rm -rf build nsui.egg-info \
    && pip uninstall -y setuptools wheel pip \
    && useradd --system --uid 10001 --home /app nsui

USER nsui
EXPOSE 8080
HEALTHCHECK --interval=60s --timeout=5s --start-period=10s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=4)"
CMD ["python", "-m", "nsui"]
