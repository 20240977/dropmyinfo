# DropMyInfo OCR 서비스: Tesseract(한국어+영어, tessdata_best) HTTP 래퍼. 내부 네트워크에서만 동작한다.
FROM python:3.12.15-slim-bookworm
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && apt-get install -y --no-install-recommends tesseract-ocr curl ca-certificates \
 && rm -rf /var/lib/apt/lists/*

# 정확도가 높은 tessdata_best 모델을 받아 해시로 검증한다 (기본 패키지 모델은 한글·숫자 혼합 인식이 약함)
ENV TESSDATA_PREFIX=/opt/tessdata
RUN mkdir -p /opt/tessdata \
 && curl -fsSL -o /opt/tessdata/kor.traineddata https://github.com/tesseract-ocr/tessdata_best/raw/main/kor.traineddata \
 && curl -fsSL -o /opt/tessdata/eng.traineddata https://github.com/tesseract-ocr/tessdata_best/raw/main/eng.traineddata \
 && echo "f888d4038348a0c3d25151e7f452bda0d74ca275b18cab146798bcbb94084fff  /opt/tessdata/kor.traineddata" | sha256sum -c - \
 && echo "8280aed0782fe27257a68ea10fe7ef324ca0f8d85bd2fd145d1c2b560bcb66ba  /opt/tessdata/eng.traineddata" | sha256sum -c -
# tsv 출력 설정(configs/tsv)과 방향 감지 모델을 같은 폴더로 복사한다
RUN cp -r /usr/share/tesseract-ocr/5/tessdata/configs /usr/share/tesseract-ocr/5/tessdata/tessconfigs /opt/tessdata/ \
 && if [ -f /usr/share/tesseract-ocr/5/tessdata/osd.traineddata ]; then cp /usr/share/tesseract-ocr/5/tessdata/osd.traineddata /opt/tessdata/; fi

# 외부 이미지를 직접 디코딩하므로 Pillow 보안 수정판을 쓴다(Phase 43). pip·setuptools·wheel도 올린다
RUN pip install --no-cache-dir --upgrade pip setuptools==84.2.1 wheel==0.48.0 \
 && pip install --no-cache-dir fastapi==0.162.5 uvicorn==0.54.0 pillow==13.0.0 \
 && pip uninstall -y pip
WORKDIR /app
COPY app.py .
RUN useradd --create-home --uid 10002 ocr
USER ocr
EXPOSE 8100
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8100", "--workers", "2"]
