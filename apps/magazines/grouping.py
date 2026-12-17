"""Which photographs to use, and in which order. Pure functions on composer.Pic."""

MIN_RELEVANCE = 2.5        # the AI's score below which a photograph is left aside when there are enough others
MIN_SHARPNESS = 8
TWIN_BITS = 6              # of 64: near duplicates


def reading_order(pics):
    """By the moment of capture when it is known. Otherwise pictures of the same surroundings are brought together,
    in the order in which those first appear."""
    if any(p.taken for p in pics):
        return sorted(pics, key=lambda p: (0, p.taken, p.name) if p.taken else (1, 0, p.name))
    first = {}
    for i, p in enumerate(pics):
        first.setdefault(p.setting or f"#{i}", i)
    return sorted(pics, key=lambda p: first.get(p.setting, pics.index(p)))     # stable


def twins(a, b):
    if not a.dhash or not b.dhash or abs(a.aspect - b.aspect) > 0.05:
        return False
    return (int(a.dhash, 16) ^ int(b.dhash, 16)).bit_count() <= TWIN_BITS


def quality(pic):
    score = pic.relevance if pic.relevance is not None else 5
    return score + min(pic.sharpness, 200) / 100 + min(pic.width * pic.height / 12e6, 1)


def set_aside(pics, keep=()):
    """(good, spare): spare holds near duplicates and weak pictures, best first. `keep` are never set aside."""
    good, spare = [], []
    # Blurred means far softer than the others: a whole series taken in fog is not set aside.
    blurred = min(MIN_SHARPNESS, sorted(p.sharpness for p in pics)[len(pics) // 2] / 3) if pics else 0
    for p in sorted(pics, key=lambda p: (p.id not in keep, -quality(p))):
        weak = (p.relevance is not None and p.relevance < MIN_RELEVANCE) or p.sharpness < blurred
        if p.id not in keep and (weak or any(twins(p, q) for q in good)):
            spare.append(p)
        else:
            good.append(p)
    order = {p.id: i for i, p in enumerate(pics)}
    return sorted(good, key=lambda p: order[p.id]), spare
