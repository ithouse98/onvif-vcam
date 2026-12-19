"""Baresip-backed virtual speaker and Windows-hosted softphone for Sipelia."""

import json
import os
import re
import secrets
import socket
import subprocess
import tempfile
import threading
import time
from collections import deque
from pathlib import Path
from urllib.parse import quote

from .util import NO_WINDOW

ROLES = ("speaker", "phone")
ENGINE_NAME = "baresip.exe" if os.name == "nt" else "baresip"
CODECS = ("PCMA", "PCMU")


def validate(role, body, previous):
    if not isinstance(body, dict):
        raise ValueError("Expected a SIP profile object")
    host = body.get("host", "")
    extension = body.get("extension", "")
    password = body.get("password") or previous.get("password", "")
    enabled = body.get("enabled", False)
    port = body.get("port", 5060)
    mode = body.get("mode", "paging") if role == "speaker" else "phone"
    codec = body.get("codec", "PCMA")
    if not isinstance(host, str) or len(host) > 253 or (
            host and not all(re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label)
                             for label in host.split("."))):
        raise ValueError("Use an IPv4 address or DNS name for Sipelia Server")
    if not isinstance(extension, str) or (extension and not re.fullmatch(r"[0-9]{1,20}", extension)):
        raise ValueError("SIP extension must contain 1–20 digits")
    if not isinstance(password, str) or (password and not re.fullmatch(r"[!-:<-~]{1,128}", password)):
        raise ValueError("SIP password must use 1–128 printable ASCII characters without spaces or semicolons")
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid SIP port")
    if type(enabled) is not bool or mode not in ("paging", "echo", "phone") or codec not in CODECS:
        raise ValueError("Invalid SIP profile settings")
    if role == "speaker" and mode == "phone":
        raise ValueError("Invalid speaker mode")
    if enabled and not (host and extension and password):
        raise ValueError("Server, extension and password are required")
    return dict(host=host, extension=extension, password=password, enabled=enabled,
                port=port, mode=mode, codec=codec)


def send_frame(sock, command, params="", token=None):
    data = json.dumps(dict(command=command, params=params, token=token or secrets.token_hex(12))).encode()
    sock.sendall(str(len(data)).encode() + b":" + data + b",")


def frames(sock, stop):
    buffer = bytearray()
    while not stop.is_set():
        try:
            chunk = sock.recv(8192)
        except socket.timeout:
            continue
        if not chunk:
            return
        buffer.extend(chunk)
        while (colon := buffer.find(b":")) >= 0:
            length = int(buffer[:colon])
            end = colon + length + 1
            if not 0 <= length <= 262144:
                raise ValueError("Invalid SIP control frame size")
            if len(buffer) <= end:
                break
            if buffer[end] != 44:
                raise ValueError("Invalid SIP control frame terminator")
            yield json.loads(buffer[colon + 1:end])
            del buffer[:end + 1]
        if len(buffer) > 262160:
            raise ValueError("SIP control frame exceeds limit")


class Endpoint:
    def __init__(self, executable, config):
        self.executable = executable
        self.config = config
        self.stop = threading.Event()
        self.lock = threading.RLock()
        self.sock = None
        self.registration = "starting"
        self.call = "idle"
        self.peer = ""
        self.events = deque(maxlen=16)
        self.thread = threading.Thread(target=self.run, name="sip-" + config["mode"], daemon=True)

    @property
    def domain(self):
        return f'{self.config["host"]}:{self.config["port"]}'

    def record(self, event, detail=""):
        self.events.appendleft(dict(event=event, detail=str(detail)[:160], time=time.time()))

    def state(self):
        with self.lock:
            return dict(registration=self.registration, call=self.call, peer=self.peer,
                        events=list(self.events))

    def command(self, command, params=""):
        with self.lock:
            if not self.sock:
                raise ValueError("SIP endpoint is starting or disconnected")
            try:
                send_frame(self.sock, command, params)
            except OSError as exc:
                raise ValueError("SIP endpoint disconnected") from exc

    def phone_action(self, action, body):
        with self.lock:
            if action == "call":
                number = body.get("number") if isinstance(body, dict) else None
                if not isinstance(number, str) or not re.fullmatch(r"[0-9*#]{1,32}", number):
                    raise ValueError("Enter a SIP extension")
                if self.registration != "registered" or self.call != "idle":
                    raise ValueError("Register the phone and end the current call before dialing")
                self.command("dialdir", f"sip:{quote(number, safe='*')}@{self.domain} audio=sendrecv video=inactive")
                self.call, self.peer = "dialing", number
            elif action == "answer" and self.call == "incoming":
                self.command("acceptdir", "audio=sendrecv video=inactive")
            elif action == "hangup" and self.call != "idle":
                self.command("hangup")
            else:
                raise ValueError("This action is unavailable in the current call state")

    def update(self, message, registration_token):
        with self.lock:
            event = message.get("type")
            if message.get("token") == registration_token:
                # The REGISTER response can arrive before the local control socket connects.
                result = re.sub(r"\x1b\[[0-9;]*m", "", message.get("data", ""))
                if self.registration == "registering" and re.search(r"\bOK\b", result):
                    self.registration = "registered"
                    self.record("registered")
            elif message.get("response") and not message.get("ok"):
                self.record("command_failed", message.get("data", ""))
                if self.call == "dialing":
                    self.call, self.peer = "idle", ""
            if event in ("REGISTER_OK", "REGISTER_FAIL", "UNREGISTERING"):
                self.registration = {"REGISTER_OK": "registered", "REGISTER_FAIL": "failed",
                                     "UNREGISTERING": "registering"}[event]
                self.record(self.registration, message.get("param") or "")
            if event in ("CALL_INCOMING", "CALL_OUTGOING", "CALL_ESTABLISHED", "CALL_CLOSED"):
                self.call = {"CALL_INCOMING": "incoming", "CALL_OUTGOING": "dialing",
                             "CALL_ESTABLISHED": "connected", "CALL_CLOSED": "idle"}[event]
                self.peer = "" if self.call == "idle" else str(message.get("peeruri") or self.peer)[:160]
                self.record(event, self.peer or message.get("param") or "")
                if event == "CALL_INCOMING" and self.config["mode"] == "paging":
                    self.command("acceptdir", "audio=recvonly video=inactive")

    def run(self):
        proc = None
        try:
            with tempfile.TemporaryDirectory(prefix="vcam-sip-") as tmp:
                try:
                    with socket.socket() as probe:
                        probe.bind(("127.0.0.1", 0))
                        port = probe.getsockname()[1]
                    secret = secrets.token_hex(32)
                    cfg = self.config
                    mode = cfg["mode"]
                    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
                        route.connect((cfg["host"], cfg["port"]))
                        local_ip = route.getsockname()[0]
                    modules = "module wasapi\n"
                    if mode == "echo":
                        modules = "module aubridge\naudio_source aubridge,none\naudio_player aubridge,none\n"
                    else:
                        modules += "audio_source wasapi,default\naudio_player wasapi,default\n"
                    config = (f"sip_transports udp\nsip_listen {local_ip}:0\ncall_max_calls 1\n"
                              "filter_registrar udp\n"
                              f"ctrl_tcp_listen 127.0.0.1:{port}\nctrl_tcp_secret {secret}\n"
                              "module g711\nmodule auconv\nmodule auresamp\n" + modules +
                              "module_app menu\nmodule_app ctrl_tcp\nmodule_app account\n" +
                              ("module_app echo\n" if mode == "echo" else ""))
                    account = (f'<sip:{cfg["extension"]}@{self.domain};transport=udp>'
                               f';auth_user={cfg["extension"]};auth_pass={cfg["password"]}'
                               f';audio_codecs={cfg["codec"]},{CODECS[1-CODECS.index(cfg["codec"])]}'
                               ';regint=120;answermode=manual;check_origin=yes\n')
                    Path(tmp, "config").write_text(config, encoding="utf-8")
                    Path(tmp, "accounts").write_text(account, encoding="utf-8")
                    proc = subprocess.Popen([str(self.executable), "-4", "-n", local_ip, "-f", tmp,
                                             "-p", str(self.executable.parent / "sounds")],
                                            cwd=self.executable.parent,
                                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
                    self.connect(proc, port, secret)
                finally:
                    if proc and proc.poll() is None:
                        try:
                            proc.wait(timeout=1)
                        except subprocess.TimeoutExpired:
                            proc.terminate()
                            proc.wait(timeout=5)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            if not self.stop.is_set():
                with self.lock:
                    self.registration, self.call, self.peer = "error", "idle", ""
                    self.record("engine_error", exc)

    def connect(self, proc, port, secret):
        deadline = time.monotonic() + 8
        while not self.stop.is_set():
            if proc.poll() is not None:
                raise ValueError(f"Baresip exited with code {proc.returncode}")
            try:
                control = socket.create_connection(("127.0.0.1", port), timeout=0.25)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise ValueError("Baresip control socket did not start")
                self.stop.wait(0.05)
        else:
            return
        with control:
            with self.lock:
                self.registration = "registering"
                send_frame(control, "reginfo", token=secret)
                self.sock = control
            try:
                for message in frames(control, self.stop):
                    self.update(message, secret)
            finally:
                with self.lock:
                    self.sock = None
        if not self.stop.is_set():
            raise ValueError("Baresip closed its control connection")

    def close(self):
        with self.lock:
            try:
                if self.sock:
                    self.command("quit")
            except ValueError:
                pass
            self.stop.set()
        self.thread.join(timeout=8)


class SipManager:
    def __init__(self, state_dir):
        self.path = Path(state_dir or "vcam-state") / "sip.json"
        self.lock = threading.RLock()
        self.endpoints = {}
        self.closed = False
        self.profiles = {role: validate(role, {}, {}) for role in ROLES}
        self.executable = Path(os.environ.get("VCAM_SIP_ENGINE") or
                               Path(__file__).resolve().parents[2] / "sip-engine" / ENGINE_NAME).resolve()
        self.load_error = ""
        if self.path.is_file():
            try:
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                self.profiles = {role: validate(role, saved.get(role, {}), {}) for role in ROLES}
            except (OSError, AttributeError, ValueError):
                self.load_error = "Could not load saved SIP settings"

    def start(self):
        with self.lock:
            for role in ROLES:
                self._start(role)

    def _start(self, role):
        if self.executable.is_file() and self.profiles[role]["enabled"]:
            endpoint = self.endpoints[role] = Endpoint(self.executable, self.profiles[role])
            endpoint.thread.start()

    def state(self):
        with self.lock:
            profiles = {}
            for role, config in self.profiles.items():
                public = {k: v for k, v in config.items() if k != "password"}
                endpoint = self.endpoints.get(role)
                runtime = endpoint.state() if endpoint else dict(
                    registration="engine_missing" if config["enabled"] else "disabled",
                    call="idle", peer="", events=[])
                profiles[role] = dict(config=public, **runtime)
            return dict(engine=self.executable.is_file(), profiles=profiles, error=self.load_error)

    def save(self, role, body):
        with self.lock:
            if self.closed:
                raise ValueError("VCam is shutting down")
            profile = validate(role, body, self.profiles[role])
            other = self.profiles["phone" if role == "speaker" else "speaker"]
            if profile["enabled"] and other["enabled"] and (
                    profile["host"].lower(), profile["port"], profile["extension"]) == (
                    other["host"].lower(), other["port"], other["extension"]):
                raise ValueError("Use a different SIP extension for each enabled endpoint")
            profiles = dict(self.profiles, **{role: profile})
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent,
                                             prefix=".sip-", delete=False) as tmp:
                pending = Path(tmp.name)
                try:
                    json.dump(profiles, tmp, ensure_ascii=False, indent=2)
                    tmp.close()
                    os.replace(pending, self.path)
                finally:
                    pending.unlink(missing_ok=True)
            self.profiles = profiles
            self.load_error = ""
            endpoint = self.endpoints.pop(role, None)
            if endpoint:
                endpoint.close()
            self._start(role)

    def phone_action(self, action, body):
        with self.lock:
            endpoint = self.endpoints.get("phone")
            if not endpoint:
                raise ValueError("Enable the SIP phone first")
            endpoint.phone_action(action, body)

    def close(self):
        with self.lock:
            self.closed = True
            for endpoint in self.endpoints.values():
                endpoint.close()
            self.endpoints.clear()
