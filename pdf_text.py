"""Восстановление переносов в русском текстовом слое PDF."""
import re
from functools import lru_cache

# В PDF встречается дополнительный пробел внутри левой части переноса.
BREAK = re.compile(r'(?<!\w)([А-Яа-яЁё]+)-\s+([а-яё]+)(?!\w)')
SPLIT = re.compile(r'(?<!\w)([А-Яа-яЁё]+) ([а-яё]{1,6})-\s+([а-яё]+)(?!\w)')


@lru_cache(maxsize=1)
def dictionary():
    from pymorphy3 import MorphAnalyzer
    return MorphAnalyzer()


@lru_cache(maxsize=24000)
def known(word):
    return dictionary().word_is_known(word.lower())


def restore(m):
    joined = ''.join(m.groups())
    if known(joined):
        return joined
    if len(m.groups()) == 2:
        compound = '-'.join(m.groups())
        if known(compound):
            return compound
    return m[0]


@lru_cache(maxsize=4096)
def clean(text, page=None):
    text = re.sub(r'\s+', ' ', text.replace('\u00ad', '-').replace('ѐ','ё')).strip()
    if page:
        text = re.sub(rf'^{page} (?=\d+\.\s|[\uf0fc\uf0b7]|[А-ЯЁ])', '', text)
    text = SPLIT.sub(restore, text)
    text = BREAK.sub(restore, text)
    text = re.sub(r'\b(\d+) - (разрядн|битн|канальн)', r'\1-\2', text)
    return re.sub('[\uf0fc\uf0b7]', '•', text)


def remove_notes(text, notes):
    """Снимаем индекс только при наличии соответствующей сноски на той же странице."""
    for index, term in notes:
        pattern = rf'\b({re.escape(term)}(?: [A-Z]{{2,}})?){index}(?![a-zA-Z0-9])'
        text = re.sub(pattern, lambda m: m[1]+(' ' if text[m.end():m.end()+1].isalpha() else ''), text)
    return text
