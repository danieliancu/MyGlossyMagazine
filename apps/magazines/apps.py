from django.apps import AppConfig


class MagazinesConfig(AppConfig):
    name = "apps.magazines"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from . import checks  # noqa: F401  the layouts against the rules, reported at start
