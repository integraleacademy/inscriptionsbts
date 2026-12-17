"""Presentation of structured person names; never changes stored identities."""
import re
import unicodedata


def _clean(value):
    return ' '.join(str(value or '').split())


def last_name(value):
    return _clean(value).upper()


def first_name(value):
    return ''.join(part.capitalize() for part in re.split(r"([ '’\-‐‑‒–—])", _clean(value).lower()))


def person_name(nom, prenom):
    return ' '.join(filter(None, (first_name(prenom), last_name(nom))))


def person_initials(nom, prenom):
    return (first_name(prenom)[:1] + last_name(nom)[:1]).upper()


def trainer_label(value):
    """Convert the NetYParéo 'Mme LAST First' label to the directory format."""
    raw = _clean(value)
    parts = re.sub(r'^(?:m(?:me|lle|r)?|monsieur|madame)\.?\s+', '', raw, flags=re.I).split()
    # Only reverse an unambiguous surname. Keep compound surnames together.
    boundary = next((i for i, part in enumerate(parts) if not part.isupper()), 0)
    if boundary:
        return person_name(' '.join(parts[:boundary]), ' '.join(parts[boundary:]))
    return ' '.join(parts) if len(parts) >= 2 else raw


def trainer_list(labels):
    """Merge presentation variants, never people with just a surname in common."""
    canonical = {}
    for label in labels:
        name = trainer_label(label)
        if not name:
            continue
        folded = unicodedata.normalize('NFKD', name.casefold())
        key = ''.join(c for c in folded if c.isalnum())
        # A structured name is preferable to a source label or a spelling without accents.
        score = (name == label, any(unicodedata.combining(c) for c in folded), name)
        if key not in canonical or score > canonical[key][0]:
            canonical[key] = (score, name)
    return ', '.join(sorted(name for _, name in canonical.values()))
