FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONUTF8=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
# The site's files gathered once, for whitenoise to serve; the key is only for this step.
RUN DJANGO_SECRET_KEY=build DEBUG=0 python manage.py collectstatic --noinput -v 0

EXPOSE 8000
# On the server (Coolify): migrate, then the worker and gunicorn side by side, see deploy/start.sh.
# /app/data must be a persistent volume: the database, the photos and the orders are there.
CMD ["bash", "deploy/start.sh"]
