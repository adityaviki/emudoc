"""How a spreadsheet shows a cell: its value written by its number format, as Excel writes it.

The grid of a workbook (app/parsing/sheet.py) shows each cell as the people who made the file
saw it, "€1,234.50" or "04/03/2026", where the indexing reads the plain value ("1234.5",
"2026-03-04"), which the model compares and sums without guessing at a locale. openpyxl gives
the value and its format code and formats nothing, so this writes the common codes itself: the
sections for positive, negative and zero numbers, digits, thousands, decimals, percentages,
scientific notation, literal text and currency tags, and dates and times by their tokens. A code
it does not take (fractions, conditions it cannot judge) falls back to the General format, which
loses no digit a cell holds. Excel writes the built-in short dates by the reader's locale; this
writes them as ISO dates, which read the same everywhere.
"""

import datetime as dt
import math
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

# Excel's built-in short date and date-and-time (formats 14 and 22), which it writes by the
# reader's locale, not by these codes.
LOCALE_DATE = "mm-dd-yy"
LOCALE_DATE_TIME = "m/d/yy h:mm"
# The General format's widest number, in characters, past which it turns scientific.
GENERAL_DIGITS = 11
# Excel's dates count days from 1899-12-30 (the 1900 system, as openpyxl reads it).
EPOCH = dt.datetime(1899, 12, 30)

MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

_DATE_LETTERS = set("ymdhsYMDHS")
_PLACEHOLDERS = set("0#?")
_EXPONENT = re.compile(r"[eE][+-]")
_ELAPSED = re.compile(r"\[(h+|m+|s+)\]", re.IGNORECASE)


def shown(value: object, number_format: str | None) -> str:
    """The cell's value as the spreadsheet shows it by `number_format`."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, str):
        return value
    code = number_format or "General"
    try:
        if isinstance(value, dt.datetime | dt.date | dt.time | dt.timedelta):
            return _moment(value, code)
        if isinstance(value, int | float):
            return _number(float(value), code)
    except (ValueError, OverflowError, InvalidOperation, IndexError):
        pass
    return _plain(value)


def _plain(value: object) -> str:
    if isinstance(value, float | int):
        return general(float(value))
    if isinstance(value, dt.datetime):
        return value.date().isoformat() if value.time() == dt.time() else value.isoformat(" ")
    if isinstance(value, dt.date | dt.time):
        return value.isoformat()
    return str(value)


def general(value: float) -> str:
    """The General format: an integer whole, a fraction to the digits that fit, scientific past
    GENERAL_DIGITS characters."""
    if not math.isfinite(value):
        return str(value)
    size = abs(value)
    if value == 0:
        return "0"
    if size >= 10**GENERAL_DIGITS or size < 1e-9:
        mantissa, exponent = f"{value:.5E}".split("E")
        mantissa = mantissa.rstrip("0").rstrip(".")
        return f"{mantissa}E{exponent[0]}{exponent[1:].lstrip('0').zfill(2)}"
    if value.is_integer():
        return str(int(value))
    whole = len(str(int(size)))
    decimals = max(0, GENERAL_DIGITS - 1 - whole)
    text = _rounded(size, decimals)
    text = text.rstrip("0").rstrip(".") if "." in text else text
    return f"-{text}" if value < 0 and text not in {"0", ""} else text


def _rounded(size: float, decimals: int) -> str:
    """`size` to `decimals` places, halves away from zero as Excel rounds them."""
    exact = Decimal(repr(size)).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
    return f"{exact:f}"


# Sections and tokens.


def sections(code: str) -> list[str]:
    """The code's sections, split at the semicolons that are not quoted or bracketed."""
    parts: list[str] = []
    current: list[str] = []
    quoted = bracketed = escaped = False
    for char in code:
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == '"':
            quoted = not quoted
        elif not quoted and char == "[":
            bracketed = True
        elif not quoted and char == "]":
            bracketed = False
        elif char == ";" and not quoted and not bracketed:
            parts.append("".join(current))
            current = []
            continue
        current.append(char)
    parts.append("".join(current))
    return parts


def _tokens(section: str) -> list[tuple[str, str]]:
    """The section as ("text", literal) and ("code", characters) pieces: quoted text, escaped
    characters, padding (`_x`, a space), fills (`*x`, nothing) and bracketed tags made literal
    (a currency tag its symbol, a colour or a locale nothing; an elapsed time stays code)."""
    tokens: list[tuple[str, str]] = []
    index = 0
    while index < len(section):
        char = section[index]
        if char == '"':
            end = section.find('"', index + 1)
            end = len(section) if end < 0 else end
            tokens.append(("text", section[index + 1 : end]))
            index = end + 1
        elif char == "\\" and index + 1 < len(section):
            tokens.append(("text", section[index + 1]))
            index += 2
        elif char == "_" and index + 1 < len(section):
            tokens.append(("text", " "))
            index += 2
        elif char == "*" and index + 1 < len(section):
            index += 2
        elif char == "[":
            end = section.find("]", index)
            end = len(section) if end < 0 else end
            tag = section[index : end + 1]
            if _ELAPSED.fullmatch(tag):
                tokens.append(("code", tag))
            elif tag.startswith("[$"):
                symbol = tag[2:-1].split("-", 1)[0]
                tokens.append(("text", symbol))
            index = end + 1
        else:
            tokens.append(("code", char))
            index += 1
    return tokens


def _is_date(tokens: list[tuple[str, str]]) -> bool:
    return any(
        kind == "code" and (piece[0] in _DATE_LETTERS or piece.startswith("["))
        for kind, piece in tokens
    )


# Numbers.


def _number(value: float, code: str) -> str:
    if not math.isfinite(value):
        return str(value)
    parts = sections(code)
    sign = ""
    if value < 0 and len(parts) >= 2:
        section, value = parts[1], -value
    elif value == 0 and len(parts) >= 3:
        section = parts[2]
    else:
        section = parts[0]
        if value < 0:
            sign, value = "-", -value
    if section.strip().lower() == "general":
        return sign + general(value)
    tokens = _tokens(section)
    if not tokens:
        return ""
    if general_at := _general(tokens):
        start, end = general_at
        return sign + f"{_literal(tokens[:start])}{general(value)}{_literal(tokens[end:])}".strip()
    if _is_date(tokens):
        return _moment(EPOCH + dt.timedelta(days=value), section)
    if any(kind == "code" and piece == "/" for kind, piece in tokens):
        return sign + general(value)
    return sign + _pictured(value, tokens)


def _general(tokens: list[tuple[str, str]]) -> tuple[int, int] | None:
    """Where the word General stands among the tokens, as the span of its letters."""
    codes = "".join(piece if kind == "code" and len(piece) == 1 else "\0" for kind, piece in tokens)
    start = codes.lower().find("general")
    return None if start < 0 else (start, start + len("general"))


def _pictured(value: float, tokens: list[tuple[str, str]]) -> str:
    """The number written into the picture its placeholders make, the literal text around them
    kept where it stands."""
    codes = [piece for kind, piece in tokens if kind == "code"]
    places = [i for i, (kind, piece) in enumerate(tokens) if kind == "code" and piece in "0#?"]
    if not places:
        # A section of text alone ("-" for a zero, say) shows that text.
        return "".join(piece for _, piece in tokens).replace("@", "")
    value *= 100 ** codes.count("%")
    first, last = places[0], places[-1]
    # A point before the first digit (".00") and the commas after the last ("#,##0,", each a
    # thousand) are the picture's.
    while first > 0 and tokens[first - 1] in {("code", "."), ("code", ",")}:
        first -= 1
    while last + 1 < len(tokens) and tokens[last + 1] == ("code", ","):
        last += 1
    picture = "".join(piece for kind, piece in tokens[first : last + 1] if kind == "code")
    before = _literal(tokens[:first])
    after = _literal(tokens[last + 1 :])
    exponent = _EXPONENT.search(picture)
    if exponent:
        body = _scientific(value, picture[: exponent.start()], picture[exponent.start() :])
    else:
        body = _fixed(value, picture)
    return f"{before}{body}{after}".strip()


def _literal(tokens: list[tuple[str, str]]) -> str:
    """What the pieces outside the picture show: their text, and the code characters that are
    shown as they are (a sign, a bracket, a space, a percent sign)."""
    return "".join(piece for kind, piece in tokens if kind == "text" or piece not in "0#?,.")


def _fixed(value: float, picture: str) -> str:
    # Commas right after the last digit, of the whole part or of the picture, divide by a
    # thousand each.
    core = picture.rstrip(",")
    whole_part, _, fraction_part = core.partition(".")
    stripped = whole_part.rstrip(",")
    value /= 1000 ** (len(picture) - len(core) + len(whole_part) - len(stripped))
    grouped = "," in stripped.strip(",")
    places = [c for c in fraction_part if c in _PLACEHOLDERS]
    text = _rounded(value, len(places))
    whole, _, fraction = text.partition(".")
    least = stripped.count("0")
    whole = whole.lstrip("0")
    if len(whole) < least:
        whole = whole.zfill(least)
    if grouped and whole:
        whole = f"{int(whole):,}"
    digits = list(fraction)
    # Optional places (# and ?) drop trailing zeros, ? leaving a space in their place.
    for index in range(len(places) - 1, -1, -1):
        if places[index] == "0" or digits[index] != "0":
            break
        digits[index] = " " if places[index] == "?" else ""
    shown_fraction = "".join(digits).rstrip()
    if "." in picture:
        return f"{whole}.{shown_fraction}"
    return whole


def _scientific(value: float, mantissa: str, exponent: str) -> str:
    whole, _, fraction = mantissa.partition(".")
    decimals = sum(1 for c in fraction if c in _PLACEHOLDERS)
    text = f"{value:.{decimals}E}"
    digits, power = text.split("E")
    number = int(power)
    width = sum(1 for c in exponent if c in _PLACEHOLDERS) or 1
    sign = "-" if number < 0 else ("+" if exponent[1] == "+" else "")
    return f"{digits}{exponent[0].upper()}{sign}{str(abs(number)).zfill(width)}"


# Dates and times.


def _moment(value: dt.datetime | dt.date | dt.time | dt.timedelta, code: str) -> str:
    """A date, a time or a span written by the code's first section with date tokens; an ISO
    date or time where the code has none, or is a built-in one Excel writes by locale."""
    section = sections(code)[0]
    if section.strip().lower() in {LOCALE_DATE, "general", ""}:
        return _plain(_as_datetime(value) if isinstance(value, dt.timedelta) else value)
    if section.strip().lower() == LOCALE_DATE_TIME:
        moment = _as_datetime(value)
        return moment.strftime("%Y-%m-%d %H:%M")
    tokens = _tokens(_named_locale(section))
    if not _is_date(tokens):
        if isinstance(value, dt.timedelta):
            return _number(value.total_seconds() / 86400, code)
        return _plain(value)
    return _dated(value, tokens)


def _named_locale(section: str) -> str:
    """Excel's system formats, the long date and the long time, as the codes they stand for."""
    if "[$-F800]" in section.upper():
        return "dddd, mmmm d, yyyy"
    if "[$-F400]" in section.upper():
        return "h:mm:ss AM/PM"
    return section


def _as_datetime(value: dt.datetime | dt.date | dt.time | dt.timedelta) -> dt.datetime:
    if isinstance(value, dt.datetime):
        return value
    if isinstance(value, dt.date):
        return dt.datetime.combine(value, dt.time())
    if isinstance(value, dt.time):
        return dt.datetime.combine(EPOCH.date(), value)
    return EPOCH + value


def _dated(value: dt.datetime | dt.date | dt.time | dt.timedelta, tokens: list) -> str:
    moment = _as_datetime(value)
    span = value if isinstance(value, dt.timedelta) else moment - EPOCH
    runs = _runs(tokens)
    twelve = any(kind == "ampm" for kind, _ in runs)
    out: list[str] = []
    for index, (kind, piece) in enumerate(runs):
        if kind == "text":
            out.append(piece)
            continue
        if kind == "ampm":
            morning = moment.hour < 12
            if piece.upper() == "AM/PM":
                word = "AM" if morning else "PM"
            else:
                word = "A" if morning else "P"
            out.append(word.lower() if piece[0].islower() else word)
            continue
        if kind == "elapsed":
            letter, width = piece[1].lower(), len(piece) - 2
            seconds = int(span.total_seconds())
            amount = {"h": seconds // 3600, "m": seconds // 60, "s": seconds}[letter]
            out.append(str(amount).zfill(width))
            continue
        letter, width = piece[0].lower(), len(piece)
        if kind == "fraction":
            out.append("." + f"{moment.microsecond / 1e6:.{width}f}"[2:])
        elif letter == "y":
            out.append(str(moment.year) if width > 2 else f"{moment.year % 100:02}")
        elif letter == "m" and _minutes(runs, index):
            out.append(f"{moment.minute:02}" if width >= 2 else str(moment.minute))
        elif letter == "m":
            out.append(_month(moment.month, width))
        elif letter == "d":
            out.append(_day(moment, width))
        elif letter == "h":
            hour = (moment.hour % 12 or 12) if twelve else moment.hour
            out.append(f"{hour:02}" if width >= 2 else str(hour))
        elif letter == "s":
            out.append(f"{moment.second:02}" if width >= 2 else str(moment.second))
        else:
            out.append(piece)
    return "".join(out)


def _runs(tokens: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The date tokens as runs of one letter ("yyyy", "mm"), AM/PM, elapsed spans and the
    fraction of a second, everything else text."""
    runs: list[tuple[str, str]] = []
    text = "".join(piece if kind == "code" else "\0" for kind, piece in tokens)
    literals = iter(piece for kind, piece in tokens if kind == "text")
    index = 0
    while index < len(text):
        char = text[index]
        if char == "\0":
            runs.append(("text", next(literals)))
            index += 1
        elif char == "[":
            end = text.index("]", index)
            runs.append(("elapsed", text[index : end + 1]))
            index = end + 1
        elif text[index : index + 5].upper() == "AM/PM":
            runs.append(("ampm", text[index : index + 5]))
            index += 5
        elif text[index : index + 3].upper() == "A/P":
            runs.append(("ampm", text[index : index + 3]))
            index += 3
        elif char in _DATE_LETTERS:
            end = index
            while end < len(text) and text[end].lower() == char.lower():
                end += 1
            runs.append(("date", text[index:end]))
            index = end
        elif char == "." and index + 1 < len(text) and text[index + 1] == "0" and runs:
            end = index + 1
            while end < len(text) and text[end] == "0":
                end += 1
            runs.append(("fraction", "0" * (end - index - 1)))
            index = end
        else:
            runs.append(("text", char))
            index += 1
    return runs


def _minutes(runs: list[tuple[str, str]], index: int) -> bool:
    """Whether the m's at `index` are minutes: after an hour, or before a second."""
    before = [piece for kind, piece in runs[:index] if kind in {"date", "elapsed"}]
    after = [piece for kind, piece in runs[index + 1 :] if kind in {"date", "elapsed"}]
    after_hour = bool(before) and before[-1].strip("[]")[0].lower() == "h"
    before_second = bool(after) and after[0].strip("[]")[0].lower() == "s"
    return after_hour or before_second


def _month(month: int, width: int) -> str:
    name = MONTHS[month - 1]
    if width >= 5:
        return name[0]
    if width == 4:
        return name
    if width == 3:
        return name[:3]
    return f"{month:02}" if width == 2 else str(month)


def _day(moment: dt.datetime, width: int) -> str:
    if width >= 4:
        return DAYS[moment.weekday()]
    if width == 3:
        return DAYS[moment.weekday()][:3]
    return f"{moment.day:02}" if width == 2 else str(moment.day)
