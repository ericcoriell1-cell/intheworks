# One image for every collector. Railway runs it per service with a different start command and cron.
FROM ubuntu:24.04

# OCR stack (free, open source): Tesseract + Ghostscript for OCRmyPDF; pdfium comes from pip.
# OCRmyPDF itself is installed from pip into a venv (the apt package lags behind).
RUN apt-get update \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      python3 python3-venv ca-certificates tesseract-ocr tesseract-ocr-eng ghostscript pngquant unpaper \
 && rm -rf /var/lib/apt/lists/* \
 && python3 -m venv /opt/venv
ENV PATH=/opt/venv/bin:$PATH PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY collectors ./collectors
COPY config ./config

# Each Railway service overrides this with its own command, e.g. "python -m collectors run ut-pmn".
CMD ["python", "-m", "collectors", "list"]
