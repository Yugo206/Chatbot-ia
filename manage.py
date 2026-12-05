"""Outil d'administration en ligne de commande.

Exemples :
  python manage.py init-db
  python manage.py hash-passwords          # migre TOUS les mots de passe en clair
  python manage.py create-user alice --credits 50
  python manage.py set-password alice
  python manage.py set-credits alice 100     # 1 message = 1 crédit, chaque pièce jointe en ajoute
  python manage.py add-credits alice 20      # en ajoute 20 à ce qu'il reste
  python manage.py list-users
  python manage.py usage                   # consommation récente et coût estimé
  python manage.py cleanup                 # supprime les vieux journaux
"""
import argparse
import getpass
import os
import sys

from dotenv import load_dotenv

load_dotenv()

import db  # noqa: E402  (après load_dotenv pour lire DATABASE_URL)

MIN_PASSWORD_CHARS = 12


def ask_password(env_name=None):
    if env_name:
        value = os.environ.get(env_name, "")
        if len(value) < MIN_PASSWORD_CHARS:
            sys.exit(f"La variable {env_name} doit contenir un mot de passe d'au moins {MIN_PASSWORD_CHARS} caractères.")
        return value, False
    if not sys.stdin.isatty():
        return db.generate_password(), True
    first = getpass.getpass(f"Mot de passe ({MIN_PASSWORD_CHARS} caractères min., vide = généré automatiquement) : ")
    if not first:
        return db.generate_password(), True
    if len(first) < MIN_PASSWORD_CHARS:
        sys.exit(f"Mot de passe trop court ({len(first)} < {MIN_PASSWORD_CHARS}).")
    if getpass.getpass("Confirme le mot de passe : ") != first:
        sys.exit("Les deux mots de passe ne correspondent pas.")
    return first, False


def cmd_init_db(_args):
    db.ping()
    print("Tables prêtes.")


def cmd_hash_passwords(_args):
    with db.transaction() as cur:
        cur.execute("SELECT username, mdp FROM users FOR UPDATE")
        rows = cur.fetchall()
        migrated = 0
        for username, stored in rows:
            if stored is None or db.is_hashed(stored):
                continue
            cur.execute("UPDATE users SET mdp = %s WHERE username = %s", (db.hash_password(stored), username))
            migrated += 1
    print(f"{migrated} mot(s) de passe migré(s) vers un hachage, {len(rows) - migrated} déjà sécurisé(s).")


def cmd_create_user(args):
    password, generated = ask_password(args.password_env)
    with db.transaction() as cur:
        # (pas de ON CONFLICT : les anciennes tables users n'ont pas forcément de clé unique)
        cur.execute("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE")
        cur.execute("SELECT 1 FROM users WHERE username = %s", (args.username,))
        if cur.fetchone():
            sys.exit(f"L'utilisateur {args.username!r} existe déjà.")
        cur.execute(
            "INSERT INTO users (username, mdp, message_restant) VALUES (%s, %s, %s)",
            (args.username, db.hash_password(password), args.messages),
        )
    print(f"Utilisateur {args.username!r} créé avec {args.messages} crédits.")
    if generated:
        print(f"Mot de passe généré (à transmettre de façon sûre, il ne sera plus affiché) : {password}")


def cmd_set_password(args):
    password, generated = ask_password(args.password_env)
    with db.transaction() as cur:
        cur.execute("UPDATE users SET mdp = %s WHERE username = %s", (db.hash_password(password), args.username))
        if cur.rowcount == 0:
            sys.exit(f"Utilisateur {args.username!r} introuvable.")
    print("Mot de passe changé. Toutes les sessions ouvertes de ce compte sont déconnectées.")
    if generated:
        print(f"Nouveau mot de passe : {password}")


def cmd_set_credits(args):
    if args.credits < 0:
        sys.exit("Le nombre de crédits ne peut pas être négatif.")
    with db.transaction() as cur:
        cur.execute("UPDATE users SET message_restant = %s WHERE username = %s", (args.credits, args.username))
        if cur.rowcount == 0:
            sys.exit(f"Utilisateur {args.username!r} introuvable.")
    print(f"{args.username!r} a maintenant {args.credits} crédits.")


def cmd_add_credits(args):
    with db.transaction() as cur:
        cur.execute(
            "UPDATE users SET message_restant = GREATEST(message_restant + %s, 0) WHERE username = %s RETURNING message_restant",
            (args.credits, args.username),
        )
        row = cur.fetchone()
        if row is None:
            sys.exit(f"Utilisateur {args.username!r} introuvable.")
    print(f"{args.username!r} a maintenant {row[0]} crédits.")


def cmd_delete_user(args):
    with db.transaction() as cur:
        cur.execute("DELETE FROM users WHERE username = %s", (args.username,))
        if cur.rowcount == 0:
            sys.exit(f"Utilisateur {args.username!r} introuvable.")
    print(f"Utilisateur {args.username!r} supprimé.")


def cmd_list_users(_args):
    with db.transaction() as cur:
        cur.execute("SELECT username, message_restant, mdp FROM users ORDER BY username")
        rows = cur.fetchall()
    for username, remaining, stored in rows:
        state = "haché" if db.is_hashed(stored) else "EN CLAIR (lance hash-passwords)"
        print(f"{username:<30} {remaining:>6} crédits   mot de passe {state}")
    if not rows:
        print("Aucun utilisateur.")


def cmd_usage(_args):
    with db.transaction() as cur:
        cur.execute("SELECT day, count FROM daily_usage WHERE day > current_date - 7 ORDER BY day")
        days = cur.fetchall()
        cur.execute(
            """SELECT username, count(*), coalesce(sum(credits), 0) FROM usage_log
               WHERE created_at > now() - interval '24 hours' AND status <> %s
               GROUP BY username ORDER BY 3 DESC LIMIT 20""",
            (db.STATUS_REFUNDED,),
        )
        top = cur.fetchall()
        cur.execute("SELECT count(*) FROM login_failures WHERE created_at > now() - interval '24 hours'")
        failures = cur.fetchone()[0]
        cur.execute(
            """SELECT day, coalesce(sum(input_tokens), 0), coalesce(sum(output_tokens), 0)
               FROM usage_log WHERE day > current_date - 30 GROUP BY day ORDER BY day"""
        )
        tokens = cur.fetchall()
    price_in = float(os.environ.get("AI_PRICE_INPUT_PER_M", "0.10"))
    price_out = float(os.environ.get("AI_PRICE_OUTPUT_PER_M", "0.50"))
    print("Crédits consommés par jour (7 derniers jours) :")
    for day, count in days:
        print(f"  {day}  {count}")
    total_in = sum(t[1] for t in tokens)
    total_out = sum(t[2] for t in tokens)
    cost = total_in / 1e6 * price_in + total_out / 1e6 * price_out
    print(f"Tokens sur 30 jours : {total_in} en entrée, {total_out} en sortie "
          f"-> coût estimé {cost:.4f} $ (tarifs {price_in} $ / {price_out} $ par million, à vérifier chez OpenAI)")
    print("Plus gros consommateurs (24 h) :")
    for username, count, credits in top:
        print(f"  {username:<30} {count} messages, {credits} crédits")
    print(f"Connexions ratées (24 h) : {failures}")


def cmd_cleanup(args):
    with db.transaction() as cur:
        cur.execute("DELETE FROM login_failures WHERE created_at < now() - interval '2 days'")
        failures = cur.rowcount
        cur.execute("DELETE FROM usage_log WHERE created_at < now() - make_interval(days => %s)", (args.days,))
        usage = cur.rowcount
        cur.execute("DELETE FROM daily_usage WHERE day < current_date - %s", (args.days,))
    print(f"Supprimé : {failures} échecs de connexion, {usage} lignes d'utilisation.")


def main():
    parser = argparse.ArgumentParser(description="Administration du chatbot")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="crée les tables manquantes").set_defaults(func=cmd_init_db)
    sub.add_parser("hash-passwords", help="hache tous les mots de passe encore en clair").set_defaults(func=cmd_hash_passwords)

    p = sub.add_parser("create-user", help="crée un compte")
    p.add_argument("username")
    p.add_argument("--credits", "--messages", dest="messages", type=int, default=20,
                   help="crédits de départ (1 message = 1 crédit)")
    p.add_argument("--password-env", metavar="VARIABLE", help="lit le mot de passe dans cette variable d'environnement")
    p.set_defaults(func=cmd_create_user)

    p = sub.add_parser("set-password", help="change un mot de passe (déconnecte les sessions)")
    p.add_argument("username")
    p.add_argument("--password-env", metavar="VARIABLE", help="lit le mot de passe dans cette variable d'environnement")
    p.set_defaults(func=cmd_set_password)

    p = sub.add_parser("set-credits", aliases=["set-messages"], help="fixe le nombre de crédits restants")
    p.add_argument("username")
    p.add_argument("credits", type=int)
    p.set_defaults(func=cmd_set_credits)

    p = sub.add_parser("add-credits", help="ajoute (ou retire, si négatif) des crédits")
    p.add_argument("username")
    p.add_argument("credits", type=int)
    p.set_defaults(func=cmd_add_credits)

    p = sub.add_parser("delete-user", help="supprime un compte")
    p.add_argument("username")
    p.set_defaults(func=cmd_delete_user)

    sub.add_parser("list-users", help="liste les comptes").set_defaults(func=cmd_list_users)
    sub.add_parser("usage", help="consommation récente").set_defaults(func=cmd_usage)

    p = sub.add_parser("cleanup", help="supprime les vieux journaux")
    p.add_argument("--days", type=int, default=90)
    p.set_defaults(func=cmd_cleanup)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
