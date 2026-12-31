#!/bin/bash
# Local Apple Silicon build. Run npm ci before invoking this script.
set -eu
cd "$(dirname "$0")/.."
export NG_CLI_ANALYTICS=false
export PYINSTALLER_CONFIG_DIR="$PWD/.tmp/pycache"
mkdir -p .tmp/helper
if [ -z "${DAYCUE_PYTHON:-}" ]; then
  python3 -m venv .tmp/venv
  DAYCUE_PYTHON="$PWD/.tmp/venv/bin/python"
  "$DAYCUE_PYTHON" -m pip install -r assistant/requirements.txt pyinstaller==6.22.3
fi
(cd assistant && "$DAYCUE_PYTHON" -m unittest)
"$DAYCUE_PYTHON" -m PyInstaller --noconfirm --onedir --name daycue-assistant \
  --add-data "$PWD/assistant/web/locales:web/locales" --specpath .tmp/helper \
  --workpath .tmp/helper/build --distpath .tmp/worker assistant/worker.py
npm run electron:build
npm run prebuild
node_modules/.bin/ng build --configuration production
node_modules/.bin/electron-builder --config daycue-builder.yml --mac --arm64 --dir --publish never
app=.tmp/daycue-mac/mac-arm64/Daycue.app
codesign --force --deep --sign - "$app"
codesign --verify --deep --strict "$app"
echo "$app"
