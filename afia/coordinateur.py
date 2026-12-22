"""Agent coordinateur.

Il enchaîne les agents, décide lesquels sont pertinents, relance en cas
d'échec, sauvegarde chaque étape (une analyse interrompue reprend où elle
s'est arrêtée) et tient un journal.
"""
import hashlib
import json
import re
import time
from datetime import datetime
from pathlib import Path

from . import agents, secteur as sec
from .calcul import calculer
from .config import Config
from .controles import bloquant, controler
from .extraction import classeur_llm, extraire, ouvrir
from .llm import ErreurLLM, Ollama
from .ocr import AgentOCR, page_scannee
from .rapport import composer

def _signature_du_code() -> str:
    """Change dès qu'un module d'AFIA change : une étape en cache n'est alors plus reprise."""
    h = hashlib.sha256()
    for f in sorted(Path(__file__).parent.glob("*.py")):
        h.update(f.read_bytes())
    return h.hexdigest()


SIGNATURE = _signature_du_code()


class AnalyseImpossible(RuntimeError):
    pass


def nom_de_dossier(nom: str) -> str:
    """Nom sûr pour le système de fichiers (pas de séparateurs, pas de « .. »)."""
    propre = re.sub(r"[^\w\- ]+", "_", nom).strip(" _")
    return propre[:60] or "analyse"


def _empreinte(*morceaux) -> str:
    h = hashlib.sha256(SIGNATURE.encode())
    for m in morceaux:
        h.update(m if isinstance(m, bytes) else json.dumps(m, sort_keys=True, ensure_ascii=False, default=str).encode())
    return h.hexdigest()


class Coordinateur:
    def __init__(self, config: Config = None, llm=None, avec_llm: bool = True, suivi=print):
        self.config = config or Config()
        self.llm = (llm or Ollama(self.config)) if avec_llm else None
        # La lecture d'un scan reste possible sans les agents rédacteurs.
        self.moteur_ocr = llm or Ollama(self.config)
        self.suivi = suivi
        self.dossier = None
        self.plan = []

    # ----- outils -----
    def journal(self, evenement: str, **details):
        ligne = {"heure": datetime.now().isoformat(timespec="seconds"), "evenement": evenement, **details}
        with open(self.dossier / "journal.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(ligne, ensure_ascii=False) + "\n")

    def _dire(self, message: str):
        self.suivi(message)
        self.journal("info", message=message)

    def _etape(self, nom: str, empreinte: str, fonction, *, reprendre=True, essais=2):
        """Exécute une étape, ou relit son résultat si les entrées n'ont pas changé."""
        fichier = self.dossier / "etapes" / f"{nom}.json"
        if reprendre and fichier.exists():
            try:
                ancien = json.loads(fichier.read_text(encoding="utf-8"))
                if ancien["empreinte"] == empreinte:
                    self._dire(f"{nom} : déjà fait, repris")
                    return ancien["sortie"]
            except (ValueError, KeyError):
                pass
        for essai in range(1, essais + 1):
            debut = time.time()
            try:
                sortie = fonction()
                break
            except ErreurLLM as e:
                self.journal("echec", etape=nom, essai=essai, erreur=str(e))
                if essai == essais:
                    raise
                self._dire(f"{nom} : échec ({e}), nouvel essai")
                time.sleep(3 * essai)
        fichier.parent.mkdir(parents=True, exist_ok=True)
        provisoire = fichier.with_suffix(".tmp")
        provisoire.write_text(json.dumps({"empreinte": empreinte, "sortie": sortie}, ensure_ascii=False, indent=1),
                              encoding="utf-8")
        provisoire.replace(fichier)
        self.journal("etape", etape=nom, secondes=round(time.time() - debut, 1))
        return sortie

    def _modele_disponible(self) -> bool:
        if not self.llm:
            self.plan.append("Mode sans modèle de langage : aucune analyse rédigée.")
            return False
        try:
            self.llm.verifier(self.config.modele, self.config.analyste)
            return True
        except ErreurLLM as e:
            self.plan.append(f"Modèle indisponible ({e}) : rapport limité aux chiffres.")
            self._dire(str(e))
            return False

    def _agent_ocr(self, mode: str):
        """Agent OCR prêt à servir, ou None si le mode ou la machine ne le permettent pas."""
        try:
            self.moteur_ocr.verifier(self.config.modele_ocr)
        except ErreurLLM as e:
            self.plan.append(f"OCR indisponible ({e}).")
            self._dire(str(e))
            return None
        return AgentOCR(self.moteur_ocr, self.config.modele_ocr, mode,
                        cache=self.dossier / "etapes" / "ocr", suivi=self._dire)

    def _lire(self, fichiers, ocr, llm_pret: bool, reprendre: bool):
        """Extraction : le modèle de texte ne sert qu'à classer les libellés inconnus."""
        cle = _empreinte([f.read_bytes().hex() for f in fichiers], llm_pret and self.config.modele,
                         ocr and [ocr.mode, ocr.modele])
        try:
            return self._etape("1_extraction", cle, reprendre=reprendre, fonction=lambda: extraire(
                [str(f) for f in fichiers], classeur_llm(self.llm) if llm_pret else None, ocr))
        except ErreurLLM as e:
            raise AnalyseImpossible(f"Lecture des documents impossible : {e}") from e

    # ----- déroulé -----
    def analyser(self, fichiers, nom: str, *, secteur: str = "", ville: str = "", taille: str = "",
                 donnees_secteur=None, reprendre: bool = True) -> Path:
        """Analyse les PDF fournis et retourne le chemin du rapport."""
        fichiers = [Path(f) for f in fichiers]
        absents = [str(f) for f in fichiers if not f.is_file()]
        if not fichiers or absents:
            raise AnalyseImpossible(f"Fichier(s) introuvable(s) : {', '.join(absents) or 'aucun fourni'}")
        self.dossier = Path(self.config.dossier_runs) / nom_de_dossier(nom)
        self.dossier.mkdir(parents=True, exist_ok=True)
        self.plan = []
        entreprise = {"Nom": nom, "Secteur": secteur, "Ville": ville, "Taille": taille}
        self.journal("debut", fichiers=[f.name for f in fichiers])
        llm_pret = self._modele_disponible()

        # 1. Extraction : l'agent OCR n'est mobilisé que si des pages l'exigent
        self._dire("1/5 Lecture des documents")
        mode = self.config.ocr
        scans = mode == "toujours" or (mode == "auto" and any(page_scannee(p) for p in ouvrir([str(f) for f in fichiers])))
        ocr = self._agent_ocr(mode) if scans else None
        etats = self._lire(fichiers, ocr, llm_pret, reprendre)
        if mode == "auto" and not etats["pages_ocr"] and bloquant(controler(etats)):
            secours = self._agent_ocr("toujours")
            if secours:
                self._dire("Rien d'exploitable dans le texte du PDF : nouvel essai par OCR")
                etats = self._lire(fichiers, secours, llm_pret, reprendre)
        par_ocr = f", dont {len(etats['pages_ocr'])} page(s) par OCR" if etats["pages_ocr"] else ""
        self.plan.append(f"Lecture : {len(etats['lignes_lues'])} lignes chiffrées lues dans "
                         f"{len(fichiers)} document(s){par_ocr}.")

        # 2. Contrôles : le coordinateur décide s'il peut continuer
        self._dire("2/5 Contrôles de cohérence")
        controles = controler(etats)
        (self.dossier / "etapes" / "2_controles.json").write_text(
            json.dumps(controles, ensure_ascii=False, indent=1), encoding="utf-8")
        if bloquant(controles):
            raison = " ".join([controles[0]["detail"], *etats["notes_de_lecture"]])
            self.journal("arret", raison=raison)
            raise AnalyseImpossible(raison)
        ecarts = sum(not c["ok"] for c in controles)
        self.plan.append(f"Contrôles : {len(controles) - ecarts} satisfait(s), {ecarts} écart(s) signalé(s).")

        # 3. Calculs
        self._dire("3/5 Calcul des soldes et des ratios")
        indicateurs = calculer(etats)
        (self.dossier / "etapes" / "3_indicateurs.json").write_text(
            json.dumps(indicateurs, ensure_ascii=False, indent=1), encoding="utf-8")

        # 4. Secteur
        secteur_texte, comparaison = "", []
        if donnees_secteur:
            brut = sec.lire(donnees_secteur)
            comparaison = sec.comparer(brut, indicateurs)
            if comparaison:
                secteur_texte = "\n".join(f"{nom} : entreprise {v} ; repère du secteur {r} ; l'entreprise est {p}"
                                          for nom, v, r, p in comparaison)
                self.plan.append(f"Secteur : {len(comparaison)} indicateur(s) comparé(s) aux repères fournis "
                                 "(non vérifiés par AFIA).")
            else:
                secteur_texte = brut
                self.plan.append("Secteur : aucun ratio reconnu dans le fichier fourni, texte transmis tel quel "
                                 "au modèle (comparaison à relire avec prudence).")
        else:
            (self.dossier / "recherche_sectorielle.txt").write_text(
                sec.demande_de_recherche(secteur, ville, taille), encoding="utf-8")
            self.plan.append("Secteur : aucun repère fourni, comparaison non faite ; la demande de recherche est "
                             "prête dans recherche_sectorielle.txt.")

        # 5. Analyses par les agents
        analyses = {}
        if llm_pret:
            blocs = agents.construire_blocs(entreprise, etats, controles, indicateurs, secteur_texte)
            connues = agents.differences(indicateurs)
            connues |= set().union(*(agents.valeurs_de(blocs[b]) for b in blocs if blocs[b]))
            for agent in agents.AGENTS:
                if not agents.applicable(agent, blocs):
                    self.plan.append(f"Agent « {agent.titre} » non lancé : données absentes.")
                    continue
                self._dire(f"4/5 Agent « {agent.titre} »")
                cle = _empreinte(agents.dossier(agent, blocs), agent.mission, self.config.analyste)
                try:
                    a = self._etape(f"4_{agent.nom}", cle, reprendre=reprendre, fonction=lambda: agents.rediger(
                        agent, blocs, self.llm, connues, journal=self.journal))
                except ErreurLLM as e:
                    self.plan.append(f"Agent « {agent.titre} » en échec : {e}")
                    continue
                analyses[agent.nom] = a
                blocs["analyses"] += f"\n\n[{agent.titre}]\n{a['texte']}"
                correction = " après une correction" if a["essais"] > 1 else ""
                restant = f", {len(a['non_verifies'])} chiffre(s) non retrouvé(s)" if a["non_verifies"] else ", chiffres vérifiés"
                self.plan.append(f"Agent « {agent.titre} » : rédigé{correction}{restant}.")

        # 6. Rapport
        self._dire("5/5 Rédaction du rapport")
        rapport = self.dossier / "rapport.md"
        rapport.write_text(composer(entreprise, etats, controles, indicateurs, analyses, self.plan,
                                    self.config.analyste if analyses else "", comparaison), encoding="utf-8")
        self.journal("fin", rapport=rapport.name)
        return rapport
