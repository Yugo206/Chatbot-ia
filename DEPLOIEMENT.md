# Mettre le chatbot en ligne

Ce guide met le chatbot en ligne gratuitement avec **Supabase** (base de données) et **Render**
(hébergement). Prévois environ 30 minutes. Tu n'as rien à installer sur un serveur.

> Informations vérifiées en décembre 2026. Les offres gratuites changent souvent : en cas de doute,
> la page officielle de chaque service fait foi.

---

## 0. Avant de commencer

- Le code est sur GitHub et les tests passent (onglet **Actions** du dépôt, coche verte).
- Tu as lu [SECURITE.md](SECURITE.md), au moins la partie « À faire de ton côté ».
- Sur ton ordinateur : Python 3.13 et le dépôt cloné, pour créer les comptes (étape 3).

---

## 1. La base de données : Supabase

1. Crée un projet sur [supabase.com](https://supabase.com) :
   - choisis une région proche de tes utilisateurs, par exemple Frankfurt ou Paris ;
   - choisis un mot de passe de base **long et aléatoire**, et garde-le.
2. Récupère l'adresse de connexion :
   - bouton **Connect** en haut du tableau de bord ;
   - choisis **Session pooler** (port **5432**). L'adresse a cette forme :
     ```
     postgresql://postgres.<ref-du-projet>:<mot-de-passe>@aws-0-<region>.pooler.supabase.com:5432/postgres
     ```
   - Prends bien le *pooler*. L'adresse directe `db.<ref>.supabase.co` ne fonctionne qu'en IPv6,
     que la plupart des hébergeurs ne gèrent pas.
   - Si le mot de passe contient des caractères spéciaux (`@ : / ? #` …), encode-les dans l'URL
     (`@` → `%40`, etc.), ou choisis un mot de passe fait seulement de lettres et de chiffres.
3. Les tables se créent **toutes seules** au premier démarrage. L'application active aussi la
   *Row Level Security* sur ses tables : l'API publique de Supabase (clé `anon`) ne peut ni lire ni
   modifier les comptes. Tu peux le vérifier dans **Advisors › Security Advisor**.

**Bon à savoir.** Sur l'offre gratuite, Supabase met le projet **en pause après une semaine sans
activité**, et il ne redémarre pas tout seul. Deux possibilités :
- **Relance automatique (conseillé)** : le chatbot relance lui-même le projet dès qu'un visiteur
  arrive. Il faut lui donner un jeton d'accès Supabase :
  1. sur supabase.com, clique sur ton avatar › **Account preferences › Access Tokens** ;
  2. **Generate new token**, nomme-le `chatbot-relance`. Si Supabase le propose, limite-le à ce
     projet et donne-lui une date d'expiration, puis note-la ;
  3. sur Render, ajoute la variable `SUPABASE_ACCESS_TOKEN` avec ce jeton.

  Le visiteur voit alors « La base de données redémarre après une longue pause » pendant 2 à
  5 minutes, puis le chatbot s'ouvre tout seul. Ce jeton donne accès à ton compte Supabase : ne le
  mets nulle part ailleurs que dans les variables de Render, et remplace-le avant son expiration.
- **À la main** : clique sur **Restore** dans le tableau de bord. En attendant, la page d'attente
  explique à l'administrateur ce qu'il faut faire.

---

## 2. L'IA : OpenAI

1. Sur [platform.openai.com](https://platform.openai.com), crée une **clé d'API** limitée à un projet.
   Ne la colle nulle part ailleurs que chez l'hébergeur.
2. **Fixe un budget mensuel** dans *Settings › Limits*. C'est la dernière barrière si tout le reste
   échouait. Pour un usage normal, 5 $ suffisent largement (voir l'estimation dans SECURITE.md).
3. Vérifie que le modèle `gpt-6-luna` est autorisé dans les réglages du projet (liste des modèles
   autorisés).
   - Pour changer de modèle, modifie la variable `OPENAI_MODEL`.
   - L'application s'adapte toute seule aux paramètres que le modèle accepte.
4. Pour la **création d'images**, autorise aussi `gpt-image-2.6-flare` (variable `OPENAI_IMAGE_MODEL`).
   Si OpenAI demande de *vérifier ton organisation* pour les images (*Settings › Organization ›
   General*), fais-le ou mets `IMAGE_GENERATION_ENABLED=0`. La **recherche sur internet** n'a besoin de
   rien de plus. Ces deux options coûtent plus cher qu'un message : regarde le paragraphe « Ce que ça
   coûte » du README.

---

## 3. Créer les comptes (depuis ton ordinateur)

Il n'y a pas d'inscription publique : c'est toi qui crées les comptes.

```bash
python -m venv .venv && source .venv/bin/activate     # Windows : .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
```

Dans `.env`, remplis au minimum :
- `DATABASE_URL` : l'adresse Supabase de l'étape 1 ;
- `SECRET_KEY` : n'importe quelle valeur longue (elle sert seulement aux commandes locales) ;
- `AI_PROVIDER=fake`, pour ne pas avoir besoin de la clé OpenAI en local.

Puis :

```bash
python manage.py init-db
python manage.py create-user alice --credits 50        # le mot de passe est demandé (ou généré)
python manage.py add-credits alice 20                  # plus tard, pour lui en donner d'autres
python manage.py list-users
```

Puis ton **compte d'administration**, pour la page `/admin` (crédits, comptes, codes prépayés,
consommation, liens publics). Choisis un identifiant **unique**, que personne ne devinera : pas
`admin`, pas ton prénom, pas le nom d'un utilisateur (par exemple `gerant-` suivi de 4 caractères au
hasard). Laisse le mot de passe vide : un mot de passe de 32 caractères est généré. Range-le dans un
gestionnaire de mots de passe.

```bash
python manage.py create-admin gerant-xxxx
python manage.py list-admins                           # pour vérifier
```

Ensuite, presque tout se fait depuis `https://ton-site/admin` : ajouter des crédits, créer des
comptes, générer les codes prépayés à remettre contre paiement.

---

## 4. L'hébergement : Render

Le fichier [`render.yaml`](render.yaml) contient déjà toute la configuration.

1. Sur [render.com](https://render.com) : **New › Blueprint**, puis choisis ce dépôt GitHub.
2. Render te demande les deux valeurs secrètes :
   - `OPENAI_API_KEY` : ta clé OpenAI ;
   - `DATABASE_URL` : l'adresse Supabase de l'étape 1.

   `SECRET_KEY` est générée automatiquement.
3. Clique sur **Apply**, puis attends la fin du déploiement (2 à 3 minutes) et ouvre l'adresse
   `https://chatbot-ia-xxxx.onrender.com`.

Ce que contient déjà `render.yaml` :

| Réglage | Valeur | Pourquoi |
|---------|--------|----------|
| Commande | `gunicorn -c gunicorn.conf.py server:app` | Serveur de production |
| Contrôle de santé | `/healthz` | Render redémarre l'app si elle ne répond plus |
| `TRUST_PROXY_HOPS` | `1` | Render passe par un proxy : sans ça, les limites par adresse IP toucheraient tout le monde à la fois |
| `DATABASE_SSLMODE` | `require` | Connexion chiffrée vers Supabase |
| Python | 3.13 (fichier `.python-version`) | Version testée |

**Bon à savoir.** Sur l'offre gratuite, Render **endort l'application après 15 minutes sans
visite**.
- La visite suivante attend environ une minute que le site se réveille.
- Pendant ce temps, les visiteurs déjà venus une fois voient **la page d'attente du chatbot** (mascotte,
  étapes, mini-jeu) au lieu de celle de Render. Elle ouvre le chatbot toute seule dès qu'il est prêt.
  Détails dans le [README](README.md#la-page-dattente-pendant-le-réveil-du-serveur).
- Pour supprimer complètement l'attente, prends une offre payante.

---

## 4 bis. La porte d'entrée (pour ne jamais voir la page de Render)

Quand le serveur dort, c'est Render qui répond à sa place et affiche **sa** page de chargement.
Le chatbot ne peut la remplacer que chez les visiteurs déjà venus sur ce navigateur. Pour que
**tout le monde** voie la page de réveil du chatbot (mascotte, étapes, mini-jeu), même à la toute
première visite, on ajoute une porte d'entrée : un site statique gratuit qui, lui, ne dort jamais.

1. Sur Render : **New › Static Site**, puis choisis ce dépôt GitHub.
2. Remplis :
   - **Name** : par exemple `chatbot-ia-accueil` (ce sera l'adresse à donner à tout le monde) ;
   - **Build Command** : `node front/build.mjs` ;
   - **Publish Directory** : `front/dist` ;
   - variable d'environnement **`CHATBOT_URL`** : l'adresse actuelle du chatbot, par exemple
     `https://chatbot-ia-xxxx.onrender.com` (sans `/` à la fin).
3. Clique sur **Create Static Site** et attends la fin (environ 1 minute).
4. Dans le site statique, onglet **Redirects/Rewrites**, ajoute deux règles de type **Rewrite** :
   - Source `/admin` → Destination `/index.html` ;
   - Source `/p/*` → Destination `/index.html`.
5. Dans le chatbot (le service web), onglet **Environment**, ajoute `FRONT_URL` = l'adresse du site
   statique (par exemple `https://chatbot-ia-accueil.onrender.com`). Les liens publics créés pointeront
   vers elle, et seule elle pourra lire l'état du serveur.

Ensuite, **donne la nouvelle adresse** (celle du site statique) à tes utilisateurs. Elle affiche la
page de réveil pendant que le serveur démarre, puis ouvre le chatbot toute seule. Si le chatbot est
déjà réveillé, on arrive directement dessus, sans rien voir. L'ancienne adresse marche toujours.

Si tu crées tout d'un coup avec **New › Blueprint**, la porte d'entrée est déjà décrite dans
`render.yaml` (règles comprises) : Render demande seulement `CHATBOT_URL`.

---

## 5. Vérifier que tout marche

1. `https://ton-site/healthz` répond `{"ok": true}`.
2. La page d'accueil affiche la connexion. Connecte-toi avec un compte de l'étape 3.
3. Envoie un message : la réponse s'affiche au fur et à mesure et le compteur de crédits baisse.
   Essaie aussi une photo (trombone) : le coût s'affiche avant l'envoi.
4. Ouvre `https://ton-site/admin` et connecte-toi avec le compte d'administration de l'étape 3 :
   la consommation du jour apparaît dans la vue d'ensemble. Génère un code « Découverte », entre-le
   dans le chat (compteur de crédits → « J'ai un code ») : 100 crédits arrivent tout de suite.
5. Le lendemain, la page `/admin` (ou `python manage.py usage` depuis ton ordinateur) montre :
   - les crédits consommés et les messages envoyés ;
   - les tokens consommés ;
   - le coût estimé ;
   - les connexions ratées (`usage` seulement).

**Répétition générale sans payer.** Mets `AI_PROVIDER=fake` chez l'hébergeur : le site fonctionne
avec le faux modèle et un badge « Mode démo » s'affiche. Retire la variable quand tout est prêt.

---

## 6. Autres hébergeurs

L'application est un serveur Python classique. Le fichier `Procfile` est reconnu par la plupart des
hébergeurs, par exemple Railway, Scalingo ou Heroku. Ailleurs :

- installe les dépendances : `pip install -r requirements.txt` ;
- démarre l'application : `gunicorn -c gunicorn.conf.py server:app`. Le port est lu dans la
  variable `PORT`.
- règle les variables : `OPENAI_API_KEY`, `SECRET_KEY` (64 caractères aléatoires) et `DATABASE_URL`.
  Ajoute `TRUST_PROXY_HOPS=1` si l'hébergeur met un proxy devant l'app, ce qui est presque toujours
  le cas.
- garde **un seul processus** (`WEB_CONCURRENCY=1`). La file d'attente est en mémoire : voir SECURITE.md.

---

## 7. Si quelque chose ne va pas

L'interface affiche toujours un message en français. Voici à quoi chacun correspond :

| Message affiché | Cause probable | Que faire |
|-----------------|----------------|-----------|
| « Démarrage du chatbot… réveil de la base de données » qui dure | Projet Supabase en pause | Tableau de bord Supabase › **Restore**, ou relance automatique (étape 1) |
| « La base de données est en pause chez Supabase » | Projet en pause et `SUPABASE_ACCESS_TOKEN` absent | **Restore** dans Supabase, ou ajoute le jeton (étape 1) |
| « La base de données ne peut pas être relancée automatiquement » | Jeton expiré ou refusé, projet supprimé, ou trop de projets gratuits actifs | Regarde les logs Render (lignes « Supabase … »), puis le tableau de bord Supabase |
| « Supabase ne trouve pas le projet… recopier l'adresse » | Le projet tourne mais `DATABASE_URL` est fausse | Recopie l'adresse depuis **Connect** dans Supabase, sans la retaper |
| « Le chatbot n'arrive pas à se connecter à sa base de données » | `DATABASE_URL` incorrecte | Reprends l'adresse *Session pooler* et vérifie le mot de passe (étape 1) |
| « Sa clé d'accès à l'IA est refusée » | Clé OpenAI invalide ou supprimée | Nouvelle clé dans `OPENAI_API_KEY`, puis redéploie |
| « Le modèle d'IA choisi n'est pas accessible » | Modèle non autorisé pour le projet OpenAI | Autorise-le (étape 2) ou change `OPENAI_MODEL` |
| « Le chatbot n'a plus de crédit chez OpenAI » | Budget atteint ou crédit épuisé | Page *Billing* d'OpenAI |
| « Le chatbot a atteint sa limite d'utilisation pour aujourd'hui » (pour tout le monde) | Plafond `GLOBAL_DAILY_CREDIT_LIMIT` atteint | Normal : protection anti-abus. Augmente-le si besoin |
| « Ce message coûte N crédits mais il ne t'en reste que M » | Pièces jointes trop coûteuses pour le solde | Retirer une pièce jointe, ou `python manage.py add-credits <nom> N` |
| « Le PDF ne contient pas de texte lisible » | PDF scanné (images) | Envoyer des photos des pages à la place |
| La page de chargement de Render s'affiche | Visiteur passé par l'adresse du chatbot, pour la première fois sur ce navigateur | Donne plutôt l'adresse de la porte d'entrée (étape 4 bis) |
| La porte d'entrée affiche « Adresse du chatbot non configurée » ou attend sans fin | `CHATBOT_URL` absente ou fausse dans le site statique | Corrige-la (adresse `https://…onrender.com` du chatbot), puis **Manual Deploy** du site statique |
| La page d'attente s'affiche alors que le site marche | Ancienne version gardée par le navigateur | Recharger la page. En dernier recours : `SERVICE_WORKER=0` |
| « Ce code n'est pas valide » | Code mal recopié | Les codes n'ont jamais 0, O, 1, I ni L. Sinon, génère-en un autre |
| « Ce code a déjà été utilisé » / « a été annulé » | Code donné deux fois, ou annulé sur `/admin` | Onglet **Codes** de `/admin` (filtre « Utilisés ») : il indique qui l'a utilisé et quand |
| « Trop de codes incorrects » | 10 codes faux en 15 minutes | Attendre 15 minutes |
| « Identifiant ou mot de passe administrateur incorrect » | Faute de frappe, ou compte inexistant | `python manage.py list-admins`, puis `set-admin-password <identifiant>` si besoin |
| « L'espace d'administration est bloqué pendant 15 minutes » | 10 échecs de connexion | Attendre 15 minutes. Si ce n'est pas toi, quelqu'un essaie d'entrer : change le mot de passe |
| « Tu as déjà 50 liens publics actifs » | Limite par compte | Supprimer d'anciens liens (menu → « Mes liens publics »), ou augmenter `SHARES_MAX_PER_USER` |
| « Le modèle d'IA choisi n'est pas accessible » en créant une image | Modèle d'images non autorisé, ou organisation non vérifiée chez OpenAI | Étape 2, point 4 ; ou `IMAGE_GENERATION_ENABLED=0` |
| « Cette image ne peut pas être créée : la demande a été refusée » | Filtre de sécurité d'OpenAI | Normal : l'utilisateur change sa description (rien n'est décompté) |
| « Cette image n'est plus disponible » | Image de plus de 30 jours, effacée | Normal. Durée réglable avec `IMAGE_TTL_DAYS` |
| « Ton mot de passe actuel n'est pas le bon » (Mon compte) | Faute de frappe | Après 10 erreurs, blocage de 15 minutes. Mot de passe oublié : `python manage.py set-password <nom>` |
| « Une erreur inattendue s'est produite (référence ABC123) » | Bug | Cherche `ABC123` dans les journaux Render (onglet **Logs**) |

Les journaux de l'hébergeur donnent toujours le détail technique. L'interface ne le montre jamais, pour
ne rien révéler à un attaquant.
