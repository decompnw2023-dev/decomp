# «Калькулятор подбора» для n8n. Сборка из корня репозитория: docker compose build podbor
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir pyyaml
COPY src ./src
COPY config ./config
ENV PYTHONPATH=/app/src PYTHONUNBUFFERED=1 STATE_DIR=/data/state PORT=8000
RUN useradd -r -u 10001 kross && mkdir -p /data/state && chown -R kross /data
USER kross
CMD ["python", "-m", "kross.service"]
