# AFIA — analyse financière locale pour TPE/PME

On lui donne un bilan et un compte de résultat en PDF (liasse fiscale, texte ou scan) ; il rend un rapport : la situation, **ce qui explique les évolutions**, les points de vigilance et les actions à mener, avec graphiques, en PDF. Tout tourne sur la machine : les documents ne sont envoyés nulle part.

> *In short: turns French financial statements (PDF, including the official tax forms) into an explained diagnosis. Amounts, ratios, causes and recommendations are computed by code; a local LLM (via Ollama) only classifies unknown labels, writes a short summary and comments sector benchmarks, under automatic checks.*

**Voir le résultat :** [rapport PDF](exemples/rapport_exemple.pdf) · [version texte](exemples/rapport_exemple.md) — entreprise fictive, sortie non retouchée.

![tests](https://github.com/Leandr75e/AFIA/actions/workflows/tests.yml/badge.svg)

## Démarrer

Python 3.10 ou plus (testé avec 3.11) et, pour le résumé rédigé et les scans, [Ollama](https://ollama.com/download).

```bash
git clone https://github.com/Leandr75e/AFIA.git
cd AFIA
pip install -r requirements.txt
ollama pull qwen2.5:7b   # environ 4,7 Go
ollama pull glm-ocr      # environ 2,7 Go, pour les PDF scannés
streamlit run app.py
```

Sous Windows, un double-clic sur `lancer.bat` suffit après `git clone`. L'interface a un bouton « Essayer avec l'entreprise fictive ».

En ligne de commande :

```bash
python -m afia exemples/menuiserie_fictive.pdf --nom "Menuiserie Exemple" \
    --donnees-secteur exemples/reperes_fictifs.json
```

Le rapport est écrit dans `runs/<nom>/rapport.pdf` (et `.md`).

## Qui fait quoi

| Tâche | Qui la fait |
|---|---|
| Lire une liasse 2050 à 2053 (codes des cases) ou un bilan libre (position des mots) | le code |
| Transcrire une page scannée | un modèle OCR local, sur des blocs découpés par le code |
| Rattacher un libellé courant à un poste comptable | le code (référentiel) |
| Rattacher un libellé inconnu | le modèle, qui ne voit pas les montants |
| Contrôler (bilan équilibré, résultat, totaux du document) | le code |
| Calculer soldes, équilibres, ratios | le code |
| Décomposer les évolutions du résultat, du besoin en fonds de roulement et de la trésorerie | le code, à l'euro près |
| Points forts, points de vigilance, actions à mener | le code, par des règles écrites |
| Résumé en quelques phrases, commentaire sectoriel | le modèle, puis vérification par le code |

Le modèle n'explique plus les évolutions : essayé sur ces phrases, un modèle local de 7 milliards de paramètres inversait des causes (« principalement grâce à… » pour ce qui pénalisait le résultat), sans qu'un contrôle des chiffres le voie. Ce qui reste de sa rédaction est refusé s'il cite un montant absent, retourne un sens, ou ajoute une cause, une comparaison ou un conseil ; après deux refus, il est abandonné.

## Architecture

```mermaid
flowchart TD
    PDF[Bilan + compte de résultat PDF] --> C{{Agent coordinateur}}
    C --> E{Extraction}
    E -- liasse 2050-2053 --> L[Lecture par codes de cases]
    E -- autre mise en page --> T[Lecture par position]
    E -. page scannée .-> O[Agent OCR : glm-ocr]
    T -. libellés inconnus .-> M[(Modèle local)]
    L & T & O --> K[Contrôles de cohérence]
    K -- rien d'exploitable --> STOP[Arrêt avec explication]
    K --> R[Soldes et ratios]
    R --> D[Diagnostic : causes, vigilances, actions]
    D --> A[Agents rédacteurs : synthèse, secteur]
    A --> V[Vérification du texte]
    D & V --> RAP[Rapport PDF + Markdown]
```

Le **coordinateur** ([`afia/coordinateur.py`](afia/coordinateur.py)) n'appelle l'OCR et les agents que s'ils sont utiles, s'arrête si les documents sont inexploitables, relance un appel qui échoue, sauvegarde chaque étape (une analyse interrompue reprend) et tient un journal. Sans Ollama (ou avec `--sans-llm`), le rapport reste complet, moins le texte rédigé.

## Liasse fiscale

Les pages 2050 à 2053 sont reconnues et lues case par case ; les annexes sont ignorées. Essayé sur le [formulaire officiel 2026](https://www.impots.gouv.fr/sites/default/files/formulaires/2050-liasse/2026/2050-liasse_5320.pdf) rempli de montants fictifs : les soldes retombent sur ceux attendus et les 9 contrôles passent. Ce millésime n'a plus de colonne N-1 : donner la liasse précédente avec `--n-1` (ou dans l'interface) pour obtenir les évolutions.

La liasse **simplifiée** (2033, régime réel simplifié) n'est pas encore reconnue par ses codes.

## Scans

L'agent OCR ([`afia/ocr.py`](afia/ocr.py)) utilise [glm-ocr](https://ollama.com/library/glm-ocr). Sur un bilan à mise en page libre, lu en une fois, ce modèle s'arrête souvent après le premier tableau et perd les titres ; le code redresse la page, la découpe, recoupe un bloc dont trop de rangées manquent, puis recolle les titres. Les pages lues ainsi sont signalées dans le rapport.

Pour une liasse scannée, la lecture en texte simple suffit (code puis montants) et perd bien moins de chiffres que la lecture en tableaux. Sur un scan **simulé** du formulaire officiel rempli, une ligne de 500 € n'a pas été transcrite ; tout le reste est exact, et deux contrôles signalent l'écart.

Essai sur des scans **simulés** de bilans libres (7 documents d'exemple et le document fictif, rendus en images inclinées et bruitées) : les 401 montants par poste sont identiques à ceux du PDF texte. C'est une borne haute : le découpage a été mis au point sur ces mêmes documents, et aucune photo ni scan réel n'a été testé.

## Options

| Option | Rôle |
|---|---|
| `--n-1 fichier.pdf` | documents de l'exercice précédent |
| `--donnees-secteur fichier` | repères sectoriels (JSON ou texte). Sans lui, AFIA écrit la demande de recherche à soumettre à l'outil de votre choix |
| `--siren 123456789` | complète nom, secteur et taille depuis le répertoire Sirene. Demande une clé [INSEE](https://portail-api.insee.fr) dans `INSEE_API_KEY` ; seul le SIREN est envoyé |
| `--sans-llm` | pas de texte rédigé (l'OCR reste actif pour les scans) |
| `--ocr auto\|toujours\|jamais` | pages sans texte (défaut), toutes, aucune |
| `--modele nom` | autre modèle Ollama |
| `--refaire` | ignore les étapes déjà calculées |

Variables d'environnement : `AFIA_OLLAMA_URL`, `AFIA_MODELE`, `AFIA_MODELE_ANALYSE`, `AFIA_MODELE_OCR`, `AFIA_OCR`, `AFIA_NUM_CTX`, `AFIA_DELAI`, `AFIA_RUNS`.

Sur un portable (RTX 4050, 6 Go de VRAM) : environ une minute avec le modèle, une seconde sans ; compter en plus 10 à 40 secondes par page scannée.

## Essai sur des comptes réels

Décembre 2026, sur les comptes 2024 publiés par quatre sociétés publiques locales :

| Document | Résultat après correction |
|---|---|
| Comptes avec liasse 2050 à 2053 | équilibre et totaux retrouvés à 1 € près |
| États financiers d'expert-comptable (30 pages avec annexes) | totaux retrouvés à quelques euros d'arrondi près |
| Rapport ne contenant que des tableaux de synthèse | analyse refusée, faute d'états complets |
| États collés en image dans un rapport | **échec** : l'OCR lit mal ces tableaux, l'analyse est refusée |

Cet essai a révélé des défauts que les documents d'exemple ne montraient pas : annexes additionnées aux états,
renvois « (2) » lus comme des montants, colonnes « Net » confondues, case totalement amortie mal lue. Ils sont
corrigés et couverts par des tests. Quatre documents ne font pas une mesure d'erreur : c'est un premier essai.

## État du projet

Commencé il y a deux ans pour le plaisir (une première version de la méthode, rendue en devoir d'analyse financière, a obtenu 19/20), réécrit et terminé en accéléré en décembre 2026. Le produit est complet mais **n'a pas encore servi sur un dossier réel** : il est testé sur des documents d'exemple, des montants fictifs et les quelques comptes publiés décrits ci-dessus.

## Limites

- Un chiffre mal lu par l'OCR n'est repéré que s'il déséquilibre un contrôle : comparer à l'original.
- Les mises en page libres n'ont été essayées que sur quelques exemples ; les contrôles signalent les lectures suspectes sans toutes les corriger.
- Les règles du diagnostic sont des seuils usuels, identiques pour tous les secteurs ; elles ne remplacent pas la connaissance de l'entreprise.
- Délais de paiement sans correction de TVA ; emprunts non ventilés par échéance.
- Repères sectoriels ni fournis ni vérifiés.
- Ce n'est pas un avis d'expert-comptable.

## Tests

```bash
python -m unittest discover tests
```

Ils tournent sans Ollama (modèle simulé), sous Linux et Windows à chaque envoi.

## Structure

```
afia/
  coordinateur.py    agent coordinateur
  extraction.py      lecture des PDF
  liasse.py          lecture des formulaires 2050 à 2053
  ocr.py             agent OCR (pages scannées)
  plan_comptable.py  référentiel des postes et libellés
  controles.py       identités comptables
  calcul.py          soldes, équilibres, ratios
  diagnostic.py      causes, points de vigilance, actions
  agents.py          agents rédacteurs et contrôle de leur texte
  verification.py    contrôle des chiffres cités
  secteur.py         repères sectoriels
  sirene.py          fiche INSEE (facultatif)
  rapport.py, pdf.py, graphiques.py   rapport
  llm.py             client Ollama
app.py               interface Streamlit
```
