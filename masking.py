"""개인정보 마스킹. 원본 서비스의 supabase/functions/_shared/pii/mask.ts 를 옮긴 것.

그래프에 넣기 *전에* 부른다. 노드 안에서 가리면 원문이 첫 체크포인트에 그대로 남기 때문이다.
사람 이름과 주소는 잡지 못한다(원본과 같은 한계).
"""
import re
import unicodedata

TOKENS = {
    "rrn": "[주민번호]", "phone": "[전화번호]", "email": "[이메일]",
    "account": "[계좌번호]", "card": "[카드번호]", "passport": "[여권번호]",
}

_KEEP = re.compile(r"[\u3131-\u318E\uFFA1-\uFFDC\uFF1C\uFF1E]+")
_CONTROL = re.compile(r"[\u0000-\u0008\u000B-\u001F\u007F-\u009F]")
_EXTRA_INVISIBLE = {0x034F, 0x115F, 0x1160, 0x3164, 0xFFA0}
_DASH = re.compile(r"[\u2010-\u2015\u2212\uFE58\uFE63]")


def _nfkc_except_kept(text: str) -> str:
    out, last = [], 0
    for m in _KEEP.finditer(text):
        out += [unicodedata.normalize("NFKC", text[last:m.start()]), m.group()]
        last = m.end()
    return "".join(out) + unicodedata.normalize("NFKC", text[last:])


def _invisible(ch: str) -> bool:
    cp = ord(ch)
    return (unicodedata.category(ch) == "Cf" or cp in _EXTRA_INVISIBLE
            or 0xFE00 <= cp <= 0xFE0F or 0xE0100 <= cp <= 0xE01EF)


def normalize(text: str) -> str:
    """전각 숫자, 보이지 않는 문자, 특수 공백 등으로 규칙을 피해 가는 것을 막는다."""
    text = re.sub(r"[\uD800-\uDFFF]", "", text)   # 짝 없는 서로게이트
    text = re.sub(r"\r\n?|[\u2028\u2029]", "\n", text)
    text = re.sub(r"[\u000B\u000C]", " ", text)
    text = _CONTROL.sub("", text)
    text = _nfkc_except_kept(text)
    text = "".join(c for c in text if not _invisible(c))
    out: list[str] = []
    after_digit = False
    for c in text:
        cat = unicodedata.category(c)
        if after_digit and cat[0] == "M":
            continue
        after_digit = c in "0123456789"
        out.append(" " if c == "\t" or cat == "Zs" else c)
    text = _DASH.sub("-", "".join(out))
    return re.sub(r"(?<=\S) {2,}(?=\S)", " ", text)


_SEP = r"(?:[ ]{0,4}[-./_][ ]{0,4}|[ ]{1,4}|[ ]{0,4}\n[ ]{0,4})?"
_D = "[0-9]"
_AREA = "(?:1[016789]|2|[3-6][1-5]|70)"


def _digits(s: str) -> str:
    return re.sub(r"[^0-9]", "", s)


def _luhn(s: str) -> bool:
    d = _digits(s)
    if not 13 <= len(d) <= 19:
        return False
    total = 0
    for i, ch in enumerate(reversed(d)):
        n = int(ch)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


# 순서가 우선순위다. 먼저 잡힌 부분은 토큰으로 바뀌어 뒤 규칙에 걸리지 않는다
_RULES = [
    ("email", re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63})*\.[A-Za-z]{2,24}"), None),
    ("rrn", re.compile(f"(?<![0-9]){_D}{{6}}{_SEP}{_D}{{7}}(?![0-9])"), None),
    ("card", re.compile(
        f"(?<![0-9])(?:{_D}{{4}}{_SEP}{_D}{{4}}{_SEP}{_D}{{4}}{_SEP}{_D}{{4}}(?:{_SEP}{_D}{{1,3}})?"
        f"|{_D}{{4}}{_SEP}{_D}{{6}}{_SEP}{_D}{{5}}|{_D}{{13,19}})(?![0-9])"), _luhn),
    ("phone", re.compile(
        rf"(?:(?<![0-9+])\+82[ -]{{0,2}}(?:\(0\)[ ]{{0,2}}|0)?{_AREA}"
        rf"|(?<![0-9])(?:\(0{_AREA}\)|0{_AREA}\)?)){_SEP}{_D}{{3,4}}{_SEP}{_D}{{4}}(?![0-9])"), None),
    ("account", re.compile(f"(?<![0-9]){_D}{{2,6}}(?:[ \\t]{{0,2}}-[ \\t]{{0,2}}{_D}{{2,7}}){{2,3}}(?![0-9])"),
     lambda s: 10 <= len(_digits(s)) <= 16),
    ("account", re.compile(r"(?<![0-9A-Za-z-])[0-9]{12,19}(?![0-9A-Za-z-])"), None),
    ("passport", re.compile(r"(?<![A-Za-z0-9])(?:[A-Za-z]{1,2}[0-9]{7,8}|[A-Za-z][0-9]{3}[A-Za-z][0-9]{4})(?![A-Za-z0-9])"), None),
]
_UUID = re.compile(r"(?<![0-9A-Za-z])[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}(?![0-9A-Za-z])")


def mask(text: str) -> tuple[str, dict[str, int]]:
    """(가린 텍스트, {유형: 건수}) 를 돌려준다."""
    counts: dict[str, int] = {}
    shielded: list[str] = []   # UUID 는 개인정보가 아니므로 가렸다가 되돌린다

    def shield(m: re.Match) -> str:
        shielded.append(m.group())
        return f"\uE000{len(shielded) - 1}\uE001"

    text = _UUID.sub(shield, re.sub(r"[\uE000\uE001]", "", normalize(text)))
    for kind, pattern, accept in _RULES:
        def repl(m: re.Match) -> str:
            if accept and not accept(m.group()):
                return m.group()
            counts[kind] = counts.get(kind, 0) + 1
            return TOKENS[kind]
        text = pattern.sub(repl, text)
    text = re.sub(r"\uE000([0-9]{1,6})\uE001", lambda m: shielded[int(m.group(1))], text)
    return text, {k: counts[k] for k in TOKENS if k in counts}
