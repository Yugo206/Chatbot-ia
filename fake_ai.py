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
  #internet         l'IA demande la permission de chercher sur internet
  #erreur-image     image refusée par le filtre de sécurité (mode image)
Le mode « recherche internet » renvoie une réponse avec deux sources d'exemple ;
le mode « image » dessine une image avec la description écrite dessus.
"""
import base64
import io
import json
import textwrap
import threading
import time
import types
import unicodedata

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
    "`#code`, `#lent`, `#long`, `#internet`, `#erreur-credit`, `#erreur-cle`, `#erreur-surcharge`, "
    "`#erreur-panne`, `#erreur-delai`, `#erreur-coupure`."
)

SEARCH_ANSWER = (
    "🌐 **Recherche sur internet (démo)** : en vrai, l'IA lirait plusieurs pages web récentes "
    "pour te répondre.\n\nTa question : « {question} »\n\n"
    "Les sources consultées s'affichent juste en dessous."
)
DEMO_SOURCES = [
    {"url": "https://fr.wikipedia.org/wiki/Agent_conversationnel", "title": "Agent conversationnel — Wikipédia"},
    {"url": "https://www.service-public.fr/", "title": "Service-Public.fr"},
]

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


def _chunk(content, finish_reason=None, tool_calls=None):
    delta = types.SimpleNamespace(content=content, tool_calls=tool_calls)
    return types.SimpleNamespace(choices=[types.SimpleNamespace(delta=delta, finish_reason=finish_reason)], usage=None)


class FakeToolStream:
    """L'IA appelle l'outil « demander_recherche_internet » au lieu de répondre (arguments en 2 morceaux)."""

    def __init__(self, arguments, include_usage):
        self.arguments = json.dumps(arguments, ensure_ascii=False)
        self.include_usage = include_usage
        self.closed = False

    def __iter__(self):
        half = len(self.arguments) // 2
        fn = types.SimpleNamespace
        yield _chunk(None, tool_calls=[fn(index=0, id="call_demo", function=fn(name="demander_recherche_internet", arguments=""))])
        yield _chunk(None, tool_calls=[fn(index=0, id=None, function=fn(name=None, arguments=self.arguments[:half]))])
        yield _chunk(None, tool_calls=[fn(index=0, id=None, function=fn(name=None, arguments=self.arguments[half:]))])
        yield _chunk(None, finish_reason="tool_calls")
        if self.include_usage:
            yield types.SimpleNamespace(choices=[], usage=types.SimpleNamespace(prompt_tokens=60, completion_tokens=18))

    def close(self):
        self.closed = True


def _event(kind, **fields):
    return types.SimpleNamespace(type=kind, **fields)


class FakeSearchStream:
    """Imite le flux de l'API Responses avec l'outil web_search."""

    def __init__(self, words, sources, delay, fail_after, finish_reason):
        self.words = words
        self.sources = sources
        self.delay = delay
        self.fail_after = fail_after
        self.finish_reason = finish_reason
        self.closed = False

    def __iter__(self):
        yield _event("response.web_search_call.in_progress", item_id="ws_demo", output_index=0)
        yield _event("response.web_search_call.searching", item_id="ws_demo", output_index=0)
        yield _event("response.web_search_call.completed", item_id="ws_demo", output_index=0)
        for i, word in enumerate(self.words):
            if self.closed:
                return
            if self.fail_after is not None and i >= self.fail_after:
                raise make_error("coupure")
            time.sleep(self.delay)
            yield _event("response.output_text.delta", delta=word)
        annotations = [{"type": "url_citation", "url": s["url"], "title": s["title"], "start_index": 0, "end_index": 0}
                       for s in self.sources]
        for i, annotation in enumerate(annotations):
            yield _event("response.output_text.annotation.added", annotation=annotation, annotation_index=i)
        final = {
            "output": [{"type": "web_search_call", "status": "completed"},
                       {"type": "message", "content": [{"type": "output_text", "annotations": annotations}]}],
            "usage": {"input_tokens": 900, "output_tokens": len(self.words)},
            "incomplete_details": {"reason": "max_output_tokens"} if self.finish_reason == "length" else None,
        }
        yield _event("response.incomplete" if self.finish_reason == "length" else "response.completed", response=final)

    def close(self):
        self.closed = True


def _plain(text):
    """Texte sans accents (pour une police qui ne les a pas)."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def _demo_image(prompt, fmt="JPEG"):
    """Une vraie image JPEG (dégradé + description), comme celle que renverrait l'IA."""
    from PIL import Image, ImageDraw, ImageFont

    size = 512
    img = Image.new("RGB", (size, size))
    draw = ImageDraw.Draw(img)
    for y in range(size):
        t = y / size
        draw.line([(0, y), (size, y)], fill=(int(249 - 212 * t), int(115 - 16 * t), int(22 + 213 * t)))
    title, text = "Image (démo)", prompt
    try:   # police avec les accents si le système l'a (Linux), sinon celle de Pillow, sans accents
        title_font, body_font = ImageFont.truetype("DejaVuSans.ttf", 34), ImageFont.truetype("DejaVuSans.ttf", 22)
    except OSError:
        try:
            title_font, body_font = ImageFont.load_default(size=34), ImageFont.load_default(size=22)
        except TypeError:   # Pillow sans FreeType
            title_font = body_font = ImageFont.load_default()
        title, text = _plain(title), _plain(text)
    draw.text((32, 32), title, fill="white", font=title_font)
    lines = textwrap.wrap(text, width=36)[:12]
    draw.multiline_text((32, 100), "\n".join(lines), fill="white", font=body_font, spacing=8)
    buffer = io.BytesIO()
    img.save(buffer, fmt, **({"quality": 85} if fmt == "JPEG" else {}))
    return buffer.getvalue()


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
        self.tool_call = None          # force l'IA à demander une recherche : {"recherche": ..., "raison": ...}
        self.fail_image = None         # nom d'erreur pendant la création d'une image ("refus" = filtre de sécurité)
        self.image_delay = 0.0
        self.calls = []
        self.streams = []
        self._lock = threading.Lock()
        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self.create))
        self.responses = types.SimpleNamespace(create=self.create_response)
        self.images = types.SimpleNamespace(generate=self.generate_image)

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

        wants_search = self.tool_call or ({"recherche": question.split("#internet")[0].strip()[:80] or "actualité",
                                           "raison": "Pour te donner des informations à jour."}
                                          if self.words is None and "#internet" in lowered else None)
        if params.get("tools") and wants_search:
            if not params.get("stream"):
                call = types.SimpleNamespace(function=types.SimpleNamespace(
                    name="demander_recherche_internet", arguments=json.dumps(wants_search, ensure_ascii=False)))
                message = types.SimpleNamespace(content=None, tool_calls=[call])
                return types.SimpleNamespace(choices=[types.SimpleNamespace(message=message, finish_reason="tool_calls")],
                                             usage=types.SimpleNamespace(prompt_tokens=60, completion_tokens=18))
            include_usage = bool((params.get("stream_options") or {}).get("include_usage"))
            stream = FakeToolStream(wants_search, include_usage)
            self.streams.append(stream)
            return stream

        if not params.get("stream"):
            text = "".join(words)
            message = types.SimpleNamespace(content=text, tool_calls=None)
            return types.SimpleNamespace(
                choices=[types.SimpleNamespace(message=message, finish_reason=finish_reason)],
                usage=types.SimpleNamespace(prompt_tokens=42, completion_tokens=len(words)),
            )

        include_usage = bool((params.get("stream_options") or {}).get("include_usage"))
        stream = FakeStream(self, words, finish_reason, fail_after, error_kind, delay, include_usage)
        self.streams.append(stream)
        return stream

    def create_response(self, *, model, input, tools=None, **params):
        """Même interface que `client.responses.create(...)` (recherche sur internet)."""
        with self._lock:
            self.calls.append({"api": "responses", "model": model, "input": input, "tools": tools, **params})
        for name in self.reject_params:
            if name in params:
                raise _status_error(openai.BadRequestError, 400, f"Unsupported parameter: '{name}'.",
                                    code="unsupported_parameter", param=name)
        question = next((m["content"] for m in reversed(input) if m["role"] == "user"), "")
        if isinstance(question, list):
            question = " ".join(part.get("text", "") for part in question if part.get("type") == "input_text")
        lowered = question.lower()
        fail_on_create, fail_after = self.fail_on_create, self.fail_after
        words, delay, finish_reason = self.words, self.delay, self.finish_reason
        if words is None:
            for kind in ("credit", "cle", "surcharge", "panne", "delai", "modele", "contexte"):
                if f"#erreur-{kind}" in lowered:
                    fail_on_create = kind
            if "#erreur-coupure" in lowered:
                fail_after = 12
            text = SEARCH_ANSWER.format(question=question.split("\n\n--- Fichier joint")[0][:200])
            if "#long" in lowered:
                text, finish_reason = "Voici une très longue réponse... " * 8, "length"
            words = _split(text)
        if fail_on_create:
            raise make_error(fail_on_create)
        stream = FakeSearchStream(words, DEMO_SOURCES, delay, fail_after, finish_reason)
        self.streams.append(stream)
        return stream

    def generate_image(self, *, model, prompt, **params):
        """Même interface que `client.images.generate(...)` (image renvoyée en base64)."""
        with self._lock:
            self.calls.append({"api": "images", "model": model, "prompt": prompt, **params})
        for name in self.reject_params:
            if name in params:
                raise _status_error(openai.BadRequestError, 400, f"Unknown parameter: '{name}'.",
                                    code="unknown_parameter", param=name)
        kind = self.fail_image or ("refus" if "#erreur-image" in prompt.lower() else None)
        if kind == "refus":
            raise _status_error(openai.BadRequestError, 400, "Your request was rejected by the safety system.",
                                code="moderation_blocked")
        if kind:
            raise make_error(kind)
        if self.image_delay:
            time.sleep(self.image_delay)
        data = base64.b64encode(_demo_image(prompt, "JPEG" if params.get("output_format") == "jpeg" else "PNG")).decode()
        return types.SimpleNamespace(data=[types.SimpleNamespace(b64_json=data)],
                                     usage=types.SimpleNamespace(input_tokens=20, output_tokens=1056))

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
