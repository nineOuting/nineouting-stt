# syntax=docker/dockerfile:1.7
FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS native
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
 && apt-get install -y --no-install-recommends build-essential ca-certificates \
 && rm -rf /var/lib/apt/lists/*
RUN python - <<'FETCH'
import hashlib,urllib.request
url='https://www.sqlite.org/2026/sqlite-autoconf-3540100.tar.gz'
data=urllib.request.urlopen(url).read()
assert hashlib.sha3_256(data).hexdigest()=='b6ced585c750916b1052667239a12c25a7ff34e7f06e1e6e01ecb0427657d9c4'
open('/tmp/sqlite.tar.gz','wb').write(data)
FETCH
RUN mkdir /tmp/sqlite && tar -xzf /tmp/sqlite.tar.gz -C /tmp/sqlite --strip-components=1
WORKDIR /tmp/sqlite
RUN ./configure --prefix=/usr/local --enable-fts5 --enable-session \
 && make -j4 && make install && ldconfig
WORKDIR /
RUN rm -rf /tmp/sqlite /tmp/sqlite.tar.gz
ENV LD_LIBRARY_PATH=/usr/local/lib

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MALLOC_ARENA_MAX=2

# Keep the same Debian release and apply available stable security updates.
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 1) 의존성 (requirements.txt가 바뀔 때만 다시 깔림)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 2) 모델 약 160MB (모델이 바뀔 때만 다시 받음). 공식 배포처에서 받고 SHA-256을 확인함
#    받는 스크립트가 envfile을 쓰므로 그 파일만 먼저 넣음
COPY app/envfile.py app/envfile.py
COPY tools/download_models.py tools/download_models.py
RUN python tools/download_models.py

# 3) 코드 (커밋마다 바뀌는 부분이라 맨 뒤)
COPY app/ app/
COPY tools/ tools/


RUN mkdir -p /app/transcripts && chown 10001:10001 /app/transcripts


FROM ubuntu:24.04@sha256:562111b88caa79c71391c0c4d3c2114a7d5c35915c20561fd893cb1e07929e6b AS runtime-builder
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
 && apt-get install -y --no-install-recommends ca-certificates tzdata libc6 \
    libssl3t64 libbz2-1.0 libffi8 libgcc-s1 libgomp1 libstdc++6 zlib1g liblzma5 \
    libdb5.3t64 libgdbm6t64 libgdbm-compat4t64 libcrypt1 \
 && rm -rf /var/lib/apt/lists/*
COPY --from=native /usr/local/ /usr/local/
ENV PATH=/usr/local/bin:$PATH LD_LIBRARY_PATH=/usr/local/lib
# Package installation belongs to the build stage, not the service runtime.
RUN python -m pip uninstall --yes pip \
 && python -c "import pathlib, shutil, sysconfig; shutil.rmtree(pathlib.Path(sysconfig.get_path('stdlib')) / 'ensurepip')"
COPY collect_runtime.py /tmp/collect_runtime.py
RUN python /tmp/collect_runtime.py

FROM scratch
COPY --from=runtime-builder /runtime/ /
COPY --from=runtime-builder /usr/local/ /usr/local/
COPY --from=native /app/ /app/
ENV PATH=/usr/local/bin:/usr/bin:/bin PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    LD_LIBRARY_PATH=/usr/local/lib HOME=/tmp SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt
WORKDIR /app
USER 10001:10001
ENV WS_HOST=0.0.0.0 STT_HOST=127.0.0.1 MALLOC_ARENA_MAX=2
EXPOSE 8770
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8770/health',timeout=4)"]
CMD ["python", "app/server.py", "--input", "ws", "--no-alt", "--no-diar"]
