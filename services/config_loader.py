import os
import json
import tempfile
from typing import Any, Dict, List, Optional

# Définition globale des chemins pour tout le projet
SERVICES_DIR = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(SERVICES_DIR)

CONFIG_DIR = os.path.join(BASE_DIR, "config")
DATA_DIR = os.path.join(BASE_DIR, "data")

GLOBAL_FILE = os.path.join(CONFIG_DIR, "global.json")
ETF_FILE = os.path.join(CONFIG_DIR, "etf.json")
STRATEGIES_FILE = os.path.join(CONFIG_DIR, "strategies.json")

STATE_FILE = os.path.join(DATA_DIR, "state.json")
ACTIONS_FILE = os.path.join(DATA_DIR, "latest_actions.json")


def load_json(filepath: str, default: Optional[Any] = None) -> Any:
    """Lit un fichier JSON de manière sécurisée.
    Retourne la valeur 'default' si le fichier n'existe pas ou est vide.
    """
    if not os.path.exists(filepath):
        if default is not None:
            return default
        raise FileNotFoundError(f"Le fichier JSON '{filepath}' est introuvable.")
    
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read().strip()
            if not content:
                return default if default is not None else {}
            return json.loads(content)
    except json.JSONDecodeError as err:
        raise ValueError(f"Erreur de syntaxe JSON dans '{filepath}' : {err}")


def save_json(filepath: str, data: Any, indent: int = 2) -> None:
    """Écrit des données dans un fichier JSON de façon atomique.
    Crée automatiquement le répertoire parent s'il n'existe pas.
    """
    directory = os.path.dirname(filepath)
    if directory and not os.path.exists(directory):
        os.makedirs(directory, exist_ok=True)
        
    dir_for_temp = directory if directory else "."
    
    # Écriture dans un fichier temporaire puis remplacement atomique
    with tempfile.NamedTemporaryFile("w", dir=dir_for_temp, delete=False, encoding="utf-8") as tf:
        json.dump(data, tf, indent=indent, ensure_ascii=False)
        temp_name = tf.name
        
    os.replace(temp_name, filepath)


def update_json_key(filepath: str, key_path: List[str], value: Any) -> Dict[str, Any]:
    """Met à jour une clé imbriquée spécifique et sauvegarde le fichier.
    Exemple : update_json_key('data/state.json', ['etfs', 'CACC.PA', 'shares'], 12)
    """
    data = load_json(filepath, default={})
    
    current = data
    for key in key_path[:-1]:
        if key not in current or not isinstance(current[key], dict):
            current[key] = {}
        current = current[key]
        
    current[key_path[-1]] = value
    save_json(filepath, data)
    return data
