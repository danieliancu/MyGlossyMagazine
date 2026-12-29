# Where the editorial guides come from

The guides are read by `apps/editorial/guides.py` and, when `AI_EDITORIAL_CONTEXT=1`, sent to the newsroom's roles by
`apps/editorial/context.py`. While the flag is off they are not used at all and every prompt is the one in
`apps/analysis/writer.py`.

| File | Source | Status |
|---|---|---|
| `global.json` | Our own rules, moved from `writer.EDITOR`, `EDITOR_LEAN` (as `short`), `HUMAN`, `TONES` and `ROLES` (PROMPT_VERSION 18) | in use since v1.2 |
| `collections/wedding.json` | The wedding sentences of `writer.HUMAN`, plus our notes from the Wedding examples | technical |
| `collections/birthday.json`, `new-baby.json`, `travel.json` | Written by us for this edition | technical |
| `languages/en.json`, `ro.json` | `writer.FLAT` and the Romanian words of `writer.HUMAN`, plus typography and register rules written by us | technical (ro to be validated by the owner, en after evaluation) |
| `languages/fr`, `de`, `es`, `it`, `pt`, `nl`, `pl`, `hu` | Written by us: common typography (quotation marks, dates, capitals) and register | technical, until a native editor validates them |

## Microsoft Localization Style Guides

The plan was to check the language rules (punctuation, capitals, diacritics, register) against the public Microsoft
Localization Style Guides. Fetching them was refused in this session, so **the language rules have not been checked
against them**. Every rule is original wording; none is copied from a style guide. They should be reviewed against such
a reference, or by a native editor, before a language guide is marked `validated`.

## What stays in the code

The order of trust in the sources (`writer.SOURCES`), the fitting of a text to its place, the answer schemas, the
fact checks (`writer.verified`, `writer.unsupported`) and the Copy Editor's lists (`copy_editor.py`) are contracts of the
code. A guide can name such a check in `checked_by` but never copies or changes it.

## Status

`technical`: written and tested by us, not read by a native editor. `validated`: read and approved by the named person on
the named date (`validated_by`, `validated_on`); the schema refuses a validated guide without both.
