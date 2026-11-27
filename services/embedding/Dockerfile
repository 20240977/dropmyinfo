# DropMyInfo 임베딩 서비스: sentence-transformers(CPU). 인터넷 없이 마운트된 모델(/models)만 읽는다.
FROM python:3.12.15-slim-bookworm
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/*
ENV PIP_NO_CACHE_DIR=1 \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    HF_HOME=/tmp/hf \
    OMP_NUM_THREADS=8
# CPU 전용 torch (CUDA 휠 제외로 이미지 크기를 줄인다)
RUN pip install --upgrade pip setuptools==84.2.1 wheel==0.48.0 \
 && pip install --index-url https://download.pytorch.org/whl/cpu torch==2.14.1 \
 && pip install sentence-transformers==6.3.0 transformers==5.22.2 fastapi==0.162.5 uvicorn==0.54.0 "jaraco.context>=6.1.2" \
 && pip uninstall -y pip
WORKDIR /app
COPY app.py eval_models.py ./
RUN useradd --create-home --uid 10003 embed
USER embed
EXPOSE 8200
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8200", "--workers", "1"]
