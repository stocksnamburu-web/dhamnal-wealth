FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Web service. APP_MODULE=main (daily prices, snapshots; default) or intraday (1-minute candles).
# The backfill jobs run: python main.py daily --backfill / python intraday.py backfill --days N
CMD exec gunicorn --bind :$PORT --workers 1 --timeout 3600 ${APP_MODULE:-main}:app
