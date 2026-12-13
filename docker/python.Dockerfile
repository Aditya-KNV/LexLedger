# syntax=docker/dockerfile:1
# Template for every Python service. Build from the repository root:
#   docker build -f docker/python.Dockerfile --build-arg SERVICE=retrieval-service \
#     --build-arg MODULE=retrieval_service .
# MODEL=onnx bakes the embedding model into the image, so nothing is downloaded at runtime.
ARG MODEL=none

FROM python:3.12-slim AS base
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app

FROM base AS builder
ARG SERVICE
WORKDIR /src
COPY libs/py-common/requirements.txt libs/py-common/requirements.txt
COPY services/${SERVICE}/requirements.txt services/${SERVICE}/requirements.txt
RUN python -m venv /opt/venv \
    && cd services/${SERVICE} && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt
COPY libs/py-common libs/py-common
RUN /opt/venv/bin/pip install --no-cache-dir --no-deps ./libs/py-common \
    && /opt/venv/bin/pip uninstall -y pip

FROM base AS model-none
RUN mkdir -p /opt/model

# Pinned revision and checksums: the build fails if the download differs.
FROM base AS model-onnx
RUN python - <<'PY'
import hashlib, pathlib, urllib.request
root = ("https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/"
        "1110a243fdf4706b3f48f1d95db1a4f5529b4d41/")
files = {
    "model.onnx": ("onnx/model_quint8_avx2.onnx",
                   "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21"),
    "tokenizer.json": ("tokenizer.json",
                       "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037"),
}
target = pathlib.Path("/opt/model")
target.mkdir(parents=True)
for name, (source, expected) in files.items():
    data = urllib.request.urlopen(root + source, timeout=300).read()
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected:
        raise SystemExit(f"checksum mismatch for {source}: {actual}")
    (target / name).write_bytes(data)
PY

FROM model-${MODEL} AS model

FROM base AS runtime
ARG SERVICE
ARG MODULE
# OS security fixes. A new OS_REFRESH value reruns this layer instead of reusing the cache.
ARG OS_REFRESH
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
RUN python -m pip uninstall -y pip
COPY --from=builder /opt/venv /opt/venv
COPY --from=model /opt/model /opt/model
WORKDIR /app
COPY services/${SERVICE}/${MODULE} ./${MODULE}
ENV PATH=/opt/venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_MODULE=${MODULE}
USER 10001
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn \"$APP_MODULE.main:build_app\" --factory --host 0.0.0.0 --port 8000 --no-server-header --timeout-graceful-shutdown 20"]
