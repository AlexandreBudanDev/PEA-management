# Image de base Debian légère et stable
FROM python:3.11-slim

# Définition du répertoire de travail
WORKDIR /app

# Optimisations Python en conteneur : pas de .pyc et logs immédiats (unbuffered)
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV TZ=Europe/Paris

# Configuration du fuseau horaire de Paris
RUN apt-get update && apt-get install -y --no-install-recommends \
    tzdata \
    && rm -rf /var/lib/apt/lists/*

# Installation des dépendances Python
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# Copie du code source
COPY . .

# Dossiers pour la persistance des données et logs
RUN mkdir -p /app/data /app/logs

# Commande exécutée lors du lancement
CMD ["python", "pea_daily_alerts.py"]