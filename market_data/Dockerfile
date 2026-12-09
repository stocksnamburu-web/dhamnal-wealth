FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Web service (daily prices, snapshots). The backfill job runs: python main.py daily --backfill
CMD exec gunicorn --bind :$PORT --workers 1 --timeout 3600 main:app
