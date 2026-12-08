"""Conservative static preview of a small subset of noname ZIP files.

Never imports or executes JavaScript, extracts files, or trusts archive paths.
"""
import ast
import io
import re
import zipfile

MAX_ZIP = 5_000_000
MAX_TEXT = 4_000_000
MAX_FILES = 100
_STR = r'''(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')'''
_ENTRY = re.compile(rf'''(?:^|[{{,\n])\s*["']?([A-Za-z0-9_]+)["']?\s*:\s*\[\s*({_STR})\s*,\s*({_STR})\s*,\s*(\d+)\s*,\s*\[([^\]]*)\]''', re.MULTILINE)
_TRANSLATION = re.compile(rf'''(?:^|[{{,\n])\s*["']?([A-Za-z0-9_]+)["']?\s*:\s*({_STR})\s*(?=,|\n|}})''', re.MULTILINE)
_SKILL = re.compile(_STR)
_FACTIONS = {"wei": "魏", "shu": "蜀", "wu": "吴", "qun": "群"}


def _string(value):
    try:
        result = ast.literal_eval(value)
        return result if isinstance(result, str) else None
    except (ValueError, SyntaxError):
        return None


def preview_noname_zip(payload):
    if not payload or len(payload) > MAX_ZIP:
        raise ValueError("ZIP 必须在 1 字节至 5 MB 内")
    try:
        archive = zipfile.ZipFile(io.BytesIO(payload))
        with archive:
            files = [i for i in archive.infolist() if not i.is_dir() and i.filename.lower().endswith('.js')]
            if len(files) > MAX_FILES or sum(i.file_size for i in files) > MAX_TEXT:
                raise ValueError("ZIP 内 JavaScript 文件数量或解压大小超限")
            texts = [archive.read(i).decode('utf-8-sig') for i in files]
    except (zipfile.BadZipFile, UnicodeDecodeError, RuntimeError, NotImplementedError) as exc:
        raise ValueError("ZIP 无效或包含无法读取的 UTF-8 JavaScript") from exc
    translations = {}
    entries = []
    for text in texts:
        for key, value in _TRANSLATION.findall(text):
            value = _string(value)
            if value is not None:
                translations.setdefault(key, value)
        entries.extend(_ENTRY.findall(text))
    heroes, skipped = [], 0
    for key, gender_raw, faction_raw, hp_raw, skills_raw in entries:
        faction = _FACTIONS.get(_string(faction_raw))
        gender = _string(gender_raw)
        if skills_raw.strip() and not re.fullmatch(rf'\s*{_STR}(?:\s*,\s*{_STR})*\s*,?\s*', skills_raw):
            skipped += 1
            continue
        skill_ids = [_string(value) for value in _SKILL.findall(skills_raw)]
        name = translations.get(key)
        if gender not in ('male', 'female') or not faction or not name or not 1 <= int(hp_raw) <= 8 or len(skill_ids) > 12 or any(not s or not translations.get(s) or not translations.get(s + '_info') for s in skill_ids):
            skipped += 1
            continue
        hero_id = 'custom_' + key.lower()
        if len(hero_id) > 48:
            skipped += 1
            continue
        heroes.append({"id": hero_id, "name": name, "faction": faction, "sex": gender, "max_hp": int(hp_raw),
                       "skills": [{"name": translations[s], "description": translations[s + '_info'],
                                   "implementation_status": "data_only"} for s in skill_ids]})
    if len(heroes) > 100:
        raise ValueError("识别超过 100 名武将，请拆分扩展包")
    return {"heroes": heroes, "skipped": skipped, "files": len(files)}
