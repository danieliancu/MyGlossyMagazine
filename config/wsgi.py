"""The entry point for a web server such as gunicorn: `gunicorn config.wsgi`."""
import logging
import os
import time
from wsgiref.util import setup_testing_defaults

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
application = get_wsgi_application()


def warm(path="/"):
    """The server asks itself for the first page before anyone else does: the code, the layouts, the designs and the files
    the page names are loaded then, so no visitor waits for them after a deploy or a restart. It goes through every layer as
    a visitor's would; with a cookie, so it is never counted as a visit."""
    environ = {"PATH_INFO": path, "HTTP_HOST": "localhost", "HTTP_COOKIE": "warm=1", "HTTP_ACCEPT_ENCODING": "gzip"}
    setup_testing_defaults(environ)
    started, answer = time.monotonic(), []
    try:
        body = application(environ, lambda status, headers, *_: answer.append(status))
        for _ in body:
            pass
        getattr(body, "close", lambda: None)()
        logging.getLogger(__name__).warning("warmed %s: %s in %.1f s", path, answer[0] if answer else "?", time.monotonic() - started)
    except Exception:                      # never keeps the server from starting
        logging.getLogger(__name__).exception("warming %s failed", path)


if os.environ.get("WARM", "1") == "1":
    warm()
    warm("/new/")          # the page to make a magazine: what each look needs at least, worked out once here
