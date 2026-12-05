"""Pièces jointes (photos et fichiers) : vérification, nettoyage, coût en crédits.

Principes de sécurité :
  - le type est déduit du CONTENU du fichier, jamais de son nom ou de ce que dit le navigateur ;
  - les photos sont décodées puis ré-encodées : le fichier envoyé à l'IA est une image neuve,
    sans métadonnées (position GPS, appareil...) ni contenu caché ;
  - les PDF et fichiers texte sont réduits à leur texte ;
  - tailles, nombre de pages et nombre de fichiers en attente sont plafonnés ;
  - seule la version nettoyée est gardée, en mémoire, 30 minutes au plus ; elle est effacée dès
    que le message est envoyé avec succès (jamais conservée en base ni dans l'historique).
"""
import base64
import io
import logging
import math
import os
import secrets
import threading
import time
import unicodedata
import warnings
from collections import OrderedDict
from dataclasses import dataclass, field

from PIL import Image, ImageOps, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.errors import PdfReadError, PyPdfError

log = logging.getLogger("chatbot")


def _env_int(name, default, minimum, maximum):
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} doit être un nombre entier (reçu : {raw!r})") from exc
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} doit être entre {minimum} et {maximum} (reçu : {value})")
    return value


ENABLED = os.environ.get("ATTACHMENTS_ENABLED", "1").strip().lower() not in ("0", "false", "non", "no")
MAX_PER_MESSAGE = _env_int("ATTACHMENTS_MAX_PER_MESSAGE", 4, 1, 10)
MAX_IMAGE_MB = _env_int("ATTACHMENTS_MAX_IMAGE_MB", 10, 1, 25)
MAX_DOCUMENT_MB = _env_int("ATTACHMENTS_MAX_DOCUMENT_MB", 5, 1, 25)
MAX_PDF_PAGES = _env_int("ATTACHMENTS_MAX_PDF_PAGES", 50, 1, 500)
MAX_TEXT_CHARS = _env_int("ATTACHMENTS_MAX_TEXT_CHARS", 60_000, 1_000, 500_000)
# Coût en crédits (1 message texte = CREDITS_PER_MESSAGE)
CREDITS_PER_MESSAGE = _env_int("CREDITS_PER_MESSAGE", 1, 1, 100)
CREDITS_PER_IMAGE = _env_int("CREDITS_PER_IMAGE", 1, 0, 100)
CHARS_PER_CREDIT = _env_int("CREDITS_CHARS_PER_CREDIT", 20_000, 1_000, 1_000_000)
# Détail de l'image pour l'IA : auto (recommandé), low (moins cher, moins précis) ou high
IMAGE_DETAIL = os.environ.get("OPENAI_IMAGE_DETAIL", "auto").strip().lower()
if IMAGE_DETAIL not in ("auto", "low", "high"):
    IMAGE_DETAIL = "auto"

MAX_IMAGE_BYTES = MAX_IMAGE_MB * 1024 * 1024
MAX_DOCUMENT_BYTES = MAX_DOCUMENT_MB * 1024 * 1024
MAX_UPLOAD_BYTES = max(MAX_IMAGE_BYTES, MAX_DOCUMENT_BYTES)
MAX_IMAGE_SIDE = 2048           # au-delà, l'IA réduit de toute façon l'image
MAX_IMAGE_PIXELS = 40_000_000   # protection contre les « bombes » de décompression
MAX_NAME_CHARS = 120

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

TEXT_EXTENSIONS = {
    "txt", "md", "markdown", "csv", "tsv", "json", "xml", "yaml", "yml", "ini", "toml", "log", "srt", "vtt",
    "html", "htm", "css", "js", "mjs", "ts", "tsx", "jsx", "py", "java", "c", "h", "cpp", "hpp", "cs", "go",
    "rs", "rb", "php", "swift", "kt", "sql", "sh", "bat", "ps1", "r", "m", "lua", "pl", "tex",
}
ACCEPT = ",".join(["image/jpeg", "image/png", "image/webp", "image/gif", ".pdf"] + [f".{e}" for e in sorted(TEXT_EXTENSIONS)])
FORMATS_HELP = "photos (JPG, PNG, WebP, GIF), PDF et fichiers texte (TXT, MD, CSV, JSON, code...)"


class AttachmentError(Exception):
    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass
class Attachment:
    name: str
    kind: str                 # "image" ou "document"
    credits: int
    size: int                 # octets gardés en mémoire
    mime: str = ""            # images : type de l'image ré-encodée
    data: bytes = b""         # images : image ré-encodée
    text: str = ""            # documents : texte extrait
    truncated: bool = False
    pages: int | None = None
    id: str = ""
    owner: str = ""
    created: float = field(default_factory=time.monotonic)

    def public(self):
        """Ce que le navigateur a le droit de savoir."""
        info = {"id": self.id, "name": self.name, "kind": self.kind, "credits": self.credits, "truncated": self.truncated}
        if self.pages is not None:
            info["pages"] = self.pages
        return info

    def label(self):
        return f"{'photo' if self.kind == 'image' else 'fichier'} « {self.name} »"


# ----------------------------------------------------------------------------- détection et traitement

def clean_name(filename):
    name = os.path.basename((filename or "").replace("\\", "/")).strip()
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C")  # pas de caractères de contrôle
    if len(name) > MAX_NAME_CHARS:
        stem, dot, ext = name.rpartition(".")
        name = (stem[: MAX_NAME_CHARS - len(ext) - 2] + "…" + dot + ext) if dot and len(ext) <= 10 else name[:MAX_NAME_CHARS]
    return name or "fichier"


def sniff(data):
    """Type réel d'après les premiers octets (signature), indépendamment du nom du fichier."""
    head = data[:16]
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if b"%PDF-" in data[:1024]:
        return "pdf"
    if head[4:8] == b"ftyp" and head[8:12] in (b"heic", b"heix", b"mif1", b"msf1", b"hevc", b"avif"):
        return "heic"
    return None


def credits_for_text(text):
    return max(1, math.ceil(len(text) / CHARS_PER_CREDIT))


def process(filename, data):
    """Vérifie et prépare un fichier envoyé. Lève AttachmentError avec un message clair sinon."""
    name = clean_name(filename)
    if not data:
        raise AttachmentError(400, "file_empty", f"Le fichier « {name} » est vide.")
    kind = sniff(data)
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""

    if kind in ("jpeg", "png", "gif", "webp"):
        if len(data) > MAX_IMAGE_BYTES:
            raise AttachmentError(413, "file_too_large", f"La photo « {name} » est trop lourde "
                                  f"({_mb(len(data))}). Maximum : {MAX_IMAGE_MB} Mo.")
        return _process_image(name, data, kind)
    if kind == "heic":
        raise AttachmentError(415, "unsupported_file", f"La photo « {name} » est au format HEIC/AVIF, pas encore "
                              "pris en charge. Envoie-la en JPG (ou fais une capture d'écran).")
    if len(data) > MAX_DOCUMENT_BYTES:
        raise AttachmentError(413, "file_too_large", f"Le fichier « {name} » est trop lourd ({_mb(len(data))}). "
                              f"Maximum : {MAX_DOCUMENT_MB} Mo.")
    if kind == "pdf":
        return _process_pdf(name, data)
    if ext in TEXT_EXTENSIONS:
        return _process_text(name, data)
    raise AttachmentError(415, "unsupported_file", f"Le fichier « {name} » n'est pas pris en charge. "
                          f"Formats acceptés : {FORMATS_HELP}.")


def _mb(size):
    return f"{size / (1024 * 1024):.1f} Mo".replace(".", ",")


def _process_image(name, data, kind):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as img:
                img.seek(0)                      # GIF animé : première image seulement
                img = ImageOps.exif_transpose(img)  # photo de téléphone : bon sens de lecture
                img.load()
                if img.width * img.height > MAX_IMAGE_PIXELS:
                    raise Image.DecompressionBombError("image trop grande")
                img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE), Image.Resampling.LANCZOS)
                has_alpha = img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info)
                out = io.BytesIO()
                if kind in ("png", "gif") or has_alpha:
                    # Captures d'écran, schémas : PNG garde le texte net
                    img = img.convert("RGBA" if has_alpha else "RGB")
                    img.save(out, "PNG", optimize=True)
                    mime = "image/png"
                else:
                    img.convert("RGB").save(out, "JPEG", quality=85, optimize=True)
                    mime = "image/jpeg"
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise AttachmentError(413, "image_too_large", f"La photo « {name} » a trop de pixels. "
                              "Réduis sa taille ou fais une capture d'écran.") from None
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, EOFError):
        raise AttachmentError(415, "file_unreadable", f"La photo « {name} » est illisible ou abîmée.") from None
    encoded = out.getvalue()
    return Attachment(name=name, kind="image", credits=CREDITS_PER_IMAGE, size=len(encoded), mime=mime, data=encoded)


def _process_pdf(name, data):
    started = time.monotonic()
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                ok = reader.decrypt("")
            except Exception:  # noqa: BLE001 - chiffrement non pris en charge
                ok = 0
            if not ok:
                raise AttachmentError(415, "pdf_protected", f"Le PDF « {name} » est protégé par un mot de passe. "
                                      "Enlève la protection puis renvoie-le.")
        total_pages = len(reader.pages)
        parts, length, truncated = [], 0, total_pages > MAX_PDF_PAGES
        for number, page in enumerate(reader.pages[:MAX_PDF_PAGES], start=1):
            if time.monotonic() - started > 15:
                truncated = True
                break
            page_text = (page.extract_text() or "").strip()
            if page_text:
                parts.append(f"[Page {number}]\n{page_text}")
                length += len(page_text)
            if length > MAX_TEXT_CHARS:
                truncated = True
                break
    except AttachmentError:
        raise
    except (PdfReadError, PyPdfError, ValueError, KeyError, TypeError, IndexError, AttributeError,
            RecursionError, OSError, AssertionError):
        raise AttachmentError(415, "file_unreadable", f"Le PDF « {name} » est illisible ou abîmé.") from None
    text = "\n\n".join(parts)
    if not text.strip():
        raise AttachmentError(422, "pdf_no_text", f"Le PDF « {name} » ne contient pas de texte lisible "
                              "(c'est sans doute un document scanné). Envoie plutôt des photos des pages.")
    text, cut = _limit(text)
    return Attachment(name=name, kind="document", credits=credits_for_text(text), size=len(text.encode()),
                      text=text, truncated=truncated or cut, pages=total_pages)


def _process_text(name, data):
    if b"\x00" in data[:8192]:
        raise AttachmentError(415, "unsupported_file", f"Le fichier « {name} » n'est pas un fichier texte. "
                              f"Formats acceptés : {FORMATS_HELP}.")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = data.decode("latin-1")
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise AttachmentError(400, "file_empty", f"Le fichier « {name} » est vide.")
    text, cut = _limit(text)
    return Attachment(name=name, kind="document", credits=credits_for_text(text), size=len(text.encode()),
                      text=text, truncated=cut)


def _limit(text):
    if len(text) <= MAX_TEXT_CHARS:
        return text, False
    return text[:MAX_TEXT_CHARS], True


# ----------------------------------------------------------------------------- pour l'IA

def describe(attachments):
    """Résumé texte (gardé dans l'historique à la place des fichiers eux-mêmes)."""
    return ", ".join(f"{a.name} ({'photo' if a.kind == 'image' else 'fichier'})" for a in attachments)


def to_ai_content(message, attachments):
    """Construit le contenu du message utilisateur envoyé à l'IA."""
    text = message or "Voici des pièces jointes. Décris-les et aide-moi avec."
    for a in attachments:
        if a.kind == "document":
            note = " (seul le début est fourni : le document est trop long)" if a.truncated else ""
            text += f"\n\n--- Fichier joint « {a.name} »{note} ---\n{a.text}\n--- Fin du fichier « {a.name} » ---"
    images = [a for a in attachments if a.kind == "image"]
    if not images:
        return text
    content = [{"type": "text", "text": text}]
    for a in images:
        url = f"data:{a.mime};base64,{base64.b64encode(a.data).decode()}"
        content.append({"type": "image_url", "image_url": {"url": url, "detail": IMAGE_DETAIL}})
    return content


# ----------------------------------------------------------------------------- stockage temporaire

class AttachmentStore:
    """Pièces jointes envoyées mais pas encore utilisées : en mémoire, par utilisateur, durée et taille bornées."""

    def __init__(self, ttl=30 * 60, max_per_user=8, max_total_bytes=64 * 1024 * 1024):
        self.ttl = ttl
        self.max_per_user = max_per_user
        self.max_total_bytes = max_total_bytes
        self._items = OrderedDict()   # id -> Attachment
        self._lock = threading.Lock()

    def _purge(self):
        now = time.monotonic()
        for key in [k for k, a in self._items.items() if now - a.created > self.ttl]:
            del self._items[key]

    def add(self, owner, attachment):
        with self._lock:
            self._purge()
            mine = sum(1 for a in self._items.values() if a.owner == owner)
            if mine >= self.max_per_user:
                raise AttachmentError(429, "too_many_attachments", "Tu as trop de pièces jointes en attente. "
                                      "Envoie ou retire celles qui sont déjà prêtes.")
            if sum(a.size for a in self._items.values()) + attachment.size > self.max_total_bytes:
                log.warning("Mémoire des pièces jointes pleine : envoi refusé")
                raise AttachmentError(503, "attachments_busy", "Le serveur reçoit beaucoup de fichiers en ce moment. "
                                      "Réessaie dans quelques minutes.")
            attachment.id = secrets.token_urlsafe(12)
            attachment.owner = owner
            attachment.created = time.monotonic()
            self._items[attachment.id] = attachment
            return attachment

    def get_many(self, owner, ids):
        """Pièces jointes de CE propriétaire, dans l'ordre demandé. Lève AttachmentError si l'une manque."""
        with self._lock:
            self._purge()
            found = []
            for key in ids:
                a = self._items.get(key)
                if a is None or a.owner != owner:
                    raise AttachmentError(410, "attachment_expired", "Une pièce jointe n'est plus disponible "
                                          "(elle expire après 30 minutes). Ajoute-la de nouveau.")
                found.append(a)
            return found

    def remove(self, owner, ids):
        with self._lock:
            for key in ids:
                a = self._items.get(key)
                if a is not None and a.owner == owner:
                    del self._items[key]

    def forget(self, owner):
        with self._lock:
            for key in [k for k, a in self._items.items() if a.owner == owner]:
                del self._items[key]

    def clear(self):
        with self._lock:
            self._items.clear()
