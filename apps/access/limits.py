"""Rate limits and the human check.

The session and the network address are two separate signals. An address is often shared by a household or a whole
company, so its limits are wider and it never identifies anybody. Only a keyed hash of it is stored.
"""
import hashlib
import hmac
import secrets
import time

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F

from .models import RateHit


class Refused(Exception):
    def __init__(self, message, status=429, challenge=None):
        super().__init__(message)
        self.status, self.challenge = status, challenge


def _hit(key, window):
    match = {"key": key, "window": window}
    if not RateHit.objects.filter(**match).update(count=F("count") + 1):
        try:
            with transaction.atomic():
                RateHit.objects.create(**match, count=1)
        except IntegrityError:
            RateHit.objects.filter(**match).update(count=F("count") + 1)
    return RateHit.objects.values_list("count", flat=True).get(**match)


def address_hash(request):
    raw = request.META.get("REMOTE_ADDR", "")
    return hmac.new(settings.SECRET_KEY.encode(), raw.encode(), hashlib.sha256).hexdigest()[:32]


def check(request, action):
    """Count this request. Above the first threshold a human check is asked for, above the second it is refused."""
    from .owners import session_token

    per_session, per_address = settings.RATE_LIMITS[action]
    window = int(time.time() // 3600)
    mine = _hit(f"{action}:s:{session_token(request)}", window)
    theirs = _hit(f"{action}:a:{address_hash(request)}", window)
    if mine > per_session or theirs > per_address:
        raise Refused("Too many requests. Please try again in an hour.")
    suspicious = mine > per_session * settings.CHALLENGE_AT or theirs > per_address * settings.CHALLENGE_AT
    if suspicious and request.session.get("human_until", 0) < time.time():
        raise Refused("Please wait a moment while we check that you are not a robot.", 403, new_challenge(request))


def often(request, action, most):
    """Whether this address has already done it more than `most` times this hour. It asks for nothing and needs no session."""
    return _hit(f"{action}:a:{address_hash(request)}", int(time.time() // 3600)) > most


def refused_often(request, action, most):
    """Whether this address has already failed at it `most` times this hour. Only asks: `failed` counts."""
    window = int(time.time() // 3600)
    row = RateHit.objects.filter(key=f"{action}:a:{address_hash(request)}", window=window).first()
    return bool(row and row.count >= most)


def failed(request, action):
    _hit(f"{action}:a:{address_hash(request)}", int(time.time() // 3600))


def new_challenge(request):
    """Proof of work, checked locally. A service such as Turnstile can replace these two functions later."""
    challenge = {"nonce": secrets.token_hex(16), "bits": settings.CHALLENGE_BITS}
    request.session["challenge"] = challenge
    return challenge


def solve_challenge(request, answer):
    challenge = request.session.pop("challenge", None)      # one attempt for each challenge
    if not challenge or len(answer) > 40:
        return False
    digest = hashlib.sha256(f"{challenge['nonce']}:{answer}".encode()).digest()
    if int.from_bytes(digest, "big") >> (256 - challenge["bits"]):
        return False
    request.session["human_until"] = time.time() + 3600
    return True


def forget_old():
    RateHit.objects.filter(window__lt=int(time.time() // 3600) - 24).delete()
