# Stage these pinned images and a compiled interface before building offline.
# Neither target runs an installer or downloads assets.
FROM python:3.12-slim@sha256:2f17fc044b579bab302c2e8054d3a686e2cb9a83de48e70534b94cd8ebbe06a9 AS gateway
COPY backend/socket_gateway.py /opt/socket_gateway.py
USER 10001:10001
CMD ["python", "-I", "-B", "/opt/socket_gateway.py"]

# The upstream distribution supplies the matching Linux Python 3.11 dependencies.
# Keep the upstream license and branding. Run only our source and compiled assets.
FROM ghcr.io/open-webui/open-webui:main@sha256:2bdf982a60ff18c7be6c8a069405b67cf64a1b6962f41496937fae4b938641ab AS webui
USER 0
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_INDEX=1 \
    DOCKER=true \
    LOCALAI_MANAGE_OLLAMA=false \
    PYTHON_DOTENV_DISABLED=1 \
    HOME=/tmp/localai \
    HF_HOME=/tmp/localai/hf \
    XDG_CACHE_HOME=/tmp/localai/cache \
    TIKTOKEN_CACHE_DIR=/tmp/localai/tiktoken \
    SENTENCE_TRANSFORMERS_HOME=/tmp/localai/sentence-transformers \
    RAG_EMBEDDING_MODEL=nomic-embed-text \
    DATA_DIR=/app/backend/data \
    FRONTEND_BUILD_DIR=/opt/localai/build \
    TOKENIZERS_PARALLELISM=false

WORKDIR /opt/localai/backend
RUN --network=none rm -rf /app/backend /app/build \
    && install -d -m 0700 -o 10001 -g 10001 /app/backend/data /run/localai \
    && python -m pip check
COPY backend/requirements.txt ./
RUN --network=none python - <<'PY'
from importlib.metadata import version
from packaging.requirements import Requirement
for line in open('requirements.txt'):
    requirement = line.split('#', 1)[0].strip()
    if not requirement:
        continue
    package = Requirement(requirement)
    if package.marker is None or package.marker.evaluate():
        if not package.specifier.contains(version(package.name)):
            raise RuntimeError(f'Incompatible offline base image for {package}')
PY
COPY build/ /opt/localai/build/
COPY CHANGELOG.md package.json LICENSE LICENSE_HISTORY LICENSE_NOTICE /opt/localai/
COPY backend/open_webui/ ./open_webui/
RUN --network=none test -s /opt/localai/build/index.html && test -s /opt/localai/build/pyodide/pyodide.asm.wasm \
    && test -s /opt/localai/build/sandbox.html && test -s /opt/localai/build/pyodide/offline.json

USER 10001:10001
HEALTHCHECK NONE
CMD ["python", "-m", "open_webui.serve_local"]
