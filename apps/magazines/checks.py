"""At start, and when the server's image is built (Dockerfile): every collection's files are read and what they name is
followed (links.py). A file that cannot be read or a name that leads nowhere is an error: that version does not start, and
the one that works stays online. What a layout does against the magazine's rules (audit.py), such as standing off its columns,
is only a warning."""
import sys

from django.core.checks import Error, Warning, register


@register()
def layouts_follow_the_rules(app_configs, **kwargs):
    if sys.argv[0].endswith("manage.py") and sys.argv[1:2] not in (["runserver"], ["check"]):
        return []           # it reads every layout: once as the site starts, not again for migrate and the worker before it
    from apps.layouts import rules
    from apps.layouts.registry import TemplateError, designs, renamed, templates

    from . import links, looks
    from .audit import audit
    unread = (OSError, ValueError, KeyError, TypeError, AttributeError, TemplateError)       # not there, not JSON, or not as it should be
    try:
        names = sorted(looks.looks())
        designs()
        renamed_to = {new for new in renamed().values() if new not in templates()}
    except unread as exc:
        return [Error(f"A collection's files could not be read: {exc}", id="layouts.unread")]
    found = [Error(f"renamed.json: {name} is not a layout", id="layouts.link") for name in sorted(renamed_to)]
    for look in names:
        try:
            found += [Error(problem, id="layouts.link") for problem in links.broken(look)]
            if rules.typography(look):
                found += [Warning(f"{look}/{name}: {element} — {what}", id=f"layouts.{rule}")
                          for name, rows in audit(look).items() for element, rule, what in rows]
        except unread as exc:
            found.append(Error(f"{look}: its files could not be read: {exc!r}", id="layouts.unread"))
    return found
