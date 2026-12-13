FROM python:3.12-slim AS builder
ENV POETRY_VERSION=1.8.2 \
    POETRY_NO_INTERACTION=1 \
    POETRY_VIRTUALENVS_IN_PROJECT=true \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN apt-get update && apt-get install --yes --no-install-recommends git build-essential autoconf automake libtool pkg-config libffi-dev && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir "poetry==${POETRY_VERSION}"
COPY pyproject.toml poetry.lock ./
RUN poetry install --only main --no-root --no-ansi
RUN .venv/bin/python -c "from acorn.acorn import Acorn; assert callable(getattr(Acorn, 'default_handle', None)), 'Update safebox-acorn and poetry.lock: default_handle is required'"

RUN .venv/bin/python -c "from acorn.acorn import Acorn; assert callable(getattr(Acorn, 'quote_ecash_transfer', None)), 'Update safebox-acorn and poetry.lock: sender-paid fee quotes are required'"

# Match the native revision and pure-signature profiles used by Spurline.
FROM builder AS pq-builder
RUN apt-get update \
    && apt-get install -y --no-install-recommends cmake ninja-build libssl-dev coreutils \
    && rm -rf /var/lib/apt/lists/*
ARG LIBOQS_REF=5a1a854b0dc9f2141bdc771c555ee60c37950183
RUN git init /tmp/liboqs \
    && git -C /tmp/liboqs remote add origin https://github.com/open-quantum-safe/liboqs.git \
    && GIT_TERMINAL_PROMPT=0 timeout --kill-after=30s 600s \
       git -C /tmp/liboqs -c http.lowSpeedLimit=1024 -c http.lowSpeedTime=60 \
       fetch --depth=1 --no-tags origin "${LIBOQS_REF}" \
    && git -C /tmp/liboqs checkout --detach FETCH_HEAD \
    && test "$(git -C /tmp/liboqs rev-parse HEAD)" = "${LIBOQS_REF}"
RUN cmake -S /tmp/liboqs -B /tmp/liboqs/build -G Ninja \
       -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=ON -DOQS_BUILD_ONLY_LIB=ON \
       -DOQS_USE_OPENSSL=ON '-DOQS_MINIMAL_BUILD=SIG_ml_dsa_44;SIG_ml_dsa_65;SIG_ml_dsa_87;KEM_ml_kem_768;SIG_slh_dsa_pure_sha2_128s;SIG_slh_dsa_pure_sha2_128f;SIG_slh_dsa_pure_sha2_192s;SIG_slh_dsa_pure_sha2_192f;SIG_slh_dsa_pure_sha2_256s;SIG_slh_dsa_pure_sha2_256f;SIG_slh_dsa_pure_shake_128s;SIG_slh_dsa_pure_shake_128f;SIG_slh_dsa_pure_shake_192s;SIG_slh_dsa_pure_shake_192f;SIG_slh_dsa_pure_shake_256s;SIG_slh_dsa_pure_shake_256f' \
       -DCMAKE_INSTALL_PREFIX=/opt/liboqs \
    && cmake --build /tmp/liboqs/build --parallel 4 \
    && cmake --install /tmp/liboqs/build

FROM python:3.12-slim AS runtime
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OPENETR_LIBOQS_PATH=/opt/liboqs/lib/liboqs.so
WORKDIR /app
RUN useradd --uid 10001 --create-home oakgate && install -d -o oakgate -g oakgate -m 700 /app/data
COPY --from=builder /app/.venv /app/.venv
COPY --from=pq-builder /opt/liboqs /opt/liboqs
COPY app ./app
COPY pos ./pos
COPY assets/branding/oakgate-logo-flat.png ./assets/branding/oakgate-logo-flat.png
USER oakgate
RUN python -c "from stroma.pq import PQBackend; from stroma.event_algorithms import ALGORITHMS; [PQBackend('/opt/liboqs/lib/liboqs.so', algorithm=a) for a in ALGORITHMS if a != 'schnorr']"
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers", "--no-access-log", "--loop", "asyncio"]
