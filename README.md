# Chatbot Pro

Chatbot web en français (Flask + OpenAI). Fonctionnalités :
- comptes utilisateurs et **crédits** (1 message = 1 crédit, chaque pièce jointe en ajoute) ;
- **photos et fichiers** joints (PDF, texte, code), vérifiés et nettoyés par le serveur ;
- réponses affichées en direct ;
- file d'attente équitable ;
- messages d'erreur clairs ;
- copier, imprimer ou partager les messages de son choix ;
- une vraie page d'attente pendant le réveil du serveur (au lieu de celle de l'hébergeur).

Les données sont dans PostgreSQL (Supabase).

- 🔒 **Sécurité** : [SECURITE.md](SECURITE.md). Audit, protections anti-abus, coûts, à lire avant la mise en ligne.
- 🚀 **Mise en ligne** : [DEPLOIEMENT.md](DEPLOIEMENT.md). Supabase + Render pas à pas, et dépannage.

## Ce que voit l'utilisateur

- **Page d'attente** pendant que le serveur ou la base Supabase se réveille. Ce n'est jamais une page blanche, une erreur ni la page de l'hébergeur.
  - Une mascotte qui se réveille, une barre de progression et les étapes (serveur, base de données, prêt).
  - Des astuces sur le chatbot, un mini-jeu pour patienter (meilleur score gardé) et une notification « c'est prêt » si on change d'onglet.
  - Elle s'ouvre toute seule sur le chatbot dès qu'il est réveillé.
  - Comment ça marche : voir [la page d'attente](#la-page-dattente-pendant-le-réveil-du-serveur).
- **Connexion** :
  - messages clairs ;
  - bouton pour afficher le mot de passe ;
  - alerte quand la touche Majuscule est verrouillée.
- **Accueil** :
  - suggestions de questions en un clic ;
  - compteur de crédits restants ;
  - menu utilisateur.
- **Réponses** :
  - mises en forme : titres, listes, tableaux, code avec bouton Copier ;
  - bouton **Stop** pour arrêter une réponse ;
  - boutons **Copier**, **Imprimer** et **Partager** sous chaque réponse ;
  - la conversation se retrouve après un rechargement de la page.
- **Pièces jointes** : bouton trombone, glisser-déposer ou coller une capture d'écran (Ctrl+V).
  - Photos (JPG, PNG, WebP, GIF), PDF avec du texte, fichiers texte et code (TXT, MD, CSV, JSON...).
  - Le coût s'affiche avant l'envoi. S'il manque des crédits, l'envoi est bloqué avec une explication.
  - Un fichier refusé est expliqué : format, taille, PDF protégé ou scanné...
- **Sélection de messages** : on coche les messages voulus, puis **Copier**, **Imprimer** ou **Partager**.
  - Depuis une réponse : la question et la réponse sont déjà cochées, on peut en ajouter.
  - Depuis le menu : toute la conversation est cochée (sauf les questions restées sans réponse).
  - Partager : envoi direct sur téléphone (WhatsApp, Messages...), copie du texte, fichier `.md` ou e-mail.
- **Impression / PDF** : des messages choisis, ou de toute la conversation (Ctrl+P).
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
python manage.py create-user alice --credits 50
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

Avec des pièces jointes, le faux modèle confirme ce qu'il a reçu (« J'ai bien reçu 1 photo et 1 fichier »).

Les tests automatiques utilisent ce même faux modèle, à travers le vrai code qui appelle OpenAI.

## Crédits et pièces jointes

| Ce qui est envoyé | Coût | Réglage |
|-------------------|------|---------|
| Un message | 1 crédit | `CREDITS_PER_MESSAGE` |
| \+ chaque photo | 1 crédit | `CREDITS_PER_IMAGE` |
| \+ chaque PDF ou fichier texte | 1 crédit par tranche de 20 000 caractères | `CREDITS_CHARS_PER_CREDIT` |

- Les crédits sont réservés à l'envoi et **rendus en totalité** si l'IA échoue avant de répondre.
- Limites par défaut : 4 pièces jointes par message, photos de 10 Mo, documents de 5 Mo, PDF de
  50 pages, 60 000 caractères lus par document (le début seulement au-delà, et l'utilisateur est prévenu).
- Les photos sont envoyées à l'IA en détail `auto` (`OPENAI_IMAGE_DETAIL=low` pour payer moins).
- `ATTACHMENTS_ENABLED=0` désactive complètement les pièces jointes.
- Sécurité (type vérifié sur le contenu, photos ré-encodées sans métadonnées, rien gardé sur disque) :
  voir [SECURITE.md](SECURITE.md).

## La page d'attente pendant le réveil du serveur

Sur l'offre gratuite de Render, le serveur s'endort sans visite et l'hébergeur affiche sa propre page
pendant le réveil. Pour montrer **la nôtre** à la place :

1. À la première visite, le navigateur installe un petit *service worker* (`/sw.js`) et garde une
   copie de la page d'attente (`/attente`).
2. Aux visites suivantes, il vérifie que la réponse vient bien de l'application (en-tête
   `X-Chatbot-App`). Si c'est la page de l'hébergeur, ou si rien ne répond en 6 secondes, il affiche
   notre page d'attente.
3. La page d'attente interroge `/health` et ouvre le chatbot dès qu'il est prêt.

Limite : la **toute première** visite d'un navigateur ne peut pas en profiter (rien n'est encore
installé). Le service worker ne touche à rien d'autre : ni aux messages, ni aux connexions.
`SERVICE_WORKER=0` le désinstalle chez tous les visiteurs.

## Administration

| Commande | Effet |
|----------|-------|
| `python manage.py create-user <nom> --credits N` | Crée un compte (mot de passe saisi ou généré ; `--password-env VAR` pour un script) |
| `python manage.py set-password <nom>` | Change le mot de passe et déconnecte ses sessions |
| `python manage.py set-credits <nom> N` | Fixe le nombre de crédits (ancien nom accepté : `set-messages`) |
| `python manage.py add-credits <nom> N` | Ajoute N crédits (ou en retire si N est négatif) |
| `python manage.py delete-user <nom>` | Supprime un compte |
| `python manage.py list-users` | Liste les comptes, leurs crédits et l'état de leur mot de passe |
| `python manage.py hash-passwords` | Hache tous les anciens mots de passe en clair |
| `python manage.py usage` | Consommation récente : crédits, messages, tokens, coût estimé, connexions ratées |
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
| `db.py` | PostgreSQL : schéma, mots de passe, crédits réservés de façon atomique, limites, sécurité Supabase |
| `attachments.py` | Pièces jointes : vérification, nettoyage, coût en crédits, stockage temporaire en mémoire |
| `limits.py` | File d'attente, anti-flood, historique (en mémoire) |
| `manage.py` | Outil d'administration |
| `templates/index.html`, `static/app.js`, `static/style.css` | Interface (sans script inline, bibliothèques versionnées, icônes) |
| `templates/wait.html`, `templates/_wait.html`, `templates/sw.js`, `static/wait.*`, `static/wake.js` | Page d'attente (réveil du serveur et de la base) et service worker |
| `tests/` | Tests Python (`pytest`) et test de l'interface (`tests/e2e/ui.mjs`) |
| `render.yaml`, `Procfile`, `.python-version` | Configuration de l'hébergement |
| `.github/` | Tests automatiques et mises à jour des dépendances (Dependabot) |
