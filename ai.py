"""Accès au modèle d'IA : OpenAI en production, ou faux modèle (mode démo et tests).

- `stream_chat()` renvoie la réponse morceau par morceau ; `complete()` d'un seul bloc
  (pour résumer les longues conversations).
- `stream_search()` répond en cherchant sur internet (API Responses, outil web_search),
  avec les sources ; `generate_image()` dessine une image.
- L'IA peut aussi DEMANDER une recherche (outil `SEARCH_REQUEST_TOOL`) : c'est
  l'utilisateur qui accepte ou non, car une recherche coûte un crédit de plus.
- Les paramètres s'adaptent tout seuls si un modèle en refuse un (ex. un modèle
  qui ne connaît pas `reasoning_effort`, ou une organisation non vérifiée qui
  n'a pas le droit au streaming) : on réessaie sans, et on s'en souvient.
- Toute erreur d'OpenAI est traduite en `AIError` avec un message clair pour
  l'utilisateur. Le détail technique reste dans les journaux du serveur.
"""
import base64
import json
import logging
import os
import threading

import openai

log = logging.getLogger("chatbot.ai")

PROVIDER = os.environ.get("AI_PROVIDER", "openai").strip().lower()
if PROVIDER not in ("openai", "fake"):
    raise ValueError("AI_PROVIDER doit valoir 'openai' ou 'fake'.")
DEMO_MODE = PROVIDER == "fake"

# gpt-6-luna : remplaçant officiel de gpt-4o-mini (arrêté le 14/01/2027), moins cher.
MODEL = "demo" if DEMO_MODE else os.environ.get("OPENAI_MODEL", "gpt-6-luna").strip()
REASONING_EFFORT = os.environ.get("OPENAI_REASONING_EFFORT", "none").strip() or None
_temperature = os.environ.get("OPENAI_TEMPERATURE", "").strip()
TEMPERATURE = float(_temperature) if _temperature else None
TIMEOUT_SECONDS = float(os.environ.get("OPENAI_TIMEOUT_SECONDS", "60"))
# Création d'images (prix indicatif de gpt-image-1.5 en qualité moyenne : ~0,034 $ l'image 1024x1024)
# gpt-image-1.5 a été retiré par OpenAI le 1er décembre 2026 : son remplaçant officiel (version rapide)
IMAGE_MODEL = os.environ.get("OPENAI_IMAGE_MODEL", "").strip() or "gpt-image-2.6-flare"
IMAGE_QUALITY = os.environ.get("OPENAI_IMAGE_QUALITY", "medium").strip() or "medium"
IMAGE_SIZE = os.environ.get("OPENAI_IMAGE_SIZE", "1024x1024").strip() or "1024x1024"
IMAGE_TIMEOUT_SECONDS = float(os.environ.get("OPENAI_IMAGE_TIMEOUT_SECONDS", "120"))

# Outil proposé à l'IA (hors mode recherche) : elle ne cherche pas elle-même, elle DEMANDE la permission
SEARCH_REQUEST_TOOL = {
    "type": "function",
    "function": {
        "name": "demander_recherche_internet",
        "description": (
            "Demande à l'utilisateur la permission de chercher sur internet, ce qui lui coûte 1 crédit de plus. "
            "Utilise-le UNIQUEMENT si la question porte sur des informations récentes ou qui changent "
            "(actualité, prix, horaires, météo, résultats, sorties, événements récents) ou très précises "
            "que tu ne connais pas de façon fiable. Ne l'utilise pas pour les questions générales, "
            "les conseils, les maths, le code, la rédaction ou ce que tu sais déjà."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "recherche": {"type": "string", "description": "Ce que tu chercherais, en quelques mots."},
                "raison": {"type": "string", "description": "Pourquoi c'est utile, en une phrase courte pour l'utilisateur."},
            },
            "required": ["recherche", "raison"],
            "additionalProperties": False,
        },
    },
}


class AIError(Exception):
    """Erreur du service d'IA, avec un message compréhensible."""

    def __init__(self, code, message, *, retryable=True):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


def _build_client():
    if DEMO_MODE:
        from fake_ai import FakeOpenAI
        log.warning("MODE DÉMO : les réponses viennent d'un faux modèle (AI_PROVIDER=fake). Aucun appel à OpenAI.")
        return FakeOpenAI()
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise ValueError("OPENAI_API_KEY manquant. Ajoute ta clé API dans les variables d'environnement "
                         "(ou mets AI_PROVIDER=fake pour tester sans OpenAI).")
    return openai.OpenAI(api_key=key, timeout=TIMEOUT_SECONDS, max_retries=1)


client = _build_client()


# ----------------------------------------------------------------- paramètres adaptatifs

_REASONING_PREFIXES = ("gpt-5", "gpt-6", "o1", "o3", "o4")
_adjustments = {}          # modèle -> réglages appris (paramètres refusés, streaming interdit...)
_adjust_lock = threading.Lock()


def _params(model, max_output_tokens):
    learned = _adjustments.get(model, {})
    params = {"stream": not learned.get("no_stream", False)}
    if params["stream"] and not learned.get("no_usage", False):
        params["stream_options"] = {"include_usage": True}
    params["max_tokens" if learned.get("use_max_tokens") else "max_completion_tokens"] = max_output_tokens
    if model.startswith(_REASONING_PREFIXES):
        if REASONING_EFFORT and not learned.get("no_reasoning_effort"):
            params["reasoning_effort"] = REASONING_EFFORT
        if TEMPERATURE is not None and not learned.get("no_temperature"):
            params["temperature"] = TEMPERATURE
    elif not learned.get("no_temperature"):
        params["temperature"] = 0.2 if TEMPERATURE is None else TEMPERATURE
    return params


def _learn(model, exc):
    """Si OpenAI refuse un paramètre précis, on l'adapte. Renvoie True s'il faut réessayer."""
    if not isinstance(exc, (openai.BadRequestError, openai.PermissionDeniedError)):
        return False
    param = (getattr(exc, "param", None) or "").lower()
    text = str(exc).lower()
    fix = None
    if param in ("stream", "stream_options") or ("stream" in text and ("verif" in text or "not supported" in text)):
        fix = "no_stream"
    elif param == "reasoning_effort" or "reasoning_effort" in text:
        fix = "no_reasoning_effort"
    elif param == "temperature" or "temperature" in text:
        fix = "no_temperature"
    elif param == "max_completion_tokens" or "max_completion_tokens" in text:
        fix = "use_max_tokens"
    elif param in ("tools", "tool_choice") or "tools" in text or "function" in text:
        fix = "no_tools"           # l'IA ne pourra pas demander de recherche : elle répond directement
    if fix is None:
        return False
    with _adjust_lock:
        learned = _adjustments.setdefault(model, {})
        if learned.get(fix):
            return False
        learned[fix] = True
    log.warning("Le modèle %s refuse un paramètre (%s) : adaptation automatique '%s'.", model, exc, fix)
    return True


# ----------------------------------------------------------------- traduction des erreurs

def translate(exc):
    if isinstance(exc, AIError):
        return exc
    if isinstance(exc, openai.APITimeoutError):
        return AIError("ai_timeout", "L'IA a mis trop de temps à répondre. Réessaie dans un instant.")
    if isinstance(exc, openai.APIConnectionError):
        return AIError("ai_unreachable", "Impossible de joindre le service d'IA pour le moment. Réessaie dans un instant.")
    if isinstance(exc, openai.AuthenticationError):
        return AIError("ai_config", "Le chatbot est mal configuré : sa clé d'accès à l'IA est refusée. "
                                    "Préviens l'administrateur.", retryable=False)
    if isinstance(exc, (openai.PermissionDeniedError, openai.NotFoundError)):
        return AIError("ai_config", "Le chatbot est mal configuré : le modèle d'IA choisi n'est pas accessible. "
                                    "Préviens l'administrateur.", retryable=False)
    if isinstance(exc, openai.RateLimitError):
        if getattr(exc, "code", None) == "insufficient_quota" or "quota" in str(exc).lower():
            return AIError("ai_no_credit", "Le chatbot n'a plus de crédit chez OpenAI. "
                                           "Préviens l'administrateur.", retryable=False)
        return AIError("ai_busy", "L'IA est très demandée en ce moment. Réessaie dans quelques secondes.")
    if isinstance(exc, openai.BadRequestError):
        code = getattr(exc, "code", None) or ""
        if code == "context_length_exceeded":
            return AIError("conversation_too_long", "La conversation est devenue trop longue pour l'IA. "
                                                    "Commence une nouvelle conversation.", retryable=False)
        if "content" in code or "policy" in code or "safety" in str(exc).lower():
            return AIError("ai_refused", "L'IA n'a pas pu traiter cette demande. Essaie de la reformuler.", retryable=False)
        return AIError("ai_error", "L'IA a refusé la requête à cause d'un problème de configuration. "
                                   "Préviens l'administrateur.", retryable=False)
    if isinstance(exc, openai.APIStatusError) and exc.status_code >= 500:
        return AIError("ai_down", "Le service d'IA a un problème de son côté. Réessaie dans quelques minutes.")
    return AIError("ai_error", "L'IA a rencontré un problème inattendu. Réessaie dans un instant.")


# ----------------------------------------------------------------- appel principal

def stream_chat(messages, max_output_tokens, tools=None):
    """Génère ("token", texte)... puis ("end", infos). Lève AIError en cas de problème.

    Les infos de fin contiennent `finish_reason` ("stop", "length", "content_filter"...)
    et, si OpenAI les fournit, `input_tokens` / `output_tokens`.
    Avec `tools`, l'IA peut appeler un outil au lieu de répondre : on génère alors
    ("tool", {"name": ..., "arguments": {...}}) avant ("end", ...).
    """
    model = MODEL
    for _attempt in range(6):
        params = _params(model, max_output_tokens)
        if tools and not _adjustments.get(model, {}).get("no_tools"):
            params["tools"] = tools
        try:
            response = client.chat.completions.create(model=model, messages=messages, **params)
            break
        except openai.APIError as exc:
            if _learn(model, exc):
                continue
            raise translate(exc) from exc
    else:
        raise AIError("ai_error", "L'IA a refusé la requête à cause d'un problème de configuration. "
                                  "Préviens l'administrateur.", retryable=False)

    if not params["stream"]:
        # Streaming interdit pour ce modèle : la réponse arrive d'un seul bloc
        choice = response.choices[0]
        text = choice.message.content or ""
        if text:
            yield "token", text
        for call in getattr(choice.message, "tool_calls", None) or []:
            yield "tool", _tool_call(call.function.name, call.function.arguments)
        yield "end", {"finish_reason": choice.finish_reason, **_usage(getattr(response, "usage", None))}
        return

    finish_reason = None
    usage = {}
    calls = {}   # index -> {"name", "arguments"} : les appels d'outil arrivent en morceaux
    try:
        for chunk in response:
            if getattr(chunk, "usage", None):
                usage = _usage(chunk.usage)
            if not chunk.choices:
                continue
            choice = chunk.choices[0]
            delta = choice.delta
            if delta is not None and delta.content:
                yield "token", delta.content
            for part in (getattr(delta, "tool_calls", None) or []) if delta is not None else []:
                call = calls.setdefault(getattr(part, "index", 0) or 0, {"name": "", "arguments": ""})
                function = getattr(part, "function", None)
                if function is not None:
                    call["name"] += getattr(function, "name", None) or ""
                    call["arguments"] += getattr(function, "arguments", None) or ""
            if choice.finish_reason:
                finish_reason = choice.finish_reason
    except AIError:
        raise
    except Exception as exc:  # noqa: BLE001 - coupure réseau en plein flux, etc.
        raise translate(exc) from exc
    finally:
        response.close()   # client parti ou erreur : on coupe OpenAI tout de suite (on arrête de payer)
    for index in sorted(calls):
        yield "tool", _tool_call(calls[index]["name"], calls[index]["arguments"])
    yield "end", {"finish_reason": finish_reason, **usage}


def _tool_call(name, arguments):
    try:
        args = json.loads(arguments or "{}")
    except ValueError:
        args = {}
    return {"name": name or "", "arguments": args if isinstance(args, dict) else {}}


# ----------------------------------------------------------------- recherche sur internet

def _responses_input(messages):
    """Messages au format Chat Completions -> format de l'API Responses (texte et photos)."""
    converted = []
    for m in messages:
        content = m["content"]
        if isinstance(content, list):
            parts = []
            for part in content:
                if part.get("type") == "text":
                    parts.append({"type": "input_text", "text": part["text"]})
                elif part.get("type") == "image_url":
                    image = part.get("image_url") or {}
                    parts.append({"type": "input_image", "image_url": image.get("url"), "detail": image.get("detail", "auto")})
            content = parts
        converted.append({"role": m["role"], "content": content})
    return converted


def _field(obj, name):
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def _sources_of(response, sources):
    """Ajoute les sources (url_citation) d'une réponse complète, sans doublon."""
    searches = 0
    for item in _field(response, "output") or []:
        if _field(item, "type") == "web_search_call":
            searches += 1
        for content in _field(item, "content") or []:
            for annotation in _field(content, "annotations") or []:
                _add_source(annotation, sources)
    return searches


def _add_source(annotation, sources):
    if _field(annotation, "type") != "url_citation":
        return
    url = _field(annotation, "url")
    if not isinstance(url, str) or not url.startswith(("https://", "http://")) or len(url) > 2000:
        return
    if any(s["url"] == url for s in sources) or len(sources) >= 8:
        return
    title = _field(annotation, "title")
    sources.append({"url": url, "title": (title if isinstance(title, str) and title.strip() else url)[:200]})


def _search_params(model, max_output_tokens):
    learned = _adjustments.get(model + ":responses", {})
    params = {"max_output_tokens": max_output_tokens}
    if model.startswith(_REASONING_PREFIXES):
        if REASONING_EFFORT and not learned.get("no_reasoning_effort"):
            params["reasoning"] = {"effort": REASONING_EFFORT}
    elif not learned.get("no_temperature"):
        params["temperature"] = 0.2 if TEMPERATURE is None else TEMPERATURE
    return params


def _learn_search(model, exc):
    if not isinstance(exc, openai.BadRequestError):
        return False
    param = (getattr(exc, "param", None) or "").lower()
    text = str(exc).lower()
    fix = None
    if "reasoning" in param or "reasoning" in text:
        fix = "no_reasoning_effort"
    elif param == "temperature" or "temperature" in text:
        fix = "no_temperature"
    if fix is None:
        return False
    with _adjust_lock:
        learned = _adjustments.setdefault(model + ":responses", {})
        if learned.get(fix):
            return False
        learned[fix] = True
    log.warning("Recherche internet : le modèle %s refuse un paramètre (%s) : adaptation '%s'.", model, exc, fix)
    return True


def stream_search(messages, max_output_tokens):
    """Réponse avec recherche sur internet. Génère ("searching", None), ("token", texte)...
    puis ("end", infos) avec `sources` [{url, title}] et `web_searches` (nombre de recherches)."""
    model = MODEL
    for _attempt in range(4):
        params = _search_params(model, max_output_tokens)
        try:
            response = client.responses.create(model=model, input=_responses_input(messages),
                                               tools=[{"type": "web_search"}], stream=True, **params)
            break
        except openai.APIError as exc:
            if _learn_search(model, exc):
                continue
            raise translate(exc) from exc
    else:
        raise AIError("ai_error", "La recherche sur internet a été refusée à cause d'un problème de configuration. "
                                  "Préviens l'administrateur.", retryable=False)

    sources = []
    finish_reason = None
    usage = {}
    searches = 0
    try:
        for event in response:
            kind = getattr(event, "type", "")
            if kind == "response.output_text.delta":
                if event.delta:
                    yield "token", event.delta
            elif kind in ("response.web_search_call.in_progress", "response.web_search_call.searching"):
                yield "searching", None
            elif kind == "response.output_text.annotation.added":
                _add_source(event.annotation, sources)
            elif kind in ("response.completed", "response.incomplete"):
                final = event.response
                searches = _sources_of(final, sources)
                usage = _responses_usage(_field(final, "usage"))
                if kind == "response.incomplete":
                    reason = _field(_field(final, "incomplete_details"), "reason")
                    finish_reason = "length" if reason == "max_output_tokens" else "content_filter"
                else:
                    finish_reason = "stop"
            elif kind in ("response.failed", "error"):
                error = _field(_field(event, "response"), "error") or event
                log.warning("Recherche internet en échec : %s", _field(error, "message") or error)
                raise AIError("ai_search_failed", "La recherche sur internet n'a pas abouti. Réessaie dans un instant.")
    except AIError:
        raise
    except Exception as exc:  # noqa: BLE001 - coupure réseau en plein flux, etc.
        raise translate(exc) from exc
    finally:
        response.close()
    yield "end", {"finish_reason": finish_reason, "sources": sources, "web_searches": searches, **usage}


def _responses_usage(usage):
    if not usage:
        return {}
    return {"input_tokens": _field(usage, "input_tokens"), "output_tokens": _field(usage, "output_tokens")}


# ----------------------------------------------------------------- création d'images

_IMAGE_OPTIONAL = ("output_compression", "output_format", "quality", "size")


def _image_mime(data):
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def generate_image(prompt):
    """Dessine une image. Renvoie (octets, infos avec "mime"). Lève AIError (dont refus du filtre de sécurité).

    Si le modèle refuse un réglage facultatif (format, compression, qualité, taille), on le retire et on
    réessaie : l'image arrive alors dans le format par défaut du modèle.
    """
    learned = _adjustments.setdefault(IMAGE_MODEL + ":images", {})
    params = {"size": IMAGE_SIZE, "quality": IMAGE_QUALITY, "output_format": "jpeg", "output_compression": 85}
    for _attempt in range(len(_IMAGE_OPTIONAL) + 1):
        for name in list(params):
            if learned.get("no_" + name):
                params.pop(name)
        try:
            result = client.images.generate(model=IMAGE_MODEL, prompt=prompt, n=1, timeout=IMAGE_TIMEOUT_SECONDS, **params)
            break
        except openai.BadRequestError as exc:
            code = (getattr(exc, "code", None) or "").lower()
            text = str(exc).lower()
            if "moderation" in code or "safety" in code or "policy" in text or "safety" in text:
                raise AIError("image_refused", "Cette image ne peut pas être créée : la demande a été refusée par le "
                                               "filtre de sécurité. Change ta description et réessaie.",
                              retryable=False) from exc
            param = (getattr(exc, "param", None) or "").lower()
            refused = next((n for n in params if n == param or (not param and n in text)), None)
            if refused is None:
                raise translate(exc) from exc
            with _adjust_lock:
                learned["no_" + refused] = True
            if refused == "output_format":
                learned["no_output_compression"] = True   # la compression ne va qu'avec un format choisi
            log.warning("Le modèle d'images %s refuse le réglage %s : on s'en passe.", IMAGE_MODEL, refused)
        except openai.APIError as exc:
            raise translate(exc) from exc
    else:
        raise AIError("ai_config", "La création d'images est mal configurée. Préviens l'administrateur.", retryable=False)
    data = result.data[0].b64_json if result.data else None
    if not data:
        raise AIError("ai_error", "L'IA n'a pas renvoyé d'image. Réessaie dans un instant.")
    raw = base64.b64decode(data)
    mime = _image_mime(raw)
    if mime is None:
        raise AIError("ai_error", "L'IA a renvoyé une image illisible. Réessaie dans un instant.")
    usage = getattr(result, "usage", None)
    return raw, {"mime": mime, "input_tokens": getattr(usage, "input_tokens", None),
                 "output_tokens": getattr(usage, "output_tokens", None)}


def complete(messages, max_output_tokens):
    """Réponse d'un seul bloc (pour les résumés). Renvoie (texte, infos). Lève AIError."""
    model = MODEL
    for _attempt in range(5):
        params = _params(model, max_output_tokens)
        params.pop("stream_options", None)
        params["stream"] = False
        try:
            response = client.chat.completions.create(model=model, messages=messages, **params)
            break
        except openai.APIError as exc:
            if _learn(model, exc):
                continue
            raise translate(exc) from exc
    else:
        raise AIError("ai_error", "L'IA a refusé la requête à cause d'un problème de configuration. "
                                  "Préviens l'administrateur.", retryable=False)
    choice = response.choices[0]
    text = (choice.message.content or "").strip()
    return text, {"finish_reason": choice.finish_reason, **_usage(getattr(response, "usage", None))}


def _usage(usage):
    if not usage:
        return {}
    return {
        "input_tokens": getattr(usage, "prompt_tokens", None),
        "output_tokens": getattr(usage, "completion_tokens", None),
    }
