"""Configuration d'AFIA. Tout se règle ici ou par variables d'environnement."""
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Config:
    ollama_url: str = os.getenv("AFIA_OLLAMA_URL", "http://127.0.0.1:11434")
    # Un modèle pour toutes les tâches par défaut ; chaque rôle peut être surchargé.
    modele: str = os.getenv("AFIA_MODELE", "qwen2.5:7b")
    modele_analyse: str = os.getenv("AFIA_MODELE_ANALYSE", "")
    # Lecture des pages scannées : « auto » (pages sans texte), « toujours » ou « jamais ».
    modele_ocr: str = os.getenv("AFIA_MODELE_OCR", "glm-ocr")
    ocr: str = os.getenv("AFIA_OCR", "auto")
    num_ctx: int = int(os.getenv("AFIA_NUM_CTX", "8192"))
    delai: int = int(os.getenv("AFIA_DELAI", "900"))
    dossier_runs: Path = Path(os.getenv("AFIA_RUNS", "runs"))

    @property
    def analyste(self) -> str:
        return self.modele_analyse or self.modele
