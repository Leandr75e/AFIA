"""Tests sans modèle : python -m unittest discover tests"""
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

RACINE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(RACINE), str(RACINE / "exemples")]

import fitz
import generer_exemple as exemple
from afia import plan_comptable as pc
from afia import agents, liasse, secteur, sirene
from afia.diagnostic import diagnostiquer
from afia.pdf import en_pdf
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
            return "Les constats sont repris ici."
        return "La trésorerie atteint 999 999 €, au-dessus de la moyenne du secteur."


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

    def test_causes_exactes(self):
        r = calculer(self.etats)
        effets = diagnostiquer(self.etats, r)["effets"]
        for cle, indicateur in (("resultat", "resultat_net"), ("bfr", "besoin_en_fonds_de_roulement"),
                                ("tresorerie", "tresorerie_nette")):
            self.assertAlmostEqual(sum(e for _, e in effets[cle]), r["n"][indicateur] - r["n_1"][indicateur], msg=cle)
        self.assertEqual(max(effets["bfr"], key=lambda e: e[1]), ("créances clients", 15000))

    def test_diagnostic(self):
        d = diagnostiquer(self.etats, calculer(self.etats))
        titres = [c.titre for c in d["vigilances"]]
        self.assertIn("Besoin en fonds de roulement en hausse, porté par la hausse des créances clients", titres)
        self.assertIn("Trésorerie en baisse, à 41 000 €", titres)
        self.assertEqual(d["avis"], "Situation globalement saine sur les indicateurs calculés.")
        self.assertTrue(all(c.action for c in d["recommandations"]))

    def test_texte_du_modele_refuse(self):
        matiere = "- Le besoin en fonds de roulement passe de 14 000 € à 28 500 €."
        self.assertEqual(agents.defauts("Le besoin passe de 14 000 € à 28 500 €.", matiere), [])
        for texte in ("Il atteint 31 000 €.", "Il monte grâce aux ventes.", "Cela reste dans la moyenne du secteur.",
                      "Il faudrait réduire les stocks.", "La trésorerie pourrait baisser."):
            self.assertTrue(agents.defauts(texte, matiere), texte)

    def test_sens_inverse_refuse(self):
        matiere = ("- Le résultat net passe de 14 200 € à 28 500 €. "
                   "Ce qui l'a pénalisé : la hausse des charges de personnel (18 000 €).")
        self.assertEqual(agents.defauts("La hausse des charges de personnel (18 000 €) pèse sur le résultat.", matiere), [])
        self.assertTrue(agents.defauts("Une trésorerie en baisse de 41 000 €.", "- Trésorerie en baisse, à 41 000 €"))
        for texte in ("Une réduction des charges de personnel de 18 000 €.", "La baisse du résultat net est nette."):
            self.assertTrue(agents.defauts(texte, matiere), texte)

    def test_coordinateur(self):
        config = Config()
        config.dossier_runs = Path(self.tmp.name) / "runs"
        faux = FauxModele(config)
        messages = []
        c = Coordinateur(config, llm=faux, suivi=messages.append)
        rapport = c.analyser([self.pdf], "Démo / ..", secteur="Menuiserie").read_text(encoding="utf-8")
        self.assertIn("## Synthèse", rapport)
        self.assertIn("Actions recommandées", rapport)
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
        rapport = c.analyser([self.pdf], "x").read_text(encoding="utf-8")
        self.assertIn("Chiffres clés", rapport)
        self.assertIn("Ce qui a fait varier le résultat net", rapport)  # sans modèle, le diagnostic est complet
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


def liasse_fictive(chemin):
    """Quatre pages au format des codes de la liasse 2050-2053, avec des montants inventés."""
    def page(numero, lignes, colonnes):
        p = doc.new_page()
        p.insert_text((400, 40), f"DGFiP N° {numero}-SD")
        for i, cases in enumerate(lignes):
            y = 80 + 18 * i
            p.insert_text((40, y), "Libellé de la ligne", fontsize=8)
            for code, montants in cases:
                p.insert_text((colonnes[code], y), code, fontsize=8)
                for x, v in montants:
                    p.insert_text((x, y), v, fontsize=8)

    doc = fitz.open()
    page(2050, [[("BT", [(310, "8 000")]), ("BU", [(510, "8 000")])],
                [("BX", [(310, "72 000")]), ("BY", [(430, "2 000"), (510, "70 000")])],
                [("CF", [(310, "41 000")]), ("CG", [(510, "41 000")])],
                [("AP", [(310, "150 000")]), ("AQ", [(430, "150 000")])],
                [("CO", [(310, "271 000")]), ("1A", [(430, "152 000"), (510, "119 000")])]],
         {"BT": 280, "BX": 280, "CF": 280, "AP": 280, "CO": 280, "BU": 385, "BY": 385, "CG": 385, "AQ": 385, "1A": 385})
    page(2051, [[("DA", [(500, "50 000")])], [("DI", [(500, "28 500")])], [("DX", [(500, "40 500")])],
                [("EE", [(500, "119 000")])]], {"DA": 465, "DI": 465, "DX": 465, "EE": 465})
    page(2052, [[("FC", [(500, "60 000")])], [("FF", [(500, "20 000")])], [("FT", [(500, "-2 000")])],
                [("FW", [(500, "47 500")])]], {"FC": 450, "FF": 450, "FT": 450, "FW": 450})
    page(2053, [[("HD", [(500, "1 000")])], [("HK", [(500, "7 000")])], [("HL", [(500, "81 000")])],
                [("HN", [(500, "28 500")])]], {"HD": 465, "HK": 465, "HL": 465, "HN": 465})
    annexe = doc.new_page()
    annexe.insert_text((50, 60), "Terrains")
    annexe.insert_text((400, 60), "999 999")
    doc.save(chemin)


class TestLiasse(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pdf = Path(self.tmp.name) / "liasse.pdf"
        liasse_fictive(self.pdf)

    def tearDown(self):
        self.tmp.cleanup()

    def test_lecture_par_codes(self):
        etats = extraire(str(self.pdf))
        lus = {l["libelle"].rsplit("(", 1)[1].rstrip(")"): l["n"] for l in etats["lignes_lues"]}
        self.assertEqual((lus["BX"], lus["CF"], lus["AP"], lus["DX"], lus["FT"], lus["HK"]),
                         (70000, 41000, 0, 40500, -2000, 7000))  # AP : totalement amorti
        self.assertNotIn(999999, lus.values())  # les annexes ne sont pas lues
        r = calculer(etats)["n"]
        self.assertEqual(r["resultat_net"], 28500)
        self.assertTrue(all(c["ok"] for c in controler(etats)), [c for c in controler(etats) if not c["ok"]])

    def test_transcription_ocr(self):
        texte = "DGFiP N° 2050-SD\nClients (3)\nBX\n72 000\nBY\n2 000\n70 000\nDisponibilités\nCF\n41 000\nCG\n41 000\nTitre"
        rangees = liasse.rangees_du_texte(texte)
        self.assertEqual([[c[0] for c in r] for r in rangees],
                         [["BX", "72 000"], ["BY", "2 000", "70 000"], ["CF", "41 000"], ["CG", "41 000"]])
        self.assertTrue(liasse.est_un_texte_de_liasse(texte))
        self.assertFalse(liasse.est_un_texte_de_liasse("Bilan\nTotal actif\n316 000"))

    def test_exercice_precedent(self):
        c = Coordinateur(Config(dossier_runs=Path(self.tmp.name)), avec_llm=False, suivi=lambda m: None)
        rapport = c.analyser([self.pdf], "x", fichiers_n1=[self.pdf])
        texte = rapport.read_text(encoding="utf-8")
        self.assertIn("Colonne N-1", texte)
        self.assertIn("Équilibre du bilan N-1", texte)
        with fitz.open(rapport.with_suffix(".pdf")) as doc:
            self.assertIn("Analyse financière", doc[0].get_text(flags=0))  # flags=0 : « fi » non liés


class TestComptesReels(unittest.TestCase):
    """Défauts trouvés sur des comptes publiés, reproduits avec des montants fictifs."""

    def document(self, dossier, pages):
        doc = fitz.open()
        for lignes in pages:
            p = doc.new_page()
            for y, cellules in lignes:
                for x, texte in cellules:
                    p.insert_text((x, y), texte, fontsize=8)
        chemin = Path(dossier) / "reel.pdf"
        doc.save(chemin)
        return chemin

    def test_case_totalement_amortie_avec_n_1(self):
        cases = {"AP": [(900, 250)], "AQ": [(100, 350), (800, 450), (850, 550)],
                 "AR": [(2000, 250)], "AS": [(2000, 350), (106, 550)]}
        lignes, _ = liasse.lignes_et_totaux(cases)
        ligne = next(l for l in lignes if "(AR)" in l["libelle"])
        self.assertEqual((ligne["n"], ligne["n1"], ligne["amort"]), (0.0, 106, 2000))

    def test_renvois_colonnes_net_et_annexes(self):
        entete = [(40, [(40, "Bilan actif")]), (60, [(300, "Brut"), (370, "Amortissements"), (450, "Net"), (520, "Net")])]
        actif = entete + [(80, [(40, "Stocks de marchandises (2)"), (300, "45 000"), (450, "45 000"), (520, "31 000")]),
                          (100, [(40, "Disponibilités"), (300, "5 000"), (450, "5 000"), (520, "4 000")]),
                          (120, [(40, "Clients et comptes rattachés"), (300, "10 000"), (450, "10 000"), (520, "10 000")])]
        passif = [(40, [(40, "Bilan passif")]), (80, [(40, "Capital social"), (450, "20 000"), (520, "20 000")]),
                  (100, [(40, "Résultat de l'exercice"), (450, "10 000"), (520, "5 000")]),
                  (120, [(40, "Emprunts et dettes financières (3)"), (450, "20 000"), (520, "10 000")]),
                  (140, [(40, "Dettes fournisseurs"), (450, "10 000"), (520, "10 000")])]
        resultat = [(40, [(40, "Compte de résultat")]),
                    (80, [(40, "Ventes de marchandises"), (450, "110 000"), (520, "105 000")]),
                    (100, [(40, "Achats de marchandises"), (450, "100 000"), (520, "100 000")])]
        annexe = [(40, [(40, "Annexe")]), (80, [(40, "Disponibilités"), (450, "999 999")]),
                  (100, [(40, "Capital social"), (450, "888 888")])]
        with tempfile.TemporaryDirectory() as tmp:
            etats = extraire(self.document(tmp, [actif, passif, resultat, annexe]))
        self.assertEqual([c["controle"] for c in controler(etats) if not c["ok"]], [])
        stocks = next(p for p in etats[pc.ACTIF] if p["nom"] == "Stocks et en-cours")
        self.assertEqual((stocks["valeur_n"], stocks["valeur_n_1"]), (45000, 31000))

    def test_bilan_desequilibre_arrete_l_analyse(self):
        page = [(40, [(40, "Bilan actif")]), (80, [(40, "Disponibilités"), (450, "5 000")]),
                (100, [(40, "Capital social"), (450, "90 000")])]
        with tempfile.TemporaryDirectory() as tmp:
            config = Config()
            config.dossier_runs, config.ocr = Path(tmp), "jamais"
            with self.assertRaisesRegex(AnalyseImpossible, "équilibre"):
                Coordinateur(config, avec_llm=False).analyser([self.document(tmp, [page])], "Déséquilibre")

    def test_niveau_dit_comme_une_amelioration(self):
        matiere = "Marge d'exploitation en progrès (2,9 %)"
        self.assertTrue(any("variation absente" in d for d in agents.defauts(
            "La marge d'exploitation s'est améliorée de 2,9 %.", matiere)))


class TestSirene(unittest.TestCase):
    def test_siren_invalide(self):
        with self.assertRaises(sirene.ErreurSirene):
            sirene.fiche("123")

    def test_fiche(self):
        reponse = mock.Mock(status_code=200)
        reponse.json.return_value = {"uniteLegale": {"categorieEntreprise": "PME", "periodesUniteLegale": [
            {"denominationUniteLegale": "EXEMPLE SARL", "activitePrincipaleUniteLegale": "43.32A"}]}}
        with mock.patch.object(sirene.requests, "get", return_value=reponse) as get, \
                mock.patch.object(sirene, "cle_api", return_value="cle"):
            self.assertEqual(sirene.fiche("123 456 789"),
                             {"nom": "EXEMPLE SARL", "secteur": "code APE 43.32A", "taille": "PME"})
        self.assertTrue(get.call_args[0][0].endswith("/siren/123456789"))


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
