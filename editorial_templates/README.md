# editorial_templates

The designs of the magazine, read by `apps/layouts/registry.py`.

| Path | What it holds |
|---|---|
| `rules.json` | The rules every collection keeps (`apps/layouts/rules.py`): <ul><li>the type area;</li><li>three columns a page, 5 mm apart;</li><li>the running head and folio;</li><li>the baseline grid of the running text;</li><li>fitting: a point smaller at most, leading kept;</li><li>crosshead, drop cap and accent.</li></ul> |
| `starters/<name>/` | A starting design, for the collections with no pages of their own yet ("Coming soon"): `design.json`, `style.json`, `layouts/`. |
| `looks/<look>/design.json` | A collection's own running order. A place without `layouts` takes any of the spreads in its `look.json`. |
| `looks/<look>/style.json` | Its sizes, faces and colours. |
| `looks/<look>/custom_styles.json` | Its custom styles: badge, quote, card, polaroid. An element asks for one by name (`"custom": "badge"`) and finds it in its own collection only; what the element says itself comes first. |
| `looks/<look>/look.json` | A collection: its logo, accent, cover, layouts and words. |
| `looks/<look>/typography.json` | A collection's own type, in eight roles: <ul><li>text serif, text light;</li><li>title serif, title light;</li><li>subtitle, crosshead, drop cap;</li><li>caption.</li></ul>With it, the collection is drawn on the rules (baseline grid, running head with the name on the cover, in the face of its logo). |
| `looks/<look>/layouts/*.json` | Its layouts, each file named as its id (`wedding_aisle.json`). |
| `looks/<look>/art/`, `examples/` | Its drawings and accessories, its example magazine. |

A collection with pages of its own shares nothing with another: `rules.json`, then the collection, then the page.

## Notes

- **Links:** `apps/magazines/links.py` follows every name between these files, the newsroom and the sample pages (`manage.py check`, `tests/test_links.py`). A layout kept but not used is listed under `"resting"` in `look.json`.
- **Columns:** an element with `grid` (`{"cols": [first, last], "edges": ["left"|"right"]}`) gets its x and width from `rules.json` each time it is loaded.
- **Exceptions:** the cover and the contents page keep their own ways.
- **Checks:**
  - `manage.py layout_rules <look>` reports what a collection's layouts do against the rules;
  - `manage.py check` shows the same report as warnings;
  - the layout lab (`/lab/`, docs/laborator-layout.md) edits the rules and a collection's type.
