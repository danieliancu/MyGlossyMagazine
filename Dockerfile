FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONUTF8=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000
# The same as start.ps1: migrate, then the worker and the web page together.
CMD ["sh", "-c", "python manage.py migrate -v 0 && (python manage.py runworker &) && exec python manage.py runserver 0.0.0.0:8000 --noreload"]
