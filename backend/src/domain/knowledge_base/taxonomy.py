"""The taxonomy of materials: what an item is, and what it is made of (D58).

Two small trees. A material's name is read into a place in each: "plastic
cup" is a cup, so a container, made of plastic. A class such as "plastic
container" holds every container made of plastic and no glass one, which a
single parent per material cannot say. Nothing is guessed: an item whose
name does not say what it is made of has no `made_of`.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from src.domain.knowledge_base.material import Material, MaterialCategory

_WORD: Final = re.compile(r"[^\W_]+(?:-[^\W_]+)*")

# What things are made of, each under the wider substance it is a kind of.
_SUBSTANCES: Final[Mapping[str, str | None]] = {
    "metal": None,
    "aluminum": "metal",
    "aluminium": "metal",
    "steel": "metal",
    "tin": "metal",
    "plastic": None,
    "hdpe": "plastic",
    "ldpe": "plastic",
    "pe": "plastic",
    "pet": "plastic",
    "pp": "plastic",
    "ps": "plastic",
    "pvc": "plastic",
    "pla": "plastic",
    "pha": "plastic",
    "phb": "plastic",
    "polyethylene": "plastic",
    "polypropylene": "plastic",
    "polystyrene": "plastic",
    "styrofoam": "plastic",
    "paper": None,
    "cardboard": "paper",
    "paperboard": "paper",
    "kraft": "paper",
    "glass": None,
    "textile": None,
    "wood": None,
    "wooden": "wood",
    "rubber": None,
}

# Items made of one thing only, whether or not a name says so. The owner
# settled that a magazine is paper, never a weapon's (D63); bubble wrap is
# sold as plastic, and paper kinds say so (D76).
ALWAYS_MADE_OF: Final[Mapping[str, str]] = {
    "bubble wrap": "plastic",
    "magazine": "paper",
    "newspaper": "paper",
}

# Read only where a name writes them in capitals, as extraction does: "pet
# food can" is no PET can.
_ACRONYMS: Final = frozenset(
    {"hdpe", "ldpe", "pe", "pet", "pp", "ps", "pvc", "pla", "pha", "phb"}
)

# What things are, each under the wider sort of item it is a kind of. An
# item not listed is its own sort.
_FORMS: Final[Mapping[str, str | None]] = {
    "container": None,
    "bottle": "container",
    "bucket": "container",
    "can": "container",
    "carton": "container",
    "clamshell": "container",
    "clam-shell": "container",
    "cup": "container",
    "jar": "container",
    "jug": "container",
    "pail": "container",
    "tub": "container",
    "box": None,
    "cutlery": None,
    "fork": "cutlery",
    "knife": "cutlery",
    "spoon": "cutlery",
    "cookware": None,
    "pan": "cookware",
    "pot": "cookware",
    "tangling item": None,
    "garden hose": "tangling item",
    "christmas light": "tangling item",
}

_CATEGORIES: Final[Mapping[str, MaterialCategory]] = {
    "metal": MaterialCategory.METAL,
    "plastic": MaterialCategory.PLASTIC,
    "paper": MaterialCategory.PAPER,
    "glass": MaterialCategory.GLASS,
    "textile": MaterialCategory.TEXTILE,
}


@dataclass(frozen=True, slots=True)
class Kind:
    """A material's place in the two trees.

    `form` is the name less what it is made of, or the whole name when
    nothing follows that word ("scrap metal"); `made_of` is None when the
    name does not say.
    """

    form: str
    made_of: str | None = None

    @property
    def category(self) -> MaterialCategory:
        if self.made_of is None:
            return MaterialCategory.OTHER
        root = _path(self.made_of, _SUBSTANCES)[-1]
        return _CATEGORIES.get(root, MaterialCategory.OTHER)


# Plurals no ending gives, and words that end in s without being one.
_IRREGULAR: Final[Mapping[str, str]] = {
    "knives": "knife",
    "leaves": "leaf",
    "christmas": "christmas",
    "canvas": "canvas",
    "gas": "gas",
    "lens": "lens",
}
_ES: Final = ("ches", "shes", "sses", "xes")
# "batteries" is "battery", but "pies" is "pie".
_MIN_IES: Final = 6


def singular(word: str) -> str:
    """The word in lower case, less its plural ending."""
    if word in _IRREGULAR:
        return _IRREGULAR[word]
    if word.endswith("ies") and len(word) >= _MIN_IES:
        return f"{word[:-3]}y"
    if word.endswith(_ES):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _tokens(text: str) -> list[str]:
    """The words in lower case and singular, an acronym in capitals."""
    found: list[str] = _WORD.findall(text)
    return [
        w
        if w.isupper() and w.casefold() in _ACRONYMS
        else singular(w.casefold())
        for w in found
    ]


def _substance(word: str) -> str | None:
    if word.isupper():
        return word.casefold()
    return word if word in _SUBSTANCES and word not in _ACRONYMS else None


def _path(name: str, tree: Mapping[str, str | None]) -> tuple[str, ...]:
    """The name and each wider one above it, widest last."""
    path = [name]
    while (wider := tree.get(path[-1])) is not None:
        path.append(wider)
    return tuple(path)


def kind_of(name: str) -> Kind:
    words = _tokens(name)
    for at, word in enumerate(words):
        made_of = _substance(word)
        if made_of is not None:
            form = " ".join(words[at + 1 :] or words)
            return Kind(form.casefold(), made_of)
    form = " ".join(words)
    return Kind(form, ALWAYS_MADE_OF.get(form))


def substance_of(material: Material) -> str | None:
    """What it is made of; one stored before the taxonomy has only its name
    to go by."""
    return material.made_of or kind_of(material.canonical_name).made_of


def same_substance(a: str, b: str) -> bool:
    """Whether one is the other or a kind of it: steel is a metal, and no
    aluminum. People call any metal tin: "tin foil" is aluminum."""
    a, b = ("metal" if s == "tin" else s for s in (a, b))
    return a in _path(b, _SUBSTANCES) or b in _path(a, _SUBSTANCES)


def _sorts(form: str) -> set[str]:
    """Every sort of item it is: its own name, each shorter name it ends
    with ("clam-shell container" is a container), and what they are
    kinds of."""
    words = form.split()
    ends = [" ".join(words[i:]) for i in range(len(words))]
    return {sort for end in ends for sort in _path(end, _FORMS)}


def belongs(kind: Kind, wider: Kind, *, unsaid: bool = False) -> bool:
    """Whether a material is one of the class: a plastic cup is a plastic
    container, a glass jar is not. `unsaid` is the answer when only the
    material does not say what it is made of."""
    if wider.form == wider.made_of:
        # The class is the substance alone: "cardboard".
        return kind.made_of is not None and wider.made_of in _path(
            kind.made_of, _SUBSTANCES
        )
    if wider.form not in _sorts(kind.form):
        return False
    if wider.made_of is None:
        return True
    if kind.made_of is None:
        return unsaid
    return wider.made_of in _path(kind.made_of, _SUBSTANCES)


# Items that come in several substances: the bare word does not say which.
_VARIED: Final = frozenset(
    {"bag", "film", "hanger", "lid", "part", "plate", "straw", "toy", "towel"}
    | {"tray", "utensil", "wrap", "wrapper"}
)


# Names that say one sort of thing, though a word in them varies or is a
# kind with others.
_ONE_SORT: Final = frozenset(
    {"chip bag", "christmas light", "garden hose", "shrink wrap"}
    | {"spray bottle", "tangling item"}
)


def varies(form: str) -> bool:
    """Whether the form alone leaves open what the item is made of: a cup
    may be paper or plastic, a magazine is paper."""
    if form in _ONE_SORT:
        return False
    return form.split()[-1] in _VARIED or bool(_sorts(form) & _FORMS.keys())


def is_item_word(word: str) -> bool:
    """Whether the word alone names a sort of item: a bag, a lid, a box."""
    return word in _FORMS or word in _VARIED


def is_container(word: str) -> bool:
    """Whether the word is a kind of container: a jar, a clamshell."""
    return "container" in _path(word, _FORMS)[1:]


_EVERY: Final = frozenset({"all", "any", "each", "every"})
# "All cardboard and paperboard boxes": the words before the class.
_MAX_BETWEEN: Final = 3


def classes_named(text: str, *, whole: bool = False) -> tuple[Kind, ...]:
    """The classes a sentence speaks of all of ("All containers should be
    empty"): forms with others under them, and boxes. A container only
    mentioned ("Place all items in the recycling container") is not one.
    `whole` leaves out a class other words narrow ("all pizza boxes")."""
    wide = {w for w in _FORMS.values() if w is not None} | {"box"}
    words = _tokens(text)
    named: dict[str, None] = {}
    for at, word in enumerate(words):
        if word not in _EVERY:
            continue
        between = 0 if whole else _MAX_BETWEEN
        for near in words[at + 1 : at + 2 + between]:
            if near == "item":
                break
            if near in wide:
                named[near] = None
                break
    return tuple(Kind(w) for w in named)
