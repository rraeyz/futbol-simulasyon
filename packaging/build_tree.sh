#!/bin/sh
# Kurulum paketine girecek dosyalari build/app altina kopyalar (veri, test ve git dosyalari haric).
set -eu
rm -rf build/app && mkdir -p build/app
cp -r src app config .streamlit packaging pyproject.toml uv.lock README.md .python-version build/app/
find build/app -name __pycache__ -prune -exec rm -rf {} +
