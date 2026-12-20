"""Asks the printer about every edition and number of pages we sell: papers, price, spine, product code and Royal Mail. Places nothing."""
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.magazines.products import catalogue
from apps.orders.models import PrintSetup, setup_of
from apps.orders.offers import least_margin, rates, reckon
from apps.orders.printer import NotSetUp, PrinterDown, PrinterError, printer

PLACES = {"London": "SW1A 1AA", "Belfast": "BT1 5GS", "Inverness": "IV2 3PP", "Lerwick": "ZE1 0HB", "Stornoway": "HS1 2BW"}


class Command(BaseCommand):
    help = __doc__

    def handle(self, *args, **options):
        try:
            ask = printer()
        except NotSetUp as exc:
            return self.stderr.write(str(exc))
        if ask.simulated:
            self.stdout.write("This is the simulated printer: the figures below are made up.")
        try:
            rates()
        except NotSetUp as exc:
            self.stdout.write(f"No margins yet. {exc}")
            known = False
        else:
            known = True
        for product in catalogue().products:
            rows = []
            for pages in product.pages:
                row = {"pages": pages, "inside": product.inside(pages)}
                try:
                    made = ask.made(product.id, pages)
                    row |= {"sku": made.sku, "spine_mm": made.spine_mm, "cover_mm": [made.cover_width_mm, made.cover_height_mm], "production_pence": made.production_pence, "delivery": {}}
                    for place, postcode in PLACES.items():
                        mail = sorted((s for s in ask.deliveries(product.id, pages, postcode, made.sku) if s.royal_mail), key=lambda s: s.pence)
                        best = next((s for s in mail if s.tracked), mail[0] if mail else None)
                        row["delivery"][place] = {"name": best.name, "pence": best.pence, "tracked": best.tracked,
                                                  **({"margin_pence": reckon(product, made, best).margin} if known else {})} if best else None
                except (PrinterError, PrinterDown) as exc:
                    row["error"] = str(exc)
                rows.append(row)
                said = row.get("error") or f"{row['sku']}, spine {row['spine_mm']:g} mm, cover {row['cover_mm'][0]} x {row['cover_mm'][1]} mm, production £{row['production_pence'] / 100:.2f}; " + ", ".join(
                    f"{place}: " + (f"{d['name']} £{d['pence'] / 100:.2f}" + (f", leaves £{d['margin_pence'] / 100:.2f}" if "margin_pence" in d else "") if d else "NO ROYAL MAIL") for place, d in row["delivery"].items())
                self.stdout.write(f"{product.name} {pages} ({row['inside']} inside): {said}")
            setup_of(product.id)
            PrintSetup.objects.filter(pk=product.id).update(checked={"at": timezone.now().isoformat(), "simulated": ask.simulated, "rows": rows})
            if known:
                self.stdout.write(f"{product.name}: an order has to leave at least £{least_margin(product.id) / 100:.2f}.")
