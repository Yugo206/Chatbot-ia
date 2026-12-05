"""Accès au modèle d'IA : OpenAI en production, ou faux modèle (mode démo et tests).

- `stream_chat()` renvoie la réponse morceau par morceau ; `complete()` d'un seul bloc
  (pour résumer les longues conversations).
- Les paramètres s'adaptent tout seuls si un modèle en refuse un (ex. un modèle
  qui ne connaît pas `reasoning_effort`, ou une organisation non vérifiée qui
  n'a pas le droit au streaming) : on réessaie sans, et on s'en souvient.
- Toute erreur d'OpenAI est traduite en `AIError` avec un message clair pour
  l'utilisateur. Le détail technique reste dans les journaux du serveur.
"""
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

def stream_chat(messages, max_output_tokens):
    """Génère ("token", texte)... puis ("end", infos). Lève AIError en cas de problème.

    Les infos de fin contiennent `finish_reason` ("stop", "length", "content_filter"...)
    et, si OpenAI les fournit, `input_tokens` / `output_tokens`.
    """
    model = MODEL
    for _attempt in range(5):
        params = _params(model, max_output_tokens)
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
        yield "end", {"finish_reason": choice.finish_reason, **_usage(getattr(response, "usage", None))}
        return

    finish_reason = None
    usage = {}
    try:
        for chunk in response:
            if getattr(chunk, "usage", None):
                usage = _usage(chunk.usage)
            if not chunk.choices:
                continue
            choice = chunk.choices[0]
            if choice.delta is not None and choice.delta.content:
                yield "token", choice.delta.content
            if choice.finish_reason:
                finish_reason = choice.finish_reason
    except AIError:
        raise
    except Exception as exc:  # noqa: BLE001 - coupure réseau en plein flux, etc.
        raise translate(exc) from exc
    finally:
        response.close()   # client parti ou erreur : on coupe OpenAI tout de suite (on arrête de payer)
    yield "end", {"finish_reason": finish_reason, **usage}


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
