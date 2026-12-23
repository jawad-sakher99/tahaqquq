"""Common Jordanian first and family names with their usual Latin spellings. The combinations are random."""

import random

FIRST = {
    "أحمد": ("Ahmad", "Ahmed"),
    "محمد": ("Mohammad", "Muhammad", "Mohammed"),
    "عبدالله": ("Abdullah", "Abdallah"),
    "عمر": ("Omar", "Omer"),
    "خالد": ("Khaled", "Khalid"),
    "يوسف": ("Yousef", "Yusuf", "Yousuf"),
    "إبراهيم": ("Ibrahim", "Ebrahim"),
    "حمزة": ("Hamza", "Hamzah"),
    "زيد": ("Zaid", "Zeid"),
    "ليث": ("Laith", "Layth"),
    "طارق": ("Tareq", "Tariq"),
    "قصي": ("Qusai", "Qosai"),
    "معاذ": ("Moath", "Muath"),
    "أنس": ("Anas",),
    "هاشم": ("Hashem", "Hashim"),
    "سارة": ("Sara", "Sarah"),
    "رنا": ("Rana",),
    "لينا": ("Lina", "Leena"),
    "نور": ("Nour", "Noor"),
    "فاطمة": ("Fatima", "Fatimah"),
    "آية": ("Aya", "Ayah"),
    "هبة": ("Heba", "Hiba"),
    "دانا": ("Dana",),
    "رغد": ("Raghad",),
    "سلمى": ("Salma",),
    "مريم": ("Mariam", "Maryam"),
    "ديما": ("Dima", "Deema"),
    "تالا": ("Tala",),
}
FAMILY = {
    "الخطيب": ("Alkhatib", "Al-Khateeb"),
    "العمري": ("Alomari", "Al-Omari"),
    "الزعبي": ("Alzoubi", "Al-Zoubi", "Alzubi"),
    "حداد": ("Haddad",),
    "النجار": ("Alnajjar", "Al-Najjar"),
    "الطراونة": ("Altarawneh", "Al-Tarawneh"),
    "المجالي": ("Almajali", "Al-Majali"),
    "العبادي": ("Alabbadi", "Al-Abadi"),
    "الشريف": ("Alsharif", "Al-Shareef"),
    "الحوراني": ("Alhourani", "Al-Hourani"),
    "الكردي": ("Alkurdi", "Al-Kurdi"),
    "عبيدات": ("Obeidat", "Obaidat"),
    "الروسان": ("Alrousan", "Al-Rousan"),
    "القضاة": ("Alqudah", "Al-Qudah"),
    "المومني": ("Almomani", "Al-Momani"),
    "درويش": ("Darwish", "Darweesh"),
    "سلامة": ("Salameh", "Salamah"),
    "منصور": ("Mansour", "Mansoor"),
    "عواد": ("Awwad", "Awad"),
}
SPELLINGS = FIRST | FAMILY
_LOOSE_ARABIC = str.maketrans("أإآةى", "اااهي")


def person(rng: random.Random) -> str:
    """A payer as the organiser wrote them: usually Arabic, sometimes Latin."""
    words = [*rng.choices(list(FIRST), k=rng.choice((1, 2))), rng.choice(list(FAMILY))]
    if rng.random() < 0.3:
        words = [SPELLINGS[word][0] for word in words]
    return " ".join(words)


def bank_spelling(rng: random.Random, name: str) -> str:
    """The same person as a bank prints them: often Latin capitals, another spelling, order or a missing name."""
    words = name.split()
    if len(words) > 2 and rng.random() < 0.4:
        words = [words[0], words[-1]]
    if rng.random() < 0.7:
        words = [rng.choice(SPELLINGS.get(word, (word,))).upper() for word in words]
    elif rng.random() < 0.5:
        words = [word.translate(_LOOSE_ARABIC) for word in words]
    if rng.random() < 0.15:
        words = [words[-1], *words[:-1]]
    return " ".join(words)
