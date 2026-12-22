# Unique Magazine: raport

16 decembrie 2026. Aplicația rulează local. Cum se folosește: [README](../README.md).

## Ce exista

Un folder din `data/input` devenea revistă într-un singur design (`nord`), cu lorem ipsum, editarea textelor pe pagină, undo
și PDF A4 cu bleed. Nu avea încărcare din browser, AI, conturi, limite sau al doilea design.

## Ce s-a schimbat

- **Două template-uri**, Editorial Classic (fostul `nord`, extins) și Modern Visual, ambele cu copertă pe toată pagina. Sunt
  fișiere JSON; al treilea se adaugă ca folder, fără cod. Exemple: [Editorial Classic](examples/editorial_classic.jpg),
  [Modern Visual](examples/modern_visual.jpg). Textele din exemple sunt scrise de mână, nu de OpenAI.
- **Creare din browser:** exemplul se răsfoiește într-un modal, apoi titlu, limbă, Standard sau Premium și poze, cu un text
  opțional la fiecare. Numărul de pagini îl decide aplicația. Fluxul cu foldere a rămas.
- **Analiza AI**, o singură dată pentru fiecare poză și revistă. Se trimite o copie de 1024 px fără date ascunse, rezultatul se
  păstrează, iar alt template, altă limbă sau alt text nu o repetă. Furnizorul se poate înlocui.
- **Texte:** întâi cuvintele utilizatorului, apoi, numai la cerere, „Generate my story”, la persoana I și pe lungimea locului din
  pagină. Restul arată text blind estompat, doar în previzualizare.
- **Zece limbi** pentru tot ce se tipărește. Interfața este în engleză.
- **Corecturi:** texte, poziție, zoom și înlocuire la poze, rescriere cu AI, undo. Template-ul se alege la creare; serverul îl poate schimba și ulterior
  fără analiză nouă, dar pagina revistei nu mai are buton pentru asta, la cererea proprietarului.
- **Limite și costuri:** 50 de poze gratuit, 100 cu Premium, plată simulată, plafoane de buget pe zi și total, limite pe sesiune
  și IP, verificare anti-robot, acces numai pentru proprietar, ștergere manuală și automată (fără cont după 24 de ore, cu cont la șase luni, după un e-mail).

## Măsurat cu OpenAI (`gpt-5.4-nano`, poze la 1.024 px), înainte de 17 decembrie 2026

De la 17 decembrie 2026 modelul implicit este `gpt-6-luna` (0,10 $ / 0,50 $ la milion de tokeni). Pozele pleacă la 640 px,
iar cele cu fețe mici sau grupuri se trimit încă o dată la 1.024 px. Costurile de mai jos sunt cele vechi. Cele noi se măsoară
cu `manage.py compare_ai`.

| | Cost |
|---|---|
| Analiza unei poze (34 de poze măsurate) | 0,0004–0,0005 $ |
| Povestea unei reviste de 12 pagini | 0,005–0,016 $, de obicei sub 0,009 $ |
| Revistă de 12 pagini cu 16 poze, în total | 0,012–0,023 $ |

Tokenii sunt măsurați. Prețurile pe token (0,20 $ și 1,25 $ la milion) vin din surse terțe și trebuie confirmate în contul
OpenAI. Reviste de peste 12 pagini nu au fost măsurate cu AI real.

## Ce rămâne

- **De hotărât:** prețurile produselor.
- **De citit înainte de tipar:** povestea AI. Instrucțiunile interzic fapte inventate și numele sau cifrele fără sursă sunt
  respinse automat (la germană numai cifrele), dar textul adaugă trăiri și mici întâmplări care nu se pot verifica.
- **Fețele** sunt localizate numai de AI, aproximativ. Portretele trebuie privite.
- **Rezoluția mică** se vede doar la selectarea pozei și în lista de verificare a PDF-ului, la cererea proprietarului.
- **Înainte de publicare pe internet:** PostgreSQL, HTTPS, plată reală, o verificare anti-robot mai puternică.
- **Neincluse, conform cerinței:** Facebook, tipografii, comenzi, livrare, CMYK și PDF/X.
