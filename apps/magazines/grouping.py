"""Which photographs to use, and in which order. Pure functions on composer.Pic."""

MIN_RELEVANCE = 2.5        # the AI's score below which a photograph is left aside when there are enough others
MIN_SHARPNESS = 8
TWIN_BITS = 6              # of 64: near duplicates


def reading_order(pics, moment=None, reading="time"):
    """`reading` "subject" (a magazine without a chronology: Pets, Fashion): the pictures of the same surroundings
    together, the group with the best picture first and the best first within it, whenever they were taken. Otherwise
    by the moment of capture when it is known. Otherwise pictures of the same surroundings are brought together, in
    the order in which those first appear. `moment(pic)`: the moment of the day it shows (the Photo Editor's), or None;
    pictures without a time then follow the day: getting ready before the ceremony, dinner before the party. One whose
    moment is not known stays beside the pictures it came with."""
    if reading == "subject":
        groups = {}
        for i, p in enumerate(pics):
            groups.setdefault(p.setting or f"#{i}", []).append(p)
        ranked = [sorted(g, key=lambda p: -quality(p)) for g in groups.values()]
        return [p for g in sorted(ranked, key=lambda g: -quality(g[0])) for p in g]
    moment = moment or (lambda p: None)
    timed = sorted((p for p in pics if p.taken), key=lambda p: (p.taken, p.name))
    untimed = [p for p in pics if not p.taken]
    if not timed:
        first = {}
        for i, p in enumerate(pics):
            first.setdefault(p.setting or f"#{i}", i)
        order = sorted(pics, key=lambda p: first.get(p.setting, pics.index(p)))     # stable
        found, last = [], 0
        for p in order:                             # one not known keeps the moment of the picture before it
            last = m if (m := moment(p)) is not None else last
            found.append(last)
        return [p for _, _, p in sorted(zip(found, range(len(order)), order), key=lambda t: t[:2])]
    if not untimed:
        return timed
    out, late = list(timed), []
    times = [moment(p) for p in timed]
    for p in sorted(untimed, key=lambda p: p.name):
        m = moment(p)
        if m is None:
            late.append(p)
            continue
        at = max((i + 1 for i, t in enumerate(times) if t is not None and t <= m), default=0)
        out.insert(at, p)
        times.insert(at, m)
    return out + late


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
