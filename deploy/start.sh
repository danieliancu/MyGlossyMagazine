#!/usr/bin/env bash
# On the server: the database brought up to date, then the worker and the web server side by side.
# When one of them stops, the container stops with it, and Docker starts it again.
set -e
python manage.py migrate -v 0
python manage.py runworker &
# One process with threads: each process holds about 1 GB of fonts, templates and pictures.
gunicorn config.wsgi --bind 0.0.0.0:8000 --workers 1 --threads 8 --timeout 120 --graceful-timeout 30 \
  --max-requests 2000 --max-requests-jitter 200 --access-logfile - &
trap 'kill -TERM $(jobs -p) 2>/dev/null; wait' TERM INT
wait -n
exit 1
