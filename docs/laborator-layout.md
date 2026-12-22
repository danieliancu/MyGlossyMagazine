# Laboratorul de layout

Plan de lucru pentru o unealtă internă cu care pagini din reviste reale se reproduc fidel în templateurile noastre.

## De ce

„Pixel to pixel” înseamnă că pagina noastră reproduce fidel așezarea din exemplu:
- poziția și proporțiile pozelor;
- titlurile, coloanele, bulinele și numerele.

Fonturile, culorile, letrina, subtitlurile și bulina rămân ale revistei noastre.

Prin chat, Claude estimează pozițiile din imagine. Rămân câțiva milimetri de diferență și ture repetate. Unde se pierd lucrurile:
- imaginile lipite doar în chat se pierd la rezumarea conversației, cum s-au pierdut 5 din 6 exemple Wedding;
- un formular nu poate descrie o așezare;
- un editor de tip InDesign ar fi săptămâni de muncă.

Soluția este o foaie de calc. Exemplul stă dedesubt, la mărimea exactă a paginii noastre, iar casetele se desenează direct peste el.

## Împărțirea muncii

- **Proprietarul** stabilește geometria, desenând peste exemplu. De aici vine fidelitatea.
- **Claude** face partea tehnică, după fiecare salvare; lista exactă e la „După salvare” mai jos.
- **Chatul** rămâne pentru intenție și decizii, de exemplu: „bulina exact ca aici”, „numerele de pe poze duc la capitole”, „asta nu”.

## Cum lucrăm, pentru fiecare pagină

1. Exemplul se pune în `docs/exemple/<colectie>/`, cu număr și nume scurt, de exemplu `docs/exemple/wedding/3_true_passion.jpg`. Trimis în chat, Claude îl salvează acolo imediat.
2. În chat se spun trei lucruri:
   - pentru ce colecție e pagina;
   - ce înlocuiește în revistă: cuprinsul, povestea principală, o galerie, ultima pagină;
   - ce contează în mod special.

   Două-trei semne pe imagine ajută mult: un cerc sau o săgeată în Paint.
3. În laborator: se încarcă exemplul, se desenează casetele peste el, se apasă **Previzualizare**, se ajustează, apoi **Salvează**.
4. Claude finalizează pagina, o desenează în revista exemplu și arată comparația: exemplul și pagina noastră alăturate, plus una peste alta la 50%.
5. Ajustări mici prin laborator sau în chat, de preferat în milimetri: „poza cu 5 mm mai jos”.
6. Abia când pagina e bună: toate testele, apoi pe site. Nimic nu se comite fără cerere.

## Ce face laboratorul (prima versiune)

Adresa este `/lab/`, deschisă doar conturilor de staff, și numai local sau pe `admin.`.

1. **Exemplul dedesubt**
   - se încarcă o imagine (o pagină sau un spread);
   - stă întinsă pe 210×297 mm sau 420×297 mm;
   - are un glisor de transparență;
   - colțurile se pot potrivi dacă scanarea e strâmbă sau tăiată: decupare și aliniere pe cele patru colțuri ale paginii.
2. **Pagina noastră**
   - designul, de exemplu `editorial_classic`;
   - felul paginii: pagină simplă sau spread;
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
   | Accesoriu decupat | `art` | PNG din `editorial_templates/<design>/art/` |
   | Legendă, folio | `text` caption/folio | |
4. **Lucrul cu casetele**
   - tras și redimensionat cu mouse-ul;
   - mutare fină cu săgețile: 1 mm, sau 0,1 mm cu Shift;
   - lipire de margini, de grilă și de alte casete;
   - coordonatele în mm, editabile direct;
   - ordinea în adâncime: ce stă peste ce;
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
   - folosește fonturile noastre, poze și texte de probă de lungimea locului;
   - rezultatul se pune peste exemplu, cu același glisor de transparență.
7. **Salvare**
   - scrie o ciornă în `editorial_templates/<design>/drafts/<nume>.json`, cu schema templateurilor;
   - lângă ea pune o copie a exemplului și o notă scurtă: colecția, poziția, ce contează;
   - ciornele nu intră în reviste până nu le finalizează Claude.
8. **Deschidere**: se poate deschide și un layout existent, ca punct de plecare sau pentru ajustări.

## După salvare (Claude)

Lista completă e în memoria „look-layouts-checklist”. Pe scurt:
1. Capacitățile textelor, măsurate cu fonturile reale. Scriptul de măsurare se mută în `tools/`.
2. Varianta fără text (`_v`) pentru fiecare număr de poze nou din poziție.
3. Înregistrarea în `design.json` și în `layouts` din `config/collections.json`, cu textele poziției și etichetele în toate limbile din `config/languages.json`.
4. Sloturile noi primesc text de probă (`placeholder.py`), indicații pentru scris (`writer.py`) și etichete în editor (`views.py`).
5. Verificarea planului de poze: revista primește într-adevăr pagina, la 7–40 de poze și cu mai multe titluri.
6. Pagina în revista exemplu, cu poze și accesorii cu licență liberă, fiecare cu sursa notată:
   - Unsplash: căutare din Chrome, pentru că terminalul e refuzat;
   - Pexels: https://www.pexels.com/search/?q=wedding%20accesories%20on%20white
7. Comparația cu exemplul, apoi testele și publicarea în `examples/<colectie>/`.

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
- **Exemplul** se păstrează doar local, în `docs/exemple/`. Nu se publică nicăieri.

## Etape

1. **Comparația**, cam o oră. Unealta `tools/examples/compare.py <exemplu> <pagina>` scoate:
   - imaginile alăturate;
   - imaginile suprapuse la 50%;
   - o diferență pe contur.

   Se poate folosi imediat, chiar înainte de laborator.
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
