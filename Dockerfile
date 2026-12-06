# Govee LAN Bridge — container image (design §3).
#
# Host networking is REQUIRED, not optional: Govee discovery uses UDP
# multicast (239.255.255.250:4001) and control uses UDP to port 4003.
# A bridged container network cannot receive the multicast replies, so
# discovery would find zero lights. Host mode also keeps the port
# mapping trivial: the bridge is on :8055 of the host.
#
# aubio (beat analysis) needs libsndfile at runtime, and there is no
# prebuilt aubio 0.4.9 wheel for Python 3.12, so pip builds it from
# source — that needs a compiler and pkg-config (plus libsndfile1-dev
# and libfftw3-dev so the build finds sndfile/FFTW support). Proven
# 3 Dec 2026: the build fails without them (gcc: No such file).

FROM python:3.12-slim

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libsndfile1 build-essential pkg-config libsndfile1-dev libfftw3-dev \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
# aubio 0.4.9 builds from source (no cp312 wheel) and its setup.py
# requires numpy at build time. pip's build isolation would install
# numpy 2 into the build env, so install numpy 1.x first, then build
# the rest against it without isolation. --no-build-isolation needs
# the build backend present in the image, so setuptools + wheel ride
# along with the numpy install. One more wrinkle: aubio's ufuncs.c
# passes non-const npy_intp* where the headers want const, and the
# base image's GCC 14 turns that warning into an error by default —
# the CFLAGS downgrades it back to a warning. The mismatch is benign
# (aubio's ufunc loops only read dimensions/steps). Proven 5 Dec 2026
# in a clean Python 3.12 env: this exact sequence builds aubio 0.4.9
# against numpy 1.26.4, both with and without GCC 14's default.
RUN pip install --no-cache-dir "numpy>=1.26,<2" setuptools wheel \
    && CFLAGS="-Wno-error=incompatible-pointer-types" pip install --no-cache-dir --no-build-isolation -r requirements.txt

COPY bridge.py ma_client.py music_sync.py presets.py version.py \
     auto_choreo.py custom_scenes.py emergency.py layout.py \
     patterns.py plexamp.py preview.py scheduler.py \
     sequence_engine.py sequence_sharing.py sequences.py \
     segments.py show_state.py shows.py transitions.py .
COPY audio ./audio
COPY static ./static
COPY docs ./docs
# Holiday content packs (content/christmas, halloween, july4th):
# shipped in the image so the packs travel with the release. The
# bridge does not read them at startup — a pack is imported through
# the API from a checkout (POST /api/sequences/import). Note
# .dockerignore excludes *.md, so the pack READMEs and the
# markdown design docs are not in the image; only the JSON packs
# and the docs/site HTML the bridge serves at /docs are.
COPY content ./content

# Rooms, zones, presets, Spotify tokens and analysis cache persist here
# (mount a volume over it).
VOLUME /app/data

EXPOSE 8055

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8055/api/status', timeout=4)"

CMD ["python", "bridge.py"]
