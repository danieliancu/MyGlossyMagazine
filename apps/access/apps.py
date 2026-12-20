from django.apps import AppConfig


class AccessConfig(AppConfig):
    name = "apps.access"

    def ready(self):
        from django.core.servers.basehttp import WSGIServer

        # A page asks for dozens of files at once and, through a tunnel, each on a connection of its own. With the ten that
        # may wait by default some were refused, so a phone got the page without its style sheet or its scripts.
        WSGIServer.request_queue_size = 256
