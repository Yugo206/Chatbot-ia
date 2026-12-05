"""Protections en mémoire (par processus) : anti-flood, file d'attente, historique.

Ces structures servent à la fluidité et à absorber les rafales de requêtes
avant qu'elles ne touchent la base. La sécurité "qui compte" (quota, plafond
global, tentatives de connexion) est vérifiée dans PostgreSQL (voir db.py).
"""
import itertools
import secrets
import threading
import time
from collections import OrderedDict, deque


class FixedWindowLimiter:
    """Au plus `limit` actions par clé (ex. une IP) sur une fenêtre de `window` secondes."""

    def __init__(self, limit, window, max_keys=50_000):
        self.limit = limit
        self.window = window
        self.max_keys = max_keys
        self._data = {}
        self._lock = threading.Lock()

    def hit(self, key):
        now = time.monotonic()
        with self._lock:
            start, count = self._data.get(key, (now, 0))
            if now - start >= self.window:
                start, count = now, 0
            if count >= self.limit:
                return False
            if key not in self._data and len(self._data) >= self.max_keys:
                self._purge(now)
            self._data[key] = (start, count + 1)
            return True

    def _purge(self, now):
        expired = [k for k, (start, _) in self._data.items() if now - start >= self.window]
        for k in expired:
            del self._data[k]
        if len(self._data) >= self.max_keys:  # attaque massive : on repart de zéro plutôt que d'exploser la RAM
            self._data.clear()

    def reset(self):
        with self._lock:
            self._data.clear()


class QueueFull(Exception):
    pass


class FairQueue:
    """File d'attente équitable (premier arrivé, premier servi).

    Chaque requête a son propre ticket (et plus le nom d'utilisateur), et le
    ticket est TOUJOURS retiré grâce à `leave()` / `release()` appelés dans un
    `finally` : un client qui ferme l'onglet ne peut plus bloquer la file.
    """

    def __init__(self, slots, max_waiting):
        self.slots = slots
        self.max_waiting = max_waiting
        self._cond = threading.Condition()
        self._waiting = deque()
        self._active = set()

    def join(self):
        ticket = object()
        with self._cond:
            if len(self._waiting) >= self.max_waiting:
                raise QueueFull()
            self._waiting.append(ticket)
        return ticket

    def is_full(self):
        with self._cond:
            return len(self._waiting) >= self.max_waiting

    def try_acquire(self, ticket):
        """Renvoie (True, 0) si c'est notre tour, sinon (False, nb de personnes devant)."""
        with self._cond:
            if ticket in self._active:
                return True, 0
            index = self._waiting.index(ticket)
            free = self.slots - len(self._active)
            if index < free:
                self._waiting.remove(ticket)
                self._active.add(ticket)
                return True, 0
            return False, len(self._active) + index

    def wait(self, timeout):
        with self._cond:
            self._cond.wait(timeout)

    def done(self, ticket):
        """Libère le ticket, qu'il soit en attente ou actif. Sans effet s'il est déjà libéré."""
        with self._cond:
            self._active.discard(ticket)
            try:
                self._waiting.remove(ticket)
            except ValueError:
                pass
            self._cond.notify_all()

    def snapshot(self):
        with self._cond:
            return len(self._active), len(self._waiting)


class ConversationStore:
    """Historique récent de chaque utilisateur, borné en taille et en durée.

    Chaque message a un identifiant aléatoire (pour le modifier, le partager...)
    et un numéro d'ordre interne. Un résumé peut couvrir le début de la
    conversation : il remplace, pour l'IA, les messages trop anciens.
    """

    def __init__(self, max_messages, max_users=1000, ttl=2 * 3600):
        self.max_messages = max_messages
        self.max_users = max_users
        self.ttl = ttl
        self._data = OrderedDict()
        self._lock = threading.Lock()

    # ------------------------------------------------------------ lecture

    def _live(self, username, now):
        item = self._data.get(username)
        if item is None:
            return None
        if now - item["stamp"] > self.ttl:
            del self._data[username]
            return None
        return item

    @staticmethod
    def _public(message):
        entry = {"id": message["id"], "role": message["role"], "content": message["content"]}
        if message.get("attachments"):
            entry["attachments"] = [dict(a) for a in message["attachments"]]
        for key in ("kind", "image"):
            if message.get(key):
                entry[key] = message[key]
        if message.get("sources"):
            entry["sources"] = [dict(s) for s in message["sources"]]
        return entry

    def get(self, username):
        """Messages visibles (copies) : id, role, content[, attachments, kind, image, sources]."""
        with self._lock:
            item = self._live(username, time.monotonic())
            return [self._public(m) for m in item["messages"]] if item else []

    def snapshot(self, username):
        """État complet (copies), y compris les numéros d'ordre internes et le résumé."""
        with self._lock:
            item = self._live(username, time.monotonic())
            if item is None:
                return {"messages": [], "summary": None, "summary_upto": None, "epoch": None}
            return {"messages": [dict(m) for m in item["messages"]], "summary": item["summary"],
                    "summary_upto": item["summary_upto"], "epoch": item["epoch"]}

    def public(self, username):
        """Pour réafficher la conversation : messages + où s'arrête le résumé (id du dernier message résumé)."""
        snap = self.snapshot(username)
        summary = None
        if snap["summary"]:
            upto = snap["summary_upto"]
            last = next((m["id"] for m in snap["messages"] if m["seq"] == upto), None)
            summary = {"upto": last, "text": snap["summary"]}
        return {"messages": [self._public(m) for m in snap["messages"]], "summary": summary}

    def find(self, username, message_id):
        with self._lock:
            item = self._live(username, time.monotonic())
            if item:
                for m in item["messages"]:
                    if m["id"] == message_id:
                        return dict(m)
        return None

    def pick(self, username, ids):
        """Messages demandés, dans l'ordre de la conversation (les identifiants inconnus sont ignorés)."""
        wanted = set(ids)
        with self._lock:
            item = self._live(username, time.monotonic())
            return [self._public(m) for m in item["messages"] if m["id"] in wanted] if item else []

    # ------------------------------------------------------------ écriture

    def append(self, username, user_message, assistant_message, attachments=None, replace_from=None,
               user_extra=None, bot_extra=None):
        """Ajoute une question et sa réponse. Renvoie leurs identifiants (question, réponse).

        attachments : liste de {"name", "kind"} (les fichiers eux-mêmes ne sont jamais gardés).
        replace_from : identifiant d'une question modifiée ; elle et tout ce qui suit sont remplacés.
        user_extra / bot_extra : champs en plus, par exemple {"kind": "image"} et {"image": id} pour une image
        créée, ou {"sources": [...]} pour une réponse tirée d'internet.
        """
        user_entry = {"id": secrets.token_hex(6), "seq": next(_sequence), "role": "user", "content": user_message}
        if attachments:
            user_entry["attachments"] = [{"name": a["name"], "kind": a["kind"]} for a in attachments]
        user_entry.update(user_extra or {})
        bot_entry = {"id": secrets.token_hex(6), "seq": next(_sequence), "role": "assistant", "content": assistant_message}
        bot_entry.update(bot_extra or {})
        with self._lock:
            item = self._live(username, time.monotonic())
            if item is None:
                item = {"messages": [], "summary": None, "summary_upto": None, "epoch": next(_sequence)}
            else:
                del self._data[username]
            messages = item["messages"]
            if replace_from is not None:
                cut = next((i for i, m in enumerate(messages) if m["id"] == replace_from), None)
                if cut is not None:
                    first_removed = messages[cut]["seq"]
                    messages = messages[:cut]
                    item["epoch"] = next(_sequence)   # un résumé en cours de calcul ne s'appliquera pas
                    if item["summary_upto"] is not None and item["summary_upto"] >= first_removed:
                        item["summary"] = item["summary_upto"] = None   # il résumait des messages remplacés
            item["messages"] = (messages + [user_entry, bot_entry])[-self.max_messages:]
            item["stamp"] = time.monotonic()
            self._data[username] = item
            while len(self._data) > self.max_users:
                self._data.popitem(last=False)
        return user_entry["id"], bot_entry["id"]

    def set_summary(self, username, text, upto_seq, epoch):
        """Enregistre un résumé couvrant les messages jusqu'à `upto_seq`, si la conversation n'a pas changé entre-temps."""
        with self._lock:
            item = self._live(username, time.monotonic())
            if item is None or item["epoch"] != epoch:
                return False
            if item["summary_upto"] is not None and item["summary_upto"] >= upto_seq:
                return False
            item["summary"] = text
            item["summary_upto"] = upto_seq
            return True

    def forget(self, username):
        with self._lock:
            self._data.pop(username, None)


_sequence = itertools.count(1)
