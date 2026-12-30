"""The end of an account, the same from its own Settings and from the admin: the magazines, their photographs and the account
go at once. Of what was bought only the figures stay, without a name."""
from apps.jobs.models import Job
from apps.library.expiry import delete_magazine
from apps.magazines.models import Issue
from apps.orders import payments
from apps.orders.models import Order
from apps.orders.production import forget, holding

from .models import Payment

BOUGHT = [Payment.PAID, Payment.REFUNDED]


def why_kept(user):
    """Why it cannot be closed now, in words for its owner, or nothing."""
    if user.is_staff:
        return "An account of the administration cannot be deleted here."
    if Job.objects.filter(issue__owner=user, status__in=[Job.QUEUED, Job.RUNNING]).exists():
        return "One of your magazines is being composed. Delete the account when it is ready."
    if holding(payment__user=user):
        return "A printed magazine is on order. You can delete the account when it is on its way."
    return ""


def close_account(user):
    payments.leave(user=user)
    forget(user)
    for issue in Issue.objects.filter(owner=user):
        if issue.origin == "upload":
            delete_magazine(issue)
        else:                                       # its photographs are in a folder of this computer: not ours to delete
            Issue.objects.filter(pk=issue.pk).update(owner=None)
    mine = Payment.objects.filter(user=user)
    Order.objects.filter(payment__in=mine.exclude(state__in=BOUGHT)).delete()
    mine.exclude(state__in=BOUGHT).delete()
    mine.update(title="", user=None)
    user.delete()
