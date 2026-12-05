#!/bin/sh
set -eu
python3 scripts/make_fixtures.py
npm run build
mkdir -p dist/lambda/backend dist/lambda/demo-docs
cp backend/cloud.py backend/dossier.py backend/fixtures.py backend/intelligence.py backend/rules.py backend/service.py dist/lambda/backend/
cp demo-docs/*.pdf dist/lambda/demo-docs/
cp -R "$(python3 -c 'from pathlib import Path; import pypdf; print(Path(pypdf.__file__).parent)')" dist/lambda/
