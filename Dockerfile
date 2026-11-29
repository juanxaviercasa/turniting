# Dockerfile unificado para Hugging Face Spaces (Docker SDK, 16 GB RAM gratis) y VPS/Docker
# Ejecuta ambos motores en el mismo contenedor sin conexiones externas en tiempo de ejecucion:
#   1. ai-detect (127.0.0.1:8765, ONNX int8 gpttrace-150m pre-descargado)
#   2. PurgaLocal Studio (0.0.0.0:7860, interfaz web en espanol + API REST)

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/home/user \
    HF_HOME=/home/user/.cache/huggingface \
    AI_DETECT_HOME=/home/user/.ai-detect \
    AI_DETECT_HISTORY=off \
    APP_HOST=0.0.0.0 \
    PORT=7860 \
    APP_ENV=production \
    AIDETECT_ENABLED=true \
    AIDETECT_BASE_URL=http://127.0.0.1:8765 \
    AIDETECT_DEFAULT_MODEL=gpttrace-150m \
    ZERO_RETENTION_MODE=true

# Dependencias del sistema minimas + usuario no-root UID 1000 requerido por Hugging Face Spaces
RUN apt-get update && apt-get install -y --no-install-recommends \
      git ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -m -u 1000 user \
    && pip install --no-cache-dir uv

WORKDIR /app

# 1. Instalar PurgaLocal Studio en /app/.venv
COPY pyproject.toml uv.lock* README.md ./
COPY rules ./rules
COPY src ./src
COPY docker/start.sh /app/docker/start.sh

RUN sed -i 's/\r$//' /app/docker/start.sh && chmod +x /app/docker/start.sh \
    && (uv sync --frozen --no-dev || uv sync --no-dev)

# 2. Instalar detector neuronal local ai-detect (rueda PyTorch CPU + ONNX) en venv separado
#    y pre-descargar gpttrace-150m (151 MB) en build para ejecucion 100% offline en runtime
ARG INSTALL_NEURAL_DETECTOR=true
ARG NEURAL_MODEL=gpttrace-150m

RUN if [ "$INSTALL_NEURAL_DETECTOR" = "true" ]; then \
      python3 -m venv /opt/aidetect-venv && \
      /opt/aidetect-venv/bin/pip install --no-cache-dir \
        "git+https://github.com/houtini-ai/ai-detect.git" \
        --extra-index-url https://download.pytorch.org/whl/cpu && \
      mkdir -p "${HF_HOME}" "${AI_DETECT_HOME}" && \
      /opt/aidetect-venv/bin/ai-detect download "${NEURAL_MODEL}" ; \
    fi \
    && chown -R user:user /app /home/user /opt/aidetect-venv 2>/dev/null || chown -R user:user /app /home/user

USER user

EXPOSE 7860

CMD ["/app/docker/start.sh"]
