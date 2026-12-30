"""At start: what the layouts of the collections on the magazine's rules do against them (apps/layouts/rules.py), as
warnings, so a layout off its columns is seen before a customer's magazine is made with it. Nothing is stopped."""
from django.core.checks import Warning, register


@register()
def layouts_follow_the_rules(app_configs, **kwargs):
    from django.conf import settings

    from apps.layouts import rules
    from apps.layouts.schema import Template
    found = []
    try:
        for folder in sorted((settings.TEMPLATE_LIBRARY / "looks").glob("*/layouts")):
            look = folder.parent.name
            if not rules.typography(look):
                continue
            for path in sorted(folder.glob("*.json")):
                template = Template.model_validate_json(path.read_text(encoding="utf-8"))
                found += [Warning(f"{look}/{path.stem}: {element} — {what}", id=f"layouts.{rule}")
                          for element, rule, what in rules.audit(template, look)]
    except (OSError, ValueError) as exc:
        found.append(Warning(f"The rules could not be checked: {exc}", id="layouts.unchecked"))
    return found
