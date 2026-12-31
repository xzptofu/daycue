"""Shared, bundled UI and service translations."""
import json
from pathlib import Path

DEFAULT = 'zh-CN'
LANGUAGES = {'zh-CN': 'Simplified Chinese', 'zh-TW': 'Traditional Chinese',
             'en': 'English', 'ja': 'Japanese'}
ROOT = Path(__file__).resolve().parent.parent / 'web' / 'locales'
MESSAGES = {lang: json.loads((ROOT / f'{lang}.json').read_text(encoding='utf-8'))
            for lang in LANGUAGES}


def tr(lang, key, **values):
    return MESSAGES.get(lang, MESSAGES[DEFAULT])[key].format(**values)
