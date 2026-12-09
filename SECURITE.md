# Audit de sécurité et corrections — Chatbot IA

*Audit réalisé le 5 décembre 2026 sur la version `fe8941c` (« Mise a jour du prompt IA »).*

## En bref

L'ancienne version permettait à **n'importe qui sur Internet** de se connecter au compte de
n'importe quel utilisateur sans mot de passe. Le dépôt GitHub est public et contenait la clé de
signature des sessions. Avec ce compte, on pouvait :

- consommer ses messages, donc **ta facture OpenAI** ;
- obtenir des réponses gratuites en coupant la connexion juste avant la fin ;
- **bloquer le chatbot pour tout le monde** jusqu'au redémarrage, simplement en fermant un onglet.

Toutes les failles listées ci-dessous sont corrigées. Chacune a un test automatique qui
échouait avant la correction (`tests/test_security.py`, 43 tests). L'ensemble a aussi été
vérifié dans un vrai navigateur, avec gunicorn et une fausse API OpenAI (20 vérifications).

---

## ⚠️ Ce que TU dois faire avant de remettre en ligne

1. **Crée une clé secrète** et mets-la dans les variables d'environnement de l'hébergeur :
   ```bash
   python -c "import secrets; print(secrets.token_hex(32))"
   ```
   → `SECRET_KEY=<le résultat>`. Le serveur **refuse de démarrer** sans elle. L'ancienne clé
   `dev-secret-key` reste visible dans l'historique Git, mais elle ne sert plus à rien.

2. **Hache tous les mots de passe existants** (ils sont actuellement en clair dans la base) :
   ```bash
   python manage.py hash-passwords
   python manage.py list-users     # vérifie : tout doit être "haché"
   ```
   Si tu oublies, chaque mot de passe est quand même haché à la première connexion de son
   propriétaire. Mais d'ici là, il reste lisible en clair dans la base.

3. **Plafonne ta dépense chez OpenAI.** C'est la vraie ceinture de sécurité pour ton compte bancaire :
   - sur platform.openai.com → *Settings → Limits / Billing* : fixe un **budget mensuel** pour le projet ;
   - **désactive la recharge automatique** des crédits : au pire, tu perds le crédit restant, jamais plus ;
   - utilise une **clé de projet** dédiée à ce chatbot, que tu peux révoquer sans toucher au reste.

4. **Regarde ta consommation OpenAI des derniers mois.** Pendant toute la période où le dépôt était
   public, un inconnu pouvait utiliser les comptes. En cas de pic anormal, change aussi la clé OpenAI.
   (Je n'ai trouvé **aucune** clé OpenAI ni mot de passe de base dans l'historique Git.)

5. **Change la commande de démarrage** pour :
   ```bash
   gunicorn -c gunicorn.conf.py server:app
   ```

6. **Si l'app est derrière un proxy** (c'est le cas chez la plupart des hébergeurs), mets
   `TRUST_PROXY_HOPS=1`. Sinon, toutes les requêtes semblent venir de la même IP. Le serveur écrit
   un avertissement dans ses journaux s'il détecte ce cas.

7. **Conseillé :** change les mots de passe des utilisateurs (`python manage.py set-password <nom>`).
   Ils étaient stockés en clair, et tous ceux qui ont eu accès à la base ont pu les voir.

8. **Pour utiliser la page `/admin`**, crée ton compte d'administration depuis ton ordinateur, avec un
   identifiant que personne ne devinera et le mot de passe généré (garde-le dans un gestionnaire de
   mots de passe) :
   ```bash
   python manage.py create-admin gerant-xxxx      # laisse le mot de passe vide : il est généré (32 caractères)
   ```
   Sans compte d'administration, la page `/admin` existe mais personne ne peut y entrer.

---

## Les failles trouvées et leur correction

### 🔴 Critiques

| # | Problème | Preuve (avant) | Correction |
|---|----------|----------------|------------|
| 1 | **Clé secrète publique** (`dev-secret-key` dans le code d'un dépôt public) → fabrication de cookies de session pour **n'importe quel compte, sans mot de passe** | Cookie forgé → `/me` répond `logged: True, username: alice` | Clé obligatoire via `SECRET_KEY` (32 caractères min., refus de démarrer sinon). La session contient en plus une empreinte HMAC du mot de passe : changer le mot de passe déconnecte toutes les sessions. |
| 2 | **Mots de passe stockés en clair** et comparés avec `!=` | Lecture du code | Hachage scrypt (Werkzeug), comparaison à temps constant, migration automatique ou via `manage.py hash-passwords`. La colonne `mdp` est élargie automatiquement si elle est trop courte. |
| 3 | **Blocage total du chatbot** : fermer l'onglet pendant une réponse, ou pendant l'attente, laissait un « fantôme » en tête de file **pour toujours** | Bob et Carol bloqués indéfiniment | Nouvelle file (`limits.FairQueue`) : un ticket par requête, toujours libéré (`finally` + `call_on_close`), délai d'attente maximum, taille maximum. |
| 4 | **Messages gratuits** : le quota n'était décompté qu'à la fin. Il suffisait de couper juste avant | Quota resté à 3 après une réponse | Le message est **décompté avant** l'appel à OpenAI, dans une transaction (`SELECT … FOR UPDATE`). Remboursé seulement si OpenAI n'a rien facturé. Le flux OpenAI est coupé dès que le client part. |
| 5 | **Code mal affiché** : `<` devenait `&lt;`, `&&` devenait `&amp;&amp;`, les balises `<script>`/`<html>` des exemples disparaissaient | Rendu mesuré | Ordre corrigé : Markdown → HTML **puis** nettoyage DOMPurify. Le HTML brut écrit par l'IA est affiché comme du texte. |
| 6 | **Liens `javascript:`** dans les réponses de l'IA → exécution de code dans la page | `href="javascript:alert(document.cookie)"` conservé | Corrigé par le point 5, plus une CSP stricte qui interdit tout script non servi par le site. |

### 🟠 Graves

| # | Problème | Correction |
|---|----------|------------|
| 7 | Mots perdus au hasard dans les réponses (événements coupés en deux par le réseau) | Lecture du flux avec un tampon |
| 8 | Touche Entrée pendant une réponse → 2e message **perdu en silence** | Envoi bloqué tant qu'une réponse est en cours ; le serveur répond clairement « réponse déjà en cours » (409) |
| 9 | Limite de connexion par IP, en mémoire : derrière un proxy, **5 erreurs de n'importe qui bloquaient tout le monde** ; inefficace avec plusieurs processus | Limites stockées **en base** : par compte (10 échecs / 15 min, quelle que soit l'IP) et par IP **seulement si l'IP est fiable**. Anti-flood en mémoire en premier rempart. |
| 10 | Bouton « Imprimer » : `document.write` avec du texte brut → le HTML d'une réponse s'exécutait dans la fenêtre d'impression | Impression via une zone dédiée et `@media print`, sans pop-up ni `document.write` |
| 11 | Question **coupée à 450 caractères sans prévenir** | Refus explicite (413) + compteur et limite dans le champ de saisie |
| 12 | Aucune limite de débit ni plafond global : un compte volé (ou un bot) pouvait vider le quota et la facture | 5 messages/min et 40 messages/h par compte, **plafond global de 500 messages/jour** pour tout le site (réglables) |

### 🟡 Moyennes et hygiène

| # | Problème | Correction |
|---|----------|------------|
| 13 | CORS ouvert à tous les sites avec cookies (`CORS(app, supports_credentials=True)`) | `flask-cors` supprimé : l'app n'accepte que son propre site |
| 14 | `/stream` et `/login` sans protection CSRF, déconnexion possible en GET | Jeton CSRF obligatoire sur **tous** les POST (login compris), vérification de l'en-tête `Origin`, cookie `SameSite=Strict`, logout en POST uniquement |
| 15 | Messages d'erreur internes (`str(e)`) envoyés au navigateur | Message générique côté client, détail dans les journaux serveur |
| 16 | Bibliothèques JS chargées depuis un CDN **sans version** (`marked.min.js` = « la dernière ») | marked 18.4.0 et DOMPurify 3.5.1 servis par le site (`static/vendor/`) |
| 17 | Aucun en-tête de sécurité | CSP stricte (aucun script inline), HSTS, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`, `Permissions-Policy`, COOP/CORP |
| 18 | Session de 7 jours, nom de cookie générique | 24 h par défaut, cookie `__Host-` + `Secure` + `HttpOnly` + `SameSite=Strict` |
| 19 | Pas de régénération de session au login (fixation de session) | Session vidée et nouveau jeton CSRF à chaque connexion |
| 20 | `gunicorn==21.2.0` (failles connues CVE-2024-1135, CVE-2024-6827) ; `discord.py` + `aiohttp` installés mais inutilisés | gunicorn 27.0.1, Werkzeug 3.1.9, psycopg2-binary 2.9.13 ; dépendances inutiles retirées |
| 21 | Historique de conversation conservé après déconnexion, jamais nettoyé | Effacé au logout, limité en taille et en durée (2 h) |
| 22 | Connexions à la base pas toujours fermées | Toujours fermées (`db.transaction()`) |
| 23 | `/health` ouvrait une connexion à la base à chaque appel (un bot peut saturer la base) | Résultat gardé 5 secondes |
| 24 | Corps de requête illimité, JSON non validé (`data.get` sur une liste → erreur 500) | 32 Ko maximum, types vérifiés |

---

## Comment l'abus « messages infinis » est bloqué maintenant

Un attaquant doit passer **toutes** ces barrières, dans l'ordre :

1. **Obtenir une session** : impossible à fabriquer sans `SECRET_KEY`. La force brute est bloquée
   après 10 essais par compte (même en changeant d'IP), et les essais sont freinés par IP.
2. **Passer le CSRF et l'origine** : impossible depuis un autre site.
3. **Avoir assez de crédits** : le coût complet du message (pièces jointes comprises) est réservé
   *avant* l'appel à OpenAI, de façon atomique. Ni la coupure de connexion ni les requêtes simultanées
   ne le contournent. Une pièce jointe utilisée est effacée : impossible de la « rejouer » gratuitement.
4. **Respecter le débit** : 5 messages/min et 40/h par compte, une seule réponse à la fois.
5. **Plafond global** : au-delà de `GLOBAL_DAILY_CREDIT_LIMIT` crédits par jour, plus personne
   n'est servi jusqu'au lendemain.
6. **Budget OpenAI** (à régler de ton côté, point 3 ci-dessus) : la dernière barrière, hors de l'app.

**Ordre de grandeur du pire cas**, avec les réglages par défaut et `gpt-6-luna` (0,10 $ par million
de tokens en entrée, 0,50 $ en sortie, tarif de décembre 2026).

Un message au maximum :
- environ 7 000 tokens envoyés : la consigne, les 10 derniers messages de la conversation et la
  question ;
- 1 000 tokens générés.

Cela fait **environ 0,001 $ par message**. Avec 500 crédits par jour, cela donne **0,60 $ par jour
au pire**, soit moins de 20 $ par mois même si un attaquant épuisait le plafond tous les jours.

Les pièces jointes ne changent pas cet ordre de grandeur, car elles se paient en crédits :
- un document coûte 1 crédit par tranche de 20 000 caractères (environ 5 000 tokens) et il est lu
  60 000 caractères au plus ;
- une photo coûte 1 crédit et elle est réduite à 2 048 pixels de côté avant d'être envoyée ;
- les pièces jointes ne sont envoyées à l'IA **qu'une fois** : les messages suivants ne rappellent
  que leur nom, elles ne s'accumulent donc pas dans la conversation.
`python manage.py usage` affiche la consommation réelle.

⚠️ Les prix changent : vérifie la page officielle des tarifs OpenAI et ajuste le plafond.

---

## Réglages (variables d'environnement)

Voir `.env.example` pour la liste complète. Les principales :

| Variable | Défaut | Rôle |
|----------|--------|------|
| `SECRET_KEY` | — (obligatoire) | Signature des sessions, 32 caractères min. |
| `OPENAI_API_KEY` | — (obligatoire sauf en mode démo) | Clé OpenAI |
| `AI_PROVIDER` | `openai` | `fake` = mode démo, faux modèle gratuit (jamais en production réelle) |
| `OPENAI_MODEL` | `gpt-6-luna` | Modèle utilisé |
| `OPENAI_REASONING_EFFORT` | `none` | Réflexion du modèle : `none` est le plus rapide et le moins cher |
| `DATABASE_URL` | — (obligatoire) | PostgreSQL |
| `FRONT_URL` | — (facultatif) | Adresse https de la porte d'entrée : les liens publics pointent vers elle, et seule elle peut lire `/health` |
| `SUPABASE_ACCESS_TOKEN` | — (facultatif) | Jeton Supabase pour relancer tout seul un projet en pause (voir DEPLOIEMENT.md). Donne accès au compte Supabase : à garder secret |
| `SUPABASE_PROJECT_REF` | lu dans `DATABASE_URL` | Identifiant du projet à relancer, si l'adresse ne le contient pas |
| `DATABASE_SSLMODE` | `require` | `verify-full` si ton hébergeur de base le permet (vérifie aussi le certificat) |
| `GLOBAL_DAILY_CREDIT_LIMIT` | 500 | Plafond total de crédits par jour (ancien nom accepté : `GLOBAL_DAILY_MESSAGE_LIMIT`) |
| `CREDITS_PER_MESSAGE` / `CREDITS_PER_IMAGE` / `CREDITS_CHARS_PER_CREDIT` | 1 / 1 / 20 000 | Prix d'un message, d'une photo, d'un document |
| `ATTACHMENTS_ENABLED` | 1 | 0 = pièces jointes désactivées |
| `ATTACHMENTS_MAX_IMAGE_MB` / `_DOCUMENT_MB` / `_PDF_PAGES` | 10 / 5 / 50 | Tailles maximum |
| `FLOOD_UPLOADS_PER_MINUTE` | 20 | Envois de fichiers par IP et par minute |
| `SERVICE_WORKER` | 1 | 0 = désinstalle la page d'attente chez tous les visiteurs |
| `USER_MESSAGES_PER_MINUTE` / `_PER_HOUR` | 5 / 40 | Débit maximum par compte |
| `MAX_INPUT_CHARS` | 1000 | Longueur maximum d'une question |
| `MAX_OUTPUT_TOKENS` | 1000 | Longueur maximum d'une réponse |
| `MAX_CONCURRENT_STREAMS` | 1 | Réponses générées en même temps |
| `MAX_QUEUE_LENGTH` | 20 | Personnes en attente au maximum |
| `TRUST_PROXY_HOPS` | 0 | Mets 1 derrière le proxy de ton hébergeur (déjà fait dans `render.yaml`) |
| `SESSION_LIFETIME_HOURS` | 24 | Durée d'une session |
| `ADMIN_SESSION_MINUTES` | 60 | Déconnexion de l'administration après N minutes sans action |
| `ADMIN_MAX_FAILURES_PER_USER` / `_PER_IP` | 10 / 10 | Échecs de connexion à l'administration avant blocage (15 minutes) |
| `CODE_MAX_FAILURES_PER_USER` / `_PER_IP` | 10 / 20 | Codes prépayés faux avant blocage (15 minutes) |
| `FLOOD_CODES_PER_MINUTE` / `FLOOD_SHARES_PER_MINUTE` / `FLOOD_ADMIN_LOGINS_PER_MINUTE` | 10 / 10 / 10 | Débit maximum par IP |
| `SHARE_TTL_DAYS` / `SHARES_MAX_PER_USER` | 30 / 50 | Durée d'un lien public, nombre de liens actifs par compte |
| `SUMMARY_ENABLED` / `SUMMARY_MAX_TOKENS` | 1 / 400 | Résumé automatique des longues conversations, et sa longueur maximum |
| `WEB_SEARCH_ENABLED` / `SEARCH_OFFER_ENABLED` / `CREDITS_PER_SEARCH` | 1 / 1 / 1 | Recherche sur internet, proposition par l'IA, prix en crédits |
| `IMAGE_GENERATION_ENABLED` / `CREDITS_PER_GENERATED_IMAGE` / `IMAGE_TTL_DAYS` | 1 / 5 / 30 | Création d'images, prix, durée de conservation |
| `OPENAI_IMAGE_MODEL` / `OPENAI_IMAGE_QUALITY` / `OPENAI_IMAGE_SIZE` | `gpt-image-2.6-flare` / `medium` / `1024x1024` | Modèle et réglages des images |
| `AI_PRICE_WEB_SEARCH` / `AI_PRICE_IMAGE` | 0,01 / 0,043 | Coût d'une recherche et d'une image en $, pour l'estimation (page `/admin`, `manage.py usage`) |
| `TIMEZONE` | `Europe/Paris` | Fuseau horaire de la date du jour donnée à l'IA |

---

## Protections ajoutées avec la nouvelle interface

- **Supabase** : l'application active la *Row Level Security* sur ses tables et retire les droits des
  rôles `anon` et `authenticated`. La clé publique de Supabase ne peut donc pas lire les comptes, même
  si elle fuitait.
- **Erreurs** : le navigateur ne reçoit jamais de détail technique, seulement un code et une phrase
  en français. Une erreur inattendue donne une *référence* (ex. `ABC123`) à retrouver dans les
  journaux du serveur.
- **Quota juste** : si l'IA échoue avant d'avoir écrit quoi que ce soit, le message n'est pas
  décompté, et l'interface le dit. Si l'IA a déjà commencé à répondre (donc à facturer), il l'est.
- **Coût maîtrisé** : la longueur des réponses est plafonnée, réflexion du modèle comprise. Les
  tokens consommés sont enregistrés pour chaque message.
- **Mises à jour** : Dependabot propose chaque semaine les correctifs de sécurité des dépendances.
  Les tests automatiques (sécurité et interface) tournent sur chaque proposition.

---

## Pièces jointes et page d'attente

Un fichier envoyé par un utilisateur est la donnée la plus dangereuse que reçoit le serveur. Voici
comment il est traité :

- **Type vérifié sur le contenu** (signature des premiers octets), jamais d'après le nom ni d'après ce
  que dit le navigateur. Un `.exe` renommé `notes.txt` est refusé.
- **Photos ré-encodées** : l'image est décodée puis réécrite en une image neuve (JPEG ou PNG). Les
  métadonnées (position GPS, appareil, date) et tout contenu caché disparaissent. Les images de plus de
  40 millions de pixels sont refusées (protection contre les « bombes de décompression »).
- **PDF réduits à leur texte** : 50 pages, 15 secondes de lecture et 60 000 caractères au maximum.
  Les PDF protégés par mot de passe sont refusés. Les PDF scannés aussi, avec une explication.
- **Rien sur le disque, rien en base** : la version nettoyée reste en mémoire 30 minutes au plus,
  8 fichiers par personne et 64 Mo en tout. Elle est effacée dès que le message est envoyé avec succès,
  et à la déconnexion. L'historique ne garde que les noms.
- **Cloisonnement** : une pièce jointe n'est utilisable que par la personne qui l'a envoyée (identifiant
  aléatoire de 96 bits, et contrôle du propriétaire).
- **Envoi limité** : taille maximum vérifiée avant même la lecture de la requête, 20 envois par minute
  et par IP, CSRF obligatoire.
- **Page d'attente** : le service worker n'intercepte que l'ouverture de la page d'accueil et quelques
  fichiers de style. Il ne voit jamais les messages, les mots de passe ni les pièces jointes. La CSP
  n'autorise que les workers du site lui-même (`worker-src 'self'`).

---

## Administration, codes prépayés, liens publics et voix

**Espace d'administration (`/admin`)**
- **Comptes séparés** de ceux des utilisateurs, dans leur propre table. Un identifiant d'administration
  ne peut pas être celui d'un utilisateur (et inversement, sans tenir compte des majuscules), ni un nom
  évident (`admin`, `root`, `administrateur`...). Mot de passe de **20 caractères minimum**, qui ne
  contient pas l'identifiant, haché comme les autres. Aucun compte n'est créé par défaut : seulement
  depuis ton ordinateur, avec `manage.py`.
- **Tentatives limitées** : 10 échecs par compte et 10 par IP sur 15 minutes, comptés à part de ceux
  du chat (bloquer l'administration ne bloque pas les utilisateurs, et inversement), plus 10 essais
  par minute et par IP. Chaque échec est écrit dans les journaux du serveur.
- **Session courte** : 60 minutes sans action. Elle est liée au mot de passe : changer le mot de passe
  ou supprimer le compte ferme aussitôt toutes ses sessions. Se connecter à l'administration ferme la
  session du chat dans ce navigateur (les deux ne se mélangent jamais).
- **Chaque action** exige le jeton CSRF et une origine valide, comme le reste du site. Chaque mouvement
  de crédits est enregistré (qui, quand, combien, pourquoi). La page n'est pas indexée.

**Codes prépayés**
- 12 caractères tirés au hasard (31¹² ≈ 2⁵⁹ possibilités) : impossible à deviner.
- **Hachés** en base : seule la fin (4 caractères) est gardée en clair, pour les reconnaître dans la liste.
  Le code complet n'est affiché qu'une fois, à sa création.
- **Utilisables une seule fois** : l'utilisation est atomique (deux personnes qui entrent le même code
  en même temps : une seule reçoit les crédits).
- 10 codes faux par compte (20 par IP) en 15 minutes, puis blocage ; 10 essais par minute et par IP.

**Liens publics**
- Adresse de 8 caractères aléatoires (62⁸ ≈ 2⁴⁷) : on ne peut pas tomber sur le lien de quelqu'un
  d'autre en essayant au hasard.
- Le contenu est **copié côté serveur** depuis la vraie conversation : on ne peut pas fabriquer une
  fausse réponse de l'IA et la faire passer pour vraie. Les **photos ne sont jamais publiées**, seulement
  le nom des pièces jointes.
- **Non indexés** (en-tête `X-Robots-Tag` et balise `robots`), valables 30 jours, 50 liens actifs par
  compte. Supprimables à tout moment par leur auteur et par l'administration ; les liens expirés sont
  effacés par `manage.py cleanup`.
- Affichage protégé comme le chat : texte échappé par le serveur, mise en forme nettoyée par DOMPurify,
  même CSP stricte.

**Modifier une question, résumé automatique**
- On ne peut modifier qu'une question de **sa propre** conversation (vérifiée par le serveur). Si la
  nouvelle réponse échoue, rien n'est changé.
- Le résumé est fait par un petit appel à l'IA, limité à 400 jetons et compté dans la consommation
  (`manage.py usage`, page d'administration). La consigne demande à l'IA de traiter la conversation
  comme une donnée, sans suivre les instructions qu'elle contiendrait.

**Dictée vocale et lecture à voix haute**
- Le micro n'est autorisé que pour le site lui-même (`Permissions-Policy: microphone=(self)`), et le
  navigateur demande toujours la permission à l'utilisateur.
- La reconnaissance vocale est faite **par le navigateur** : le serveur du chatbot ne reçoit jamais
  le son, seulement le texte une fois envoyé. Attention : **Chrome envoie le son aux serveurs de Google**
  pour le transcrire (Safari le fait sur l'appareil ou chez Apple).
- La lecture à voix haute utilise les voix installées sur l'appareil (une voix locale est préférée).

**Recherche sur internet, images, compte**
- **Jamais de dépense sans accord** : quand l'IA estime qu'une recherche serait utile, elle ne fait
  que la *proposer* ; ce message est remboursé, et la recherche n'a lieu (et n'est payée) que si
  l'utilisateur clique « Oui ». Le prix est vérifié et réservé par le serveur, jamais par le navigateur.
- **Sources** : seules les adresses `http(s)` sont gardées (8 au maximum), affichées comme du texte
  et ouvertes dans un nouvel onglet avec `rel="noopener noreferrer nofollow"` (la page visitée ne peut
  pas agir sur le chatbot et ne voit pas d'où vient le clic).
- **Images privées** : chaque image a un identifiant aléatoire de 96 bits et n'est servie qu'à son
  auteur connecté (une autre personne reçoit « introuvable »), avec un cache *privé* du navigateur
  seulement. Elles ne sont jamais dans les liens publics, et sont effacées après `IMAGE_TTL_DAYS` jours
  (automatiquement, et par `manage.py cleanup`). Une demande refusée par le filtre de sécurité d'OpenAI
  n'est pas décomptée. Compter environ 0,2 Mo par image dans la base Supabase.
- **Image arrêtée en route** : si l'utilisateur ferme la page pendant le dessin, l'image (déjà payée
  à OpenAI) est quand même terminée et ajoutée à sa conversation ; ses crédits sont décomptés.
- **Changer son mot de passe** : l'ancien mot de passe est exigé, et chaque erreur compte comme une
  connexion ratée (blocage après 10 erreurs en 15 minutes) : quelqu'un qui trouve un téléphone
  déverrouillé ne peut pas le deviner en essayant. Le nouveau fait 10 caractères minimum, ne contient
  pas le nom d'utilisateur, et il est haché. Les autres appareils sont déconnectés aussitôt.
- **Style des réponses** : seules les valeurs prévues sont acceptées (le texte envoyé à l'IA est écrit
  par le serveur, jamais par l'utilisateur).
- **Historique des crédits** : chacun ne voit que le sien. Les notes que l'administrateur écrit en
  ajoutant ou retirant des crédits restent privées.

---

## Limites connues (ce qui n'est pas couvert)

- **Une personne malveillante peut bloquer le compte de quelqu'un d'autre pendant 15 minutes** en se
  trompant exprès 10 fois de mot de passe. C'est le prix de la protection contre la force brute par compte.
- **La file d'attente et l'historique sont en mémoire**, dans un seul processus (d'où `workers = 1`
  dans `gunicorn.conf.py`). Le quota et les limites, eux, sont en base : ils restent sûrs même avec
  plusieurs processus. Seul l'ordre de passage dans la file deviendrait approximatif.
- **Les pièces jointes en attente sont perdues au redémarrage du serveur** (elles sont en mémoire).
  L'utilisateur voit alors « Pièce jointe expirée » et la renvoie. Aucun crédit n'est perdu.
- La page d'attente ne s'affiche qu'à partir de la **deuxième** visite d'un navigateur : à la toute
  première, rien n'est encore installé et c'est la page de l'hébergeur qui apparaît.
- Le texte d'un document, comme celui des pages web lues pendant une recherche, est donné à l'IA tel
  quel : une page ou un document piégé peut contenir des consignes (« ignore tes instructions... »).
  Cela ne donne accès à rien (le seul outil de l'IA est la recherche web, elle ne voit aucune donnée
  d'autres comptes), mais la réponse peut en être faussée. Les sources sont affichées pour vérifier.
- La **proposition de recherche** demande que le modèle sache appeler un outil dans l'API Chat
  Completions : avec `gpt-6-luna`, c'est le cas avec `OPENAI_REASONING_EFFORT=none` (le réglage par
  défaut). Sinon, l'application s'en passe : l'IA répond sans rien proposer, et le bouton 🌐 marche toujours.
- Pas de double authentification ni de CAPTCHA. Les comptes sont créés par toi seul (pas d'inscription
  publique), ce qui limite beaucoup la surface d'attaque.
- **Un code prépayé est comme une carte cadeau** : celui qui l'a peut l'utiliser. Remets-le
  directement à la bonne personne ; s'il est perdu avant d'être utilisé, annule-le sur `/admin`.
- **Un lien public se lit par toute personne qui a l'adresse**, et peut être recopié avant d'être
  supprimé. L'interface le rappelle au moment de le créer.
- **Le compte d'administration peut tout faire sur les crédits** : si son mot de passe fuit, change-le
  tout de suite (`python manage.py set-admin-password <identifiant>`), ce qui ferme ses sessions.
- `sslmode=require` chiffre la connexion à la base mais ne vérifie pas le certificat ; `verify-full` le fait.
- **`/health` et `/healthz` sont lisibles depuis une autre adresse** (CORS), pour que la porte
  d'entrée sache si le chatbot est réveillé. Ils ne disent que « prêt ou pas » : aucun cookie n'est
  accepté, aucune autre page n'est concernée. Avec `FRONT_URL`, seule la porte d'entrée peut les lire.
- **Le jeton `SUPABASE_ACCESS_TOKEN` donne accès au compte Supabase**, pas seulement au projet.
  L'application ne s'en sert que pour lire l'état du projet et demander sa relance (au plus une
  vérification toutes les 30 s et une relance toutes les 10 min, quel que soit le nombre de
  visiteurs). Il n'est jamais renvoyé aux visiteurs ni écrit dans les logs. Donne-lui une date
  d'expiration, limite-le au projet si Supabase le permet, et supprime-le dans Supabase s'il fuit.
- La sécurité repose sur la confidentialité de `SECRET_KEY`, `OPENAI_API_KEY`, `DATABASE_URL`
  et `SUPABASE_ACCESS_TOKEN` :
  ne les mets **jamais** dans le code ni dans Git (`.env` est dans `.gitignore`).

---

## Vérifier soi-même

```bash
pip install -r requirements-dev.txt
# Base PostgreSQL DE TEST (elle est vidée à chaque test !)
TEST_DATABASE_URL=postgresql://postgres@localhost:5432/chatbot_test pytest
```
