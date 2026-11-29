FROM python:3.11-slim

ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
# El modelo de embeddings se descarga fuera de /root para que lo pueda leer el usuario de la aplicación
ENV HF_HOME=/opt/huggingface
ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update && apt-get install -y \
    libgbm-dev \
    libnss3 \
    libasound2 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt constraints.txt ./
# PyTorch sin CUDA: el servidor no tiene GPU y la versión con CUDA ocupa unos 10 GB más
RUN pip install --no-cache-dir torch==2.14.1 --index-url https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir -r requirements.txt -c constraints.txt
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('intfloat/multilingual-e5-small')"
ENV HF_HUB_OFFLINE=1

RUN playwright install --with-deps chromium

# La aplicación no se ejecuta como root. El UID es el del primer usuario de un servidor Linux,
# que suele ser el dueño de la carpeta SiteWhisper montada como volumen: así puede escribir en ella
ARG APP_UID=1000
RUN useradd --create-home --uid ${APP_UID} sitewhisper

COPY --chown=sitewhisper . .

USER sitewhisper

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
