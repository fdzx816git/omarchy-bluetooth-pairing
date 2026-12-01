#!/usr/bin/env python3
"""Validate the plugin layout without needing Omarchy installed."""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
errors = []


def fail(message):
    errors.append(message)


def load_json(relative):
    path = ROOT / relative
    if not path.is_file():
        fail("missing file: %s" % relative)
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        fail("invalid JSON in %s: %s" % (relative, exc))
        return None


manifest = load_json("manifest.json")
if isinstance(manifest, dict):
    if manifest.get("schemaVersion") != 1:
        fail("schemaVersion must be 1")

    plugin_id = manifest.get("id")
    if not isinstance(plugin_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_.-]+", plugin_id):
        fail("id must look like 'author.plugin'")

    for field in ("name", "version", "author", "description"):
        if not isinstance(manifest.get(field), str) or not manifest[field].strip():
            fail("%s must be a non-empty string" % field)

    kinds = manifest.get("kinds")
    if not isinstance(kinds, list) or not kinds or not all(isinstance(k, str) for k in kinds):
        fail("kinds must be a non-empty list of strings")
        kinds = []

    entry_points = manifest.get("entryPoints")
    if not isinstance(entry_points, dict):
        fail("entryPoints must be an object")
        entry_points = {}

    for kind in kinds:
        value = entry_points.get(kind)
        if not isinstance(value, str) or not value.strip():
            fail("entryPoints.%s is missing" % kind)
            continue
        path = Path(value)
        if path.is_absolute() or ".." in path.parts:
            fail("entryPoints.%s must be a relative path inside the plugin" % kind)
        elif not (ROOT / path).is_file():
            fail("entryPoints.%s file does not exist: %s" % (kind, value))

    if "keepLoaded" in manifest and not isinstance(manifest["keepLoaded"], bool):
        fail("keepLoaded must be a boolean")

for required in ("README.md", "LICENSE", "scripts/bluetooth-agent.py", "i18n/en.json"):
    if not (ROOT / required).is_file():
        fail("missing file: %s" % required)

english = load_json("i18n/en.json")
if english is not None and not isinstance(english, dict):
    fail("i18n/en.json must contain a JSON object")

if errors:
    print("Manifest validation failed:", file=sys.stderr)
    for error in errors:
        print("  - %s" % error, file=sys.stderr)
    sys.exit(1)

print("OK: manifest and plugin files are valid")
