FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOST=0.0.0.0
WORKDIR /app

COPY LICENSE requirements-dashboard.txt ./
RUN python -m pip install --no-cache-dir -r requirements-dashboard.txt

COPY dashboard/app.py dashboard/style.css ./dashboard/
COPY src/public_dashboard_data.py ./src/
COPY data/public/aggregates.csv data/public/hourly.csv data/public/metadata.json ./data/public/

CMD ["python", "dashboard/app.py"]
