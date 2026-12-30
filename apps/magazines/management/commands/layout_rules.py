"""What the layouts of a look do against the magazine's rules (apps/layouts/rules.py): a report, nothing is changed.

    manage.py layout_rules wedding
"""
import json

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.layouts import rules
from apps.layouts.schema import Template


class Command(BaseCommand):
    help = "Report what a look's layouts do against editorial_templates/rules.json."

    def add_arguments(self, parser):
        parser.add_argument("look", nargs="?", default="wedding")
        parser.add_argument("--json", action="store_true")

    def handle(self, look, **options):
        report = {}
        for path in sorted((settings.TEMPLATE_LIBRARY / "looks" / look / "layouts").glob("*.json")):
            template = Template.model_validate_json(path.read_text(encoding="utf-8"))
            report[path.stem] = rules.audit(template, look)
        if options["json"]:
            self.stdout.write(json.dumps(report, indent=1))
            return
        total = 0
        for name, found in report.items():
            total += len(found)
            self.stdout.write(f"{name}: {'ok' if not found else len(found)}")
            for element, rule, what in found:
                self.stdout.write(f"   {element:<14} {rule:<10} {what}")
        self.stdout.write(f"{total} findings in {len(report)} layouts")
