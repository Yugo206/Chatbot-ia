"""Faux modèle d'IA : imite le client OpenAI sans rien appeler ni rien payer.

Utilisé :
- par les tests automatiques ;
- en mode démo (AI_PROVIDER=fake) pour essayer l'interface sans clé OpenAI.

En mode démo, des mots-clés dans le message permettent de simuler des situations :
  #code             réponse avec des exemples de code
  #lent             réponse lente (pour tester le bouton Stop et la file d'attente)
  #long             réponse coupée car trop longue
  #erreur-credit    plus de crédit OpenAI
  #erreur-cle       clé OpenAI refusée
  #erreur-surcharge OpenAI surchargé
  #erreur-panne     panne d'OpenAI
  #erreur-delai     OpenAI ne répond pas à temps
  #erreur-coupure   coupure au milieu de la réponse
"""
import threading
import time
import types

import httpx
import openai

_URL = "https://api.openai.com/v1/chat/completions"


def _status_error(cls, status, message, *, code=None, param=None, type_=None):
    body = {"message": message, "code": code, "param": param, "type": type_}
    response = httpx.Response(status, request=httpx.Request("POST", _URL), json={"error": body})
    return cls(message, response=response, body=body)


def make_error(kind):
    """Fabrique une vraie exception OpenAI, comme celles renvoyées par l'API."""
    request = httpx.Request("POST", _URL)
    return {
        "credit": lambda: _status_error(openai.RateLimitError, 429, "You exceeded your current quota.", code="insufficient_quota"),
        "cle": lambda: _status_error(openai.AuthenticationError, 401, "Incorrect API key provided.", code="invalid_api_key"),
        "surcharge": lambda: _status_error(openai.RateLimitError, 429, "Rate limit reached.", code="rate_limit_exceeded"),
        "panne": lambda: _status_error(openai.InternalServerError, 500, "The server had an error."),
        "delai": lambda: openai.APITimeoutError(request=request),
        "coupure": lambda: openai.APIConnectionError(message="Connection reset.", request=request),
        "modele": lambda: _status_error(openai.NotFoundError, 404, "The model does not exist.", code="model_not_found"),
        "contexte": lambda: _status_error(openai.BadRequestError, 400, "Too long.", code="context_length_exceeded"),
    }[kind]()


DEMO_ANSWER = (
    "**Mode démo** : je suis une IA simulée, aucune vraie IA n'est appelée.\n\n"
    "Tu m'as écrit : « {question} »\n\n"
    "Pour tester l'interface, ajoute un de ces mots-clés à ton message : "
    "`#code`, `#lent`, `#long`, `#erreur-credit`, `#erreur-cle`, `#erreur-surcharge`, "
    "`#erreur-panne`, `#erreur-delai`, `#erreur-coupure`."
)

def _received(images, documents):
    parts = []
    if images:
        parts.append(f"{images} photo{'s' if images > 1 else ''}")
    if documents:
        parts.append(f"{documents} fichier{'s' if documents > 1 else ''}")
    return f"📎 J'ai bien reçu {' et '.join(parts)}. (En mode démo, je ne les analyse pas vraiment.)\n\n"


CODE_ANSWER = (
    "Voici des exemples :\n\n"
    "```python\ndef est_majeur(age):\n    return age >= 18 and age < 130\n```\n\n"
    "```javascript\nif (a && b) {\n  console.log('<ok>');\n}\n```\n\n"
    "```html\n<!DOCTYPE html>\n<html>\n  <body><p>Bonjour</p></body>\n</html>\n```\n\n"
    "| Langage | Usage |\n|---|---|\n| Python | scripts |\n| JavaScript | web |\n\n"
    "[Documentation Python](https://docs.python.org/fr/3/)"
)


class FakeStream:
    def __init__(self, owner, words, finish_reason, fail_after, error_kind, delay, include_usage):
        self.owner = owner
        self.words = words
        self.finish_reason = finish_reason
        self.fail_after = fail_after
        self.error_kind = error_kind
        self.delay = delay
        self.include_usage = include_usage
        self.closed = False

    def __iter__(self):
        for i, word in enumerate(self.words):
            if self.closed:
                return
            if self.fail_after is not None and i >= self.fail_after:
                raise make_error(self.error_kind or "coupure")
            time.sleep(self.delay)
            yield _chunk(word)
        yield _chunk(None, finish_reason=self.finish_reason)
        if self.include_usage:
            yield types.SimpleNamespace(choices=[], usage=types.SimpleNamespace(prompt_tokens=42, completion_tokens=len(self.words)))

    def close(self):
        self.closed = True


def _chunk(content, finish_reason=None):
    delta = types.SimpleNamespace(content=content)
    return types.SimpleNamespace(choices=[types.SimpleNamespace(delta=delta, finish_reason=finish_reason)], usage=None)


def _split(text, size=6):
    return [text[i:i + size] for i in range(0, len(text), size)] or [""]


class FakeOpenAI:
    """Même interface que `openai.OpenAI().chat.completions.create(...)`.

    Réglages pour les tests : words, delay, fail_on_create (nom d'erreur), fail_after
    (nombre de morceaux avant une coupure), reject_params (paramètres refusés),
    forbid_stream (streaming interdit), finish_reason, fail_summary (erreur pendant
    un résumé de conversation).
    """

    def __init__(self):
        self.words = None
        self.delay = 0.02
        self.fail_on_create = None
        self.fail_after = None
        self.error_kind = None
        self.reject_params = set()
        self.forbid_stream = False
        self.finish_reason = "stop"
        self.fail_summary = None
        self.calls = []
        self.streams = []
        self._lock = threading.Lock()
        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self.create))

    def create(self, *, model, messages, **params):
        with self._lock:
            self.calls.append({"model": model, "messages": messages, **params})
        for name in self.reject_params:
            if name in params:
                raise _status_error(openai.BadRequestError, 400, f"Unsupported parameter: '{name}'.",
                                    code="unsupported_parameter", param=name)
        if params.get("stream") and self.forbid_stream:
            raise _status_error(openai.BadRequestError, 400, "Your organization must be verified to stream this model.",
                                code="unsupported_value", param="stream")

        if messages and messages[0]["role"] == "system" and messages[0]["content"].startswith(SUMMARY_MARKER):
            return self._summary(messages, params)

        question = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        images = 0
        if isinstance(question, list):  # message avec photos : [{"type": "text"}, {"type": "image_url"}...]
            images = sum(1 for part in question if part.get("type") == "image_url")
            question = " ".join(part.get("text", "") for part in question if part.get("type") == "text")
        documents = question.count("--- Fichier joint « ")
        lowered = question.lower()
        words, delay = self.words, self.delay
        fail_on_create, fail_after, error_kind = self.fail_on_create, self.fail_after, self.error_kind
        finish_reason = self.finish_reason

        if words is None:  # comportement « démo » piloté par mots-clés
            for kind in ("credit", "cle", "surcharge", "panne", "delai", "modele", "contexte"):
                if f"#erreur-{kind}" in lowered:
                    fail_on_create = kind
            if "#erreur-coupure" in lowered:
                fail_after, error_kind = 12, "coupure"
            if "#lent" in lowered:
                delay = 0.15
            text = CODE_ANSWER if "#code" in lowered else DEMO_ANSWER.format(question=question.split("\n\n--- Fichier joint")[0][:200])
            if images or documents:
                text = _received(images, documents) + text
            if "#long" in lowered:
                text = "Voici une très longue réponse... " * 8
                finish_reason = "length"
            words = _split(text)

        if fail_on_create:
            raise make_error(fail_on_create)

        if not params.get("stream"):
            text = "".join(words)
            message = types.SimpleNamespace(content=text)
            return types.SimpleNamespace(
                choices=[types.SimpleNamespace(message=message, finish_reason=finish_reason)],
                usage=types.SimpleNamespace(prompt_tokens=42, completion_tokens=len(words)),
            )

        include_usage = bool((params.get("stream_options") or {}).get("include_usage"))
        stream = FakeStream(self, words, finish_reason, fail_after, error_kind, delay, include_usage)
        self.streams.append(stream)
        return stream

    def _summary(self, messages, params):
        """Demande de résumé : réponse courte et reconnaissable (jamais en streaming)."""
        if self.fail_summary:
            raise make_error(self.fail_summary)
        text = messages[-1]["content"] if messages else ""
        count = text.count("\nUtilisateur :") + text.startswith("Utilisateur :")
        summary = f"Résumé (démo) : {count} question(s) déjà posée(s) plus tôt dans la conversation."
        message = types.SimpleNamespace(content=summary)
        return types.SimpleNamespace(
            choices=[types.SimpleNamespace(message=message, finish_reason="stop")],
            usage=types.SimpleNamespace(prompt_tokens=30, completion_tokens=12),
        )


# Début de la consigne système des demandes de résumé (voir server.py)
SUMMARY_MARKER = "Tu résumes des conversations"
