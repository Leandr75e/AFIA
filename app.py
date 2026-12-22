"""Interface web : streamlit run app.py"""
import tempfile
from pathlib import Path

import streamlit as st

from afia.config import Config
from afia.coordinateur import AnalyseImpossible, Coordinateur

st.set_page_config(page_title="AFIA — analyse financière", page_icon="📊", layout="wide")
st.title("AFIA — analyse financière par agents locaux")
st.caption("Les documents restent sur cette machine : les modèles tournent avec Ollama.")

with st.sidebar:
    nom = st.text_input("Nom de l'entreprise")
    secteur = st.text_input("Secteur")
    ville = st.text_input("Ville")
    taille = st.selectbox("Taille", ["", "TPE", "PME", "ETI"])
    modele = st.text_input("Modèle Ollama", Config().modele)
    avec_llm = st.checkbox("Rédiger les analyses avec le modèle", value=True)
    ocr = st.selectbox("Lecture OCR", ["auto", "toujours", "jamais"],
                       help="auto : seulement les pages sans texte (scans).")

fichiers = st.file_uploader("Bilan et compte de résultat (PDF)", type="pdf", accept_multiple_files=True)
repere = st.file_uploader("Repères sectoriels (facultatif, JSON ou texte)", type=["json", "txt"])

if st.button("Lancer l'analyse", type="primary", disabled=not (fichiers and nom)):
    config = Config()
    config.modele = modele.strip() or config.modele
    config.ocr = ocr
    with tempfile.TemporaryDirectory() as tmp, st.status("Analyse en cours…", expanded=True) as etat:
        # Noms neutres : on ne réutilise jamais le nom de fichier envoyé comme chemin.
        chemins = []
        for i, f in enumerate(fichiers):
            chemin = Path(tmp) / f"document_{i}.pdf"
            chemin.write_bytes(f.getvalue())
            chemins.append(chemin)
        donnees = None
        if repere:
            donnees = Path(tmp) / "secteur.txt"
            donnees.write_bytes(repere.getvalue())
        try:
            rapport = Coordinateur(config, avec_llm=avec_llm, suivi=st.write).analyser(
                chemins, nom, secteur=secteur, ville=ville, taille=taille, donnees_secteur=donnees)
            st.session_state["rapport"] = rapport.read_text(encoding="utf-8")
            etat.update(label="Analyse terminée", state="complete", expanded=False)
        except AnalyseImpossible as e:
            st.session_state.pop("rapport", None)
            etat.update(label="Analyse impossible", state="error")
            st.error(str(e))

if "rapport" in st.session_state:
    st.download_button("Télécharger le rapport", st.session_state["rapport"], "rapport_afia.md", "text/markdown")
    st.markdown(st.session_state["rapport"])
