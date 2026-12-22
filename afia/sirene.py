"""Fiche d'entreprise depuis le répertoire Sirene de l'INSEE (facultatif).

C'est la seule fonction d'AFIA qui utilise internet, et seulement si un SIREN
est demandé : seul ce numéro est envoyé. La clé se lit dans INSEE_API_KEY
(variable d'environnement ou fichier .env) ; elle n'est jamais écrite ailleurs.
"""
import os
import re
from pathlib import Path

import requests

URL = "https://api.insee.fr/api-sirene/3.11/siren/{}"


class ErreurSirene(RuntimeError):
    pass


def cle_api() -> str:
    if os.environ.get("INSEE_API_KEY"):
        return os.environ["INSEE_API_KEY"]
    depot = Path(__file__).resolve().parent.parent
    for dossier in (Path.cwd(), depot, depot.parent):
        fichier = dossier / ".env"
        if fichier.is_file():
            for ligne in fichier.read_text(encoding="utf-8", errors="replace").splitlines():
                if ligne.startswith("INSEE_API_KEY="):
                    return ligne.split("=", 1)[1].strip().strip("\"'")
    raise ErreurSirene("Clé INSEE absente : renseignez INSEE_API_KEY (variable d'environnement ou fichier .env), "
                       "ou laissez le SIREN vide.")


def fiche(siren: str) -> dict:
    """{"nom", "secteur", "taille"} pour un SIREN."""
    numero = re.sub(r"\s", "", siren)
    if not re.fullmatch(r"\d{9}", numero):
        raise ErreurSirene("Un SIREN compte 9 chiffres.")
    try:
        reponse = requests.get(URL.format(numero), headers={"X-INSEE-Api-Key-Integration": cle_api()}, timeout=30)
    except requests.RequestException as e:
        raise ErreurSirene(f"INSEE injoignable ({type(e).__name__}).") from e
    if reponse.status_code != 200:
        motif = {401: "clé refusée", 403: "accès refusé", 404: "SIREN inconnu", 429: "trop de demandes"}
        raise ErreurSirene(f"INSEE : {motif.get(reponse.status_code, f'erreur {reponse.status_code}')}.")
    unite = reponse.json()["uniteLegale"]
    periode = unite["periodesUniteLegale"][0]
    nom = periode.get("denominationUniteLegale") or " ".join(
        filter(None, (unite.get("prenom1UniteLegale"), periode.get("nomUniteLegale"))))
    ape = periode.get("activitePrincipaleUniteLegale")
    return {"nom": nom or numero, "secteur": f"code APE {ape}" if ape else "",
            "taille": unite.get("categorieEntreprise") or ""}
