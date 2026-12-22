# AFIA — analyse financière par agents locaux

À partir du bilan et du compte de résultat en PDF d'une TPE/PME, AFIA lit les montants (PDF texte ou scannés), vérifie leur cohérence, calcule les soldes et les ratios, puis fait rédiger un diagnostic par des agents (modèle de langage local, via [Ollama](https://ollama.com)). Les documents ne quittent pas la machine.

> *In short: a local multi-agent pipeline that turns French financial statements (PDF) into a checked, ratio-based analysis report. Figures are computed by code (scanned pages are first transcribed by a local OCR model); the LLM only classifies unknown labels and writes the commentary, and every amount it quotes is checked against the data.*

[Exemple de rapport](exemples/rapport_exemple.md) · entreprise fictive, sortie non retouchée.

## Principe

Un petit modèle local se trompe sur les chiffres. Il n'a donc pas à en produire :

| Tâche | Qui la fait |
|---|---|
| Lire les montants d'un PDF texte (position des mots dans la page) | le code |
| Transcrire une page scannée | un modèle OCR local, sur des blocs découpés par le code |
| Rattacher un libellé courant à un poste comptable | le code (référentiel) |
| Rattacher un libellé inconnu | le modèle, qui ne voit pas les montants |
| Contrôler (bilan équilibré, résultat, totaux du document) | le code |
| Calculer soldes, équilibres, ratios et sens des évolutions | le code |
| Comparer aux repères du secteur (au-dessus / en dessous) | le code |
| Commenter et recommander | le modèle |
| Vérifier que les chiffres cités existent | le code, avec demande de réécriture |

## Architecture

```mermaid
flowchart TD
    PDF[Bilan + compte de résultat PDF] --> C{{Agent coordinateur}}
    C --> E[Extraction]
    E -. page scannée .-> O[Agent OCR : glm-ocr]
    O -. tableaux et titres .-> E
    E -. libellés inconnus .-> M[(Modèle local)]
    E --> K[Contrôles de cohérence]
    K -- rien d'exploitable --> STOP[Arrêt avec explication]
    K --> R[Soldes et ratios]
    R --> A1[Agent activité]
    R --> A2[Agent structure financière]
    R --> A3[Agent secteur, si repères fournis]
    A1 & A2 & A3 --> A4[Agent diagnostic]
    A1 & A2 & A3 & A4 --> V[Vérification des chiffres]
    V -- chiffre absent : une réécriture --> M
    V --> RAP[Rapport Markdown]
```

Le **coordinateur** ([`afia/coordinateur.py`](afia/coordinateur.py)) :

- décide quels agents lancer selon ce qui a été lu (pas d'agent sectoriel sans repères, pas d'analyse de structure sans bilan) ;
- n'appelle l'**agent OCR** que pour les pages sans texte, ou si le texte du PDF ne donne rien d'exploitable ;
- s'arrête si les documents ne contiennent rien d'exploitable, et signale les incohérences aux agents et au lecteur ;
- relance un appel qui échoue, et continue si un agent reste en échec ;
- sauvegarde chaque étape : une analyse interrompue reprend où elle s'est arrêtée, et tout est recalculé si les documents ou le code changent ;
- tient un journal (`journal.jsonl`) et écrit dans le rapport ce qui a été fait ou non.

Sans Ollama (ou avec `--sans-llm`), le rapport contient les contrôles et les chiffres.

## Lecture des scans

L'agent OCR ([`afia/ocr.py`](afia/ocr.py)) utilise [glm-ocr](https://ollama.com/library/glm-ocr) (2,7 Go). Sur une page entière, ce modèle s'arrête souvent après le premier tableau et perd les titres ; le code redresse donc la page, la découpe aux grands espaces, recoupe un bloc dont trop de rangées manquent, puis recolle les titres à partir d'une seconde lecture en texte simple. Les pages lues ainsi sont signalées dans le rapport.

Essai sur des scans **simulés** (les 7 documents d'exemple et le document fictif, rendus en images inclinées et bruitées) : les 401 montants par poste sont identiques à ceux lus dans le PDF texte. C'est une borne haute : le découpage a été mis au point sur ces mêmes documents, et aucune photo ni scan réel n'a été testé.

## Installation

Python 3.10 ou plus (testé avec 3.11 sous Windows) et [Ollama](https://ollama.com/download).

```bash
git clone https://github.com/Leandr75e/AFIA.git
cd AFIA
pip install -r requirements.txt
ollama pull qwen2.5:7b   # environ 4,7 Go
ollama pull glm-ocr      # environ 2,7 Go, pour les PDF scannés
```

## Utilisation

```bash
python -m afia exemples/menuiserie_fictive.pdf --nom "Menuiserie Exemple" \
    --secteur Menuiserie --taille TPE --donnees-secteur exemples/reperes_fictifs.json
```

Le rapport est écrit dans `runs/<nom>/rapport.md`. Interface web : `streamlit run app.py`.

L'exemple contient volontairement un libellé libre (« Loyer de l'atelier et électricité ») : avec `--sans-llm`, il reste non rattaché et les contrôles le signalent.

| Option | Rôle |
|---|---|
| `--donnees-secteur fichier` | repères sectoriels (JSON ou texte). Sans ce fichier, AFIA écrit la demande de recherche à soumettre à l'outil de votre choix |
| `--sans-llm` | contrôles et chiffres seulement (l'OCR reste actif pour les scans) |
| `--ocr auto\|toujours\|jamais` | lecture OCR : pages sans texte (défaut), toutes, aucune |
| `--modele nom` | autre modèle Ollama |
| `--refaire` | ignore les étapes déjà calculées |

Variables d'environnement : `AFIA_OLLAMA_URL`, `AFIA_MODELE`, `AFIA_MODELE_ANALYSE`, `AFIA_MODELE_OCR`, `AFIA_OCR`, `AFIA_NUM_CTX`, `AFIA_DELAI`, `AFIA_RUNS`.

Ordre de grandeur sur un portable (RTX 4050, 6 Go de VRAM) : 2 à 5 minutes avec le modèle, moins d'une seconde sans ; compter en plus 10 à 40 secondes par page scannée.

## Tests

```bash
python -m unittest discover tests
```

Ils tournent sans Ollama (modèle simulé) sur le document fictif généré par [`exemples/generer_exemple.py`](exemples/generer_exemple.py).

## Limites

- **Scans** : un chiffre mal lu par l'OCR n'est repéré que s'il déséquilibre un contrôle. Comparer les montants à l'original. Photos de mauvaise qualité, cachets et écriture manuscrite non testés.
- **Mises en page** : essayé sur quelques documents d'exemple, pas sur de vraies liasses fiscales en volume. Les contrôles signalent les lectures suspectes, ils ne les corrigent pas tous.
- **Le modèle reste un petit modèle** : la vérification garantit qu'un montant cité existe dans les données, pas qu'il est attribué au bon indicateur ni que le raisonnement est juste. Le rapport est à relire.
- **Ratios** : certains sont des approximations annoncées comme telles (délais de paiement sans correction de TVA ; emprunts non ventilés par échéance, donc la liquidité ignore leur part à court terme).
- **Repères sectoriels** : AFIA n'en fournit pas et ne vérifie pas ceux qu'on lui donne.
- Ce n'est pas un avis d'expert-comptable.

## Structure

```
afia/
  coordinateur.py    agent coordinateur
  extraction.py      lecture des PDF
  ocr.py             agent OCR (pages scannées)
  plan_comptable.py  référentiel des postes et libellés
  controles.py       identités comptables
  calcul.py          soldes, équilibres, ratios
  agents.py          agents rédacteurs
  verification.py    contrôle des chiffres cités
  secteur.py         repères sectoriels
  rapport.py         assemblage du rapport
  llm.py             client Ollama
app.py               interface Streamlit
```
