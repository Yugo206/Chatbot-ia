"""Configuration de production : gunicorn -c gunicorn.conf.py server:app"""
import os

bind = f"{os.environ.get('HOST', '0.0.0.0')}:{os.environ.get('PORT', '8000')}"

# Un seul processus avec plusieurs threads : la file d'attente et l'historique
# des conversations sont en mémoire. (Le quota et les limites sont en base,
# donc restent sûrs même si tu augmentes WEB_CONCURRENCY.)
workers = int(os.environ.get("WEB_CONCURRENCY", "1"))
worker_class = "gthread"
# Chaque personne en attente ou en train de recevoir une réponse occupe un thread :
# garde threads > MAX_QUEUE_LENGTH + MAX_CONCURRENT_STREAMS.
threads = int(os.environ.get("GUNICORN_THREADS", "32"))

timeout = 120
graceful_timeout = 30
keepalive = 5

# Rejette les requêtes anormalement grosses avant qu'elles n'atteignent Flask
limit_request_line = 4094
limit_request_fields = 50
limit_request_field_size = 8190

accesslog = "-"
errorlog = "-"
