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
3. **Avoir du quota** : décompté *avant* l'appel à OpenAI, de façon atomique.
   Ni la coupure de connexion ni les requêtes simultanées ne le contournent.
4. **Respecter le débit** : 5 messages/min et 40/h par compte, une seule réponse à la fois.
5. **Plafond global** : au-delà de `GLOBAL_DAILY_MESSAGE_LIMIT` messages par jour, plus personne
   n'est servi jusqu'au lendemain.
6. **Budget OpenAI** (à régler de ton côté, point 3 ci-dessus) : la dernière barrière, hors de l'app.

**Ordre de grandeur du pire cas**, avec les réglages par défaut et `gpt-6-luna` (0,10 $ par million
de tokens en entrée, 0,50 $ en sortie, tarif de décembre 2026).

Un message au maximum :
- environ 7 000 tokens envoyés : la consigne, les 10 derniers messages de la conversation et la
  question ;
- 1 000 tokens générés.

Cela fait **environ 0,001 $ par message**. Avec 500 messages par jour, cela donne **0,60 $ par jour
au pire**, soit moins de 20 $ par mois même si un attaquant épuisait le plafond tous les jours.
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
| `DATABASE_SSLMODE` | `require` | `verify-full` si ton hébergeur de base le permet (vérifie aussi le certificat) |
| `GLOBAL_DAILY_MESSAGE_LIMIT` | 500 | Plafond total de messages par jour |
| `USER_MESSAGES_PER_MINUTE` / `_PER_HOUR` | 5 / 40 | Débit maximum par compte |
| `MAX_INPUT_CHARS` | 1000 | Longueur maximum d'une question |
| `MAX_OUTPUT_TOKENS` | 1000 | Longueur maximum d'une réponse |
| `MAX_CONCURRENT_STREAMS` | 1 | Réponses générées en même temps |
| `MAX_QUEUE_LENGTH` | 20 | Personnes en attente au maximum |
| `TRUST_PROXY_HOPS` | 0 | Mets 1 derrière le proxy de ton hébergeur (déjà fait dans `render.yaml`) |
| `SESSION_LIFETIME_HOURS` | 24 | Durée d'une session |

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

## Limites connues (ce qui n'est pas couvert)

- **Une personne malveillante peut bloquer le compte de quelqu'un d'autre pendant 15 minutes** en se
  trompant exprès 10 fois de mot de passe. C'est le prix de la protection contre la force brute par compte.
- **La file d'attente et l'historique sont en mémoire**, dans un seul processus (d'où `workers = 1`
  dans `gunicorn.conf.py`). Le quota et les limites, eux, sont en base : ils restent sûrs même avec
  plusieurs processus. Seul l'ordre de passage dans la file deviendrait approximatif.
- Pas de double authentification ni de CAPTCHA. Les comptes sont créés par toi seul (pas d'inscription
  publique), ce qui limite beaucoup la surface d'attaque.
- `sslmode=require` chiffre la connexion à la base mais ne vérifie pas le certificat ; `verify-full` le fait.
- La sécurité repose sur la confidentialité de `SECRET_KEY`, `OPENAI_API_KEY` et `DATABASE_URL` :
  ne les mets **jamais** dans le code ni dans Git (`.env` est dans `.gitignore`).

---

## Vérifier soi-même

```bash
pip install -r requirements-dev.txt
# Base PostgreSQL DE TEST (elle est vidée à chaque test !)
TEST_DATABASE_URL=postgresql://postgres@localhost:5432/chatbot_test pytest
```
