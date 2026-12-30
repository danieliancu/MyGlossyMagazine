"""At start: what every layout a collection on the magazine's rules can be made of does against them (audit.py), as
warnings, so a layout off its columns, or an older page that is not the collection's own, is seen before a customer's magazine is made with it. Nothing is stopped."""
import sys

from django.core.checks import Error, Warning, register


@register()
def layouts_follow_the_rules(app_configs, **kwargs):
    if sys.argv[0].endswith("manage.py") and sys.argv[1:2] not in (["runserver"], ["check"]):
        return []           # it reads every layout: once as the site starts, not again for migrate and the worker before it
    from apps.layouts import rules
    from apps.layouts.registry import TemplateError

    from . import links, looks
    from .audit import audit
    found = []
    try:
        found += [Error(problem, id="layouts.link") for look in sorted(looks.looks()) for problem in links.broken(look)]
        for look in sorted(looks.looks()):
            if rules.typography(look):
                found += [Warning(f"{look}/{name}: {element} — {what}", id=f"layouts.{rule}")
                          for name, rows in audit(look).items() for element, rule, what in rows]
    except (OSError, ValueError, TemplateError) as exc:
        found.append(Warning(f"The rules could not be checked: {exc}", id="layouts.unchecked"))
    return found
