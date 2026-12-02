#!/usr/bin/env python3
"""Create safe Github Release assets; does not upload or access private files."""
import hashlib
import json
import zipfile
from pathlib import Path
import updater

HERE=Path(__file__).resolve().parent
OUT=HERE/'release_assets'

def main():
    OUT.mkdir(exist_ok=True)
    version=updater.read_version(HERE)
    files = sorted(x for x in updater.ALLOWED if (HERE/x).is_file())
    archive=OUT/updater.ARCHIVE_NAME
    with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED) as zipf:
        for name in files:
            zipf.write(HERE/name,name)
    manifest={'version':version,'archive':updater.ARCHIVE_NAME,
              'sha256':hashlib.sha256(archive.read_bytes()).hexdigest()}
    (OUT/updater.MANIFEST_NAME).write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf8')
    print('Релиз',version,'готов:',OUT)
    print('Загрузите в GitHub Release ОБА файла: manifest.json и ek_news_bot_update.zip')
    print('Секреты .env и файл базы в релиз НЕ входят.')

if __name__=='__main__':
    main()
