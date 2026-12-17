# MyGlossyMagazine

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
puțin analiza AI a pozelor, „Generate my story” și „Rewrite with AI”. Celelalte setări sunt explicate în `.env.example`.

## Cum se folosește

1. **Make a magazine:** apeși pe o copertă de pe raft ca să răsfoiești exemplul, apoi alegi titlul, limba, Standard sau
   Premium și pozele. Sub fiecare poză poți scrie câteva cuvinte.
2. Aplicația alege coperta, ordinea și numărul de pagini.
3. Apeși pe un text sau pe o poză ca să le schimbi. Locurile necompletate arată lorem ipsum, care nu ajunge în PDF.
4. **✨ Generate my story** umple locurile rămase, la persoana I, din ce se vede în poze și din cuvintele tale.
5. Limba se schimbă oricând din bara revistei; textele scrise de tine rămân. Template-ul și produsul se aleg la creare.
6. **Unlock** simulează plata. După ea apare **Print PDF**; fișierul rămâne și în `data/output`.

Merge și cu foldere: pune un folder de poze în `data/input` și revista apare singură. Un folder al cărui nume începe cu `_` sau
`.` este ignorat. Pozele de acolo sunt doar citite. Explicațiile pot veni dintr-un `captions.json` pus lângă ele:
`{"IMG_2041.jpg": "Dimineața pe dig"}`. Un fișier numit `cover.jpg` sau `coperta.jpg` devine copertă.

| | Pagini | Poze |
|---|---|---|
| Previzualizare gratuită | ca produsul ales | maximum 50 |
| Standard | 12–36, din 4 în 4 | maximum 50 |
| Premium | 40, 48 sau 64 | maximum 100, după deblocare |

Se schimbă în `config/products.json`. Limbile și etichetele lor sunt în `config/languages.json`.

## De unde vin pozele

Rândul de sigle de pe prima pagină și din „Make a magazine” se configurează în `config/sources.json`. Browserul deschide pozele; aplicația
nu se conectează la niciun cont și nu cere nicio parolă.

| Sursă | Cum merge acum | Integrare directă, ca pas următor |
|---|---|---|
| Browser | Alegi sau tragi pozele | – |
| Folder | Alegi un folder, și din rețea; numele lui devine titlul. Pe acest calculator merge și `data/input` | – |
| Dropbox | Folderul sincronizat sau un ZIP | Dropbox Chooser: aplicație gratuită și App key |
| OneDrive | Folderul sincronizat sau un ZIP | File Picker v8: aplicație în Microsoft Entra |
| Google Drive | Folderul sincronizat sau un ZIP | Google Picker cu permisiunea `drive.file` |
| Google Photos | ZIP din „Download all” | Photos Picker API; biblioteca întreagă nu mai poate fi citită din 2025 |
| Facebook | ZIP din exportul datelor | `user_photos`: aprobare Meta și verificarea firmei |

## Un template nou

Un folder în `editorial_templates/`, fără cod:

| Fișier | Conținut |
|---|---|
| `design.json` | Ordinea paginilor: `front`, `modules` (grupuri de 4 pagini care se adaugă) și `back` |
| `style.json` | Fonturi, culori, mărimi. Are același `id` ca designul |
| `layouts/*.json` | Câte un fișier pentru fiecare pagină sau pagină dublă, în milimetri |
| `examples/*.jpg` | Paginile exemplului, în ordine; prima este coperta de pe raft |

Schema este în `apps/layouts/schema.py`. Testele verifică fiecare layout: suprapuneri, bleed, cât text încape.

## Unde se află lucrurile

| Folder | Conținut |
|---|---|
| `data/input` | Folderele tale cu poze |
| `data/uploads` | Pozele încărcate din browser |
| `data/output` | PDF-urile |
| `data/working` | Baza de date și previzualizările. Dacă îl ștergi, pierzi revistele |
| `docs` | Raportul și exemplele |
| `backup` | Versiuni vechi. Nu intră în git |

Revistele încărcate din browser, nedeblocate și nefolosite 14 zile, se șterg singure. Folderele din `data/input`, niciodată.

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
