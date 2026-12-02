#!/usr/bin/env python3
"""BlueZ pairing agent with a Quickshell front end.

The agent registers itself with the KeyboardDisplay capability so BlueZ asks
for a PIN/passkey instead of silently using Just Works. Requests are sent to
the shell as JSON lines on stdout; the shell answers with JSON lines on stdin.

    {"type":"request","id":"...","mode":"pin|passkey|confirm|display",
     "device":"...","address":"...","code":"...","entered":0}
    {"id":"...","action":"submit","value":"1234"}   (or "cancel")
    {"type":"done","id":"..."}

Only the canonical JSON lines go to stdout. Diagnostics go to stderr.
"""

import json
import os
import re
import signal
import sys
import threading
import time
import unicodedata
import uuid

import dbus
from dbus.mainloop.glib import DBusGMainLoop
from dbus.service import Object, method
from gi.repository import GLib

BUS_NAME = "org.bluez"
ROOT_PATH = "/org/bluez"
AGENT_PATH = "/org/t7/BluetoothPairingAgent"
AGENT_IFACE = "org.bluez.Agent1"
MANAGER_IFACE = "org.bluez.AgentManager1"
CAPABILITY = "KeyboardDisplay"
REQUEST_TIMEOUT = 60
# The shell can show only one pairing dialog. Serialize requests instead of
# accumulating unbounded pending callbacks or replacing an active prompt.
MAX_PENDING_REQUESTS = 1

_lock = threading.Lock()
_pending = {}
_bus = None
_manager = None
LOG_PATH = os.environ.get("BT_PAIRING_LOG", "")


def log(message):
    """Optional diagnostics. Never log a PIN or a device name."""
    if not LOG_PATH:
        return
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as handle:
            handle.write("%s %s\n" % (time.strftime("%H:%M:%S"), message))
    except OSError:
        pass


def emit(message):
    """Write one JSON line for the QML side. Never let a dead reader kill us."""
    try:
        sys.stdout.write(json.dumps(message, separators=(",", ":")) + "\n")
        sys.stdout.flush()
    except (BrokenPipeError, OSError):
        pass


def clean(value, limit=80):
    """Device names come from Bluetooth: keep them plain and bounded."""
    text = "" if value is None else str(value)
    kept = []
    for char in text:
        if char.isspace():
            kept.append(" ")
        elif unicodedata.category(char)[0] != "C":
            kept.append(char)
    return re.sub(r"\s+", " ", "".join(kept)).strip()[:limit]


def device_info(path):
    name = address = ""
    try:
        proxy = _bus.get_object(BUS_NAME, str(path))
        props = dbus.Interface(proxy, "org.freedesktop.DBus.Properties")
        name = clean(props.Get("org.bluez.Device1", "Name"))
        address = clean(props.Get("org.bluez.Device1", "Address"), 20)
    except Exception as exc:
        print("agent: cannot read device properties: %s" % exc, file=sys.stderr)
    return name, address


def reject(reason="Canceled by user"):
    return dbus.exceptions.DBusException(reason, name="org.bluez.Error.Rejected")


def is_just_works_code(passkey):
    """BlueZ uses 000000 for a confirmation that needs no user input."""
    try:
        return int(passkey) == 0
    except (TypeError, ValueError):
        return False


def validate(mode, text):
    """Turn what the dialog returned into what BlueZ expects."""
    if mode == "pin":
        if not re.fullmatch(r"[!-~]{1,16}", text):
            raise ValueError("PIN must be 1-16 printable characters")
        return text
    if mode == "passkey":
        if not re.fullmatch(r"[0-9]{1,6}", text):
            raise ValueError("passkey must be 1-6 digits")
        return dbus.UInt32(int(text))
    return None


def ask(mode, device, reply, error, code="", entered=0):
    """Show a dialog and answer the D-Bus call when the shell replies."""
    with _lock:
        busy = len(_pending) >= MAX_PENDING_REQUESTS
    if busy:
        log("reject busy mode=%s" % mode)
        error(reject("Another pairing request is in progress"))
        return

    name, address = device_info(device)
    request_id = uuid.uuid4().hex
    with _lock:
        busy = len(_pending) >= MAX_PENDING_REQUESTS
        if not busy:
            _pending[request_id] = {
                "event": threading.Event(),
                "reply": reply,
                "error": error,
                "mode": mode,
                "created": time.monotonic(),
                "result": None,
            }
    if busy:
        log("reject busy mode=%s" % mode)
        error(reject("Another pairing request is in progress"))
        return

    log("ask %s id=%s" % (mode, request_id[:8]))
    emit({
        "type": "request",
        "id": request_id,
        "mode": mode,
        "device": name,
        "address": address,
        "code": code,
        "entered": int(entered),
    })
    GLib.timeout_add(100, settle, request_id)


def show_code(mode, device, code, entered=0):
    """Informational agent methods: show the code, do not block BlueZ."""
    name, address = device_info(device)
    emit({
        "type": "request",
        "id": uuid.uuid4().hex,
        "mode": mode,
        "device": name,
        "address": address,
        "code": code,
        "entered": int(entered),
    })


def settle(request_id):
    """Runs on the GLib main loop, so the D-Bus reply is thread-safe."""
    with _lock:
        request = _pending.get(request_id)
        if request is None:
            return False
        timed_out = time.monotonic() - request["created"] >= REQUEST_TIMEOUT
        if not request["event"].is_set() and not timed_out:
            return True
        result = request["result"] if request["event"].is_set() else {"action": "cancel"}
        del _pending[request_id]

    log("settle %s id=%s action=%s timeout=%s" % (
        request["mode"], request_id[:8], result.get("action"), timed_out))
    emit({"type": "done", "id": request_id})
    reply, error = request["reply"], request["error"]
    try:
        if result.get("action") != "submit":
            log("reject %s id=%s" % (request["mode"], request_id[:8]))
            error(reject())
            return False
        value = validate(request["mode"], str(result.get("value", "")))
        if value is None:
            log("reply void %s" % request["mode"])
            reply()
        else:
            log("reply value %s" % request["mode"])
            reply(value)
    except (ValueError, TypeError) as exc:
        print("agent: invalid response: %s" % exc, file=sys.stderr)
        log("invalid %s: %s" % (request["mode"], exc))
        error(reject(str(exc)))
    except Exception as exc:
        print("agent: cannot answer BlueZ: %s" % exc, file=sys.stderr)
        log("reply failed %s: %s" % (request["mode"], exc))
    return False


class PairingAgent(Object):
    def __init__(self, bus):
        super().__init__(bus, AGENT_PATH)

    @method(AGENT_IFACE, in_signature="", out_signature="")
    def Release(self):
        print("agent: released by BlueZ", file=sys.stderr)

    @method(AGENT_IFACE, in_signature="", out_signature="")
    def Cancel(self):
        with _lock:
            for request in _pending.values():
                request["result"] = {"action": "cancel"}
                request["event"].set()
        # The scheduled settle() on the GLib main loop rejects the D-Bus
        # request, removes it and emits a single "done" for each request.

    @method(AGENT_IFACE, in_signature="o", out_signature="s",
            async_callbacks=("reply", "error"))
    def RequestPinCode(self, device, reply, error):
        ask("pin", device, reply, error)

    @method(AGENT_IFACE, in_signature="o", out_signature="u",
            async_callbacks=("reply", "error"))
    def RequestPasskey(self, device, reply, error):
        ask("passkey", device, reply, error)

    @method(AGENT_IFACE, in_signature="ou", out_signature="",
            async_callbacks=("reply", "error"))
    def RequestConfirmation(self, device, passkey, reply, error):
        if is_just_works_code(passkey):
            log("auto-confirm Just Works")
            reply()
            return
        ask("confirm", device, reply, error, code="%06d" % int(passkey))

    @method(AGENT_IFACE, in_signature="os", out_signature="",
            async_callbacks=("reply", "error"))
    def DisplayPinCode(self, device, pincode, reply, error):
        show_code("display", device, clean(str(pincode), 16))
        reply()

    @method(AGENT_IFACE, in_signature="ouu", out_signature="",
            async_callbacks=("reply", "error"))
    def DisplayPasskey(self, device, passkey, entered, reply, error):
        if not is_just_works_code(passkey):
            show_code("display", device, "%06d" % int(passkey), entered)
        reply()

    @method(AGENT_IFACE, in_signature="o", out_signature="",
            async_callbacks=("reply", "error"))
    def RequestAuthorization(self, device, reply, error):
        # No code and no input requested: keep today's Just Works behaviour.
        reply()

    @method(AGENT_IFACE, in_signature="os", out_signature="",
            async_callbacks=("reply", "error"))
    def AuthorizeService(self, device, service, reply, error):
        reply()


def read_stdin():
    for line in sys.stdin:
        try:
            message = json.loads(line)
        except (ValueError, TypeError):
            continue
        if not isinstance(message, dict):
            continue
        request_id = str(message.get("id", ""))
        with _lock:
            request = _pending.get(request_id)
            if request is None:
                log("unknown response id=%s" % request_id[:8])
                continue
            log("stdin id=%s action=%s" % (request_id[:8], message.get("action")))
            request["result"] = message
            request["event"].set()


def main():
    global _bus, _manager

    DBusGMainLoop(set_as_default=True)
    _bus = dbus.SystemBus()
    PairingAgent(_bus)
    _manager = dbus.Interface(
        _bus.get_object(BUS_NAME, ROOT_PATH), MANAGER_IFACE)

    try:
        _manager.RegisterAgent(AGENT_PATH, CAPABILITY)
    except dbus.exceptions.DBusException as exc:
        # A previous instance may still be registered after a shell restart.
        print("agent: re-registering (%s)" % exc, file=sys.stderr)
        try:
            _manager.UnregisterAgent(AGENT_PATH)
        except dbus.exceptions.DBusException:
            pass
        _manager.RegisterAgent(AGENT_PATH, CAPABILITY)

    _manager.RequestDefaultAgent(AGENT_PATH)
    print("agent: default agent, capability %s" % CAPABILITY, file=sys.stderr)

    threading.Thread(target=read_stdin, daemon=True).start()

    loop = GLib.MainLoop()

    def stop():
        try:
            _manager.UnregisterAgent(AGENT_PATH)
        except dbus.exceptions.DBusException:
            pass
        loop.quit()
        return False

    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, stop)
    GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, stop)
    loop.run()


if __name__ == "__main__":
    main()
