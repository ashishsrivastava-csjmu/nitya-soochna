#!/usr/bin/env bash
# Build the dashboard into python_backend/dist (Linux/macOS). Windows: build_ui.bat
set -e
cd "$(dirname "$0")"
ESBUILD="${ESBUILD:-node_modules/.bin/esbuild}"
command -v "$ESBUILD" >/dev/null 2>&1 || ESBUILD=/opt/npm-tools/node_modules/.bin/esbuild
STAMP=$(date +%Y%m%d%H%M%S)
rm -rf python_backend/dist && mkdir -p python_backend/dist/assets
cp public/csjmu-logo-main.png python_backend/dist/
"$ESBUILD" src/main.tsx --bundle --minify --format=esm --target=es2020 --jsx=automatic \
  --loader:.png=file --loader:.svg=dataurl --define:process.env.NODE_ENV='"production"' \
  --drop:console --drop:debugger --outfile="python_backend/dist/assets/index-$STAMP.js"
cat > python_backend/dist/index.html <<HTML
<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>नित्य सूचना · Nitya Soochna</title>
    <link rel="icon" href="/csjmu-logo-main.png" />
    <script type="module" src="/assets/index-$STAMP.js"></script>
    <link rel="stylesheet" href="/assets/index-$STAMP.css">
  </head>
  <body>
    <div id="root"></div>
  </body>
</html>
HTML
echo "Dashboard built: python_backend/dist (index-$STAMP)"
