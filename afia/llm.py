"""Client unique pour Ollama : mêmes réglages pour tous les agents."""
import base64
import json
from typing import Callable, Optional

import requests

from .config import Config


class ErreurLLM(RuntimeError):
    pass


class Ollama:
    def __init__(self, config: Config):
        self.config = config

    def verifier(self, *modeles: str) -> None:
        """Échoue tôt, avec un message clair, si le serveur ou un modèle manque."""
        try:
            r = requests.get(f"{self.config.ollama_url}/api/tags", timeout=5)
            r.raise_for_status()
        except requests.RequestException as e:
            raise ErreurLLM(f"Ollama ne répond pas sur {self.config.ollama_url} (lancez « ollama serve ») : {e}") from e
        presents = {m["name"] for m in r.json().get("models", [])}
        for m in modeles:
            if m not in presents and f"{m}:latest" not in presents:
                raise ErreurLLM(f"Modèle « {m} » absent : ollama pull {m}")

    def generer(self, prompt: str, *, systeme: str = "", modele: Optional[str] = None,
                temperature: float = 0.2, num_predict: int = 1500, format_json: bool = False,
                suivi: Optional[Callable[[str], None]] = None, images: Optional[list] = None) -> str:
        charge = {
            "model": modele or self.config.modele,
            "prompt": prompt,
            "stream": True,
            # Les réglages doivent être dans « options » : ailleurs, Ollama les ignore.
            "options": {"temperature": temperature, "num_ctx": self.config.num_ctx, "num_predict": num_predict},
        }
        if systeme:
            charge["system"] = systeme
        if images:
            charge["images"] = [base64.b64encode(i).decode() for i in images]
        if format_json:
            charge["format"] = "json"
        morceaux = []
        try:
            with requests.post(f"{self.config.ollama_url}/api/generate", json=charge,
                               stream=True, timeout=self.config.delai) as r:
                r.raise_for_status()
                for ligne in r.iter_lines():
                    if not ligne:
                        continue
                    bloc = json.loads(ligne)
                    if "error" in bloc:
                        raise ErreurLLM(bloc["error"])
                    morceaux.append(bloc.get("response", ""))
                    if suivi:
                        suivi(bloc.get("response", ""))
                    if bloc.get("done"):
                        break
        except requests.RequestException as e:
            raise ErreurLLM(f"Appel à Ollama impossible : {e}") from e
        return "".join(morceaux).strip()
