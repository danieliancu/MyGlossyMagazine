"""begin_checkout: whenever a payment is opened for a magazine, PDF or printed, wherever in the site that happens."""
from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.access.models import Payment


@receiver(post_save, sender=Payment)
def opened(sender, instance, created, **kwargs):
    if created and instance.issue_id:
        from .conversions import step

        step(instance.issue, "begin_checkout")
