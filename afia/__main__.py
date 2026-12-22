"""Ligne de commande : python -m afia bilan.pdf [compte_de_resultat.pdf] --nom "Ma société"."""
import argparse
import sys
from pathlib import Path

from .config import Config
from .coordinateur import AnalyseImpossible, Coordinateur
from .sirene import ErreurSirene, fiche


def main(argv=None) -> int:
    for flux in (sys.stdout, sys.stderr):
        if hasattr(flux, "reconfigure"):
            flux.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="afia", description="Analyse financière par agents locaux.")
    p.add_argument("fichiers", nargs="+", help="PDF du bilan et du compte de résultat (un ou plusieurs)")
    p.add_argument("--n-1", dest="n_1", nargs="+", default=[], metavar="PDF",
                   help="documents de l'exercice précédent, si ceux de N n'ont pas de colonne N-1")
    p.add_argument("--nom", help="nom de l'entreprise (par défaut : nom du premier fichier)")
    p.add_argument("--siren", help="complète nom, secteur et taille depuis l'INSEE (clé INSEE_API_KEY)")
    p.add_argument("--secteur", default="")
    p.add_argument("--ville", default="")
    p.add_argument("--taille", default="", help="TPE, PME…")
    p.add_argument("--donnees-secteur", help="fichier JSON ou texte de repères sectoriels")
    p.add_argument("--modele", help="modèle Ollama (défaut : qwen2.5:7b)")
    p.add_argument("--sorties", help="dossier des résultats (défaut : runs)")
    p.add_argument("--ocr", choices=["auto", "toujours", "jamais"],
                   help="lecture des pages scannées (défaut : auto)")
    p.add_argument("--sans-llm", action="store_true", help="chiffres et contrôles uniquement (l'OCR reste actif pour les scans)")
    p.add_argument("--refaire", action="store_true", help="ignorer les étapes déjà calculées")
    a = p.parse_args(argv)

    config = Config()
    if a.ocr:
        config.ocr = a.ocr
    if a.modele:
        config.modele = a.modele
    if a.sorties:
        config.dossier_runs = Path(a.sorties)
    try:
        if a.siren:
            trouve = fiche(a.siren)
            print(f"INSEE : {trouve['nom']}")
            a.nom, a.secteur, a.taille = a.nom or trouve["nom"], a.secteur or trouve["secteur"], a.taille or trouve["taille"]
        rapport = Coordinateur(config, avec_llm=not a.sans_llm).analyser(
            a.fichiers, a.nom or Path(a.fichiers[0]).stem, secteur=a.secteur, ville=a.ville, taille=a.taille,
            donnees_secteur=a.donnees_secteur, fichiers_n1=a.n_1, reprendre=not a.refaire)
    except (AnalyseImpossible, ErreurSirene, OSError) as e:
        print(f"Analyse impossible : {e}", file=sys.stderr)
        return 1
    print(f"Rapport : {rapport.resolve()}")
    print(f"Version PDF : {rapport.with_suffix('.pdf').resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
