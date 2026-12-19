#!/usr/bin/env bash

set -euo pipefail

workspace_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
prototype_dir="$workspace_dir/outputs/vireal-wan-video-h5/prototype"
source_dir="$workspace_dir/src"
source_file="$source_dir/vireal-v1.2.html"
fallback_file="$prototype_dir/prototype_v1.1.html"
output_dir="$workspace_dir/dist/vireal-pages"
api_base_url="${VIREAL_API_BASE_URL:-}"
clerk_publishable_key="${VITE_CLERK_PUBLISHABLE_KEY:-}"
# Optional explicit installed compiler for hosts where the local binary cannot run.
# CI and deployment continue to use the lockfile's compiler by default.
esbuild_bin="${VIREAL_ESBUILD_BIN:-$workspace_dir/node_modules/.bin/esbuild}"
tailwind_bin="${VIREAL_TAILWIND_BIN:-$workspace_dir/node_modules/.bin/tailwindcss}"
release_commit="${VIREAL_RELEASE_COMMIT:-$(git -C "$workspace_dir" rev-parse HEAD 2>/dev/null || true)}"
creative_preview_only="${VIREAL_CREATIVE_PREVIEW_ONLY:-0}"

if [[ ! "$release_commit" =~ ^[0-9a-f]{40}$ ]]; then
  echo "VIREAL_RELEASE_COMMIT must identify the reviewed 40-character Git commit" >&2
  exit 1
fi

if [[ "$creative_preview_only" != "0" && "$creative_preview_only" != "1" ]]; then
  echo "VIREAL_CREATIVE_PREVIEW_ONLY must be 0 or 1" >&2
  exit 1
fi
release_name="v1.2-production"
if [[ "$creative_preview_only" == "1" ]]; then
  release_name="creative-preview"
fi

if [[ "$creative_preview_only" == "1" ]]; then
  # The preview is static: never embed a live API or an authentication key.
  api_base_url="https://preview.invalid"
  clerk_publishable_key=""
else
  if [[ -z "$api_base_url" ]]; then
    echo "VIREAL_API_BASE_URL is required, for example https://api.example.com" >&2
    exit 1
  fi
  if [[ -z "$clerk_publishable_key" ]]; then
    echo "VITE_CLERK_PUBLISHABLE_KEY is required" >&2
    exit 1
  fi
  if [[ ! "$clerk_publishable_key" =~ ^pk_(test|live)_ ]]; then
    echo "VITE_CLERK_PUBLISHABLE_KEY must be a Clerk publishable key" >&2
    exit 1
  fi
fi

api_base_url="${api_base_url%/}"
if [[ ! "$api_base_url" =~ ^https://[A-Za-z0-9.-]+(:[0-9]+)?$ ]]; then
  echo "VIREAL_API_BASE_URL must be an HTTPS origin without a path or query" >&2
  exit 1
fi

escaped_api_base_url="${api_base_url//&/\\&}"
escaped_api_base_url="${escaped_api_base_url//|/\\|}"
escaped_clerk_publishable_key="${clerk_publishable_key//&/\\&}"
escaped_clerk_publishable_key="${escaped_clerk_publishable_key//|/\\|}"

rm -rf "$output_dir"
mkdir -p "$output_dir"
mkdir -p "$output_dir/assets"
cp "$source_dir/media/pet-orange-source.jpg" "$output_dir/assets/"
cp "$source_dir/media/pet-orange-trial.mp4" "$output_dir/assets/"
if [[ "$creative_preview_only" == "0" ]]; then
  mkdir -p "$output_dir/fallback/v1.1"
fi

sed \
  -e "s|__VIREAL_API_BASE_URL__|$escaped_api_base_url|g" \
  -e "s|__VIREAL_BACKEND_MODE__|1|g" \
  -e "s|__VIREAL_CLERK_PUBLISHABLE_KEY__|$escaped_clerk_publishable_key|g" \
  -e "s|__VIREAL_RELEASE_COMMIT__|$release_commit|g" \
  -e "s|__VIREAL_CREATIVE_PREVIEW_ONLY__|$creative_preview_only|g" \
  -e "s|v1.2-production|$release_name|g" \
  "$source_file" > "$output_dir/index.html"

if [[ "$creative_preview_only" == "1" ]]; then
  grep -v '<script defer src="/assets/vireal-auth.js"></script>' "$output_dir/index.html" > "$output_dir/index.tmp"
  mv "$output_dir/index.tmp" "$output_dir/index.html"
  sed 's|/assets/vireal-app.js|/assets/creative-preview.js|' "$output_dir/index.html" > "$output_dir/index.tmp"
  mv "$output_dir/index.tmp" "$output_dir/index.html"
else
  sed \
    -e "s|__VIREAL_API_BASE_URL__|$escaped_api_base_url|g" \
    -e "s|__VIREAL_BACKEND_MODE__|1|g" \
    -e "s|__VIREAL_CLERK_PUBLISHABLE_KEY__|$escaped_clerk_publishable_key|g" \
    "$fallback_file" > "$output_dir/fallback/v1.1/index.html"

  "$esbuild_bin" "$prototype_dir/vireal-auth.js" \
    --bundle \
    --format=iife \
    --platform=browser \
    --minify \
    --outfile="$output_dir/assets/vireal-auth.js"
fi

app_entry="$source_dir/vireal-app.js"
app_output="$output_dir/assets/vireal-app.js"
if [[ "$creative_preview_only" == "1" ]]; then
  app_entry="$source_dir/creative-preview.js"
  app_output="$output_dir/assets/creative-preview.js"
fi

"$esbuild_bin" "$app_entry" \
  --bundle \
  --format=iife \
  --platform=browser \
  --minify \
  --outfile="$app_output"

awk '/<style>/{capture=1;next}/<\/style>/{capture=0}capture' \
  "$prototype_dir/prototype_v1.2.html" > "$output_dir/assets/vireal-v1.2.css"

"$esbuild_bin" "$source_dir/vireal-production.css" \
  --minify \
  --outfile="$output_dir/assets/vireal-production.css"

"$tailwind_bin" \
  --input "$workspace_dir/styles/vireal.css" \
  --output "$output_dir/assets/vireal.css" \
  --minify

cp "$prototype_dir/_headers" "$output_dir/_headers"
printf 'User-agent: *\nDisallow: /\n' > "$output_dir/robots.txt"

if grep -Eq '__VIREAL_API_BASE_URL__|__VIREAL_BACKEND_MODE__|__VIREAL_CLERK_PUBLISHABLE_KEY__|__VIREAL_RELEASE_COMMIT__|__VIREAL_CREATIVE_PREVIEW_ONLY__' "$output_dir/index.html"; then
  echo "Cloudflare Pages placeholders were not fully replaced" >&2
  exit 1
fi

echo "Built Cloudflare Pages site in $output_dir"
