# Chatbot IA

Chatbot web (Flask + OpenAI) avec comptes utilisateurs, quota de messages, réponses en direct
et file d'attente. Données dans PostgreSQL.

👉 **Sécurité : lis [SECURITE.md](SECURITE.md)**. Il contient l'audit, les corrections, et ce que
tu dois faire avant la mise en ligne.

## Installation

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # puis remplis OPENAI_API_KEY, SECRET_KEY, DATABASE_URL
python manage.py init-db    # crée les tables manquantes (sans toucher aux données)
python manage.py create-user alice --messages 50
```

## Lancer

```bash
# Production
gunicorn -c gunicorn.conf.py server:app

# Développement local (http://127.0.0.1:6767)
python server.py
```

En local sans HTTPS, Chrome et Firefox acceptent le cookie sécurisé sur `localhost`. Avec une
autre adresse, mets `SESSION_COOKIE_SECURE=0` dans `.env` (jamais en production).

## Administration

| Commande | Effet |
|----------|-------|
| `python manage.py create-user <nom> --messages N` | Crée un compte (mot de passe saisi ou généré) |
| `python manage.py set-password <nom>` | Change le mot de passe et déconnecte ses sessions |
| `python manage.py set-messages <nom> N` | Fixe le quota de messages |
| `python manage.py delete-user <nom>` | Supprime un compte |
| `python manage.py list-users` | Liste les comptes, leur quota et l'état de leur mot de passe |
| `python manage.py hash-passwords` | Hache tous les anciens mots de passe en clair |
| `python manage.py usage` | Consommation récente et connexions ratées |
| `python manage.py cleanup` | Supprime les vieux journaux |

## Structure

| Fichier | Rôle |
|---------|------|
| `server.py` | Application Flask : routes, sécurité, streaming |
| `db.py` | PostgreSQL : schéma, mots de passe, quota atomique, limites |
| `limits.py` | File d'attente, anti-flood, historique (en mémoire) |
| `manage.py` | Outil d'administration |
| `templates/index.html`, `static/` | Interface (sans script inline, bibliothèques versionnées) |
| `tests/` | Tests de sécurité (`TEST_DATABASE_URL=... pytest`) |
