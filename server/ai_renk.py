"""Skinlerin ana renkleri: "kırmızı ak", "mavi eldiven öner" gibi sorular için.

Katalogda renk bilgisi yok. Liste elle yazıldı ve yalnızca rengi tartışmasız olan bilinen adları
içerir; anahtar "Silah | Ad" içindeki addır, aynı ad başka silahta da aynı renktedir. Listede olmayan
skin renk sorusunda gösterilmez (yanlış renk göstermektense eksik göstermek daha iyidir).
"""

import re

# anahtar: (kalıp, türkçe, ingilizce). Kalıp fold edilmiş metinde aranır.
COLOURS = {
    "red": (r"kirmizi\w*|\bkizil\w*|\bred\b", "kırmızı", "red"),
    "blue": (r"\bmavi\w*|lacivert\w*|\bblue\b", "mavi", "blue"),
    "green": (r"\byesil\w*|\bgreen\b", "yeşil", "green"),
    "yellow": (r"\bsari\b|\bsarisi\b|altin (renk|sari)\w*|\byellow\b|\bgold(en)?\b", "sarı / altın", "yellow / gold"),
    "orange": (r"\bturuncu\w*|\borange\b", "turuncu", "orange"),
    "purple": (r"\bmor\b|\bmoru\b|\bmorlu\b|\bpurple\b", "mor", "purple"),
    "pink": (r"\bpembe\w*|\bpink\b", "pembe", "pink"),
    "black": (r"\bsiyah\w*|\bblack\b", "siyah", "black"),
    "white": (r"\bbeyaz\w*|\bwhite\b", "beyaz", "white"),
}
_COLOUR_RE = {k: re.compile(p) for k, (p, _tr, _en) in COLOURS.items()}

_FINISHES = {
    "red": "Crimson Web, Slaughter, Bloodsport, Autotronic, Redline, Crimson Kimono, Code Red, Cyrex, Hot Rod, Howl, "
           "Kill Confirmed, Red Laminate, Scarlet Shamagh, Wildfire, Rezan the Red",
    "blue": "Vulcan, Bright Water, Blue Steel, Blue Phosphor, Case Hardened, Gungnir, Frontside Misty, Cobalt Disruption, "
            "Blue Laminate, Cobalt Skulls, Poseidon, Superconductor, Amphibious, Ice Coaled, Cobalt Quartz, Vice",
    "green": "Fire Serpent, Emerald Web, Gamma Doppler, Hydroponic, Racing Green, Hedge Maze, Atheris, Containment Breach, "
             "Emerald Jörmungandr, Forest DDPAT, Boreal Forest, Jade",
    "yellow": "Tiger Tooth, Lore, Gold Arabesque, Golden Coil, Dragon Lore, Fuel Injector, CAUTION!",
    "orange": "Asiimov, Blaze, Fennec Fox, Chantico's Fire",
    "purple": "Ultraviolet, Pandora's Box, Neon Rider, Lightning Strike, Neo-Noir, Freehand, Imperial Plaid, The Empress",
    "pink": "Vice, Temukau, Decimator, Pink DDPAT",
    "black": "Slate, Black Laminate, Night, Nocts, Printstream, Black Tie, Redline, Ultraviolet, Night Stripe",
    "white": "Printstream, Whiteout, Asiimov, Snow Leopard, Mecha Industries",
}
FINISHES = {k: frozenset(x.strip().lower() for x in v.split(",")) for k, v in _FINISHES.items()}


def asked(text: str) -> str | None:
    """Fold edilmiş soruda geçen ilk renk."""
    hits = [(m.start(), k) for k, rx in _COLOUR_RE.items() for m in [rx.search(text)] if m]
    return min(hits)[1] if hits else None


_COLOUR_WORDS = {"red", "blue", "green", "yellow", "gold", "golden", "orange", "purple", "pink", "black", "white"}


def only_colour(base_name: str, text: str) -> bool:
    """Skin yalnızca renk sözcüğüyle mi eşleşti? "blue knives" -> Blue Steel değil, mavi bıçaklar."""
    words = re.findall(r"[a-z]{3,}", base_name.split("|", 1)[-1].lower())
    rest = [w for w in words if w not in _COLOUR_WORDS]
    return bool(asked(text)) and len(rest) < len(words) and bool(rest) and not any(re.search(rf"\b{re.escape(w[:3])}", text) for w in rest)


def matches(base_name: str, colour: str) -> bool:
    return base_name.split("|", 1)[-1].strip().lower() in FINISHES[colour]


def label(colour: str, english: bool) -> str:
    return COLOURS[colour][2 if english else 1]
