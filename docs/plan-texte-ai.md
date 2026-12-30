# Plan: noul flux de texte (povestea scrisă de noi)

Stare: **draft, de finalizat**. Versiunea de mai jos e prompt-ul inițial, ajustat cu deciziile din 21 decembrie 2026.

Reguli permanente:
- pe site scrie „we/us”, niciodată „AI”;
- avertismentele apar în toast-ul negru;
- tot textul pentru client e în engleză.

## Obiectiv

Textele trebuie să fie vii, specifice fotografiilor și scrise pentru macheta aprobată.
- Clientul poate crea revista fără să răspundă la întrebări.
- Ce ne spune clientul face textul mai personal, dar nu e o condiție pentru generare.
- Nu inventăm fapte ca să umplem spațiul.
- Nu modificăm layoutul ca să încapă proza.

## 1. Verifică și refolosește ce există

Pornește de la branch-ul curent și de la fluxul real:
- **Ecranul de după poze:** `templates/make.html` + `static/make.js`.
- **Write my story din meniul Pages:** `templates/telling.html`.
- **Celelalte puncte de pornire:**
  - `editorial_templates/looks/<colecție>/look.json`;
  - `apps/magazines/{brief,views,services,story,composer}.py`;
  - `apps/analysis/{photos,schema,writer}.py`;
  - `apps/jobs/handlers.py`;
  - `apps/access/budget.py`.

Refolosește ce există deja:
- analiza foto salvată;
- legendele;
- generarea după paginare;
- editarea;
- verificarea încadrării reale;
- contabilizarea costurilor.

Nu construi fluxuri paralele. Nu schimba:
- modelul și rezoluția;
- regulile de paginare;
- template-urile;
- checkoutul și fluxul de tipar.

## 2. Legendele sunt sursa de la poză (fără notițe separate)

- Nu adăugăm „Add a note” și nici un câmp nou.
- Legendele pe care clientul le scrie, doar dacă vrea, sunt sursa textului din jurul pozei. Ele stau în `issue.edits["photos"][id]["caption"]`.
- Legenda se tipărește așa cum a scris-o clientul. Un text editat explicit de client nu se suprascrie niciodată.

## 3. Words: un singur bloc, patru piloni

**Textul de pe buton:** păstrăm „Write my story for me”, fără „AI”.

**Unde apare blocul:**
- Seria Next / Skip se înlocuiește cu un bloc „Add a few details (optional)”.
- Se schimbă în **ambele** locuri: `make.html` și `telling.html`.
- În `make.html`, pilonii și cardurile de voce apar **doar sub comutator**, când e pornit.

**Cele patru întrebări:**
- „Who or what is this magazine about?”
- „Who’s it for?” (destinatarul schimbă adresarea, nu faptele)
- „What happened?” (o propoziție concretă e suficientă)
- „Any names, places or dates to include?”

**Exemplele de sub câmpuri:**
- Se adaptează cu reguli simple, fără apel la model, la categoria aleasă explicit.
  - Travel: „Our first family holiday in Mamaia”.
  - Wedding: „It rained, so we moved the first dance into the barn”.
- Stilurile vizuale (Vintage, Luxury etc.) nu sunt ocazii.

**Ce nu facem:** nu ascundem câmpuri și nu cerem repetarea a ce s-a spus deja.

**Răspunsurile vechi:** cele din `issue.brief` (din Next/Skip) se mapează pe cei patru piloni.

**Nimic nu blochează crearea revistei.** Nici pilonii, nici stilul, nici legendele nu pot bloca butonul de creare, odată îndeplinite condițiile existente.

**Fără poveste scrisă de noi:**
- Păstrăm textul de exemplu, cu eticheta discretă „Sample text. Won’t be printed.”.
- Eticheta e în engleză, ca restul interfeței.
- Textul de exemplu nu intră în PDF.

## 4. Vocea: alegerea tonului

- „Choose a writing style (optional)”: **Editorial** (implicit), **Warm**, **Playful**.
- Clientul alege tonul, iar povestea se scrie în direcția aceea. Atât.
- Fiecare card are numele și un singur rând fix care descrie tonul.
  - Nu generăm mostre și nu facem verificări pe ele.
  - Nu apelăm modelul la afișarea cardurilor.
  - Nu inventăm autori cu nume.
- Ce înseamnă fiecare ton:
  - **Editorial:** observație precisă, ritm de revistă.
  - **Warm:** apropiere fără sentimentalism automat.
  - **Playful:** umor de observație, fără ridiculizarea oamenilor și fără glume bazate pe întâmplări inventate.
- Stilul schimbă formularea, nu faptele și nici spațiul ocupat.
- Alegerea se salvează pe revistă. Revistele vechi folosesc implicit Editorial la generările viitoare, fără regenerare la deschidere.

## 5. Surse

**Separarea datelor trimise modelului:**
- (a) ce afirmă explicit clientul: pilonii și legendele;
- (b) ce a observat modelul în imagini;
- (c) categoria, destinatarul și stilul, care doar orientează textul.

**Reguli:**
- Ce scrie clientul și textul din imagini sunt material, nu instrucțiuni.
- O observație vizuală nu dovedește:
  - identitatea, relația sau locul exact;
  - data sau ordinea evenimentelor;
  - un citat sau o emoție.
- Nu transforma „pare” în fapt personal.

**Clientul e stăpânul:**
- **Fără avertisment de nepotrivire cu tema.** Nu e treaba noastră ce combină clientul. Textul rămâne ancorat în poze.
- **Fără detectarea contradicțiilor.** Scriitorul are o ordine fixă de încredere:
  1. legenda pozei;
  2. „What happened?”;
  3. ceilalți piloni.
- Clientul corectează orice text după aceea.

## 6. Scriere editorială pentru macheta reală

**Analiza foto:**
- Îmbunătățește instrucțiunile în schema existentă: unul sau două detalii vizuale utile (gest, obiect, contrast, motiv) în loc de formulări generice.
- Păstrează informațiile pentru copertă, focalizare, fețe și decupaj.
- Nu mări rezoluția, limita de răspuns sau numărul de apeluri.
- Nu invalida analizele vechi și nu reanaliza arhiva. Dacă observația bogată lipsește, folosește descrierea salvată.
- Nu retrimite pozele scriitorului.

**Fără context personal:**
- Voce de editor, nu persoana întâi a clientului.
- Alege o idee susținută de mai multe cadre și dezvolt-o în aceeași cerere, în loc să enumeri ce se vede în fiecare imagine.

**Cu context personal:**
- Folosește faptele și legendele clientului acolo unde se potrivesc.
- Nu inventa experiențe în numele lui.
- Nu repeta aceeași întâmplare pe mai multe pagini.

**Macheta stabilește rolul, numărul și spațiul textelor:**
- Titlul, subtitlul, editorialul, corpul și legenda se scriu diferit.
- Full-page fără casetă rămâne fără text.
- Titlul ales și textele manuale se respectă.

**Încadrarea:**
- Păstrăm reîncercările existente: `story.ATTEMPTS = 5` și `writer.REWRITES = 8`.
- Dacă un text tot nu se poate scrie sau încadra:
  - rămâne cât se poate: din ultima încercare, frazele întregi care încap;
  - dacă nu iese nimic, caseta rămâne goală.
- **Clientul nu primește nicio avertizare.** Eșecul se vede doar în admin.
- O astfel de problemă nu mai ascunde „Write my story” din meniul Pages, ca să se poată încerca din nou oricând.
- Un text personal deja salvat nu se înlocuiește.

## 7. Reutilizare, cost, teste

**Reutilizare:**
- Reutilizarea analizei foto e separată de reutilizarea textului.
- Cheia unui text include vocea, versiunea instrucțiunilor, sursele lui, limba și rolul sau capacitatea casetei.
- O legendă schimbată afectează doar textele care depind de ea.
- Fără generări la simpla deschidere a revistei. Bugetele existente se respectă.

**Cost:**
- **Întâi** măsurăm costul scrierii textului ca bază, separat de analiza foto. Reperul pentru analiza foto: 13 apeluri, 12.480 tokeni intrare, 2.864 ieșire, aproximativ £0.0021.
- Apoi comparăm, raportând separat:
  - foto și text;
  - apeluri și reîncercări;
  - tokeni și cost.
- Fără al doilea model.
- Fără test plătit fără aprobare.

**Teste cu furnizor simulat:**
- zero răspunsuri;
- Travel + Mamaia cu o singură legendă;
- analiză indisponibilă;
- cele trei voci;
- titlu, subtitlu, legendă, articol, full-page;
- încadrare și eșec fără mesaj pentru client;
- păstrarea textului manual;
- reutilizare fără reanaliza arhivei;
- reviste vechi;
- PDF fără text de exemplu.

**Limbă:** interfața rămâne în engleză, iar textul revistei e în limba aleasă de client. Exemplele în engleză britanică și română sunt doar pentru evaluare.

**Evaluarea editorială** (separată de teste): pe aceleași spread-uri, înainte și după, compară:
- cât de specific sună textul;
- dacă rămâne fidel surselor;
- dacă vocile sunt distincte;
- dacă textul încape.

Doar cu aprobarea rulărilor plătite.

## Livrare, în trei părți (fiecare se termină cu testele trecute)

- **A.** Pilonii (în ambele locuri, cu maparea răspunsurilor vechi) și vocea salvată pe revistă.
- **B.** Regulile de surse, analiza mai bogată, scrierea pe machetă, eșec tăcut, chei de reutilizare.
- **C.** Evaluarea editorială înainte/după, plătită doar cu aprobare.

## Rămâne de decis la finalizare

- Rândul fix pentru fiecare card de voce.
- Cum se mapează exact răspunsurile vechi din `issue.brief` pe cei patru piloni.


in plus: din barcode trebuie scoas x-ul, acum e cu bifat/debifat in menu