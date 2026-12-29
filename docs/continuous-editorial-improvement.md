# Continuous Editorial Improvement

Ce știu editorii noștri despre scris stă în ghiduri versionate în Git (`editorial_guides/`), separat de cod. Ghidurile
ajung în prompturi doar când e pornit `AI_EDITORIAL_CONTEXT=1`. Cât timp e oprit, fiecare prompt e identic, octet cu
octet, cu cel din `apps/analysis/writer.py`.

Planul are patru faze. **Faza 1 (Editorial Foundation)** e cea descrisă aici. Fazele 2–4 (evaluare, Editorial Lab,
îmbunătățire continuă) urmează doar după aprobare.

## Ce conține

| Loc | Ce face |
|---|---|
| `editorial_guides/global.json` | Vocea Chique Magazine: regulile editorului, „sound human”, cele două voci, rolul fiecărui fel de text |
| `editorial_guides/collections/` | `wedding`, `birthday`, `new-baby`, `travel`. Celelalte look-uri primesc doar ghidul global. |
| `editorial_guides/languages/` | câte un ghid pentru fiecare din cele 10 limbi ale site-ului |
| `editorial_guides/VERSION` | versiunea ghidurilor (`2026.12.29`) |
| `editorial_guides/CHANGELOG.json` | ce s-a schimbat la fiecare versiune |
| `editorial_guides/PROVENANCE.md` | de unde vine fiecare ghid și starea lui |
| `apps/editorial/guides.py` | schema strictă (Pydantic) și citirea ghidurilor, păstrată în cache cât timp fișierele nu se schimbă |
| `apps/editorial/context.py` | construiește instrucțiunile pentru un rol; alege edition-ul unei reviste |

## O regulă

```json
{
  "id": "wedding.order",
  "applies_to": ["plan"],
  "text": "With \"reading\" day, the pages follow the day only as far as its pictures show it ...",
  "good": [], "bad": [],
  "short": null,
  "voices": [],
  "checked_by": "",
  "source": "writer.HUMAN, PROMPT_VERSION 18",
  "since": "2026.12.29"
}
```

| Câmp | Ce înseamnă |
|---|---|
| `id` | stabil; începe cu id-ul ghidului; nu se refolosește după ce o regulă e ștearsă |
| `applies_to` | rolurile: `plan` (Editor-in-Chief), `write` (Writer: povestea, coperta, chatul, locurile noi), `rewrite` (o rescriere, Shorten), `line_edit` |
| `short` | forma scurtă, folosită cu `AI_LEAN`; `""` scoate regula atunci |
| `voices` | gol = ambele voci |
| `good` / `bad` | cel mult 4 exemple scurte; un `bad` cere și un `good` |
| `checked_by` | numele unei verificări din cod care urmărește același lucru (de exemplu o listă din `copy_editor.py`); nu o copiază |

Schema refuză: id-uri duplicate, reguli goale sau identice, roluri necunoscute, peste 60 de reguli într-un ghid și un
ghid `validated` fără `validated_by` și `validated_on`.

## Ce primește un rol

`context.build(role, language, look, voice)` alege, în ordine:

1. regulile globale ale rolului;
2. ale colecției („For a wedding magazine: …”);
3. ale limbii („Writing in Romanian: …”);
4. vocea și felurile de text.

Ordinea de prioritate e spusă în prompt: colecția, apoi limba, apoi regulile generale. **Nicio regulă nu trece înaintea
faptelor din date, a cuvintelor proprietarului sau a spațiului din pagină.**

Rămân în cod, ca contract, și nu pot fi schimbate de un ghid:
- `writer.SOURCES` (ordinea de încredere a surselor);
- încadrarea în pagină;
- schemele de răspuns;
- `verified` / `unsupported`;
- listele Copy Editor.

**Mărimea.** Cu ghidurile pornite, promptul unui rol crește cu cel mult 10% (`writer.ROOM`). Peste limită se scot întâi
exemplele: ale ghidului global, apoi ale limbii, apoi ale colecției. Regulile nu se scot niciodată. Un ghid prea lung
pentru spațiul lui pică testul `test_with_the_guides_no_prompt_grows_by_more_than_a_tenth`.

## Edition-ul unei reviste

Textele unei reviste sunt păstrate sub o cheie (`story.stamp`) care începe cu edition-ul:

| Situație | Edition |
|---|---|
| Ghidurile oprite | `v18`, exact ca înainte, deci nicio revistă nu se rescrie |
| Ghidurile pornite | `ctx-<VERSION>-<digest12>`. Digest-ul acoperă tot ce primesc cele 4 roluri pentru limba, colecția și vocea revistei. |

- **Un edition nou se ia doar când revista e scrisă prima oară sau din nou** (Write the inside pages again). Un ghid
  publicat între timp nu rescrie singur nicio revistă; ea rămâne pe edition-ul fixat în `Issue.newsroom["edition"]`.
- **Limita de rescrieri nu poate fi ocolită.** Rescrierea „cu aceleași răspunsuri” se numără la `REWRITES` (views.py),
  oricât de nou ar fi ghidul.
- **Un job oprit și reluat** își păstrează textele deja plătite doar dacă edition-ul e același. Altfel scrie de la capăt.
- **Ce acoperă edition-ul fixat.** Rescrierile punctuale (chat, Shorten, Let us rewrite it) folosesc ghidurile de azi,
  nu pe cele fixate. Versiunile vechi ale ghidurilor nu se păstrează în aplicație: sunt în Git.

## Cum se schimbă un ghid (până la Faza 3)

1. Editează JSON-ul, adaugă `since` = versiunea nouă, ridică `VERSION` și scrie intrarea în `CHANGELOG.json`.
2. Rulează `pytest tests/test_editorial_guides.py`: schema, mărimea și cele 10 limbi.
3. Fă PR, merge și deploy.

**Rollback:** revert în Git. Revistele scrise cu edition-ul vechi își păstrează textele.

## Cum se pornește

`AI_EDITORIAL_CONTEXT=1` în `.env`, apoi restart. **În producție se pornește doar după evaluarea din Faza 2 și după
aprobare.**

