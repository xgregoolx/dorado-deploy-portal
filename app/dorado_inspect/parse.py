"""Parseurs de sorties CLI OceanStor, alignés sur cliUtil.py de SmartKit.

- horizontal() : tableau à colonnes (ligne d'en-tête puis ligne de tirets) -> liste de dicts
- vertical()   : blocs « clé : valeur » séparés par des lignes de tirets -> liste de dicts
- section()    : portion de sortie qui suit un marqueur (« Controller: »…)
"""
import re

CLI_RET_END_FLAG = ":/>"
CMD_SUCCESS = "Command executed successfully"

_HEADLINE = re.compile(r"^\s*-+(\s+-+)*\s*$")
_SPLIT = re.compile(r"\s*-+\s*")


def no_record(text):
    """Équivalent de cliUtil.queryResultWithNoRecord : la commande a réussi sans rien lister."""
    return re.search(CMD_SUCCESS, text, re.IGNORECASE) is not None


def horizontal(text):
    lines = text.splitlines()
    idx = next((i for i, l in enumerate(lines) if _HEADLINE.search(l)), None)
    if idx is None or idx == 0 or idx >= len(lines) - 1:
        return []
    headline, title = lines[idx], lines[idx - 1]

    # Colonnes délimitées par les groupes de tirets, comme cliUtil.getHorizontalCliRet.
    spans, pos = [], 0
    while pos <= len(headline):
        m = _SPLIT.search(headline, pos)
        if not m:
            break
        spans.append((pos, m.end()))
        pos = m.end()

    keys = []
    for a, b in spans:
        key = title[a:b].strip()
        if key in keys:
            key += "_" + str(sum(1 for k in keys if k.startswith(key + "_")) + 1)
        keys.append(key)

    min_len = spans[-1][0]
    rows = []
    for line in lines[idx + 1:]:
        if CLI_RET_END_FLAG in line:
            break
        if _HEADLINE.search(line) or not line.strip() or len(line) <= min_len:
            continue
        rows.append({k: line[a:b].strip() for k, (a, b) in zip(keys, spans)})
    return rows


def vertical(text):
    rows, cur = [], {}
    for line in text.splitlines():
        if CLI_RET_END_FLAG in line:
            break
        if re.match(r"^-+\r?$", line):
            rows.append(dict(cur))
            cur.clear()
        fields = line.split(":")
        if len(fields) < 2:
            continue
        key = fields[0].strip()
        value = ":".join(fields[1:]).strip()
        if key in cur:
            key += "_" + str(sum(1 for k in cur if k.startswith(key + "_")) + 1)
        cur.setdefault(key, value)
    if cur:
        rows.append(dict(cur))
    return rows


def section(text, mark):
    """Équivalent de cliUtil.getSplitedCliRet."""
    parts = text.split(mark)
    if len(parts) < 2:
        return ""
    chunk = parts[1]
    m = re.search(r"^.*:(/>)*\r?$", chunk, re.MULTILINE)
    if m:
        chunk = chunk[:m.start()]
    return chunk if chunk.strip() else ""


def nonstandard(text):
    """Équivalent de cliUtil.getHorizontalNostandardCliRet : colonnes non alignées.

    Chaque ligne est découpée sur les doubles espaces ; elle n'est gardée que si elle donne
    exactement autant de valeurs que d'en-têtes.
    """
    lines = text.splitlines()
    idx = next((i for i, l in enumerate(lines) if _HEADLINE.search(l)), None)
    if idx is None or idx == 0 or idx >= len(lines) - 1:
        return []
    headline, title = lines[idx], lines[idx - 1]
    spans, pos = [], 0
    while pos <= len(headline):
        m = _SPLIT.search(headline, pos)
        if not m:
            break
        spans.append((pos, m.end()))
        pos = m.end()
    keys = []
    for a, b in spans:
        key = title[a:b].strip()
        if key in keys:
            key += "_" + str(str(keys).count(key + "_") + 1)
        keys.append(key)
    rows = []
    for line in lines[idx + 1:]:
        if CLI_RET_END_FLAG in line:
            break
        if re.search(r"^-+(\s+-+)*\s*$", line) or not line.strip():
            continue
        vals = [v.strip() for v in line.strip().split("  ") if v != ""]
        if len(vals) == len(keys):
            rows.append(dict(zip(keys, vals)))
    return rows


def is_engine(value):
    return "ENG" in value or "CTE" in value


def is_engine0(value):
    return "ENG0" in value or "CTE0" in value


_UNITS = {"B": 1.0 / 1024 ** 3, "KB": 1.0 / 1024 ** 2, "MB": 1.0 / 1024, "GB": 1.0, "TB": 1024.0, "PB": 1024.0 ** 2}


def to_gb(value):
    """« 12.345TB » -> 12641.28 (Go) ; None si illisible (common.changUnit2GBDecimal)."""
    m = re.match(r"^\s*([\d.]+)\s*([KMGTP]?B)\s*$", value or "", re.I)
    if not m:
        return None
    return float(m.group(1)) * _UNITS[m.group(2).upper()]
