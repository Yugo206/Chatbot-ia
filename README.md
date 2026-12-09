# Chatbot Pro

Chatbot web en français (Flask + OpenAI). Fonctionnalités :
- comptes utilisateurs et **crédits** (1 message = 1 crédit, chaque pièce jointe en ajoute) ;
- **photos et fichiers** joints (PDF, texte, code), vérifiés et nettoyés par le serveur ;
- réponses affichées en direct ;
- file d'attente équitable ;
- messages d'erreur clairs ;
- copier, imprimer ou partager les messages de son choix, y compris par **lien public** court ;
- **packs de crédits** payés en main propre contre un **code prépayé** ;
- une **page d'administration** (`/admin`) : crédits, comptes, codes, consommation, liens publics ;
- **résumé automatique** des longues conversations, **modification** d'une question déjà envoyée ;
- **recherche sur internet** (avec les sources), à la demande ou proposée par l'IA quand elle en a besoin ;
- **création d'images** à partir d'une description ;
- un espace **Mon compte** : style des réponses (courtes ou détaillées, « tu » ou « vous »), changement
  du mot de passe, et l'**historique de ses crédits** ;
- **dictée vocale** et **lecture à voix haute** ;
- 4 **thèmes** : auto, sombre, clair, contraste élevé ;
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
  - compteur de crédits restants : un clic ouvre les **packs** et le champ « J'ai un code » ;
  - menu utilisateur : recharger, historique des crédits, mon compte, mes liens publics, thème,
    copier/imprimer/partager, déconnexion.
- **Réponses** :
  - mises en forme : titres, listes, tableaux, code avec bouton Copier ;
  - bouton **Stop** pour arrêter une réponse ;
  - boutons **Copier**, **Imprimer**, **Partager** et **Écouter** (lecture à voix haute) sous chaque réponse ;
  - la conversation se retrouve après un rechargement de la page.
- **Modifier une question** (crayon sur la question) : elle revient dans la saisie, on la corrige et on
  la renvoie. Après confirmation, la suite de la conversation est remplacée par la nouvelle réponse.
  Ça coûte des crédits comme une nouvelle question ; en cas d'échec, rien n'est perdu.
- **Résumé automatique** : quand la conversation devient longue, l'IA résume le début pour garder le
  fil (gratuit pour l'utilisateur). Un repère « 📝 L'IA a résumé ce qui précède » s'affiche, et le
  résumé se lit en le touchant.
- **Recherche sur internet** (bouton 🌐 « Internet » sous la zone de saisie) : l'IA lit des pages web
  récentes et donne ses **sources** (liens cliquables) sous la réponse. Ça coûte **1 crédit de plus**.
  - Bouton activé : la recherche se fait directement.
  - Bouton désactivé : si la question demande des infos récentes (actualité, prix, météo...), l'IA
    **demande la permission** : « Oui, chercher (+1 crédit) » ou « Non, réponds sans internet ».
    Tant qu'on n'a pas répondu, rien n'est décompté.
- **Créer une image** (bouton 🎨 « Image ») : on décrit l'image, l'IA la dessine (5 crédits, jusqu'à une
  minute). Boutons Télécharger et Ouvrir en grand. L'image n'est visible que par son auteur, gardée
  30 jours, et jamais incluse dans un lien public. Si le filtre de sécurité refuse la demande, rien
  n'est décompté.
- **Mon compte** (menu) :
  - **style des réponses** : courtes, normales ou détaillées, et tutoiement ou vouvoiement. Enregistré
    dans le compte (donc sur tous les appareils), appliqué dès la question suivante ;
  - **changer son mot de passe** : l'ancien est demandé, 10 caractères minimum pour le nouveau. On
    reste connecté sur cet appareil, les autres sont déconnectés.
- **Historique de mes crédits** (menu, ou depuis la fenêtre « Recharger ») : crédits utilisés jour par
  jour sur 30 jours (avec le nombre de recherches et d'images), et chaque ajout (code prépayé, ajout de
  l'administrateur).
- **Dictée vocale** (micro dans la zone de saisie) : on parle, le texte s'écrit. La reconnaissance est
  faite par le navigateur ; le bouton n'apparaît que s'il en est capable (Chrome, Edge, Safari).
- **Pièces jointes** : bouton trombone, glisser-déposer ou coller une capture d'écran (Ctrl+V).
  - Photos (JPG, PNG, WebP, GIF), PDF avec du texte, fichiers texte et code (TXT, MD, CSV, JSON...).
  - Le coût s'affiche avant l'envoi. S'il manque des crédits, l'envoi est bloqué avec une explication.
  - Un fichier refusé est expliqué : format, taille, PDF protégé ou scanné...
- **Sélection de messages** : on coche les messages voulus, puis **Copier**, **Imprimer** ou **Partager**.
  - Depuis une réponse : la question et la réponse sont déjà cochées, on peut en ajouter.
  - Depuis le menu : toute la conversation est cochée (sauf les questions restées sans réponse).
  - Partager : envoi direct sur téléphone (WhatsApp, Messages...), copie du texte, fichier `.md` ou e-mail.
  - **Lien public** : une adresse courte (`/p/xxxxxxxx`) que n'importe qui peut ouvrir sans compte,
    valable 30 jours. Le menu « Mes liens publics » les liste, avec le nombre de vues, et permet de les
    supprimer. Les photos ne sont jamais partagées (seulement leur nom), et la page n'est pas indexée
    par les moteurs de recherche.
- **Impression / PDF** : des messages choisis, ou de toute la conversation (Ctrl+P).
  - Format A4, avec en-tête, date et numéros de page.
  - Chaque question reste avec sa réponse, le code et les tableaux restent lisibles, et l'adresse des liens est écrite.
- **Erreurs** : chaque problème est expliqué en français, avec le bon bouton.
  - Les boutons possibles : Réessayer (avec compte à rebours si besoin), Se reconnecter, Nouvelle conversation.
  - Le message dit aussi quand il n'a pas été décompté.
- **Thèmes** (menu utilisateur) : auto (suit le téléphone ou l'ordinateur), sombre, clair, contraste
  élevé. Le choix est gardé dans le navigateur, et s'applique aussi aux pages d'attente et aux liens publics.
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
| `#internet` | L'IA propose de chercher sur internet (Oui / Non) ; la « recherche » renvoie deux sources d'exemple |
| `#erreur-image` (en mode 🎨 Image) | Image refusée par le filtre de sécurité |
| `#erreur-credit`, `#erreur-cle`, `#erreur-modele` | Problème de configuration côté OpenAI |
| `#erreur-surcharge`, `#erreur-panne`, `#erreur-delai`, `#erreur-contexte` | Erreurs temporaires de l'IA |
| `#erreur-coupure` | Connexion coupée en plein milieu de la réponse |

Avec des pièces jointes, le faux modèle confirme ce qu'il a reçu (« J'ai bien reçu 1 photo et 1 fichier »).
En mode 🎨 Image, il dessine une vraie image (un dégradé avec la description écrite dessus).

Les tests automatiques utilisent ce même faux modèle, à travers le vrai code qui appelle OpenAI.

## Crédits et pièces jointes

| Ce qui est envoyé | Coût | Réglage |
|-------------------|------|---------|
| Un message | 1 crédit | `CREDITS_PER_MESSAGE` |
| \+ chaque photo | 1 crédit | `CREDITS_PER_IMAGE` |
| \+ chaque PDF ou fichier texte | 1 crédit par tranche de 20 000 caractères | `CREDITS_CHARS_PER_CREDIT` |
| \+ recherche sur internet | 1 crédit (un message simple coûte donc 2 crédits) | `CREDITS_PER_SEARCH` |
| Une image créée par l'IA | 5 crédits | `CREDITS_PER_GENERATED_IMAGE` |

- Les crédits sont réservés à l'envoi et **rendus en totalité** si l'IA échoue avant de répondre.
- Limites par défaut : 4 pièces jointes par message, photos de 10 Mo, documents de 5 Mo, PDF de
  50 pages, 60 000 caractères lus par document (le début seulement au-delà, et l'utilisateur est prévenu).
- Les photos sont envoyées à l'IA en détail `auto` (`OPENAI_IMAGE_DETAIL=low` pour payer moins).
- `ATTACHMENTS_ENABLED=0` désactive complètement les pièces jointes. De même, `WEB_SEARCH_ENABLED=0`
  enlève la recherche sur internet, `SEARCH_OFFER_ENABLED=0` empêche seulement l'IA de la proposer, et
  `IMAGE_GENERATION_ENABLED=0` enlève la création d'images.
- Ce que ça coûte chez OpenAI (décembre 2026, à vérifier sur leur page de tarifs) : environ 0,01 $ par
  recherche (10 $ les 1 000) plus les tokens lus, et environ 0,043 $ par image 1024×1024 en qualité
  moyenne avec `gpt-image-2.6-flare` (modèle réglable avec `OPENAI_IMAGE_MODEL`). Avec les packs par
  défaut, 1 crédit vaut entre 0,8 et 1 centime : 5 crédits couvrent juste une image, d'où le réglage
  `CREDITS_PER_GENERATED_IMAGE` si tu veux plus de marge.
- Sécurité (type vérifié sur le contenu, photos ré-encodées sans métadonnées, rien gardé sur disque) :
  voir [SECURITE.md](SECURITE.md).

## Acheter des crédits : packs et codes prépayés

Le paiement se fait **en main propre** (pas de carte bancaire en ligne). Le code sert de reçu : il
crédite le bon compte, une seule fois, sans que tu aies à le faire à la main.

1. L'utilisateur clique sur son compteur de crédits et choisit un pack :

   | Pack | Crédits | Prix | Bonus |
   |------|---------|------|-------|
   | 🌱 Découverte | 100 | 1 € | — |
   | ⭐ Classique (le plus choisi) | 550 | 5 € | +10 % |
   | 🚀 Grand | 1 200 | 10 € | +20 % |

2. Il te donne l'argent. Tu génères un code sur la page `/admin` (onglet Codes), ou avec
   `python manage.py generate-codes classique`, et tu le lui remets (écrit, envoyé, ou imprimé :
   la page d'administration imprime des cartes à découper).
3. Il entre le code dans « J'ai un code » : les crédits arrivent tout de suite.

- Un code a 12 caractères faciles à recopier (`K7QF-M2XP-9WHT`, sans 0/O ni 1/I/L), et marche
  **une seule fois**. Majuscules, espaces et tirets n'ont pas d'importance.
- Seule la **fin** du code est gardée en clair (le reste est haché) : même avec la base, on ne peut
  pas retrouver un code non utilisé. Il n'est montré en entier qu'au moment de sa création.
- Un code pas encore utilisé peut être **annulé** (code perdu, paiement annulé).
- Les packs se changent avec `CREDIT_PACKS`, et le texte d'explication avec `PAYMENT_INSTRUCTIONS`
  (voir `.env.example`).

## Espace d'administration (`/admin`)

Accessible avec un **compte d'administration séparé** : un identifiant unique (différent de tous les
comptes utilisateurs, et pas un nom évident comme `admin` ou `root`) et un mot de passe de
**20 caractères minimum**. Il se crée depuis ton ordinateur :

```bash
python manage.py create-admin gerant-xxxx     # mot de passe demandé, ou généré si tu laisses vide
```

La page propose :
- **Vue d'ensemble** : comptes, crédits consommés (aujourd'hui, 7 et 30 jours), coût estimé de l'IA,
  codes à remettre et argent encaissé par les codes, liens publics actifs, graphique jour par jour
  (aussi en tableau), derniers mouvements de crédits ;
- **Comptes** : ajouter ou retirer des crédits, créer un compte, générer un nouveau mot de passe ;
- **Codes** : générer des codes (pack ou sur mesure), les copier ou imprimer en cartes, les annuler ;
- **Liens publics** : voir et supprimer n'importe quel lien en cas d'abus.

Session de 60 minutes sans action, tentatives de connexion limitées, et chaque mouvement de crédits
est enregistré avec son auteur. Se connecter à l'administration déconnecte le chat dans ce navigateur
(et inversement).

## La page d'attente pendant le réveil du serveur

Sur l'offre gratuite de Render, le serveur s'endort sans visite et l'hébergeur affiche sa propre page
pendant le réveil. Pour montrer **la nôtre** à la place :

1. À la première visite, le navigateur installe un petit *service worker* (`/sw.js`) et garde une
   copie de la page d'attente (`/attente`).
2. Aux visites suivantes, il vérifie que la réponse vient bien de l'application (en-tête
   `X-Chatbot-App`). Si c'est la page de l'hébergeur, ou si rien ne répond en 6 secondes, il affiche
   notre page d'attente.
3. La page d'attente interroge `/health` et ouvre le chatbot dès qu'il est prêt.

Ça marche pour l'accueil, `/admin` et les liens publics `/p/...`. Le service worker ne touche à
rien d'autre : ni aux messages, ni aux connexions. `SERVICE_WORKER=0` le désinstalle chez tous les
visiteurs.

Limite : la **toute première** visite d'un navigateur (nouvel appareil, navigation privée, lien
partagé) ne peut pas en profiter, rien n'étant encore installé. Pour ça, il y a la **porte
d'entrée** (`front/`) : un petit site statique, gratuit chez Render et qui ne dort jamais. Il
affiche la même page de réveil, réveille le serveur, puis ouvre le chatbot (même chemin : `/`,
`/admin`, `/p/...`). Si le chatbot est déjà réveillé, on passe directement. C'est l'adresse à donner
aux utilisateurs. Mise en place : [DEPLOIEMENT.md, étape 4 bis](DEPLOIEMENT.md#4-bis-la-porte-dentrée-pour-ne-jamais-voir-la-page-de-render).

## Commandes d'administration

| Commande | Effet |
|----------|-------|
| `python manage.py create-user <nom> --credits N` | Crée un compte (mot de passe saisi ou généré ; `--password-env VAR` pour un script) |
| `python manage.py set-password <nom>` | Change le mot de passe et déconnecte ses sessions |
| `python manage.py set-credits <nom> N` | Fixe le nombre de crédits (ancien nom accepté : `set-messages`) |
| `python manage.py add-credits <nom> N` | Ajoute N crédits (ou en retire si N est négatif) |
| `python manage.py delete-user <nom>` | Supprime un compte |
| `python manage.py list-users` | Liste les comptes, leurs crédits et l'état de leur mot de passe |
| `python manage.py hash-passwords` | Hache tous les anciens mots de passe en clair |
| `python manage.py usage` | Consommation récente : crédits, messages, tokens, recherches, images, coût estimé, connexions ratées |
| `python manage.py cleanup` | Supprime les vieux journaux, les liens publics et les images expirés |
| `python manage.py create-admin <identifiant>` | Crée un compte d'administration (identifiant unique, mot de passe de 20 caractères min.) |
| `python manage.py set-admin-password <identifiant>` | Change son mot de passe et déconnecte ses sessions |
| `python manage.py list-admins` / `delete-admin <identifiant>` | Liste ou supprime les comptes d'administration |
| `python manage.py generate-codes <pack> --count N` | Génère N codes prépayés (`decouverte`, `classique`, `grand`, ou `sur-mesure --credits C --price P`) |

## Tests

Les tests tournent automatiquement sur GitHub à chaque push (onglet **Actions**). Pour les lancer
toi-même :

```bash
pip install -r requirements-dev.txt
# Tests Python, sur une base PostgreSQL DE TEST (elle est vidée à chaque test !)
TEST_DATABASE_URL=postgresql://postgres@localhost:5432/chatbot_test pytest

# Test de l'interface dans un vrai navigateur. Il faut l'application lancée en mode démo
# (AI_PROVIDER=fake), un compte de test et, pour tester /admin, un compte d'administration.
npm install --no-save playwright && npx playwright install chromium
BASE_URL=http://localhost:8000 E2E_USER=test E2E_PASSWORD=... \
  E2E_ADMIN=gerant-test E2E_ADMIN_PASSWORD=... node tests/e2e/ui.mjs
```

## Structure

| Fichier | Rôle |
|---------|------|
| `server.py` | Application Flask : routes, sécurité, streaming, erreurs compréhensibles |
| `ai.py` | Appel à l'IA : choix du modèle, adaptation des paramètres, traduction des erreurs |
| `fake_ai.py` | Faux modèle (mode démo et tests) |
| `db.py` | PostgreSQL : schéma, mots de passe, crédits réservés de façon atomique, limites, comptes d'administration, codes prépayés, liens publics, sécurité Supabase |
| `packs.py` | Packs de crédits (lecture de `CREDIT_PACKS`, calcul des bonus) |
| `attachments.py` | Pièces jointes : vérification, nettoyage, coût en crédits, stockage temporaire en mémoire |
| `limits.py` | File d'attente, anti-flood, historique et résumé de la conversation (en mémoire) |
| `manage.py` | Outil d'administration |
| `templates/index.html`, `static/app.js`, `static/style.css` | Interface (sans script inline, bibliothèques versionnées, icônes) |
| `static/markdown.js`, `static/theme.js` | Mise en forme des réponses (partagée avec les liens publics) et thèmes |
| `templates/admin.html`, `static/admin.js`, `static/admin.css` | Page d'administration |
| `templates/share.html`, `static/share.js` | Page d'un lien public (`/p/...`) |
| `templates/wait.html`, `templates/_wait.html`, `templates/sw.js`, `static/wait.*`, `static/wake.js` | Page d'attente (réveil du serveur et de la base) et service worker |
| `front/build.mjs`, `front/front.js` | Porte d'entrée : site statique qui affiche la page de réveil (construit dans `front/dist`) |
| `tests/` | Tests Python (`pytest`) et test de l'interface (`tests/e2e/ui.mjs`) |
| `render.yaml`, `Procfile`, `.python-version` | Configuration de l'hébergement |
| `.github/` | Tests automatiques et mises à jour des dépendances (Dependabot) |
