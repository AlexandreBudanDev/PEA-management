FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV TZ=Europe/Paris

# Installation des paquets système (cron, make, tzdata)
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
# - 0 0 * * *   : Rapport journalier horodaté dans /app/logs/daily_AAAA-MM-JJ.log
# - 0 0 1 * *   : Rapport de versement mensuel dans /app/logs/deposit_AAAA-MM.log
RUN echo "0 0 * * * cd /app && make daily >> /app/logs/daily_\$(date +\%Y-\%m-\%d).log 2>&1" > /etc/cron.d/pea-cron && \
    echo "0 0 1 * * cd /app && make deposit >> /app/logs/deposit_\$(date +\%Y-\%m).log 2>&1" >> /etc/cron.d/pea-cron && \
    chmod 0644 /etc/cron.d/pea-cron && \
    crontab /etc/cron.d/pea-cron

# Démarrage de cron au premier plan
CMD ["cron", "-f"]