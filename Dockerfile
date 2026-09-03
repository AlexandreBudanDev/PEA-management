FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV TZ=Europe/Paris

# Installation des paquets système requis (cron, make, tzdata)
RUN apt-get update && apt-get install -y --no-install-recommends \
    cron \
    make \
    tzdata \
    && rm -rf /var/lib/apt/lists/*

# Dépendances Python
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copie du projet
COPY . .

# Dossiers pour la persistance
RUN mkdir -p /app/data /app/logs

# Configuration de la crontab :
# - 0 0 * * *   : make daily tous les soirs à 00h00
# - 0 0 1 * *   : make deposit tous les 1ers du mois à 00h00
RUN echo "0 0 * * * cd /app && make daily >> /app/logs/cron.log 2>&1" > /etc/cron.d/pea-cron && \
    echo "0 0 1 * * cd /app && make deposit >> /app/logs/cron.log 2>&1" >> /etc/cron.d/pea-cron && \
    chmod 0644 /etc/cron.d/pea-cron && \
    crontab /etc/cron.d/pea-cron

# Démarrage de cron au premier plan (maintient le conteneur actif)
CMD ["cron", "-f"]