# Laboratorul de layout: unde am rămas (24 dec. 2026)

Punct de plecare pentru data viitoare. Regulile complete, planul și etapele sunt în `docs/laborator-layout.md`, iar aici e doar starea de acum.

## Cum îl pornești

| Ce | Unde |
|---|---|
| Laboratorul (doar staff) | http://admin.localhost:8010/lab/ |
| Site-ul (Docker) | container `myglossymagazine-web-1`, port 8010, ramura `texte-noi` |
| După o schimbare în Python | `docker restart myglossymagazine-web-1` (rulează cu `--noreload`) |
| Exemplele (nu intră în git) | `docs/exemple/wedding/` (1_aisle, 2_country_charm, 3_true_passion, 4_details, 5_ceremony, 6_contents) |
| Încercare rapidă a unui exemplu | `docker exec myglossymagazine-web-1 python data/working/try_propose_preview.py docs/exemple/wedding/4_details.png` scoate `data/working/pp.png` și `pp_both.png` |
| Verificare suprapuneri și margini | `docker exec myglossymagazine-web-1 python data/working/overlaps.py` |
| Testele | `tests/test_lab.py`, `tests/test_layout.py` (pe host, cu `WORKING_DIR` într-un dosar propriu) |

## Ce face laboratorul acum

| Pas | Ce se întâmplă |
|---|---|
| 1. Încarci exemplul | Poza unei pagini din altă revistă, salvată în `docs/exemple/<colecție>/` |
| 2. Propune | Găsește singur pozele, textele, titlurile și bulinele, cu fontul și mărimea lor (`apps/lab/detect.py`) |
| 3. Reguli automate | Spații, aliniere pe liniile de lucru, margini, culoarea revistei, letrina, colțurile cu titlul revistei și numerele de pagină |
| 4. Modifici de mână | Muți, redimensionezi, adaugi sau ștergi casete. Schimbi rânduri, aliniere, stil, font. Ce schimbi tu rămâne |
| 5. Previzualizare | Pagina noastră reală, cu poze și text de probă, peste exemplu (`apps/lab/drafting.py`). Ce nu încape și ce lipsește sunt numite |
| 6. Salvează | O ciornă JSON lângă layouturi, care nu intră încă în nicio revistă |

## Reguli stabilite (valabile pentru toate revistele)

| Regula | Pe scurt |
|---|---|
| Titlul revistei și numerele de pagină | Titlul în colțul de sus, numerele în colțul de jos. Albe peste poze închise. Niciodată luate din exemplu |
| Culoarea revistei | O culoare și cel mult două alternative pe look (`accents` în `editorial_templates/looks/<colecție>/look.json`). Wedding = roz #C75990 |
| Letrina | Una singură pe pagină, iar la un spread una pe tot spreadul, la textul cu serif (textul principal). Celelalte texte curente de pe pagină sau spread sunt fără serif și fără letrină |
| Centrare | Pe spațiul dintre liniile de lucru ale paginii, nu pe caseta din exemplu |
| Spații | Ale noastre: poza se oprește la cotor, între poze e distanța designului, iar textul stă la 5 mm de poză |
| Marginea | O poză până la tăietură doar dacă exemplul o ducea la mai puțin de 3 mm de ea, altfel la margine. Dacă are doar hârtie goală până la margine, stă pe linia de lucru |
| Good to know | Titlul „GOOD TO KNOW” (fost „Top tip”) mare, cu majuscule, pe un rând. Textul la mărimea intertitlurilor și mai gros, și primește cel puțin jumătate din loc. Textul nu iese niciodată din cerc |
| Bulina | Nu acoperă text: urcă (sau coboară) până se desparte de cuvinte |
| Textul curent | Niciodată colorat. Paragrafele și subtitlurile le alege clientul în editor |
| Subtitluri | Ca în sursă, adică așa cum le scrie clientul. Cu majuscule doar dacă așa e setat în laborator, la Text · body („Subtitluri: majuscule”) |
| Cuprinsul | Exemplul se vede și se salvează așa cum arată. Lista de capitole și cifrele vin automat din revistă, așezate în cel mai mare spațiu liber |
| Rânduri | Previzualizarea umple exact câte rânduri ceri, iar caseta crește cât să le cuprindă |
| Nimic nu dispare pe tăcute | O casetă care nu mai are loc pe pagină e numită în previzualizare („This box is not on the page…”) |

## Făcut pe 24 dec. 2026

| Ce | Cum |
|---|---|
| „details”: supratitlul de jos | Era numărul paginii din exemplu („106 BRIDETOBE.COM.AU”) lipit de umbra unei poze: un singur rând în ultimii 20 mm ai paginii e acum folio, deci nu se mai propune. Paragraful „GOOD GROOMING”, citit ca titlu (rânduri contopite de scanare), e acum text curent |
| „Contents”: titlul semnalat ca „nu încape” | Caseta unui text cu mărime măsurată crește cât să-și cuprindă rândurile la cea mai mică mărime (măsurată pe cerneala literelor, îi lipsea loc deasupra și dedesubt). Lista de capitole apare și în încercarea rapidă |
| „True passion”: titlul peste text | Paragraful de jos („AUTUMN THEME”) era citit ca titlu plus un rând: două sau trei rânduri contopite se recunosc acum și după marginea dreaptă, iar textul ocolește pe partea cealaltă o poză mică din interiorul lui. Un titlu pe un rând poate coborî la 3/4 din mărimea ghicită, ca să încapă în lățimea exemplului |
| Câmpurile de mărime ale bulinei | Scoase din panou; a rămas „Rânduri sfat”, singurul care mai are efect |
| Imaginile-exemplu Wedding | Refăcute în roz: `tools/examples/make.py` trimite acum culoarea look-ului |
| Letrina | Una pe pagină, iar la un spread una pe tot spreadul |
| Testele | Capacitățile Top tip din layouturile Wedding, măsurate cu fonturile reale (7 teste căzute înainte) |

Încercarea rapidă dă acum zero semnalări pe 5 din cele 6 exemple Wedding.

## Ce e de făcut

| Ce | Cât de greu |
|---|---|
| Elemente pe colecție: fiecare colecție își alege elementele (de exemplu, Sport nu are neapărat bulina „Top tip”, ci alte elemente ale ei), iar laboratorul propune doar elementele colecției. Trebuie întâi lista elementelor fiecărei colecții | Mediu |
| „Country charm”: paragraful de sub titlu iese un singur „rând” de 56 mm, iar lista „Contributors” nu e găsită. Scanarea e atât de moale încât între rânduri nu rămâne niciun rând alb: trebuie altă citire a rândurilor, care atinge toate exemplele (problemă mai veche, era și în commit) | Mediu |
| Pe cuprins, accesoriile decupate (sandaua, cerceii) ies ca o poză mică. La rezoluția exemplelor (~2 px/mm) nu se deosebesc sigur de poze adevărate (hârtie în dreptunghi: 17% față de 13–19% la poze reale): deocamdată se pun de mână, cu „Accesoriu” | Mediu |
| Cifre mari pe pozele cuprinsului, cu poza luată din capitolul respectiv (amânat la cererea ta) | Câteva ore |
| Commit: totul e comis și urcat (24 dec. 2026) | — |

## Fișierele laboratorului

| Fișier | Ce conține |
|---|---|
| `apps/lab/detect.py` | Detectarea din exemplu, spațiile, alinierea, bulinele, cuprinsul |
| `apps/lab/drafting.py` | Ciorna în formatul revistei, previzualizarea, textul de probă, lista cuprinsului |
| `apps/lab/views.py`, `apps/lab/urls.py` | Paginile și cererile laboratorului |
| `templates/lab/`, `static/lab/lab.js`, `static/lab/lab.css` | Ecranul laboratorului |
| `apps/layouts/resolver.py` | Regulile valabile în toate revistele: culoare, letrină, fonturi, Top tip |
| `docs/laborator-layout.md` | Planul și toate regulile |
| `tests/test_lab.py` | Testele laboratorului |
