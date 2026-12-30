# Laboratorul de layout

Plan de lucru pentru o unealtă internă cu care pagini din reviste reale se reproduc fidel în templateurile noastre.

## De ce

„Pixel to pixel” înseamnă că pagina noastră reproduce fidel așezarea din exemplu:
- poziția și proporțiile pozelor;
- titlurile, coloanele, bulinele și numerele;
- ordinea în adâncime: ce stă peste ce. Dacă la ei bulina stă peste poză, și la noi stă peste poză;
- caracterul fiecărui text:
  - italic sau drept, regular sau bold, același pe toate cuvintele dacă așa e la ei;
  - alinierea: centrat, stânga sau dreapta, și centrul pe care stă, de exemplu sub titlu;
  - tonul: gri deschis sau negru.

Fonturile, culorile, letrina, subtitlurile și bulina rămân ale revistei noastre. Din fonturile designului se alege cel mai apropiat ca aspect: un titlu italic subțire se face cu un italic regular al nostru, nu cu un font bold.

Reguli ale revistei, aceleași în toate revistele și neinfluențate niciodată de exemplu (stabilite pe 23 dec. 2026):
- **Titlul revistei** (de exemplu „Wedding”, pe care clientul îl poate schimba) stă sus, în colțul exterior al fiecărei pagini interioare: stânga pe pagina stângă, dreapta pe pagina dreaptă.
- **Numărul paginii** stă jos, tot în colțul exterior.
- Amândouă stau în afara cadrului textelor, în margine, la 6 mm de marginea tăiată. Pozele pot trece de acest cadru.
- Peste o poză închisă la culoare, titlul revistei și numărul paginii devin albe.
- Laboratorul nu le propune din exemplu: biblioteca le pune singură (`running()` în `apps/layouts/registry.py`).
- **Textul principal** al paginii (locul `body`) începe întotdeauna cu letrină. Excepție: când începe cu ghilimele sau cu o cifră.
- **Semnele mari singure** de lângă un titlu (ghilimelele) nu intră în calcule: nici ca poză, nici ca text, nici la aliniere.
- **Culoarea de accent** e a look-ului, nu a exemplului. Fiecare look are o culoare și cel mult două alternative (`accents` în `editorial_templates/looks/<colecție>/look.json`). În ea se pun letrina, subtitlurile, badge-ul „Top tip” și tot ce designul pune în accent. Wedding: rozul măsurat din exemple, #C75990. Alte culori dintr-o sursă nu schimbă nimic.
- **Un text centrat** se centrează pe spațiul dintre liniile de lucru ale paginii lui (marginea de siguranță și cei 12 mm lângă cotor), nu pe caseta sugerată de exemplu. Caseta lui se întinde de la o linie la alta, mai puțin ce stă lângă ea.
- **Spațiile și alinierea** sunt ale noastre: o poză care ajunge spre cotor se oprește la el, golurile dintre poze sunt golul designului, iar textul stă la 5 mm de poză. Marginile se așază pe liniile de lucru.
- **O poză iese până la tăietură** doar dacă în exemplu ajunge la cel mult 3 mm de ea. Dacă între ea și tăietură e hârtie, poza se așază pe marginea de siguranță. Un text care intră puțin într-o poză se oprește la 5 mm de ea.
- **Textul principal nu e niciodată colorat**, nici când în exemplu stă pe o casetă colorată. Culoarea rămâne pentru textele scurte, de exemplu numele.
- **Un badge** e doar un cerc cu câteva rânduri mici de text înăuntru, colorat sau alb. O pată rotundă dintr-o poză (o floare) nu e badge.
- **Badge-ul „Good to know” (fost „Top tip”)**, în toate revistele: titlul mare și cu majuscule (cât încape în badge, până la 18 pt); textul de dedesubt la mărimea intertitlurilor și mai gros (fontul intertitlurilor). Mai mic doar unde nu încape. Din exemplu se ia doar locul badge-ului.
- **O singură letrină pe pagină, iar la un spread una pe tot spreadul**, la textul curent cu serif: textul principal (`body`) acolo unde e, altfel cel mai mare text curent al paginii sau al spreadului. Orice alt text curent de pe aceeași pagină sau de pe același spread e fără serif (fontul legendelor) și fără letrină.
- **Nimic nu dispare pe tăcute**: în previzualizare, o casetă care nu mai are loc pe pagină e numită. Textul bulinei primește cel puțin jumătate din ea și nu iese din cerc; titlul ei e pe un rând.
- **Badge-ul nu acoperă text**: urcă (sau coboară, dacă e mai aproape) până se desparte de cuvinte, rămânând peste poze.
- **O poză cu doar hârtie goală până la marginea paginii** (la mai puțin de 24 mm de tăietură) stă pe linia de lucru, nu la distanța din exemplu.
- **Pagina de cuprins**: exemplul ei se încarcă și se vede în laborator, iar pagina se salvează în JSON așa cum arată (poze, titlul „Contents”, badge, accesorii). Lista de capitole și cifrele vin automat din revistă: laboratorul nu face casete pentru ele, ci pune lista în cel mai mare spațiu liber dintre liniile de lucru. Un exemplu e de cuprins când numele lui conține „contents”, „cuprins” sau „sumar”.
- **Subtitlurile din textul curent** rămân așa cum sunt scrise (ca în sursă). Cu majuscule doar dacă layoutul o cere: în laborator, la Text · body, „Subtitluri: majuscule” (`subheads_upper` în template).
- **„Rânduri”** în laborator: previzualizarea umple exact atâtea rânduri, iar caseta crește cât să le cuprindă.

Prin chat, Claude estimează pozițiile din imagine. Rămân câțiva milimetri de diferență și ture repetate. Unde se pierd lucrurile:
- imaginile lipite doar în chat se pierd la rezumarea conversației, cum s-au pierdut 5 din 6 exemple Wedding;
- un formular nu poate descrie o așezare;
- un editor de tip InDesign ar fi săptămâni de muncă.

Soluția este o foaie de calc. Exemplul stă dedesubt, la mărimea exactă a paginii noastre, iar casetele se desenează direct peste el.

## Împărțirea muncii

- **Proprietarul** stabilește geometria, desenând peste exemplu. De aici vine fidelitatea.
- **Claude** face partea tehnică, după fiecare salvare; lista exactă e la „După salvare” mai jos.
- **Chatul** rămâne pentru intenție și decizii, de exemplu: „bulina exact ca aici”, „numerele de pelocal
 poze duc la capitole”, „asta nu”.

## Cum lucrăm, pentru fiecare pagină

1. Exemplul se pune în `docs/exemple/<colectie>/`, cu număr și nume scurt, de exemplu `docs/exemple/wedding/3_true_passion.png`. Trimis în chat, Claude îl salvează acolo imediat. Folderul e în `.gitignore`, pentru că repo-ul e public: exemplele rămân doar pe calculator.
2. În chat se spun trei lucruri:
   - pentru ce colecție e pagina;
   - ce înlocuiește în revistă: cuprinsul, povestea principală, o galerie, ultima pagină;
   - ce contează în mod special.

   Două-trei semne pe imagine ajută mult: un cerc sau o săgeată în Paint.
3. În laborator: se încarcă exemplul, se desenează casetele peste el, se apasă **Previzualizare**, se ajustează, apoi **Salvează**.
4. Claude finalizează pagina, o desenează în revista exemplu și arată comparația: exemplul și pagina noastră alăturate, plus una peste alta la 50%. Înainte să o arate, Claude verifică singur pe comparație:
   - pozițiile, măsurate, nu estimate din ochi;
   - ce stă peste ce;
   - stilul fiecărui text: italic/drept, regular/bold;
   - alinierea fiecărui text;
   - tonul fiecărui text: gri/negru.
5. Ajustări mici prin laborator sau în chat, de preferat în milimetri: „poza cu 5 mm mai jos”.
6. Abia când pagina e bună: toate testele, apoi pe site. Nimic nu se comite fără cerere.

## Ediția 2: pe reguli (decembrie 2026)

Laboratorul lucrează la fel ca până acum: încarci un exemplu, propui casetele, le corectezi, previzualizezi și salvezi ciorna. Diferența este că, pentru o colecție trecută pe reguli (Wedding, până acum), totul se așază după regulile tipografice ale revistei, nu după exemplu.

**Unde stau regulile**
- `editorial_templates/rules.json` conține **regulile generale**, impuse tuturor colecțiilor:
  - oglinda paginii (12 mm de jur împrejur, 12 mm la cotor);
  - 3 coloane pe pagină, cu 5 mm între ele;
  - capul de pagină și numărul paginii: același loc și același corp (8 pt), în fontul logo-ului colecției; capul de pagină arată numele capitolului;
  - grila de rânduri pentru textul serif și intertitluri;
  - încadrarea: textul scade cel mult 1 pt, iar interlinia rămâne;
  - interlinia titlurilor: 100–115%;
  - un rând liber deasupra intertitlului;
  - letrina pe 3 rânduri;
  - culoarea dominantă doar pe titlu, intertitlu și letrină;
  - pozele: aliniate la coloane sau ieșite până la marginea paginii; când ajung sus, stau pe marginea de sus a oglinzii.
- `editorial_templates/looks/<colecție>/typography.json` conține **setările colecției**, pentru cele 8 roluri:
  - text serif, text light, titlu serif, titlu light, subtitlu, intertitlu, letrină, legendă foto;
  - pentru fiecare: fontul, corpul, interlinia, spațierea și majusculele;
  - plus culoarea dominantă și felul paragrafului.
  - Corpul textului serif e unul singur: grila de rânduri îl urmează.
  - Citatul și bulina rămân libere.
  - Un rol poate avea câteva mărimi cu nume (`sizes`, de exemplu „large” și „medium” la titlu); macheta cere una prin `size`.
  - Cu `"strict": true` (Birthday), machetele nu mai au font, corp sau majuscule ale lor: toate se scriu aici, iar verificarea arată orice abatere. Cuprinsul ia și el stilurile colecției; coperta rămâne liberă.
- Coperta și cuprinsul își păstrează regulile lor.

**În laborator**
- **Reguli generale** și **Setări colecție** deschid același spațiu de lucru, organizat ca în InDesign (`static/lab/indesign.js`):
  - **meniul** File / Edit / Layout / Type / View / Window;
  - **documentul**: un spread cu ghidajele în culorile InDesign (oglinda magenta, coloanele violet, grila de rânduri albastru deschis); pe pagina din dreapta, mostra desenată de motorul revistei;
  - **panourile** Paragraph Styles (rolurile: text serif, text light, titlu serif, titlu light, subtitlu, intertitlu, legendă foto, plus grupul „Libere”), Character Styles (letrina) și Swatches (accentul colecției);
  - **Preflight** la baza documentului: câte abateri au machetele colecției față de reguli; un clic arată lista.
- **Regulile generale** (scrise în `rules.json`):
  - File → Document Setup: formatul, doar de citit;
  - Layout → Margins and Columns: oglinda și coloanele, cu Preview pe ghidaje;
  - Layout → Numbering & Section Options: capul de pagină și numărul;
  - Edit → Preferences: Composition (încadrarea, aliniatul stânga-dreapta, interlinia titlurilor, intertitlul, letrina), Grids (grila de rânduri), Guides & Pasteboard (lipirea pozelor sus);
  - salvarea (OK) e refuzată dacă vreo machetă n-ar mai încăpea.
- **Stilurile colecției** (scrise în `looks/<colecție>/typography.json`):
  - dublu clic pe un stil deschide Paragraph Style Options, cu paginile InDesign în stânga; unitățile sunt cele din InDesign (pt, interlinia în pt, tracking-ul în miimi de em);
  - ce impun regulile generale apare gri, la locul unde s-ar seta;
  - Preview redesenează mostra din setările încă nesalvate; OK le salvează;
  - o colecție care nu e încă pe reguli pornește de la fonturile de azi ale designului ei, iar primul OK o trece pe reguli.
- **Pe pagină:**
  - liniile de lucru arată oglinda, cele 3 coloane ale fiecărei pagini, grila de rânduri și locul capului de pagină și al numărului;
  - lipirea se face pe marginile coloanelor.
- **Propune casetele și Aliniază** pun casetele pe cele mai apropiate coloane:
  - fiecare primește `grid` (prima și ultima coloană, plus marginile până la care iese o poză);
  - poza care ajunge sus urcă pe marginea oglinzii;
  - bulinele, legendele, textul light, titlul light și accesoriile rămân libere.
- O casetă mutată cu mâna își pierde coloanele până la următoarea aliniere. Cu lipirea pornită, previzualizarea și salvarea o aliniază singure.
- **Previzualizarea** arată și ce nu respectă regulile: nu stă pe coloane, culoarea dominantă pe alt rol, text lung centrat.

**În machete**
- Un element cu `grid` își primește x-ul și lățimea din reguli de fiecare dată când se încarcă (`registry.on_columns`). Dacă se schimbă distanța dintre coloane sau oglinda, machetele o urmează singure.
- `tools/grid_layouts.py <colecție>` trece machetele unei colecții pe coloane:
  - le ține cât mai aproape de cum erau și nu pune nimic peste ce stătea liber;
  - textul lung curge în coloanele grilei;
  - capacitatea textelor se micșorează cât e nevoie ca să încapă.
- `manage.py layout_rules <colecție>` raportează abaterile. Aceleași abateri apar ca avertismente la pornirea serverului (`manage.py check`).

## Ce face laboratorul (prima versiune)

Adresa este `/lab/`, deschisă doar conturilor de staff, și numai local sau pe `admin.`. Local rulează în Docker, ca restul site-ului: `http://admin.localhost:8010/lab/`, sau portul 8020 pentru `main`. Se lucrează pe calculator; pentru telefon nu se face.

1. **Exemplul dedesubt**
   - se încarcă o imagine (o pagină sau un spread);
   - stă întinsă pe 210×297 mm sau 420×297 mm;
   - are un glisor de transparență;
   - colțurile se pot potrivi dacă scanarea e strâmbă sau tăiată: decupare și aliniere pe cele patru colțuri ale paginii.
2. **Pagina noastră**
   - colecția, din care vine designul (al ei, dacă are pagini proprii, altfel un model de pornire); pagina se face doar pentru colecția ei;
   - felul paginii: pagină simplă sau spread;
   - poziția din revistă în care intră. Laboratorul arată de la început ce cere designul (`apps/layouts/registry.py`):
     - layouturile unei poziții au același număr de pagini;
     - modulele fac 4 pagini;
     - pentru fiecare număr nou de poze trebuie și varianta `_v`;
   - liniile de lucru se văd tot timpul: trimul, bleedul de 3 mm, marginea de siguranță de 12 mm, cotorul (12 mm de fiecare parte a pliului) și grila designului.
3. **Casete**, cu tipul ales dintr-o listă. Fiecare tip devine un element din `apps/layouts/schema.py`:

   | Tip în laborator | Element | Note |
   |---|---|---|
   | Poză | `image` | sloturi a, b, c… sau hero; bleed pe marginile atinse |
   | Supratitlu, titlu, subtitlu | `text` | stilurile kicker, feature_headline/chapter_title, standfirst |
   | Text lung cu subtitluri | `text` style body | coloane, distanța dintre coloane, numărul de subtitluri |
   | Ghilimele mari | `text` slot mark | default_text „“” |
   | Bulină cu sfat | `circle` + tip_title + tip | textele încap automat în pătratul din cerc |
   | Listă „Ziua pe scurt” | glance_title + glance | |
   | Cuprins | `contents` | numere stânga/dreapta, titluri și rânduri de descriere, două coloane |
   | Număr mare pe poză | `contents` numbers only | rândul din cuprins pe care îl arată |
   | Accesoriu decupat | `art` | PNG din `editorial_templates/looks/<colecție>/art/` |
   | Legendă, folio | `text` caption/folio | |
4. **Lucrul cu casetele**
   - tras și redimensionat cu mouse-ul;
   - mutare fină cu săgețile: 1 mm, sau 0,1 mm cu Shift;
   - lipire de margini, de grilă și de alte casete;
   - coordonatele în mm, editabile direct;
   - ordinea în adâncime: ce stă peste ce, ca în exemplu; bulinele noi se pun deasupra pozelor;
   - la fiecare text, luate după exemplu:
     - stilul: italic sau drept, regular sau bold;
     - alinierea;
     - tonul: gri sau negru;
   - duplicare și ștergere;
   - undo.
5. **Avertismente pe loc**
   - text în margine sau în cotor;
   - poză la mai puțin de 3 mm de margine fără bleed;
   - suprapuneri nedeclarate;
   - cerc care nu e rotund.

   Sunt aceleași reguli ca în testele din `tests/test_layout.py`.
6. **Previzualizare**
   - pagina se desenează cu motorul real (`resolve` + `render_bytes` + `rasterise`);
   - folosește fonturile noastre, poze și texte de probă de lungimea locului:
     - pozele vin din `tools/examples/<colectie>/`, iar pentru o colecție fără poze proprii, din cele Wedding;
     - textele vin din `placeholder.py`;
   - textul care nu încape în casetă e marcat cu roșu;
   - rezultatul se pune peste exemplu, cu același glisor de transparență.
7. **Salvare**
   - scrie o ciornă în folderul colecției, `editorial_templates/looks/<colecție>/drafts/<nume>.json`, cu schema templateurilor;
   - în ciornă se trec doar numele exemplului din `docs/exemple/<colectie>/` și o notă scurtă: colecția, poziția, ce contează. Imaginea exemplului nu se copiază lângă ciornă, ca să nu ajungă în repo sau pe server;
   - ciornele nu intră în reviste până nu le finalizează Claude. Registry citește doar `starters/*/layouts/*.json` și `looks/*/layouts/*.json`, deci `drafts/` nu se încarcă.
8. **Deschidere**: se poate deschide și un layout existent, ca punct de plecare sau pentru ajustări.

## După salvare (Claude)

Lista completă e în memoria „look-layouts-checklist”. Pe scurt:
1. Capacitățile textelor, măsurate cu fonturile reale. Scriptul de măsurare se mută în `tools/`.
2. Varianta fără text (`_v`) pentru fiecare număr de poze nou din poziție.
3. Mutarea în `editorial_templates/looks/<colecție>/layouts/`, înregistrarea în `design.json` și în `layouts` din `looks/<colecție>/look.json`, cu textele poziției și etichetele în toate limbile din `config/languages.json`.
4. Sloturile noi primesc text de probă (`placeholder.py`), indicații pentru scris (`writer.py`) și etichete în editor (`views.py`).
5. Verificarea planului de poze: revista primește într-adevăr pagina, la 7–40 de poze și cu mai multe titluri.
6. Pagina în revista exemplu, cu poze și accesorii cu licență liberă, fiecare cu sursa notată:
   - Unsplash: căutare din Chrome, pentru că terminalul e refuzat;
   - Pexels: https://www.pexels.com/search/?q=wedding%20accesories%20on%20white
7. Comparația cu exemplul, apoi testele și publicarea în `editorial_templates/looks/<colecție>/examples/`.

## Cum se construiește

- **Pagina**
  - o vedere Django `apps/lab/`, cu un singur template și un singur fișier JS;
  - fără framework nou: SVG pentru casete și linii, imaginea exemplului ca fundal;
  - unitatea de lucru este milimetrul, la fel ca în templateuri.
- **API intern** (POST, CSRF, doar staff):
  - `lab/designs`: designurile, stilurile și sloturile cunoscute;
  - `lab/layout/<id>`: încarcă un layout sau o ciornă;
  - `lab/preview`: primește JSON-ul casetelor, îl validează cu `Template` și întoarce PNG-ul paginii;
  - `lab/save`: scrie ciorna.
- **Validarea**
  - aceeași ca la încărcarea templateurilor (pydantic din `schema.py`);
  - erorile apar lângă caseta vinovată.
- **Exemplul** se păstrează doar local, în `docs/exemple/`, ignorat de git. Nu se publică nicăieri.
  - Până la 23 dec. 2026, exemplele Wedding au fost comise și urcate pe GitHub. Din 23 dec. nu mai sunt urmărite, dar istoricul vechi încă le conține.
  - Curățarea istoricului se face doar la cerere.

## Etape

1. **Comparația**, cam o oră. Unealta `tools/examples/compare.py <exemplu> <pagina>` scoate:
   - imaginile alăturate;
   - imaginile suprapuse la 50%;
   - o diferență pe contur.

   Rezultatele se scriu în `docs/exemple/<colectie>/compare/`, ca să nu se piardă. Se poate folosi imediat, chiar înainte de laborator.
2. **Laboratorul, prima versiune**, cam o zi: exemplul dedesubt, casetele, liniile de lucru, previzualizarea și salvarea.
3. **Mai târziu, dacă e nevoie:**
   - potrivirea pe colțuri a scanărilor strâmbe;
   - mai multe pagini deodată;
   - trimiterea directă a ciornei către finalizare.

## Gata înseamnă

- O pagină din `docs/exemple/` se poate desena peste exemplu în 10–15 minute.
- Previzualizarea arată pagina cu fonturile noastre peste exemplu, iar diferențele se văd la 50%.
- Ciorna salvată trece validarea templateurilor fără modificări de mână la geometrie.
- După finalizare, pagina apare în revista exemplu și în reviste noi ale colecției, cu toate testele trecute.

## Ce nu face

- Nu e un editor pentru clienți și nu apare pe site.
- Nu schimbă fonturile, culorile sau elementele comune ale revistei; acestea rămân ale designului.
- Nu copiază conținutul exemplului: pozele, textele și logourile lor rămân ale lor.
