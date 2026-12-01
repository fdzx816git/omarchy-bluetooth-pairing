# Bluetooth PIN Pairing

[![Validate](https://github.com/fdzx816git/omarchy-bluetooth-pairing/actions/workflows/validate.yml/badge.svg)](https://github.com/fdzx816git/omarchy-bluetooth-pairing/actions/workflows/validate.yml)

An Omarchy shell **service** plugin that gives Bluetooth pairing a dialog for
PINs, passkeys and displayed codes. It works with the Bluetooth widget you
already use (`omarchy.bluetooth`, Bluetooth Monitor, `bluetoothctl`): nothing in
those panels is changed or replaced.

## Why

Omarchy starts `bt-agent -c NoInputNoOutput`, which auto-accepts Just Works and
cannot answer devices that ask the host for a PIN or passkey. This plugin
registers its own BlueZ agent with the **KeyboardDisplay** capability and makes
it the default agent while the shell is running. The stock agent stays
registered as a fallback.

- Devices that do not need a PIN keep pairing exactly as before — the agent
  approves plain authorization requests silently.
- `RequestPinCode` / `RequestPasskey` open a small dialog with a code field.
- `RequestConfirmation` shows the six-digit code with **Confirm / Cancel**.
- `DisplayPasskey` / `DisplayPinCode` show the code; the banner closes after
  12 seconds or on a click.
- **Esc** or **Cancel** rejects the request and leaves the device unpaired.

## how it works

`scripts/bluetooth-agent.py` (Python standard library plus `dbus-python`,
installed on Omarchy) exports `org.bluez.Agent1` on the system bus and talks to
`Service.qml` with newline-delimited JSON over stdin/stdout. No network access,
no files outside the plugin, and the PIN is never passed as a command-line
argument. The QML side draws one modal shell overlay with themed `qs.Ui`
components; device names are shown as plain text.

Strings follow the shell language (`i18n/en.json`, `i18n/pl.json`, falling back
to English for the other languages).

## Install

```sh
omarchy plugin add https://github.com/fdzx816git/omarchy-bluetooth-pairing.git --enable
```

`omarchy plugin add` validates the manifest, rescans plugins and then enables
the service, so the freshly cloned plugin is already known to the running
shell. Add `--yes` to skip the confirmation prompts in scripts.

If you cloned manually instead, rescan before enabling:

```sh
omarchy-shell shell rescanPlugins
omarchy plugin enable t7.bluetooth-pairing
```

If the plugin is already in place, just run `omarchy plugin enable t7.bluetooth-pairing`.

The service starts with the shell. Pair as usual from the Bluetooth panel;
when BlueZ asks for a code, the dialog appears.

## Uninstall

```sh
omarchy plugin disable t7.bluetooth-pairing
rm -rf ~/.config/omarchy/plugins/t7.bluetooth-pairing
```

Disabling unregisters the agent and restores the stock `bt-agent` behavior on
the next shell restart. No Omarchy configuration is modified: enabling only
adds the plugin id to `~/.config/omarchy/shell.json`.

## Development

```sh
omarchy plugin validate .
python3 tests/check_manifest.py
python3 -m unittest discover -s tests
```

Saving plugin code reloads it automatically. `omarchy restart shell` forces a
full restart.

## GitHub automation

No OpenCode or local machine is needed:

- **Validate** runs on every push, pull request and manual dispatch. It checks
  the manifest and required files, compiles the Python agent, and runs the unit
  tests.
- **Release** runs when a `v*` tag is pushed (or on manual dispatch). It repeats
  the checks and attaches `t7.bluetooth-pairing.tar.gz` to the GitHub release.

The CI runners install `python3-dbus` and `python3-gi`, the only Python
bindings the agent needs.
