# Laboratorul de layout: unde am rămas (23 dec. 2026)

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
| Culoarea revistei | O culoare și cel mult două alternative pe look (`accents` în `config/collections.json`). Wedding = roz #C75990 |
| Letrina | Una singură pe pagină, la textul cu serif (textul principal). Celelalte texte curente de pe pagină sunt fără serif și fără letrină |
| Centrare | Pe spațiul dintre liniile de lucru ale paginii, nu pe caseta din exemplu |
| Spații | Ale noastre: poza se oprește la cotor, între poze e distanța designului, iar textul stă la 5 mm de poză |
| Marginea | O poză până la tăietură doar dacă exemplul o ducea la mai puțin de 3 mm de ea, altfel la margine. Dacă are doar hârtie goală până la margine, stă pe linia de lucru |
| Top tip | Titlul „TOP TIP” mare, cu majuscule, pe un rând. Textul la mărimea intertitlurilor și mai gros, și primește cel puțin jumătate din loc. Textul nu iese niciodată din cerc |
| Bulina | Nu acoperă text: urcă (sau coboară) până se desparte de cuvinte |
| Textul curent | Niciodată colorat. Paragrafele și subtitlurile le alege clientul în editor |
| Cuprinsul | Exemplul se vede și se salvează așa cum arată. Lista de capitole și cifrele vin automat din revistă, așezate în cel mai mare spațiu liber |
| Rânduri | Previzualizarea umple exact câte rânduri ceri, iar caseta crește cât să le cuprindă |
| Nimic nu dispare pe tăcute | O casetă care nu mai are loc pe pagină e numită în previzualizare („This box is not on the page…”) |

## Ce e de făcut

| Ce | Cât de greu |
|---|---|
| Elemente pe colecție: fiecare colecție își alege elementele (de exemplu, Sport nu are neapărat bulina „Top tip”, ci alte elemente ale ei), iar laboratorul propune doar elementele colecției | Mediu |
| Cifre mari pe pozele cuprinsului, cu poza luată din capitolul respectiv (amânat la cererea ta) | Câteva ore |
| „details”: supratitlul de jos nu are loc (acum e semnalat în previzualizare) | Mic |
| „Contents”: titlul e semnalat ca „nu încape”, deși apare întreg | Mic |
| Pe cuprins, detectarea pozelor e mai slabă (poza cu inelele iese mică) | Mediu |
| „True passion”: titlul iese peste text (problemă mai veche) | Mediu |
| Câmpurile de mărime ale bulinei din panou nu mai au efect: de scos | Mic |
| Imaginile-exemplu Wedding de pe site sunt încă roșii: de refăcut în roz | Mic |
| Subtitluri: cu majuscule (acum) sau ca în sursă: aștept decizia | — |
| Commit: nimic nu e comis | Când spui |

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
