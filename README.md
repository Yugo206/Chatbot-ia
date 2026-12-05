# Chatbot Pro

Chatbot web en français (Flask + OpenAI). Fonctionnalités :
- comptes utilisateurs et quota de messages ;
- réponses affichées en direct ;
- file d'attente équitable ;
- messages d'erreur clairs ;
- impression ou PDF avec une vraie mise en page.

Les données sont dans PostgreSQL (Supabase).

- 🔒 **Sécurité** : [SECURITE.md](SECURITE.md). Audit, protections anti-abus, coûts, à lire avant la mise en ligne.
- 🚀 **Mise en ligne** : [DEPLOIEMENT.md](DEPLOIEMENT.md). Supabase + Render pas à pas, et dépannage.

## Ce que voit l'utilisateur

- **Écran de démarrage** pendant que le serveur ou la base Supabase se réveille. Ce n'est jamais une page blanche ni une erreur.
- **Connexion** :
  - messages clairs ;
  - bouton pour afficher le mot de passe ;
  - alerte quand la touche Majuscule est verrouillée.
- **Accueil** :
  - suggestions de questions en un clic ;
  - compteur de messages restants ;
  - menu utilisateur.
- **Réponses** :
  - mises en forme : titres, listes, tableaux, code avec bouton Copier ;
  - bouton **Stop** pour arrêter une réponse ;
  - boutons **Copier** et **Imprimer** sous chaque réponse ;
  - la conversation se retrouve après un rechargement de la page.
- **Impression / PDF** : d'une réponse, ou de toute la conversation (menu, ou Ctrl+P).
  - Format A4, avec en-tête, date et numéros de page.
  - Chaque question reste avec sa réponse, le code et les tableaux restent lisibles, et l'adresse des liens est écrite.
- **Erreurs** : chaque problème est expliqué en français, avec le bon bouton.
  - Les boutons possibles : Réessayer (avec compte à rebours si besoin), Se reconnecter, Nouvelle conversation.
  - Le message dit aussi quand il n'a pas été décompté.
- **Mobile**, clavier (Entrée, Maj+Entrée, Échap) et lecteurs d'écran pris en charge. Icône de site et installation comme application (manifeste).

## Installation locale

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # puis remplis SECRET_KEY et DATABASE_URL (et OPENAI_API_KEY)
python manage.py init-db    # crée les tables manquantes (sans toucher aux données)
python manage.py create-user alice --messages 50
python server.py            # http://127.0.0.1:6767
```

En local sans HTTPS, Chrome et Firefox acceptent le cookie sécurisé sur `localhost`. Avec une
autre adresse, mets `SESSION_COOKIE_SECURE=0` dans `.env` (jamais en production).

## Le modèle d'IA

Par défaut : **`gpt-6-luna`** d'OpenAI. C'est un modèle récent et très bon marché, le remplaçant
officiel de gpt-4o-mini.
- Tarif : 0,10 $ par million de tokens en entrée, 0,50 $ en sortie.
- Le modèle se change avec `OPENAI_MODEL`.
- L'application détecte toute seule les paramètres qu'un modèle refuse et s'adapte.

### Mode démo (faux modèle)

`AI_PROVIDER=fake` remplace OpenAI par un **faux modèle** : aucune clé n'est nécessaire et rien
n'est facturé. Un badge « Mode démo » s'affiche. Ajoute un mot-clé à un message pour voir comment
l'interface réagit :

| Mot-clé | Effet |
|---------|-------|
| `#code` | Réponse avec code, tableau et lien |
| `#lent` | Réponse lente, pour essayer le bouton Stop |
| `#long` | Réponse coupée car trop longue |
| `#erreur-credit`, `#erreur-cle`, `#erreur-modele` | Problème de configuration côté OpenAI |
| `#erreur-surcharge`, `#erreur-panne`, `#erreur-delai`, `#erreur-contexte` | Erreurs temporaires de l'IA |
| `#erreur-coupure` | Connexion coupée en plein milieu de la réponse |

Les tests automatiques utilisent ce même faux modèle, à travers le vrai code qui appelle OpenAI.

## Administration

| Commande | Effet |
|----------|-------|
| `python manage.py create-user <nom> --messages N` | Crée un compte (mot de passe saisi ou généré ; `--password-env VAR` pour un script) |
| `python manage.py set-password <nom>` | Change le mot de passe et déconnecte ses sessions |
| `python manage.py set-messages <nom> N` | Fixe le quota de messages |
| `python manage.py delete-user <nom>` | Supprime un compte |
| `python manage.py list-users` | Liste les comptes, leur quota et l'état de leur mot de passe |
| `python manage.py hash-passwords` | Hache tous les anciens mots de passe en clair |
| `python manage.py usage` | Consommation récente : messages, tokens, coût estimé, connexions ratées |
| `python manage.py cleanup` | Supprime les vieux journaux |

## Tests

Les tests tournent automatiquement sur GitHub à chaque push (onglet **Actions**). Pour les lancer
toi-même :

```bash
pip install -r requirements-dev.txt
# Tests Python, sur une base PostgreSQL DE TEST (elle est vidée à chaque test !)
TEST_DATABASE_URL=postgresql://postgres@localhost:5432/chatbot_test pytest

# Test de l'interface dans un vrai navigateur. Il faut l'application lancée en mode démo
# (AI_PROVIDER=fake) et un compte de test.
npm install --no-save playwright && npx playwright install chromium
BASE_URL=http://localhost:8000 E2E_USER=test E2E_PASSWORD=... node tests/e2e/ui.mjs
```

## Structure

| Fichier | Rôle |
|---------|------|
| `server.py` | Application Flask : routes, sécurité, streaming, erreurs compréhensibles |
| `ai.py` | Appel à l'IA : choix du modèle, adaptation des paramètres, traduction des erreurs |
| `fake_ai.py` | Faux modèle (mode démo et tests) |
| `db.py` | PostgreSQL : schéma, mots de passe, quota atomique, limites, sécurité Supabase |
| `limits.py` | File d'attente, anti-flood, historique (en mémoire) |
| `manage.py` | Outil d'administration |
| `templates/index.html`, `static/` | Interface (sans script inline, bibliothèques versionnées, icônes) |
| `tests/` | Tests Python (`pytest`) et test de l'interface (`tests/e2e/ui.mjs`) |
| `render.yaml`, `Procfile`, `.python-version` | Configuration de l'hébergement |
| `.github/` | Tests automatiques et mises à jour des dépendances (Dependabot) |
