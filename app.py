"""Interface web : streamlit run app.py"""
import json
import tempfile
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from afia.calcul import formater
from afia.config import Config
from afia.coordinateur import AnalyseImpossible, Coordinateur
from afia.graphiques import cascade
from afia.sirene import ErreurSirene, fiche

ICI = Path(__file__).parent
DEMO = ICI / "exemples"
CHIFFRES_CLES = {"chiffre_affaires": "Chiffre d'affaires", "resultat_net": "Résultat net", "ebe": "EBE",
                 "tresorerie_nette": "Trésorerie nette"}

st.set_page_config(page_title="AFIA — analyse financière", page_icon="📊", layout="wide")
# Chiffres clés entiers même sur un écran étroit.
st.markdown("<style>[data-testid='stMetricValue'], [data-testid='stMetricValue'] *{font-size:1.35rem !important}</style>", unsafe_allow_html=True)
st.title("AFIA — analyse financière locale")
st.caption("Bilan et compte de résultat en PDF, texte ou scanné. Les documents restent sur cette machine : "
           "les modèles tournent avec Ollama.")

with st.sidebar:
    st.header("Entreprise")
    nom = st.text_input("Nom")
    siren = st.text_input("SIREN (facultatif)", help="Complète le secteur et la taille depuis le répertoire Sirene "
                          "de l'INSEE. Seul le numéro est envoyé. Demande une clé INSEE (voir le README).")
    secteur = st.text_input("Secteur")
    ville = st.text_input("Ville")
    taille = st.selectbox("Taille", ["", "TPE", "PME", "ETI"])
    st.header("Réglages")
    avec_llm = st.checkbox("Résumé rédigé par le modèle local", value=True,
                           help="Sans lui, le diagnostic reste complet : il est calculé.")
    modele = st.text_input("Modèle Ollama", Config().modele)
    ocr = st.selectbox("Lecture des scans (OCR)", ["auto", "toujours", "jamais"],
                       help="auto : seulement les pages sans texte.")

gauche, droite = st.columns(2)
fichiers = gauche.file_uploader("Bilan et compte de résultat (PDF)", type="pdf", accept_multiple_files=True)
anciens = droite.file_uploader("Exercice précédent (facultatif)", type="pdf", accept_multiple_files=True,
                               help="Utile si vos documents n'ont pas de colonne N-1, comme la liasse 2026.")
repere = droite.file_uploader("Repères sectoriels (facultatif, JSON ou texte)", type=["json", "txt"])


def lancer(nom_entreprise, documents, precedents=(), reperes=None):
    """documents et precedents : contenus PDF en octets."""
    config = Config()
    config.modele = modele.strip() or config.modele
    config.ocr = ocr
    infos = {"secteur": secteur, "ville": ville, "taille": taille}
    st.session_state.pop("resultat", None)
    with tempfile.TemporaryDirectory() as tmp, st.status("Analyse en cours…", expanded=True) as etat:
        # Noms neutres : on ne réutilise jamais le nom de fichier envoyé comme chemin.
        def deposer(nom_fichier, contenu):
            chemin = Path(tmp) / nom_fichier
            chemin.write_bytes(contenu)
            return chemin

        chemins = [deposer(f"document_{i}.pdf", c) for i, c in enumerate(documents)]
        chemins_n1 = [deposer(f"precedent_{i}.pdf", c) for i, c in enumerate(precedents)]
        donnees = deposer("secteur.txt", reperes) if reperes else None
        try:
            if siren.strip():
                trouve = fiche(siren)
                st.write(f"INSEE : {trouve['nom']}")
                nom_entreprise = nom_entreprise or trouve["nom"]
                infos = {cle: valeur or trouve.get(cle, "") for cle, valeur in infos.items()}
            if not nom_entreprise:
                raise AnalyseImpossible("Indiquez le nom de l'entreprise (ou un SIREN) dans le panneau de gauche.")
            rapport = Coordinateur(config, avec_llm=avec_llm, suivi=st.write).analyser(
                chemins, nom_entreprise, donnees_secteur=donnees, fichiers_n1=chemins_n1, **infos)
        except (AnalyseImpossible, ErreurSirene) as e:
            etat.update(label="Analyse impossible", state="error")
            st.error(str(e))
            return
        etapes = rapport.parent / "etapes"
        st.session_state["resultat"] = {
            "markdown": rapport.read_text(encoding="utf-8"),
            "pdf": rapport.with_suffix(".pdf").read_bytes(),
            "indicateurs": json.loads((etapes / "3_indicateurs.json").read_text(encoding="utf-8")),
            "diagnostic": json.loads((etapes / "4_diagnostic.json").read_text(encoding="utf-8")),
        }
        etat.update(label="Analyse terminée", state="complete", expanded=False)


bouton, essai = st.columns([1, 2])
if bouton.button("Lancer l'analyse", type="primary", disabled=not fichiers):
    lancer(nom.strip(), [f.getvalue() for f in fichiers], [f.getvalue() for f in anciens or []],
           repere.getvalue() if repere else None)
if essai.button("Essayer avec l'entreprise fictive"):
    lancer("Menuiserie Exemple", [(DEMO / "menuiserie_fictive.pdf").read_bytes()],
           reperes=(DEMO / "reperes_fictifs.json").read_bytes())


def graphique(barres, titre):
    donnees = pd.DataFrame(barres, columns=["cause", "bas", "haut", "nature"])
    donnees["montant"] = [formater(h - b, "€") for b, h in zip(donnees.bas, donnees.haut)]
    st.subheader(titre)
    # Cascade à l'horizontale : les libellés des causes restent entiers.
    st.altair_chart(alt.Chart(donnees).mark_bar().encode(
        y=alt.Y("cause:N", sort=None, title=None, axis=alt.Axis(labelLimit=300, labelOverlap=False)),
        x=alt.X("bas:Q", title="€"), x2="haut:Q",
        color=alt.Color("nature:N", legend=None, scale=alt.Scale(domain=["total", "favorable", "defavorable"],
                                                                 range=["#1f5f8b", "#2e8b57", "#c0403a"])),
        tooltip=["cause", "montant"]).properties(height=38 * len(donnees)), use_container_width=True)


if resultat := st.session_state.get("resultat"):
    indicateurs, diagnostic = resultat["indicateurs"], resultat["diagnostic"]
    avis = diagnostic["avis"]
    (st.success if "saine" in avis and "Attention" not in avis else st.warning)(avis)
    for colonne, (cle, libelle) in zip(st.columns(len(CHIFFRES_CLES)), CHIFFRES_CLES.items()):
        n, n1 = indicateurs["n"].get(cle), indicateurs["n_1"].get(cle)
        delta = None if n is None or not n1 else f"{(n - n1) / abs(n1) * 100:+.1f} %".replace(".", ",")
        colonne.metric(libelle, formater(n, "€"), delta)
    st.download_button("Télécharger le rapport PDF", resultat["pdf"], "rapport_afia.pdf", "application/pdf",
                       type="primary")
    st.download_button("Version texte (Markdown)", resultat["markdown"], "rapport_afia.md", "text/markdown")
    rapport, graphiques = st.tabs(["Rapport", "Graphiques"])
    rapport.markdown(resultat["markdown"])
    with graphiques:
        traces = [(cascade(diagnostic, indicateurs, cle), titre) for cle, titre in
                  (("resultat", "Du résultat net N-1 au résultat N"), ("tresorerie", "De la trésorerie N-1 à la trésorerie N"))]
        if not any(barres for barres, _ in traces):
            st.info("Les graphiques d'évolution demandent l'exercice précédent.")
        for barres, titre in traces:
            if barres:
                graphique(barres, titre)
