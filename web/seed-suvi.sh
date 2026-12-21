#!/bin/sh
# If the SUVI volume is empty, copy the seed stills baked into the image.
# A later ingest run overwrites those files. nginx's own entrypoint runs
# every script in /docker-entrypoint.d before the server starts.
set -e
dest=/usr/share/nginx/html/suvi
seed=/opt/suvi-seed
mkdir -p "$dest"
if [ ! -f "$dest/metadata.json" ]; then
  cp "$seed/"*.png "$dest/"
  cp "$seed/metadata.json" "$dest/"
fi
