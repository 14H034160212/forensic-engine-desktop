#!/usr/bin/env bash
# Install a local model for Deep staged reasoning. Fully local — nothing leaves the machine.
#
#   ./setup_local_model.sh qwen
#       Pull qwen2.5:32b from the Ollama registry (easiest; ~20 GB; needs a bigger GPU).
#
#   ./setup_local_model.sh bonsai /path/to/Ternary-Bonsai-27B-Q2_g64.gguf
#       Register Ternary Bonsai 27B (recommended for laptops / on-prem; ~7.6 GB; best quality/size).
#
# See README.md for details. On Windows, run the equivalent `ollama pull` / `ollama create` in PowerShell.
set -euo pipefail

die() { echo "ERROR: $*" >&2; exit 1; }

command -v ollama >/dev/null 2>&1 || die "Ollama is not installed. Get it from https://ollama.com/download then re-run."

choice="${1:-}"
case "$choice" in
  qwen)
    echo "[setup] pulling qwen2.5:32b from the Ollama registry ..."
    ollama pull qwen2.5:32b
    name="qwen2.5:32b"
    ;;
  bonsai)
    gguf="${2:-}"
    [ -n "$gguf" ] || die "Usage: $0 bonsai /path/to/Ternary-Bonsai-27B-Q2_g64.gguf"
    [ -f "$gguf" ] || die "GGUF not found: $gguf"
    case "$gguf" in
      *Q2_g64*) : ;;
      *) echo "[setup] WARNING: expected the Q2_g64 variant; other ternary builds (Q2_0/PQ2_0) need a custom llama.cpp fork and will not load in stock Ollama." >&2 ;;
    esac
    tmpmf="$(mktemp)"
    trap 'rm -f "$tmpmf"' EXIT
    {
      echo "FROM $gguf"
      echo "PARAMETER num_ctx 16384"
      echo "PARAMETER temperature 0.2"
    } > "$tmpmf"
    echo "[setup] registering bonsai27b from $gguf ..."
    if ! ollama create bonsai27b -f "$tmpmf"; then
      die "ollama create failed. If the error mentions an unsupported tensor / invalid file magic, update Ollama to the latest (https://ollama.com/download) and retry — the ternary build needs a recent Ollama."
    fi
    name="bonsai27b"
    ;;
  *)
    die "Usage: $0 {qwen | bonsai /path/to/Ternary-Bonsai-27B-Q2_g64.gguf}"
    ;;
esac

echo "[setup] verifying $name responds ..."
if ollama run "$name" "Reply with exactly: OK" >/dev/null 2>&1; then
  echo "[setup] DONE: '$name' is installed. In the app, pick it in the Model dropdown and tick 'Deep staged reasoning'."
else
  echo "[setup] '$name' registered but a test prompt did not return cleanly; try 'ollama run $name' manually." >&2
fi
