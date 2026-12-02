#!/usr/bin/env python3
"""Verified GitHub Release updater for a user-owned EKNewsBot repository.

Only the paired Telegram chat may request an update from the running bot.
No updates work until a release repository is configured. The code does not
fetch, run, or auto-approve scripts from RSS/news or arbitrary Telegram links.
Python 3.9+, standard library only. Never copies .env or SQLite from releases.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
VERSION_FILE = 'VERSION'
ARCHIVE_NAME = 'ek_news_bot_update.zip'
MANIFEST_NAME = 'manifest.json'
ALLOWED = {
    'VERSION', 'news_bot.py', 'impact_engine.py', 'updater.py',
    'test_news_bot.py', 'README_RU.md', 'historical_events.csv',
    'source_catalog.csv', '.env.example', 'install_once.sh', 'package_release.py',
    'macro_surprise.py', 'macro_surprises_template.csv',
}
MAX_ARCHIVE_BYTES = 2_500_000
MAX_TOTAL_BYTES = 6_000_000


class UpdateError(Exception):
    pass


def version_tuple(version):
    if not re.fullmatch(r'\d+\.\d+\.\d+', str(version)):
        raise UpdateError('Некорректный номер версии (ожидаем X.Y.Z).')
    return tuple(int(v) for v in str(version).split('.'))


def repo_parts(repo):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}', repo or ''):
        raise UpdateError('Укажите GitHub репозиторий как ВЛАДЕЛЕЦ/НАЗВАНИЕ.')
    owner, name = repo.split('/', 1)
    if name in ('.', '..') or name.endswith('.git') and len(name)<5:
        raise UpdateError('Некорректное название репозитория.')
    return owner, name


def release_url(repo, name):
    owner, name_repo = repo_parts(repo)
    if name not in (MANIFEST_NAME, ARCHIVE_NAME):
        raise UpdateError('Неподдерживаемый файл обновления.')
    return f'https://github.com/{owner}/{name_repo}/releases/latest/download/{name}'


def read_version(root=HERE):
    path = root / VERSION_FILE
    return path.read_text(encoding='utf-8').strip() if path.exists() else '0.0.0'


def get_bytes(url, limit):
    request = urllib.request.Request(url, headers={'User-Agent': 'EKNewsBot-Updater/4.0'})
    with urllib.request.urlopen(request, timeout=16) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise UpdateError('Файл обновления превышает безопасный лимит размера.')
    return data


def validate_manifest(manifest):
    if not isinstance(manifest, dict):
        raise UpdateError('Некорректный manifest.json.')
    version_tuple(manifest.get('version'))
    if manifest.get('archive') != ARCHIVE_NAME:
        raise UpdateError('Некорректное имя архива.')
    if not re.fullmatch(r'[a-f0-9]{64}', manifest.get('sha256','')):
        raise UpdateError('Некорректная контрольная сумма SHA256.')
    return manifest


def check_update(repo, root=HERE):
    current = read_version(root)
    repo_parts(repo)
    manifest = validate_manifest(json.loads(get_bytes(release_url(repo, MANIFEST_NAME), 30_000)))
    return {'current': current, 'latest': manifest['version'],
            'available': version_tuple(manifest['version']) > version_tuple(current),
            'manifest': manifest}


def extract_release(blob, folder, expected_version):
    """Allow-listed top-level ordinary files only; reject symlinks, dot-secrets and bombs."""
    total = 0
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        names = [i.filename for i in archive.infolist() if not i.is_dir()]
        if len(names) != len(set(names)):
            raise UpdateError('Повторяющиеся имена файлов в архиве.')
        if not {'news_bot.py', 'impact_engine.py', 'updater.py', 'test_news_bot.py', 'VERSION'}.issubset(names):
            raise UpdateError('В архиве отсутствуют обязательные файлы.')
        for info in archive.infolist():
            if info.is_dir():
                raise UpdateError('В архиве есть лишние каталоги.')
            if info.filename not in ALLOWED:
                raise UpdateError('Запрещённый файл в релизе: ' + info.filename)
            if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                raise UpdateError('В архиве обнаружена символическая ссылка.')
            total += info.file_size
            if total > MAX_TOTAL_BYTES:
                raise UpdateError('Распакованные файлы слишком велики.')
            (folder / info.filename).write_bytes(archive.read(info))
    if read_version(folder) != expected_version:
        raise UpdateError('Версия внутри архива не совпадает с manifest.')
    return names


def install_update(repo, root=HERE):
    """Backup old code; offline test new code; install. No restart is done here."""
    info = check_update(repo, root)
    if not info['available']:
        return {'updated': False, 'version': info['current']}
    blob = get_bytes(release_url(repo, ARCHIVE_NAME), MAX_ARCHIVE_BYTES)
    digest = hashlib.sha256(blob).hexdigest()
    if digest != info['manifest']['sha256']:
        raise UpdateError('SHA256 не совпадает — обновление остановлено.')
    with tempfile.TemporaryDirectory(prefix='eknews_update_') as temporary:
        stage = Path(temporary) / 'stage'
        backup = Path(temporary) / 'backup'
        stage.mkdir()
        backup.mkdir()
        names = extract_release(blob, stage, info['latest'])
        test = subprocess.run([sys.executable, 'test_news_bot.py'], cwd=stage,
                              capture_output=True, text=True, timeout=40,
                              env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
        if test.returncode != 0:
            raise UpdateError('Новая версия не прошла тесты: ' + (test.stderr or test.stdout)[-300:])
        existed = {name for name in names if (root / name).exists()}
        for name in existed:
            shutil.copy2(root / name, backup / name)
        installed = []
        try:
            for name in names:
                os.replace(stage / name, root / name)
                installed.append(name)
        except Exception:
            for name in installed:
                if name in existed:
                    shutil.copy2(backup / name, root / name)
                else:
                    (root / name).unlink(missing_ok=True)
            raise UpdateError('Ошибка копирования обновления: старые файлы восстановлены.')
    return {'updated': True, 'version': info['latest']}


def main():
    repo = os.environ.get('UPDATE_REPO','').strip()
    if not repo:
        print('Источника обновлений пока нет. Нужен ваш GitHub репозиторий с Releases.')
        return 2
    try:
        if len(sys.argv) > 1 and sys.argv[1] == '--install':
            result = install_update(repo)
            print('Обновление:', result)
        else:
            result = check_update(repo)
            print('Установленная версия:', result['current'])
            print('Последняя опубликованная:', result['latest'])
            print('Обновление доступно:', 'ДА' if result['available'] else 'НЕТ')
        return 0
    except Exception as e:
        print('Ошибка обновления:', e)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
