# Reorganizarea colecțiilor

Fiecare colecție devine de sine stătătoare. Dispar cele două familii, `editorial_classic` și `modern_visual`.

**Acum:** `rules.json` → familie → colecție → pagină
**După:** `rules.json` → colecție → pagină

## Ce conține o colecție

| Fișier din `editorial_templates/looks/<colecție>/` | Ce ține |
|---|---|
| `look.json` | Coperțile, lista de pagini, `themes` (ce subiect merge pe ce pagină), `moments` (ordinea zilei), cuvintele copertei |
| `design.json` | Ordinea paginilor în revistă |
| `style.json`, `typography.json` | Fonturile, mărimile și culorile |
| `custom_styles.json` | Stilurile speciale ale colecției: bulină, citat, casetă, polaroid |
| `layouts/` | Paginile întregi: unde stau pozele și textele |
| `art/`, `examples/` | Grafica și exemplele ei |

- O pagină folosește un stil special după nume. Numele se caută **doar în colecția ei**, deci două colecții pot avea fiecare un `badge` diferit.
- Codul Python doar desenează (un cerc, un text, o poză înclinată). Nu ține culori, mărimi sau fonturi ale vreunei colecții.

## Etape

- [x] 1. Costurile revistelor șterse rămân în admin, cu revista și colecția lor
- [x] 2. Revistele salvate se șterg
- [x] 3. Pozele de referință: exemplele Wedding și Birthday, desenate înainte de orice mutare
- [x] 4. Birthday are totul în dosarul ei
- [x] 5. Wedding are totul în dosarul ei
- [x] 6. Paginile primesc nume noi (`modern_visual_birthday_toast` → `birthday_toast`)
- [x] 7. Stilurile speciale trec în `custom_styles.json`
- [x] 8. **Redacția și integritatea legăturilor** (mai jos)
- [x] 9. Paginile generale trec în modele de pornire, pentru colecțiile „Coming soon"; familiile se șterg
- [ ] 10. Exemplele ies identice cu cele de la etapa 3; trec toate testele

## Etapa 8: redacția și integritatea legăturilor

Redacția citește direct din colecție. Un nume vechi rămas undeva nu dă eroare: pagina doar nu mai este aleasă. De aceea fiecare legătură se verifică automat.

### Ce citește fiecare rol

| Rol | Ce citește |
|---|---|
| Photo Editor | `themes`, `moments`, `only_with_subject` |
| Layout Designer | `design.json`, lista de pagini, câte poze intră în fiecare |
| Editor-in-Chief | Paginile alese și pozele de pe ele |
| Writer, Copy Editor | Locurile de text ale paginii și cât încape în ele |
| Art Director | Pagina desenată: texte, fețe, titluri, stiluri speciale |
| Proofreader | Legătura dintre texte și poze |

### Ce se verifică, pentru fiecare colecție

- [x] Fiecare pagină din `themes` și `only_with_subject` există și este în lista colecției
- [x] Fiecare pagină din listă are un fișier, iar fiecare fișier este în listă
- [x] Fiecare copertă numită există
- [x] Fiecare pagină are un loc în ordinea revistei (`design.json`), altfel nu poate fi aleasă niciodată
- [x] Fiecare stil special folosit există în `custom_styles.json` al aceleiași colecții; niciunul nu rămâne nefolosit
- [x] Fiecare imagine decorativă există în `art/` al aceleiași colecții
- [x] Nicio colecție nu trimite la fișierele alteia
- [x] Niciun nume vechi (`editorial_classic`, `modern_visual`) nu mai apare în cod sau în fișierele de design
- [x] O poză cu un subiect din `themes` chiar ajunge pe pagina lui (tort → pagina tortului)

Verificările stau în teste și în `manage.py check`, deci prind și greșelile viitoare, la fiecare colecție nouă.

O pagină păstrată, dar care nu intră în reviste, se trece la `resting` în `look.json`. Acum: `wedding_details`, o pagină simplă care nu mai avea loc nici înainte.
