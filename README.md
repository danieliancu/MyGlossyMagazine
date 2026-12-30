# Chique Magazine

Alegi un template, dai un titlu, pui pozele și primești o revistă A4 gata de răsfoit și de corectat. Rulează pe
calculatorul tău. Singurul serviciu extern este AI-ul, și numai dacă pui o cheie.

## Pornire

```powershell
.\start.ps1
```

Prima pornire pregătește Python. `Ctrl+C` oprește tot. Dacă portul 8000 este ocupat: `.\start.ps1 -Port 8010`.
Dacă Windows blochează scriptul: `powershell -ExecutionPolicy Bypass -File .\start.ps1`.

### Cheia pentru AI

Copiază `.env.example` ca `.env`, pune cheia după `OPENAI_API_KEY=` și repornește aplicația. Fără cheie totul merge, mai
puțin analiza AI a pozelor, „Generate my story” și „Let us rewrite it”. Celelalte setări sunt explicate în `.env.example`.

Modelul implicit este `gpt-6-luna`. Toate pozele sunt analizate. AI-ul primește o copie de 640 px, fără date ascunse. Pozele cu
fețe mici, grupurile și persoanele fără față găsită se trimit încă o dată la 1.024 px, iar a doua cerere se plătește separat.
Analiza se face o singură dată pentru fiecare poză. Nu se repetă la răsfoire, la rearanjare sau la schimbarea modelului.

Pentru comparații, fără să salveze ceva și fără să folosească bugetul aplicației:

```powershell
.venv\Scripts\python manage.py compare_ai photos <folder> --run openai:gpt-6-luna:1024 --run openai:gpt-6-luna:640 --run qwen:qwen3.7-flash:640
.venv\Scripts\python manage.py compare_ai texts <id revistă> --run openai:gpt-6-luna --run qwen:qwen3.7-flash
```

Qwen are nevoie de `QWEN_API_KEY`. Până nu sunt verificate regiunea și condițiile de date, folosește numai poze proprii sau de test.

## Cum se folosește

1. Pe prima pagină apeși pe o copertă de pe raft ca să răsfoiești exemplul, apoi **Make this magazine**. Alegi
   titlul, limba, pozele și Standard sau Premium. Sub fiecare poză poți scrie câteva cuvinte.
2. Aplicația alege coperta, ordinea și numărul de pagini.
3. Apeși pe un text sau pe o poză ca să le schimbi. Locurile necompletate arată text blind, estompat și cu contur punctat, care nu ajunge în PDF.
4. **Edit → Generate my story** întreabă un singur câmp opțional, **Names, place and date** (orice se scrie acolo e folosit pentru toată revista, în `issue.brief["details"]`), și stilul (Editorial sau Warm; Playful de dinainte se scrie ca Editorial), apoi umple locurile rămase din ce se vede în poze și din cuvintele de sub ele.
   **Faptele se spun în chatul fiecărui spread** (*Tell us about these pages*, jos în stânga; pe telefon lângă *All pages*): e singurul loc, în afară de textele de sub poze, unde clientul ne dă fapte. E opțional: butonul are un punct când spreadul e scris doar din poze, iar lista ⚠ amintește („N spreads were written from the photos alone”).
   Un fapt doar apare în chat, fără răspuns; un mesaj despre altceva primește un răspuns din cod, fără AI, care trimite la butonul potrivit (preț → Order, poze → click pe poză, aranjare → More layouts); un mesaj „pentru toată revista” se păstrează separat. Fiecare mesaj are × ca să fie retras.
   **Write it with this** rescrie doar acel spread (textele noastre, nu ale clientului), cu Copy Editor o singură dată față de restul revistei; se plătește ca „Owner”, de cel mult 3 ori pe spread, iar Undo aduce textele vechi și păstrează chatul.
   Faptele stau în `edits["told"]` pe rolul spreadului (deci rămân la refacerea revistei și intră în *Rewrite my story* pentru acele pagini), iar numele din ele sunt acceptate peste tot de verificarea writerului. Un spread despre care s-a spus ceva nu se mai rescrie singur când i se mută pozele: fereastra textului oferă *Check what I told you* și *Write it again with what I told you*. Layouturile alternative cresc cu faptele spuse (`TOLD_ROOM`). Faptele merg și la rescrierile automate (poze mutate, layout schimbat, Shorten). Copy Editor trimite înapoi, o dată, un cuvânt cu înțeles spus a treia oară pe același spread și formulele goale („nu e nevoie de multe”, „cineva…, cineva…, cineva…”). Pilonii de dinainte (`issue.brief`) se citesc în continuare la revistele vechi.
   Bifa **Add a caption to every photo** (la „Write my story for me” și în fereastra **Rewrite my story**) pune captionul scris și pe pozele mari, fără cost nou.
5. Limba se schimbă oricând din bara revistei; textele scrise de tine rămân. Template-ul și produsul se aleg la creare.
6. **Unlock** vinde PDF-ul sau un exemplar tipărit. Fără cheie Stripe, plata este simulată. După ea apare **Print PDF**; fișierul rămâne și în `data/output`.

Merge și cu foldere: pune un folder de poze în `data/input` și revista apare singură. Un folder al cărui nume începe cu `_` sau
`.` este ignorat. Pozele de acolo sunt doar citite. Explicațiile pot veni dintr-un `captions.json` pus lângă ele:
`{"IMG_2041.jpg": "Dimineața pe dig"}`. Un fișier numit `cover.jpg` sau `coperta.jpg` devine copertă.

| | Pagini | Poze |
|---|---|---|
| Standard | 12, 16, 20, 24 sau 28 | maximum 40 |
| Premium | 40, 48 sau 64 | maximum 100; peste 40 de poze clientul alege Premium sau mai puține poze |

Se schimbă în `config/products.json`, împreună cu hârtia, legarea și prețurile. Limbile și etichetele lor sunt în `config/languages.json`.

Meniul și paginile „By Occasion”, „By Theme” și „By Style” sunt în `config/collections.json`: nume și text. Setările fiecărei colecții (design, copertă, pagini) sunt în `editorial_templates/looks/<colecție>/look.json`.

## De unde vin pozele

Rândul de sigle din „Make a magazine” se configurează în `config/sources.json`. Browserul deschide pozele; aplicația
nu se conectează la niciun cont și nu cere nicio parolă.

| Sursă | Cum merge acum | Integrare directă, ca pas următor |
|---|---|---|
| Browser | Alegi sau tragi pozele | – |
| Folder | Alegi un folder, și din rețea; numele lui devine titlul. Pe acest calculator merge și `data/input` | – |
| Facebook | ZIP din exportul datelor | `user_photos`: aprobare Meta și verificarea firmei |

## Reviste tipărite

Clientul alege adresa din Regatul Unit, vede revista înghețată, „Standard delivery: FREE” și totalul, apoi plătește la Stripe.
Aplicația face două PDF-uri (interiorul și coperta, tipărită pe ambele fețe) și le trimite la Bookvault. Codul este în `apps/orders`.

Pornirea, în ordinea aceasta:

Tot ce lipsește se vede în admin, la **Printing → Set-up**.

1. Completează în `.env` cheile explicate în `.env.example`: Stripe (întâi cele de test), Bookvault, Resend. Comisionul, TVA-ul și câștigul minim se scriu direct în Set-up; `.env` se folosește numai pentru ce rămâne gol acolo.
2. Apasă „Ask the printer” în Set-up, sau rulează `.venv\Scripts\python manage.py check_bookvault`. Întreabă de toate cele opt combinații și nu comandă nimic.
3. În admin, la **Printing → Editions for print**, bifezi ce a confirmat Bookvault și proba tipărită. Pagina arată ce mai lipsește.
4. Abia apoi `PRINT_LIVE=1` și „printed copies on sale”. Cu `PRINT_LIVE=0`, cheile Stripe reale sunt refuzate și nicio comandă nu ajunge la tipar.

Trimiterea este **manuală**: fiecare comandă așteaptă „Approve & send to print”. Automată devine numai când bifezi tu, separat pentru
Standard și Premium, și se oprește singură după mai multe erori la rând. Ce nu se potrivește (fișier, cost, adresă, plată) apare la
„Needs manual review”, cu motivul. O comandă fără răspuns clar este căutată la Bookvault înainte să fie trimisă din nou.

Emailurile, trimiterea și urmărirea comenzilor le face workerul, deci `runworker` trebuie să meargă.

## Modelele de pornire

Colecțiile care încă nu au pagini proprii („Coming soon”) pornesc de la un model general, din `editorial_templates/starters/`. Un model nou este un folder acolo, fără cod:

| Fișier | Conținut |
|---|---|
| `design.json` | Ordinea paginilor: `front`, `modules` (grupuri de 4 pagini care se adaugă) și `back` |
| `style.json` | Fonturi, culori, mărimi. Are același `id` ca designul: `starter_<folder>` |
| `layouts/*.json` | Câte un fișier pentru fiecare pagină sau pagină dublă, în milimetri |
| `examples/*.jpg` | Paginile exemplului, în ordine; prima este coperta de pe raft |

Schema este în `apps/layouts/schema.py`. Testele verifică fiecare layout: suprapuneri, bleed, cât text încape.

### Paginile proprii ale unei colecții

O colecție cu pagini proprii (acum Wedding și Birthday) este propriul ei design și ține **totul** în folderul ei, `editorial_templates/looks/<colecție>/`. Nu împarte nimic cu alta:

| Fișier | Conținut |
|---|---|
| `look.json` | Cum se citește revista, designul, numele de pe copertă și culorile, copertele și paginile proprii, temele și momentele pozelor, cuvintele copertei de probă |
| `design.json` | Ordinea paginilor. Un loc fără `layouts` primește oricare dintre paginile duble din `look.json` |
| `style.json`, `typography.json` | Fonturile, mărimile și culorile ei |
| `custom_styles.json` | Stilurile ei speciale: bulină, citat, card, polaroid. O pagină cere unul după nume (`"custom": "badge"`) și îl găsește doar în colecția ei |
| `layouts/*.json` | Paginile ei. Fișierul are numele paginii: `wedding_aisle.json` |
| `art/` | Grafica și accesoriile ei, cu sursele în `credits.json` |
| `drafts/` | Ciornele din laborator ale colecției |
| `examples/*.jpg` | Revista exemplu a colecției |

`config/collections.json` păstrează doar ce spune site-ul despre colecție.

**Legăturile.** Redacția citește direct aceste fișiere: Photo Editor ia `themes` și `moments`, Layout Designer ia `design.json` și lista de pagini. Un nume greșit nu ar opri nimic, pagina doar nu ar mai fi aleasă. De aceea `apps/magazines/links.py` urmărește fiecare nume, la pornire (`manage.py check`) și în teste. O pagină păstrată, dar nefolosită, se trece în `look.json` → `"resting"`.

**Accesoriile colecției.** O pagină poate avea un loc de accesoriu (`"type": "art", "pool": true`), de exemplu paginile Wedding cu o singură poză și puțin text (`wedding_keepsake`, `wedding_keepsake_left`, `wedding_still`, `wedding_vista`). Locul primește unul dintre accesoriile din `look.json` → `"accessories"`, fiecare o singură dată pe revistă cât timp mai sunt altele (nici cel pe care revista îl arată deja, de pildă verighetele din cuprins). Un accesoriu nou se face dintr-o poză a unui obiect pe fundal alb:

```
.venv\Scripts\python tools\cutout.py poza.jpg wedding_ribbon --look wedding --source "https://... (licența)"
```

Unealta decupează albul de la margini și salvează `editorial_templates/looks/wedding/art/wedding_ribbon.png` (cel mult 1600 px), cu sursa în `credits.json`. Apoi numele se adaugă în `"accessories"`. Opțiuni:
- `--whiten` albește un fundal crem sau gri deschis;
- `--key` scoate culoarea fundalului, pentru un obiect alb pe gri (un card);
- `--shadow` pune o umbră fină, ca un obiect alb să se vadă pe pagina albă.

Accesoriul stă mare în pagină, tăiat de marginile ei (`"fit": "cover"`, `anchor`, `zoom`, `bleed_edges`). Dacă fotografia însăși a tăiat obiectul (cureaua unui papion), unealta notează latura în `art/edges.json`, iar pagina întoarce accesoriul în oglindă ca latura tăiată să cadă pe marginea paginii. Accesoriile Wedding: petale de lalea, buchet, petale, card de așezare, perle, papion. Un loc de accesoriu fără accesoriu nu desenează nimic. Fiecare dintre aceste pagini are și un bloc scurt de text (`body`, cu letrină); la `wedding_vista` textul stă pe un panou alb (`"type": "rect"`) care taie din accesoriu.

**Pagini pentru un singur subiect.** `wedding_music` (o vioară decupată pe tot spread-ul, trei poze în golful ei, textul pe o coloană) e trecută în `look.json` → `"only_with_subject"`: revista o primește doar când Photo Editor găsește subiectul ei (`"themes"`) în poze și nu o pune niciodată în locul unei pagini mai liniștite. Clientul o poate alege oricând din layouturile alternative ale unui spread cu trei poze.

**Clientul poate alege alt layout** pentru un spread (în editor, *More layouts*): paginile colecției cu același număr de poze. Alegerea se păstrează în `edits["layouts"]` (rol → layout) și la refacerea revistei.

## Unde se află lucrurile

| Folder | Conținut |
|---|---|
| `data/input` | Folderele tale cu poze |
| `data/uploads` | Pozele încărcate din browser |
| `data/output` | PDF-urile |
| `data/orders` | Fișierele comenzilor tipărite, păstrate 90 de zile după expediere |
| `data/working` | Baza de date și previzualizările. Dacă îl ștergi, pierzi revistele |
| `docs` | Raportul și exemplele |
| `tools/films` | Unealta care filmează editorul pentru prima pagină |
| `backup` | Versiuni vechi. Nu intră în git |

Revistele încărcate din browser se șterg singure așa:

- **fără cont:** după 24 de ore fără activitate; după închiderea browserului nu se mai regăsesc, dacă nu te-ai conectat înainte;
- **cu cont, nedeblocate:** la șase luni de la ultima modificare, numai după un e-mail trimis cu 30 de zile înainte. Cât timp e-mailul (Resend sau `EMAIL_*`, și `PUBLIC_SITE_URL` în `.env`) nu este configurat, nu se șterg;
- **deblocate și folderele din `data/input`:** niciodată. O revistă cu un exemplar în lucru nu poate fi ștearsă nici de client.

## Filmele de pe prima pagină

Filmele din „See how it comes together” arată editorul adevărat. Când i se schimbă aspectul, se refac așa:

```powershell
.venv\Scripts\python tools\films\make.py                  # toate nouă, doar de privit, în data\working\films\films
.venv\Scripts\python tools\films\make.py text move        # numai acestea
.venv\Scripts\python tools\films\make.py text --publish   # și le pune pe site, în static\care
```

Are nevoie de Node 20, ffmpeg și Edge sau Chrome. Pornește o copie separată a aplicației, cu revista exemplu din `tools/films` și
un AI simulat: nu costă nimic și nu atinge revistele tale. Scenele sunt la sfârșitul fișierului `tools/films/film.mjs`.

Primii doi pași, „Lay out your photos” și „Write your story”, nu sunt filme. Se desenează în pagină, în `static/care.js`. Pozele lor de
întâi, care se văd pe telefon și până pornesc (`placed.webp`, `told.webp`), se fac tot din `make.py`, din animația din pagină.

## Teste

```powershell
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

Testele folosesc un AI simulat și nu costă nimic.

## Limite

- **Tipar:** PDF A4, RGB, cu 3 mm bleed și fonturi incluse. Nu este CMYK sau PDF/X. Cere tipografiei cerințele ei și o probă.
- **Fețe:** zonele de protejat vin de la AI și sunt aproximative. Fără AI, fețele nu sunt recunoscute.
- **Pe internet:** nu e pregătită încă. Cel puțin `DEBUG=0`, `LOCAL_FOLDERS=0`, HTTPS și PostgreSQL.
