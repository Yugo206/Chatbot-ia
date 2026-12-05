"""Protections en mémoire (par processus) : anti-flood, file d'attente, historique.

Ces structures servent à la fluidité et à absorber les rafales de requêtes
avant qu'elles ne touchent la base. La sécurité "qui compte" (quota, plafond
global, tentatives de connexion) est vérifiée dans PostgreSQL (voir db.py).
"""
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
    """Historique récent de chaque utilisateur, borné en taille et en durée."""

    def __init__(self, max_messages, max_users=1000, ttl=2 * 3600):
        self.max_messages = max_messages
        self.max_users = max_users
        self.ttl = ttl
        self._data = OrderedDict()
        self._lock = threading.Lock()

    def get(self, username):
        now = time.monotonic()
        with self._lock:
            item = self._data.get(username)
            if item is None:
                return []
            stamp, messages = item
            if now - stamp > self.ttl:
                del self._data[username]
                return []
            return list(messages)  # copie : personne ne modifie l'historique stocké par erreur

    def append(self, username, user_message, assistant_message, attachments=None):
        """attachments : liste de {"name", "kind"} (les fichiers eux-mêmes ne sont jamais gardés)."""
        user_entry = {"role": "user", "content": user_message}
        if attachments:
            user_entry["attachments"] = [{"name": a["name"], "kind": a["kind"]} for a in attachments]
        with self._lock:
            _, messages = self._data.pop(username, (0, []))
            messages = messages + [user_entry, {"role": "assistant", "content": assistant_message}]
            self._data[username] = (time.monotonic(), messages[-self.max_messages:])
            while len(self._data) > self.max_users:
                self._data.popitem(last=False)

    def forget(self, username):
        with self._lock:
            self._data.pop(username, None)
