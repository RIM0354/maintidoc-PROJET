# Image unique pour l'API et le bot. WITH_MODELS=1 installe aussi les dépendances du RAG (torch, LlamaIndex...)
# pour le vrai workflow de l'étape 3 ; par défaut, image légère avec la doublure.
FROM python:3.12-slim
ARG WITH_MODELS=0
WORKDIR /app
COPY requirements.txt requirements-api.txt ./
RUN pip install --no-cache-dir -r requirements-api.txt \
 && if [ "$WITH_MODELS" = "1" ]; then \
      apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/* \
      && pip install --no-cache-dir -r requirements.txt; fi   # libgl1 : OpenCV, utilisé par l'OCR local
COPY maintidoc ./maintidoc
COPY config ./config
COPY scripts ./scripts
COPY prompts ./prompts
# BM25 (finetune/dataset.py) sert à la recherche hybride quand MAINTIDOC_FUSION=1
COPY finetune ./finetune
RUN useradd --create-home maintidoc && mkdir -p /app/data && chown maintidoc /app/data
USER maintidoc
ENV PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["uvicorn", "maintidoc.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
