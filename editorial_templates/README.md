# editorial_templates

The designs of the magazine, read by `apps/layouts/registry.py`.

| Path | What it holds |
|---|---|
| `rules.json` | The rules every collection keeps (`apps/layouts/rules.py`): <ul><li>the type area;</li><li>three columns a page, 5 mm apart;</li><li>the running head and folio;</li><li>the baseline grid of the running text;</li><li>fitting: a point smaller at most, leading kept;</li><li>crosshead, drop cap and accent.</li></ul> |
| `<design>/design.json` | The running order of a magazine. |
| `<design>/style.json` | The faces, sizes and colours of the design. |
| `<design>/layouts/*.json` | Its layouts. |
| `looks/<look>/look.json` | A collection: its logo, accent, cover, layouts and words. |
| `looks/<look>/typography.json` | A collection's own type, in eight roles: <ul><li>text serif, text light;</li><li>title serif, title light;</li><li>subtitle, crosshead, drop cap;</li><li>caption.</li></ul>With it, the collection is drawn on the rules (baseline grid, running head with the name on the cover, in the face of its logo). |
| `looks/<look>/layouts/*.json` | A collection's own layouts. |

## Notes

- **Columns:** an element with `grid` (`{"cols": [first, last], "edges": ["left"|"right"]}`) gets its x and width from `rules.json` each time it is loaded.
- **Exceptions:** the cover and the contents page keep their own ways.
- **Checks:**
  - `manage.py layout_rules <look>` reports what a collection's layouts do against the rules;
  - `manage.py check` shows the same report as warnings;
  - the layout lab (`/lab/`, docs/laborator-layout.md) edits the rules and a collection's type.
