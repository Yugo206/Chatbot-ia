"""Packs de crédits affichés aux utilisateurs (et proposés à l'administrateur pour générer des codes).

Réglage optionnel CREDIT_PACKS, un pack par élément séparé par « ; » :

    CREDIT_PACKS="🌱 Découverte|100|1 ; ⭐ Classique|550|5|Le plus choisi ; 🚀 Grand|1200|10"

Chaque pack : « [emoji] nom | crédits | prix en euros [| badge] ». Le bonus (+10 %, +20 %...)
est calculé automatiquement par rapport au pack le moins avantageux.
"""
import re
import unicodedata

DEFAULT_PACKS = "🌱 Découverte|100|1 ; ⭐ Classique|550|5|Le plus choisi ; 🚀 Grand|1200|10"


class PackError(ValueError):
    pass


def _slug(name):
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-") or "pack"


def _split_emoji(label):
    """« ⭐ Classique » -> ("⭐", "Classique"). Le premier mot est un emoji s'il ne contient aucune lettre ni chiffre."""
    first, _, rest = label.partition(" ")
    if rest and not any(ch.isalnum() for ch in first):
        return first, rest.strip()
    return "", label.strip()


def parse_packs(raw):
    packs = []
    for chunk in (raw or "").split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        fields = [f.strip() for f in chunk.split("|")]
        if len(fields) not in (3, 4) or not fields[0]:
            raise PackError(f"Pack mal écrit : {chunk!r}. Format attendu : « emoji nom | crédits | prix [| badge] ».")
        emoji, name = _split_emoji(fields[0])
        try:
            credits = int(fields[1])
            price_cents = round(float(fields[2].replace(",", ".").replace("€", "").strip()) * 100)
        except ValueError as exc:
            raise PackError(f"Pack {name!r} : crédits et prix doivent être des nombres.") from exc
        if not 1 <= credits <= 1_000_000 or not 0 < price_cents <= 1_000_000:
            raise PackError(f"Pack {name!r} : nombre de crédits ou prix hors limites.")
        packs.append({"id": _slug(name), "emoji": emoji, "name": name[:40], "credits": credits,
                      "price_cents": price_cents, "badge": (fields[3][:40] if len(fields) == 4 else "") or None})
    if not packs:
        raise PackError("CREDIT_PACKS ne contient aucun pack.")
    ids = [p["id"] for p in packs]
    if len(set(ids)) != len(ids):
        raise PackError("CREDIT_PACKS : deux packs ont le même nom.")
    base = min(p["credits"] / p["price_cents"] for p in packs)
    for p in packs:
        p["bonus"] = max(0, round((p["credits"] / p["price_cents"] / base - 1) * 100))
    return packs


def format_price(cents):
    euros, rest = divmod(int(cents), 100)
    return f"{euros} €" if rest == 0 else f"{euros},{rest:02d} €"
