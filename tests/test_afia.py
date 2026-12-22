"""Tests sans modèle : python -m unittest discover tests"""
import sys
import tempfile
import unittest
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(RACINE), str(RACINE / "exemples")]

import fitz
import generer_exemple as exemple
from afia import plan_comptable as pc
from afia import secteur
from afia.calcul import calculer
from afia.config import Config
from afia.controles import controler
from afia.coordinateur import AnalyseImpossible, Coordinateur, nom_de_dossier
from afia.extraction import extraire, lire_montant
from afia.ocr import AgentOCR, completer, lire_reponse, page_scannee
from afia.verification import chiffres_non_verifies, valeurs_de


class FauxModele:
    """Remplace Ollama : classe le loyer et « rédige » un texte, avec un chiffre inventé au premier essai."""

    def __init__(self, config):
        self.config, self.appels = config, 0

    def verifier(self, *modeles):
        pass

    def generer(self, prompt, **options):
        if options.get("format_json"):
            numero = pc.postes(pc.CHARGES).index("Autres achats et charges externes") + 1
            return f'{{"numero": {numero}}}'
        self.appels += 1
        if "version précédente" in prompt:
            return "Le résultat net atteint 28 500 €."
        return "Le résultat net atteint 28 500 € et la trésorerie 999 999 €."


class TestLecture(unittest.TestCase):
    def test_montants(self):
        cas = {"1 500": 1500, "1 234,50": 1234.5, "(2 000)": -2000, "-500": -500, "1.250.000": 1250000, "0": 0}
        for texte, attendu in cas.items():
            self.assertEqual(lire_montant(texte), attendu, texte)
        for texte in ("N-1", "Stocks", "31/12/2024"):
            self.assertIsNone(lire_montant(texte), texte)

    def test_libelles(self):
        self.assertEqual(pc.reconnaitre("Immobilisations incorp.", pc.ACTIF), "Immobilisations incorporelles")
        self.assertEqual(pc.reconnaitre("Sur opérations de gestion", pc.CHARGES),
                         "Charges exceptionnelles sur opérations de gestion")
        self.assertEqual(pc.reconnaitre("Autres", pc.ACTIF, "Immobilisations corporelles :"), "Immobilisations corporelles")
        self.assertIsNone(pc.reconnaitre("Ligne inconnue", pc.CHARGES))


class TestChaine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.pdf = exemple.creer(Path(cls.tmp.name) / "demo.pdf")
        cls.etats = extraire(cls.pdf, lambda couples: {c: "Autres achats et charges externes" for c in couples})

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_controles_tous_verts(self):
        self.assertEqual([c for c in controler(self.etats) if not c["ok"]], [])

    def test_indicateurs(self):
        r = calculer(self.etats)
        self.assertEqual(r["n"]["chiffre_affaires"], 580000)
        self.assertEqual(r["n"]["resultat_net"], 28500)
        self.assertEqual(r["n_1"]["resultat_net"], 14200)
        self.assertEqual(r["n"]["ebe"], 60000)
        self.assertEqual(r["n"]["total_bilan"], 316000)
        # fonds de roulement − besoin en fonds de roulement = trésorerie
        self.assertEqual(r["n"]["fonds_de_roulement"] - r["n"]["besoin_en_fonds_de_roulement"], r["n"]["tresorerie_nette"])
        self.assertIsNone(r["n_1"]["vetuste_immobilisations_pct"])

    def test_bilan_desequilibre_signale(self):
        actif = [list(l) for l in exemple.ACTIF]
        actif[0][3] += 1000
        pdf = exemple.creer(Path(self.tmp.name) / "faux.pdf", actif)
        ecarts = [c["controle"] for c in controler(extraire(pdf)) if not c["ok"]]
        self.assertIn("Équilibre du bilan N", ecarts)

    def test_verification_des_chiffres(self):
        connues = valeurs_de("Clos en 2024. Résultat : 28 500 € ; marge 4,91 % ; chiffre d'affaires 1 200 000 €")
        self.assertEqual(chiffres_non_verifies("Sur 12 mois en 2024 : 28 500 €, 4,9 % et 1,2 million d'euros.", connues), [])
        self.assertEqual(chiffres_non_verifies("La marge atteint 17 %.", connues), ["17 %"])
        self.assertEqual(chiffres_non_verifies("Une marge de 28 500 %, depuis 2021.", connues), ["28 500 %", "2021"])

    def test_comparaison_sectorielle(self):
        indicateurs = calculer(self.etats)
        fichier = '{"ratios": {"marge_nette": "3–7 %", "current_ratio": "1.4", "delai_clients": "45 jours", "roe": null}}'
        positions = {l[0]: l[3] for l in secteur.comparer(fichier, indicateurs)}
        self.assertEqual(positions, {"Marge nette": "dans la fourchette", "Liquidité générale": "au-dessus",
                                     "Délai clients (hors correction de TVA)": "proche du repère"})

    def test_coordinateur(self):
        config = Config()
        config.dossier_runs = Path(self.tmp.name) / "runs"
        faux = FauxModele(config)
        messages = []
        c = Coordinateur(config, llm=faux, suivi=messages.append)
        rapport = c.analyser([self.pdf], "Démo / ..", secteur="Menuiserie").read_text(encoding="utf-8")
        self.assertIn("## Diagnostic et recommandations", rapport)
        self.assertNotIn("999 999", rapport)  # chiffre inventé : réécrit à la demande du coordinateur
        self.assertTrue((c.dossier / "recherche_sectorielle.txt").exists())
        self.assertEqual(c.dossier.parent, config.dossier_runs)

        avant = faux.appels
        c.analyser([self.pdf], "Démo / ..", secteur="Menuiserie")
        self.assertEqual(faux.appels, avant)  # reprise : rien n'est rédigé deux fois

    def test_sans_modele_et_fichier_absent(self):
        config = Config()
        config.dossier_runs = Path(self.tmp.name) / "runs2"
        c = Coordinateur(config, avec_llm=False, suivi=lambda m: None)
        self.assertIn("Chiffres clés", c.analyser([self.pdf], "x").read_text(encoding="utf-8"))
        with self.assertRaises(AnalyseImpossible):
            c.analyser(["absent.pdf"], "x")
        self.assertNotIn("..", nom_de_dossier("../../etc"))


def scan(source, cible):
    """Le même document sous forme d'images, comme après un passage au scanner."""
    sortie = fitz.open()
    for page in fitz.open(source):
        copie = sortie.new_page(width=page.rect.width, height=page.rect.height)
        copie.insert_image(copie.rect, stream=page.get_pixmap(dpi=100).tobytes("png"))
    sortie.save(cible)
    return cible


class FauxOCR:
    """Remplace glm-ocr : rend toujours le même petit tableau."""

    def verifier(self, *modeles):
        pass

    def generer(self, consigne, *, images, **options):
        if consigne.startswith("Text"):
            return "ACTIF\nDisponibilités 41 000 47 500\nPASSIF\nCapital social 41 000 47 500"
        return ("<table><tr><td>Disponibilités</td><td>41 000</td><td>47 500</td></tr>"
                "<tr><td>Capital social</td><td>41 000</td><td>47 500</td></tr></table>")


class TestOCR(unittest.TestCase):
    def test_tableau_rendu_par_le_modele(self):
        rangees = lire_reponse("<table><tr><td>Stocks</td><td></td><td>—</td><td>8 000</td></tr>"
                               "<tr><th colspan='2'>Total</th><th>9</th></tr></table>")
        self.assertEqual(rangees, [[("Stocks", 0, 1), ("8 000", 3, 1)], [("Total", 0, 2), ("9", 2, 1)]])

    def test_titres_et_lignes_hors_tableau_recuperes(self):
        rangees = [[("Ventes", 0, 1), ("5", 1, 1)]]
        completes = completer(rangees, ["COMPTE DE RÉSULTAT", "Ventes 5", "• Autres charges | 800 | 700"])
        self.assertEqual([r[0][0] for r in completes], ["COMPTE DE RÉSULTAT", "Ventes", "Autres charges"])

    def test_lecture_d_un_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            texte = exemple.creer(Path(tmp) / "demo.pdf")
            image = scan(texte, Path(tmp) / "scan.pdf")
            self.assertFalse(page_scannee(fitz.open(texte)[0]))
            self.assertTrue(page_scannee(fitz.open(image)[0]))
            etats = extraire(image, ocr=AgentOCR(FauxOCR(), "faux"))
            self.assertEqual(etats["pages_ocr"], [1, 2])
            # le faux modèle répond le même tableau pour chaque bloc de page : montant multiple de 41 000
            dispo = next(p for p in etats[pc.ACTIF] if p["nom"] == "Disponibilités")["valeur_n"]
            self.assertTrue(dispo > 0 and dispo % 41000 == 0, dispo)

            config = Config()
            config.dossier_runs, config.ocr = Path(tmp) / "runs", "jamais"
            with self.assertRaisesRegex(AnalyseImpossible, "non lue"):
                Coordinateur(config, avec_llm=False, suivi=lambda m: None).analyser([image], "scan")


if __name__ == "__main__":
    unittest.main()
