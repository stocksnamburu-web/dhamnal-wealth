FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# A Cloud Run job (no web server). Default: monthly sector refresh.
# Only (re)make the views: gcloud run jobs execute stock-sector --region asia-south1 --args=views
ENTRYPOINT ["python", "main.py"]
CMD ["refresh"]
