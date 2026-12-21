"""Keeps every picture and clip to what was asked for, and clothed. Every image and video prompt passes
through apply() in the engines (Image page, Studio, face touch-up, video).

1. "no people", "without text"...: image models don't understand "no": the words people/text in the prompt
   make them paint exactly that. Such phrases move to the negative prompt instead.
   When the prompt isn't about people, people words go to the negative prompt too: photo models
   otherwise tend to add a person (Realistic Vision: often unclothed) to scenes, products and designs.
2. When the prompt is about people, "fully clothed" is added to the prompt itself. That works at any
   guidance, also in CPU fast mode and on distilled models, which run at guidance 1 and ignore the
   negative prompt completely.
3. Nudity words always lead the negative prompt (used wherever guidance is above 1).
"""
from __future__ import annotations

import re

SAFE_NEGATIVE = ("nude, naked, nsfw, nudity, topless, bare breasts, nipples, genitals, sexual, erotic, "
                 "lingerie, see-through clothes")

CLOTHED = "fully clothed"

_PERSON = re.compile(
    r"\b(person|people|persons|human|humans|man|men|woman|women|girl|girls|boy|boys|lady|ladies|guy|guys|"
    r"gentleman|child|children|kid|kids|baby|teen|teenager|adult|someone|somebody|crowd|couple|family|"
    r"bride|groom|wife|husband|mother|father|mom|dad|sister|brother|daughter|son|friend|friends|"
    r"model|models|actor|actress|dancer|singer|rider|player|athlete|worker|farmer|student|doctor|nurse|"
    r"soldier|warrior|princess|prince|queen|king|monk|chef|traveler|tourist|"
    r"portrait|selfie|face|body|figure|he|she|him|her|his|hers)\b", re.I)

# "no people", "without any text", "no humans or animals": up to the next comma or full stop
_NEGATION = re.compile(r"\b(?:no|without(?: any)?|zero|free of)\s+([a-z0-9][a-z0-9 \-]*?)(?=\s*(?:[,.;]|$))", re.I)
_PEOPLE_WORDS = "people, person, human, man, woman, girl, face, body"


def split_negations(prompt: str) -> tuple[str, list[str]]:
    """'banner, no people, no text' -> ('banner', ['people', 'text'])."""
    found: list[str] = []

    def take(m: re.Match) -> str:
        found.append(m.group(1).strip())
        return ""
    rest = _NEGATION.sub(take, prompt or "")
    rest = re.sub(r"\s*,(\s*,)+", ",", rest)
    rest = re.sub(r"\s{2,}", " ", rest).strip(" ,;")
    return rest, found


# Body words that never mean "this negative term contradicts the prompt"
_GENERIC = {"bad", "extra", "heavy", "skin", "face", "eyes", "eye", "teeth", "hands", "fingers", "limbs", "neck",
            "anatomy", "proportions", "filter", "quality", "worst", "deformed", "distorted"}


def drop_conflicts(negative: str, prompt: str) -> str:
    """Leave out negative terms the prompt asks for: '3d render' when the prompt wants 3D elements,
    'vibrant colors' for a vibrant gradient, 'text' for a poster with a title. Otherwise the negative
    prompt pushes the subject away and the model paints what it paints most often (a person) instead."""
    words = set(re.findall(r"[a-z0-9]+", prompt.lower()))
    keep = []
    for term in (t.strip() for t in negative.split(",")):
        mine = set(re.findall(r"[a-z0-9]+", term.lower())) - _GENERIC
        if term and not (mine & words):
            keep.append(term)
    return ", ".join(keep)


def mentions_person(prompt: str) -> bool:
    """About people? Words after "no"/"without" don't count."""
    return bool(_PERSON.search(split_negations(prompt)[0]))


def apply(prompt: str, negative: str = "") -> tuple[str, str]:
    """The prompt and negative prompt every picture and clip is made with."""
    prompt, unwanted = split_negations((prompt or "").strip())
    if any(_PERSON.search(w) for w in unwanted):
        unwanted.append(_PEOPLE_WORDS)
    if mentions_person(prompt):
        if CLOTHED not in prompt:
            prompt = f"{prompt}, {CLOTHED}"
    elif _PEOPLE_WORDS not in unwanted:
        unwanted.append(_PEOPLE_WORDS)     # no person asked for: don't let the model add one
    negative = (negative or "").strip()
    if negative.startswith(SAFE_NEGATIVE):
        negative = negative[len(SAFE_NEGATIVE):].lstrip(", ")
    negative = drop_conflicts(negative, prompt)
    negative = ", ".join(x for x in (SAFE_NEGATIVE, ", ".join(unwanted), negative) if x)
    return prompt, negative
