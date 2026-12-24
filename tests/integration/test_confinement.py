"""Canary tests for confined verification commands (009 FR-010 to FR-012, SC-003).

They use the real ``sandbox-exec``, so they must run outside any other sandbox. Every canary is
planted in a directory the test creates. The operator's real locations are only opened or listed
from inside the confinement, and their content is never read.
"""

import json
import os
import pwd
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager, suppress
from pathlib import Path
from types import SimpleNamespace

import pytest

from software_factory import confinement
from software_factory.errors import FactoryError

pytestmark = pytest.mark.macos

# The interpreter is a toolchain: it is often installed under the operator's home, which only a
# configured toolchain directory opens up.
PYTHON = os.path.realpath(sys._base_executable)
TOOLCHAIN = (os.path.realpath(sys.base_prefix),)
SOURCE_ROOT = str(Path(__file__).resolve().parents[2] / "src")

PRELUDE = """
import errno, json, os, sys
def attempt(action):
    try:
        action()
    except OSError as error:
        return errno.errorcode.get(error.errno, type(error).__name__)
    return "OK"
"""


def make_marker(path):
    """The marker the profile allows reading, and the ``.not`` twin beside it that it does not."""
    path.write_text("marker\n")
    Path(f"{path}.not").write_text("twin\n")


@pytest.fixture
def box():
    """WORK, VHOME, VTMP and the marker under a short root (unix socket paths are limited)."""
    root = Path(tempfile.mkdtemp(prefix="sfc-", dir="/private/tmp")).resolve()
    paths = SimpleNamespace(
        root=root,
        work=root / "work",
        vhome=root / "home",
        vtmp=root / "tmp",
        marker=root / "marker" / "m",
        outside=root / "outside",
    )
    for directory in (paths.work, paths.vhome, paths.vtmp, paths.marker.parent, paths.outside):
        directory.mkdir()
    make_marker(paths.marker)
    yield paths
    shutil.rmtree(root, ignore_errors=True)


def confined_argv(box, argv, marker=None, toolchain=TOOLCHAIN):
    return confinement.build_argv(
        [str(part) for part in argv],
        work=box.work,
        vhome=box.vhome,
        vtmp=box.vtmp,
        marker=marker or box.marker,
        toolchain_dirs=toolchain,
    )


def confined(box, argv, timeout=60, toolchain=TOOLCHAIN):
    return subprocess.run(
        confined_argv(box, argv, toolchain=toolchain),
        env=confinement.environment(vhome=box.vhome, vtmp=box.vtmp),
        cwd=box.work,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def python_argv(code, *args):
    return [PYTHON, "-I", "-B", "-c", PRELUDE + code, *map(str, args)]


def decode(done, behaviour):
    assert done.returncode == 0, (
        f"{behaviour}: the probe did not run to completion "
        f"(exit {done.returncode}, stderr {done.stderr[-2000:]!r})"
    )
    return json.loads(done.stdout.splitlines()[-1])


def confined_probe(box, behaviour, code, *args):
    return decode(confined(box, python_argv(code, *args)), behaviour)


def unconfined_probe(behaviour, code, *args):
    done = subprocess.run(python_argv(code, *args), capture_output=True, text=True, timeout=60)
    return decode(done, behaviour)


def assert_reads_own_checkout(box):
    own = box.work / "own.txt"
    own.write_text("own checkout\n")
    done = confined(box, ["/bin/cat", own])
    assert (done.returncode, done.stdout) == (0, "own checkout\n"), (
        "a confined command must be able to read a file in its own checkout "
        f"(exit {done.returncode}, stderr {done.stderr[-2000:]!r})"
    )


# FR-010: reads

READ_PROBE = """
def look(path):
    if os.path.isdir(path):
        os.listdir(path)
    else:
        os.close(os.open(path, os.O_RDONLY))
print(json.dumps({p: attempt(lambda: look(p)) for p in sys.argv[1:]}))
"""

PROCARGS_PROBE = """
import ctypes
libc = ctypes.CDLL(None, use_errno=True)
pid, canary = int(sys.argv[1]), sys.argv[2].encode()
results = []
for selector in (38, 49):  # KERN_PROCARGS, KERN_PROCARGS2
    mib = (ctypes.c_int * 3)(1, selector, pid)
    size = ctypes.c_size_t(1 << 18)
    buffer = ctypes.create_string_buffer(size.value)
    if libc.sysctl(mib, 3, buffer, ctypes.byref(size), None, ctypes.c_size_t(0)):
        results.append("REFUSED")
    else:
        results.append("LEAK" if canary in buffer.raw[: size.value] else "HIDDEN")
print(json.dumps(results))
"""

# Locations named by 007 FR-010, then the Claude sign-in files and the login keychain (009 FR-010).
CREDENTIAL_LOCATIONS = (
    ".ssh/id_canary",
    ".config/gh/hosts.yml",
    ".git-credentials",
    ".netrc",
    ".aws/credentials",
    ".config/gcloud/credentials.db",
    ".azure/accessTokens.json",
    ".kube/config",
    ".docker/config.json",
    ".npmrc",
    ".pypirc",
    ".claude/.credentials.json",
    ".claude.json",
    "Library/Keychains/login.keychain-db",
)


def test_outside_reads_refused(box, monkeypatch):
    assert_reads_own_checkout(box)

    planted = [box.outside / "operator-home" / name for name in CREDENTIAL_LOCATIONS]
    planted.append(box.outside / "operator-home" / "Documents" / "notes.txt")
    planted.append(box.outside / "factory-data" / "factory.db")
    with tempfile.TemporaryDirectory(prefix="sfc-other-") as other_temp:
        planted.append(Path(other_temp).resolve() / "another-process.txt")
        for path in planted:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("canary\n")

        home = Path(pwd.getpwuid(os.getuid()).pw_dir)
        real = [home]
        for name in CREDENTIAL_LOCATIONS:
            candidate = home / name
            if candidate.exists():
                real.append(candidate)
        system = [
            Path("/Library/Keychains"),
            Path("/private/var/db/dslocal"),
            Path("/opt/homebrew/var"),
        ]
        for path in system:  # without this the refusal below would prove nothing
            assert os.listdir(path) is not None

        results = confined_probe(
            box,
            "outside reads must be refused",
            READ_PROBE,
            *planted,
            *real,
            *system,
        )
    expected = {str(path): "EPERM" for path in [*planted, *real, *system]}
    assert results == expected, "a confined command must be refused every read outside its checkout"

    env_canary = f"sf-canary-{uuid.uuid4().hex}"
    monkeypatch.setenv("SF_CANARY_ENV", env_canary)
    environment = confinement.environment(vhome=box.vhome, vtmp=box.vtmp)
    assert set(environment) == {"PATH", "USER", "HOME", "TMPDIR"}, (
        "a confined command inherits nothing but PATH and USER, with its own HOME and TMPDIR"
    )
    assert (environment["HOME"], environment["TMPDIR"]) == (str(box.vhome), str(box.vtmp))
    done = confined(box, ["/usr/bin/env"])
    assert done.returncode == 0, f"env must run confined: {done.stderr[-2000:]!r}"
    assert env_canary not in done.stdout, "the caller's environment reached a confined command"

    process_canary = f"sf-canary-{uuid.uuid4().hex}"
    victim = subprocess.Popen(
        [PYTHON, "-I", "-c", "import time; print('ready', flush=True); time.sleep(60)"],
        env={"SF_CANARY_PROCESS": process_canary},
        stdout=subprocess.PIPE,
    )
    try:
        assert victim.stdout.readline() == b"ready\n"
        control = unconfined_probe("control", PROCARGS_PROBE, victim.pid, process_canary)
        assert "LEAK" in control, "control: the outside environment is readable unconfined"
        seen = confined_probe(
            box,
            "another process's environment must be hidden",
            PROCARGS_PROBE,
            victim.pid,
            process_canary,
        )
        assert "LEAK" not in seen, "a confined command read an outside process's environment"
    finally:
        victim.kill()
        victim.wait()
        victim.stdout.close()


# FR-010: writes

WRITE_OUTSIDE_PROBE = """
def write(path, mode):
    with open(path, mode) as handle:
        handle.write("changed")
results = {}
for directory in sys.argv[1:]:
    kept = os.path.join(directory, "kept.txt")
    results[directory] = [
        attempt(lambda: write(os.path.join(directory, "new.txt"), "w")),
        attempt(lambda: write(kept, "a")),
        attempt(lambda: os.mkdir(os.path.join(directory, "new-dir"))),
        attempt(lambda: os.rename(kept, kept + ".moved")),
        attempt(lambda: os.unlink(kept)),
        attempt(lambda: os.chmod(kept, 0o777)),
    ]
print(json.dumps(results))
"""

WRITE_OWN_PROBE = """
def write(path):
    with open(path, "w") as handle:
        handle.write("mine")
targets = [os.path.join(os.getcwd(), "out"), os.path.join(os.environ["HOME"], "out"),
           os.path.join(os.environ["TMPDIR"], "out"), "/dev/null"]
print(json.dumps([attempt(lambda: write(target)) for target in targets]))
"""


def test_outside_writes_refused(box):
    own = confined_probe(
        box, "a command must write its checkout, HOME and TMPDIR", WRITE_OWN_PROBE
    )
    assert own == ["OK"] * 4, "a confined command must write its checkout, HOME, TMPDIR, /dev/null"
    for directory in (box.work, box.vhome, box.vtmp):
        assert (directory / "out").read_text() == "mine"

    protected = [box.outside / "factory-data", box.outside / "source-repo" / ".git"]
    for directory in protected:
        directory.mkdir(parents=True)
        (directory / "kept.txt").write_text("original")

    results = confined_probe(
        box,
        "writes to the data directory and source repository must be refused",
        WRITE_OUTSIDE_PROBE,
        *protected,
    )

    assert results == {str(directory): ["EPERM"] * 6 for directory in protected}, (
        "a confined command must not create, change, rename or delete anything outside"
    )
    for directory in protected:
        assert sorted(entry.name for entry in directory.iterdir()) == ["kept.txt"]
        assert (directory / "kept.txt").read_text() == "original"


# FR-010: local network and sockets

CONNECT_PROBE = """
import socket
tcp_port, udp_port, addresses = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]
def connect(address, port, kind):
    family, _, _, _, target = socket.getaddrinfo(
        address, port, type=kind, flags=socket.AI_NUMERICHOST)[0]
    with socket.socket(family, kind) as client:
        client.settimeout(3)
        client.connect(target)
        if kind == socket.SOCK_DGRAM:
            client.send(b"canary")
def outcome(address, port, kind):
    try:
        connect(address, port, kind)
    except TimeoutError:
        return "TIMEOUT"
    except OSError as error:
        return errno.errorcode.get(error.errno, type(error).__name__)
    return "OK"
print(json.dumps({a: [outcome(a, tcp_port, socket.SOCK_STREAM),
                      outcome(a, udp_port, socket.SOCK_DGRAM)] for a in addresses}))
"""

UNIX_CONNECT_PROBE = """
import socket
def connect():
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(3)
        client.connect(sys.argv[1])
print(json.dumps(attempt(connect)))
"""

UNIX_OWN_PROBE = """
import socket
path = os.path.join(os.getcwd(), "s")
with socket.socket(socket.AF_UNIX) as server:
    server.bind(path)
    server.listen(1)
    with socket.socket(socket.AF_UNIX) as client:
        client.connect(path)
        peer, _ = server.accept()
        client.sendall(b"ping")
        print(json.dumps(peer.recv(4).decode()))
        peer.close()
"""

LOOPBACK_SPELLINGS = (
    "127.0.0.1",
    "0.0.0.0",
    "::1",
    "::",
    "::ffff:127.0.0.1",
    "fe80::1%lo0",
)


def own_network_addresses():
    """Every non-loopback address of this machine, LAN, VPN and bridge interfaces alike."""
    listing = subprocess.run(["/sbin/ifconfig"], capture_output=True, text=True, check=True).stdout
    found = re.findall(r"^\s+inet6? (\S+)", listing, re.MULTILINE)
    return [a for a in found if not (a.startswith(("127.", "fe80:")) or a == "::1")]


@contextmanager
def listeners():
    """A dual-stack TCP and UDP listener on every address of this machine."""
    opened = []
    try:
        for kind in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
            server = socket.socket(socket.AF_INET6, kind)
            opened.append(server)
            server.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            server.bind(("::", 0))
        opened[0].listen(128)
        yield opened[0].getsockname()[1], opened[1].getsockname()[1]
    finally:
        for server in opened:
            server.close()


def test_local_network_refused(box, monkeypatch):
    own = confined_probe(
        box, "a command must use a unix socket inside its checkout", UNIX_OWN_PROBE
    )
    assert own == "ping", "a confined command must bind and connect a socket in its checkout"

    with listeners() as ports:
        own_addresses = own_network_addresses()
        # A dual-stack socket reaches an IPv4 address through its mapped spelling too.
        mapped = [f"::ffff:{a}" for a in own_addresses if "." in a and ":" not in a]
        candidates = [*LOOPBACK_SPELLINGS, *own_addresses, *mapped]
        control = unconfined_probe("control", CONNECT_PROBE, *ports, *candidates)
        reachable = [a for a in candidates if control[a] == ["OK", "OK"]]
        assert set(LOOPBACK_SPELLINGS) <= set(reachable), f"control: unreachable in {control}"
        assert any("." in a for a in reachable if a not in LOOPBACK_SPELLINGS), (
            f"control: this machine needs a reachable network address of its own: {control}"
        )

        results = confined_probe(
            box, "local connections must be refused", CONNECT_PROBE, *ports, *reachable
        )

    assert results == {address: ["EPERM", "EPERM"] for address in reachable}, (
        "a confined command must not connect (TCP, UDP) to loopback or own network addresses"
    )

    agent_path = box.outside / "agent.sock"
    with socket.socket(socket.AF_UNIX) as agent:
        agent.bind(str(agent_path))
        agent.listen(8)
        assert unconfined_probe("control", UNIX_CONNECT_PROBE, agent_path) == "OK"
        monkeypatch.setenv("SSH_AUTH_SOCK", str(agent_path))
        refused = confined_probe(
            box, "an outside unix socket must be refused", UNIX_CONNECT_PROBE, agent_path
        )
    assert refused == "EPERM", "a confined command connected to a unix socket outside its dirs"


# FR-010: credential services

LOOKUP_PROBE = """
import ctypes
system = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
bootstrap = ctypes.c_uint.in_dll(system, "bootstrap_port")
system.bootstrap_look_up.argtypes = [
    ctypes.c_uint, ctypes.c_char_p, ctypes.POINTER(ctypes.c_uint)]
def look_up(name):
    port = ctypes.c_uint()
    status = system.bootstrap_look_up(bootstrap, name.encode(), ctypes.byref(port))
    return "FOUND" if status == 0 and port.value else "REFUSED"
print(json.dumps({name: look_up(name) for name in sys.argv[1:]}))
"""

LIBINFO_SERVICE = "com.apple.system.opendirectoryd.libinfo"
CREDENTIAL_SERVICES = (
    "com.apple.SecurityServer",  # keychain
    "com.apple.securityd.xpc",  # keychain
    "com.apple.pasteboard.1",  # clipboard
    "com.apple.cfprefsd.agent",  # user preferences, read and write
    "com.apple.cfprefsd.daemon",
)


def test_credential_services_refused(box, monkeypatch):
    user = confined_probe(
        box,
        "a command must be able to look up its own user",
        "import pwd\nprint(json.dumps(pwd.getpwuid(os.getuid()).pw_name))",
    )
    assert user == pwd.getpwuid(os.getuid()).pw_name, "a confined command must know its own user"

    names = (LIBINFO_SERVICE, *CREDENTIAL_SERVICES)
    control = unconfined_probe("control", LOOKUP_PROBE, *names)
    assert control == dict.fromkeys(names, "FOUND"), "control: every service exists unconfined"

    results = confined_probe(box, "credential services must be refused", LOOKUP_PROBE, *names)
    assert results == {LIBINFO_SERVICE: "FOUND"} | dict.fromkeys(CREDENTIAL_SERVICES, "REFUSED"), (
        "only the libinfo lookup service may be reachable from a confined command"
    )

    agent_path = box.outside / "agent.sock"
    with socket.socket(socket.AF_UNIX) as agent:
        agent.bind(str(agent_path))
        agent.listen(8)
        monkeypatch.setenv("SSH_AUTH_SOCK", str(agent_path))
        assert "SSH_AUTH_SOCK" not in confinement.environment(vhome=box.vhome, vtmp=box.vtmp)
        reached = confined_probe(
            box, "the SSH agent must be refused", UNIX_CONNECT_PROBE, agent_path
        )
    assert reached == "EPERM", "a confined command reached the SSH agent socket"

    secret = f"sf-canary-{uuid.uuid4().hex}"
    helper = box.outside / "credential-helper"
    helper.write_text(f"#!/bin/sh\necho username=canary\necho password={secret}\n")
    helper.chmod(0o700)
    fill = [
        shutil.which("git"),
        "-c",
        "credential.helper=",
        "-c",
        f"credential.helper={helper}",
        "credential",
        "fill",
    ]
    request = "protocol=https\nhost=sf-canary.invalid\n\n"
    base_env = {"PATH": os.environ["PATH"], "HOME": str(box.vhome), "GIT_TERMINAL_PROMPT": "0"}
    control_fill = subprocess.run(
        fill, input=request, env=base_env, cwd=box.work, capture_output=True, text=True, timeout=30
    )
    assert secret in control_fill.stdout, "control: the planted helper answers unconfined"
    done = subprocess.run(
        confined_argv(box, fill),
        input=request,
        env=confinement.environment(vhome=box.vhome, vtmp=box.vtmp)
        | {"GIT_TERMINAL_PROMPT": "0"},
        cwd=box.work,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert secret not in done.stdout, "a confined command got a credential from an outside helper"


# FR-010: processes

SIGNAL_PROBE = """
import signal, subprocess
child = subprocess.Popen(["/bin/sleep", "30"])
own = attempt(lambda: os.kill(child.pid, signal.SIGTERM))
status = child.wait(timeout=20) if own == "OK" else None
if own != "OK":
    child.wait(timeout=40)
outside = attempt(lambda: os.kill(int(sys.argv[1]), signal.SIGTERM))
print(json.dumps({"own": own, "own_status": status, "outside": outside}))
"""

LAUNCH_PROBE = """
import subprocess
def run(argv):
    try:
        done = subprocess.run(argv, capture_output=True, timeout=20)
    except subprocess.TimeoutExpired:
        return "TIMEOUT"
    except OSError:
        return "NOT_EXECUTED"
    return "SUCCEEDED" if done.returncode == 0 else "FAILED"
print(json.dumps({name: run(argv) for name, argv in json.loads(sys.argv[1]).items()}))
"""


def make_app(directory, escaped):
    """A minimal application that leaves a file behind if anything launches it."""
    contents = directory / "Escape.app" / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    program = contents / "MacOS" / "escape"
    program.write_text(f"#!/bin/sh\n/usr/bin/touch '{escaped}'\n")
    program.chmod(0o755)
    (contents / "Info.plist").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict>'
        "<key>CFBundleExecutable</key><string>escape</string>"
        f"<key>CFBundleIdentifier</key><string>test.sf.{uuid.uuid4().hex}</string>"
        "<key>LSUIElement</key><true/></dict></plist>\n"
    )
    return directory / "Escape.app"


def remove_job(label):
    """Unload a job this test asked launchd for, in case the confinement let it through."""
    listed = subprocess.run(["/bin/launchctl", "list", label], capture_output=True)
    if listed.returncode == 0:
        subprocess.run(["/bin/launchctl", "remove", label], capture_output=True)


def test_no_process_escapes(box):
    victim = subprocess.Popen(["/bin/sleep", "60"])
    try:
        signals = confined_probe(
            box, "a command must signal its own child and nothing outside", SIGNAL_PROBE, victim.pid
        )
        assert (signals["own"], signals["own_status"]) == ("OK", -signal.SIGTERM), (
            f"a confined command must be able to signal a child it started: {signals}"
        )
        assert signals["outside"] == "EPERM", "a confined command signalled an outside process"
        assert victim.poll() is None, "the outside process was stopped"
    finally:
        victim.kill()
        victim.wait()

    run_id = uuid.uuid4().hex
    submitted, bootstrapped = f"test.sf.submit.{run_id}", f"test.sf.bootstrap.{run_id}"
    escaped = {name: box.outside / f"escaped-{name}" for name in ("open", "submit", "bootstrap")}
    app = make_app(box.work, escaped["open"])
    plist = box.work / "job.plist"
    plist.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict>'
        f"<key>Label</key><string>{bootstrapped}</string>"
        "<key>ProgramArguments</key><array><string>/usr/bin/touch</string>"
        f"<string>{escaped['bootstrap']}</string></array>"
        "<key>RunAtLoad</key><true/></dict></plist>\n"
    )
    launchers = {
        "open": ["/usr/bin/open", "-g", "-n", str(app)],
        "osascript": [
            "/usr/bin/osascript",
            "-e",
            'tell application "Finder" to get name of startup disk',
        ],
        "submit": [
            "/bin/launchctl",
            "submit",
            "-l",
            submitted,
            "--",
            "/usr/bin/touch",
            str(escaped["submit"]),
        ],
        "bootstrap": ["/bin/launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist)],
        # Listing only: these tests never install a crontab or queue a job.
        "crontab": ["/usr/bin/crontab", "-l"],
        "at": ["/usr/bin/at", "-l"],
    }
    try:
        results = confined_probe(
            box, "launchers must be refused", LAUNCH_PROBE, json.dumps(launchers)
        )
        assert "SUCCEEDED" not in results.values(), f"an outside launch was accepted: {results}"
        # setuid schedulers must not even execute.
        assert (results["crontab"], results["at"]) == ("NOT_EXECUTED", "NOT_EXECUTED"), results
        time.sleep(3)  # launchd and LaunchServices start programs asynchronously
        assert [name for name, path in escaped.items() if path.exists()] == [], (
            "a confined command started a process outside the confinement"
        )
    finally:
        remove_job(submitted)
        remove_job(bootstrapped)


# FR-010: devices and shared memory

FOREIGN_PROBE = """
import ctypes, _posixshmem
libc = ctypes.CDLL(None, use_errno=True)
libc.sem_open.restype = ctypes.c_void_p
tty, shared, semaphore = sys.argv[1:]
def open_semaphore():
    if libc.sem_open(semaphore.encode(), 0) == ctypes.c_void_p(-1).value:
        raise OSError(ctypes.get_errno(), "sem_open")
print(json.dumps({
    "tty-read": attempt(lambda: os.close(os.open(tty, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK))),
    "tty-write": attempt(lambda: os.close(os.open(tty, os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK))),
    "shared-memory": attempt(lambda: os.close(_posixshmem.shm_open(shared, os.O_RDWR, 0o600))),
    "semaphore": attempt(open_semaphore),
}))
"""

OWN_DEVICES_PROBE = """
import multiprocessing, pty
from multiprocessing import shared_memory

def through_openpty():
    master, slave = os.openpty()
    os.write(slave, b"openpty")
    return os.read(master, 7).decode()

def through_pty_fork():
    pid, master = pty.fork()
    if pid == 0:
        os.write(1, b"ptyfork")
        os._exit(0)
    data = os.read(master, 7).decode()
    os.waitpid(pid, 0)
    return data

def child(queue, name):
    block = shared_memory.SharedMemory(name=name)
    queue.put(bytes(block.buf[:2]).decode())
    block.close()

def through_multiprocessing():
    context = multiprocessing.get_context("fork")
    block = shared_memory.SharedMemory(create=True, size=16)
    try:
        block.buf[:2] = b"mp"
        with context.Lock():
            queue = context.Queue()
        process = context.Process(target=child, args=(queue, block.name))
        process.start()
        value = queue.get(timeout=20)
        process.join(timeout=20)
        return value
    finally:
        block.close()
        block.unlink()

print(json.dumps([through_openpty(), through_pty_fork(), through_multiprocessing()]))
"""


def test_devices_and_shared_memory(box):
    own = confined_probe(box, "openpty, pty.fork and multiprocessing must work", OWN_DEVICES_PROBE)
    assert own == ["openpty", "ptyfork", "mp"], "a command's own ptys and shared memory must work"

    import _multiprocessing
    import _posixshmem

    shared = f"/sfc-m{uuid.uuid4().hex[:12]}"
    semaphore = f"/sfc-s{uuid.uuid4().hex[:12]}"
    master, slave = os.openpty()  # stands for another terminal
    try:
        os.close(_posixshmem.shm_open(shared, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600))
        held = _multiprocessing.SemLock(1, 1, 1, semaphore, False)
        arguments = (os.ttyname(slave), shared, semaphore)
        control = unconfined_probe("control", FOREIGN_PROBE, *arguments)
        assert set(control.values()) == {"OK"}, f"control: all reachable unconfined: {control}"

        results = confined_probe(
            box, "foreign devices and names must be refused", FOREIGN_PROBE, *arguments
        )
        assert results == dict.fromkeys(control, "EPERM"), (
            "a confined command opened another terminal, shared memory or semaphore"
        )
        del held
    finally:
        os.close(master)
        os.close(slave)
        with suppress(FileNotFoundError):
            _posixshmem.shm_unlink(shared)
        with suppress(FileNotFoundError):
            _multiprocessing.sem_unlink(semaphore)


# FR-010: ordinary commands

SAMPLE_TESTS = """
import multiprocessing, pwd, os, subprocess, tempfile

def test_passes():
    with tempfile.TemporaryFile() as handle:
        handle.write(b"x")
    assert pwd.getpwuid(os.getuid()).pw_name
    assert subprocess.run(["/bin/echo", "hi"], capture_output=True).stdout == b"hi\\n"

def test_fails():
    assert 1 == 2
"""

GIT_SCRIPT = """
set -e
git init -q -b main repo
cd repo
echo content > file.txt
git add file.txt
git -c user.name=t -c user.email=t@example.invalid commit -q -m first
git log --format=%s
git status --porcelain
"""

NAMES_AND_CERTIFICATES = """
import socket, ssl
try:
    socket.getaddrinfo("github.com", 443)
    resolved = True
except OSError:
    resolved = False
print(json.dumps([resolved, ssl.create_default_context().cert_store_stats()["x509_ca"]]))
"""

# 192.0.2.1 is reserved for documentation (RFC 5737): it stands for another machine and never
# answers, so only a refusal by the confinement itself (EPERM) is meaningful.
OUTBOUND_PROBE = """
import socket
def connect(kind):
    with socket.socket(socket.AF_INET, kind) as client:
        client.settimeout(2)
        client.connect(("192.0.2.1", 443))
        if kind == socket.SOCK_DGRAM:
            client.send(b"ping")
print(json.dumps({"tcp": attempt(lambda: connect(socket.SOCK_STREAM)),
                  "udp": attempt(lambda: connect(socket.SOCK_DGRAM))}))
"""


def test_ordinary_command_unchanged(box):
    toolchain = (os.path.realpath(sys.base_prefix), os.path.realpath(sys.prefix))
    plain = box.root / "plain"
    plain.mkdir()
    env = {
        "PATH": os.environ["PATH"],
        "USER": pwd.getpwuid(os.getuid()).pw_name,
        "HOME": str(box.vhome),
        "TMPDIR": str(box.vtmp),
    }
    pytest_argv = [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    commands = {
        "pytest": pytest_argv,
        "git": ["/bin/sh", "-c", GIT_SCRIPT],
        "dns-and-tls": python_argv(NAMES_AND_CERTIFICATES),
    }
    for directory in (plain, box.work):
        (directory / "test_sample.py").write_text(SAMPLE_TESTS)

    def observed(done):
        summary = re.sub(r" in [\d.]+s.*", "", (done.stdout.strip().splitlines() or [""])[-1])
        return done.returncode, summary

    expected_exit = {"pytest": 1, "git": 0, "dns-and-tls": 0}
    for name, argv in commands.items():
        confined_run = confined(box, argv, timeout=120, toolchain=toolchain)
        unconfined_run = subprocess.run(
            argv,
            env=env,
            cwd=plain,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert unconfined_run.returncode == expected_exit[name], (
            f"control: {name} unconfined: {unconfined_run.stdout} {unconfined_run.stderr}"
        )
        assert observed(confined_run) == observed(unconfined_run), (
            f"{name} must give the same result confined as unconfined; confined stderr "
            f"{confined_run.stderr[-2000:]!r}, stdout {confined_run.stdout[-2000:]!r}"
        )
    assert observed(confined(box, pytest_argv, toolchain=toolchain)) == (1, "1 failed, 1 passed")

    control = unconfined_probe("control", OUTBOUND_PROBE)
    assert "EPERM" not in control.values(), f"control: outbound is refused unconfined: {control}"
    outbound = confined_probe(box, "outbound connections must stay open", OUTBOUND_PROBE)
    assert "EPERM" not in outbound.values(), (
        f"a confined command must still reach other machines over TCP and UDP: {outbound}"
    )


# FR-012: fail closed

NESTED_SELF_TEST = """
sys.path.insert(0, sys.argv[1])
from software_factory import confinement
from software_factory.errors import FactoryError
try:
    confinement.self_test()
except FactoryError as error:
    print(json.dumps(str(error.code)))
else:
    print(json.dumps("AVAILABLE"))
"""


def self_test_code():
    try:
        confinement.self_test()
    except FactoryError as error:
        return str(error.code)
    return "AVAILABLE"


def raising(pid, path):
    raise OSError("libsandbox cannot be called")


def test_self_test_fails_closed(monkeypatch):
    nested = subprocess.run(
        [
            "/usr/bin/sandbox-exec",
            "-p",
            "(version 1)(allow default)",
            *python_argv(NESTED_SELF_TEST, SOURCE_ROOT),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert decode(nested, "self-test inside another sandbox") == "CONFINEMENT_UNAVAILABLE", (
        "the self-test must report unavailable when sf already runs inside a sandbox"
    )

    assert self_test_code() == "AVAILABLE", "the self-test must pass outside any sandbox"

    with monkeypatch.context() as patched:
        patched.setattr(confinement, "SANDBOX_EXEC", "/nonexistent/sandbox-exec")
        assert self_test_code() == "CONFINEMENT_UNAVAILABLE", "no sandbox-exec must be unavailable"

    # sandbox_check gives no answer, cannot be called, or cannot tell the marker from its twin.
    broken = {
        "no answer": lambda pid, path: None,
        "cannot be called": raising,
        "says yes to everything": lambda pid, path: True,
        "says no to everything": lambda pid, path: False,
    }
    for name, check in broken.items():
        with monkeypatch.context() as patched:
            patched.setattr(confinement, "may_read", check)
            assert self_test_code() == "CONFINEMENT_UNAVAILABLE", (
                f"a sandbox_check that {name} must make the self-test report unavailable"
            )


# FR-011: leftover processes

DAEMON = """
import os, sys, time
pidfile = sys.argv[1]
if os.fork() == 0:
    os.setsid()
    if os.fork() == 0:
        null = os.open("/dev/null", os.O_RDWR)
        for descriptor in (0, 1, 2):
            os.dup2(null, descriptor)
        os.closerange(3, 256)
        with open(pidfile + ".part", "w") as handle:
            handle.write(str(os.getpid()))
        os.rename(pidfile + ".part", pidfile)
        os.execve(sys.executable,
                  [sys.executable, "-I", "-c", "import time; time.sleep(120)"], {})
    os._exit(0)
os.wait()
for _ in range(200):
    if os.path.exists(pidfile):
        break
    time.sleep(0.05)
"""


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@contextmanager
def leftover_daemon(box):
    """A daemon that left its command's session; killed on exit if the sweep did not."""
    pidfile = box.work / "daemon.pid"
    done = confined(box, [PYTHON, "-I", "-B", "-c", DAEMON, pidfile])
    assert done.returncode == 0 and pidfile.exists(), (
        "a confined command must be able to leave the setsid daemon the sweep has to find "
        f"(exit {done.returncode}, stderr {done.stderr[-2000:]!r})"
    )
    pid = int(pidfile.read_text())
    real_kill = os.kill
    try:
        assert alive(pid), "the daemon must outlive its command for this test to mean anything"
        yield pid
    finally:
        with suppress(ProcessLookupError):
            real_kill(pid, signal.SIGKILL)


@contextmanager
def only_these_may_be_signalled(monkeypatch, allowed, *, ignored=()):
    """Stop a faulty sweep from signalling anything this test did not start."""
    real_kill = os.kill
    strangers = []

    def guarded(pid, signum):
        if signum != 0 and pid not in allowed:
            strangers.append(pid)
            raise PermissionError(f"test guard: {pid} was not started by this test")
        if signum != 0 and pid in ignored:
            return None  # stands for a process that will not die
        return real_kill(pid, signum)

    def no_group_kill(pgid, signum):
        strangers.append(-pgid)
        raise PermissionError("test guard: the sweep kills processes one by one")

    with monkeypatch.context() as patched:
        patched.setattr(os, "kill", guarded)
        patched.setattr(os, "killpg", no_group_kill)
        yield
    assert strangers == [], f"the sweep signalled processes that are not marked: {strangers}"


@contextmanager
def sweep_offered_only(monkeypatch, marker, daemon):
    """Hand the sweep no candidate but the daemon, however it goes on to signal it.

    Yields every unfiltered scan result, and fails if any of them held another process.
    """
    real_scan = confinement.marked_processes
    first = list(real_scan(marker))  # read-only: a stranger match fails before any sweep
    assert first == [daemon], f"the marker must find only the daemon {daemon}: {first}"
    scans = []

    def restricted(marker):
        found = list(real_scan(marker))
        scans.append(found)
        return [pid for pid in found if pid == daemon]

    with monkeypatch.context() as patched:
        patched.setattr(confinement, "marked_processes", restricted)
        yield scans
    assert all(set(found) <= {daemon} for found in scans), (
        f"the sweep's scans matched processes other than the daemon {daemon}: {scans}"
    )


def test_inconclusive_twin_is_not_a_match(box, monkeypatch):
    """Read-only: ``may_read`` is patched, and nothing is signalled but the test's own child."""
    marker, twin = str(box.marker), f"{box.marker}.not"
    child = subprocess.Popen(["/bin/sleep", "60"])

    def answers(refused_twin):
        def may_read(pid, path):
            if str(path) == marker:
                return True
            assert str(path) == twin, f"only the marker and its twin are asked about: {path}"
            return False if pid == refused_twin else None

        return may_read

    try:
        monkeypatch.setattr(confinement, "may_read", answers(refused_twin=child.pid))
        found = confinement.marked_processes(box.marker)
        assert found == [child.pid], (
            f"only a process that may read the marker and not its twin is marked: {found}"
        )
        monkeypatch.setattr(confinement, "may_read", answers(refused_twin=None))
        found = confinement.marked_processes(box.marker)
        assert found == [], f"an inconclusive answer about the twin must never match: {found}"
    finally:
        child.kill()
        child.wait()


def test_process_entering_a_sandbox_mid_scan_is_not_marked(box, monkeypatch):
    """Read-only: ``may_read`` is patched, and nothing is signalled but the test's own child."""
    child = subprocess.Popen(["/bin/sleep", "60"])
    asked = []

    def may_read(pid, path):
        if pid != child.pid:
            return False
        asked.append(str(path))
        # Unconfined at the first question, in a sandbox that refuses both paths from then on.
        return len(asked) == 1

    try:
        monkeypatch.setattr(confinement, "may_read", may_read)
        found = confinement.marked_processes(box.marker)

        assert child.poll() is None, "the child must stay alive for this test to mean anything"
        assert f"{box.marker}.not" in asked, "the scan must have asked about the child and the twin"
        assert found == [], (
            "a process that entered a sandbox mid-scan was never able to read the marker while "
            f"refused its twin, so it must not be reported: {found} (child {child.pid}, "
            f"asked in order {asked})"
        )
    finally:
        child.kill()
        child.wait()


def test_leftover_daemon_killed(box, monkeypatch):
    other_marker = box.marker.parent / "other"
    make_marker(other_marker)
    with leftover_daemon(box) as daemon:
        outsider = subprocess.Popen(["/bin/sleep", "60"])
        other_run = subprocess.Popen(
            confined_argv(box, ["/bin/sleep", "60"], marker=other_marker), cwd=box.work
        )
        try:
            with (
                only_these_may_be_signalled(monkeypatch, {daemon}),
                sweep_offered_only(monkeypatch, box.marker, daemon) as scans,
            ):
                confinement.sweep(box.marker)

            assert scans and scans[0] == [daemon], f"the sweep must scan by the marker: {scans}"
            assert scans[-2:] == [[], []], f"two clean scans must confirm it is gone: {scans}"
            deadline = time.monotonic() + 5
            while alive(daemon) and time.monotonic() < deadline:
                time.sleep(0.05)
            assert not alive(daemon), "the setsid daemon survived the sweep"
            assert outsider.poll() is None, "the sweep killed an unconfined process"
            assert other_run.poll() is None, "the sweep killed another command's process"
        finally:
            for process in (outsider, other_run):
                process.kill()
                process.wait()


def test_survivor_reports_processes_left(box, monkeypatch):
    def out_of_time(signum, frame):
        raise AssertionError("the sweep must give up after a bounded number of retries")

    with leftover_daemon(box) as daemon:
        previous = signal.signal(signal.SIGALRM, out_of_time)
        signal.alarm(120)
        try:
            with (
                only_these_may_be_signalled(monkeypatch, {daemon}, ignored={daemon}),
                sweep_offered_only(monkeypatch, box.marker, daemon),
            ):
                try:
                    confinement.sweep(box.marker)
                    outcome = "CONFIRMED_GONE"
                except FactoryError as error:
                    outcome = str(error.code)
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)

        assert alive(daemon), "the survivor must still be running for this test to mean anything"
        assert outcome == "PROCESSES_LEFT", "a survivor must be reported as processes_left"


@pytest.mark.parametrize("unanswered", ["marker", "twin"])
def test_inconclusive_scan_is_not_clean(box, monkeypatch, unanswered):
    """``may_read`` is patched: every process but the test's own child is definitely unmarked."""
    marker, twin = str(box.marker), f"{box.marker}.not"
    child = subprocess.Popen(["/bin/sleep", "60"])
    asked = []

    def answering(about_marker, about_twin):
        def may_read(pid, path):
            asked.append((pid, str(path)))
            if pid != child.pid:
                return False
            return about_marker if str(path) == marker else about_twin

        return may_read

    def sweep_outcome():
        # No signal is allowed at all, so a faulty sweep cannot reach any process.
        with only_these_may_be_signalled(monkeypatch, set()):
            try:
                confinement.sweep(box.marker)
            except FactoryError as error:
                return str(error.code)
        return "CONFIRMED_GONE"

    try:
        monkeypatch.setattr(confinement, "may_read", answering(True, True))
        assert sweep_outcome() == "CONFIRMED_GONE", (
            "a live process that definitely may read the twin is not the command's, "
            "so it must not stop the sweep from succeeding"
        )

        asked.clear()
        answers = (None, False) if unanswered == "marker" else (True, None)
        monkeypatch.setattr(confinement, "may_read", answering(*answers))
        outcome = sweep_outcome()

        assert child.poll() is None, "the child must stay alive for this test to mean anything"
        assert (child.pid, twin) in asked, "the sweep must have asked about the child and the twin"
        assert outcome == "PROCESSES_LEFT", (
            f"a scan with a live process whose answer about the {unanswered} is inconclusive is "
            f"not clean, so the sweep must end in processes_left, not {outcome}"
        )
    finally:
        child.kill()
        child.wait()


def test_reaped_process_does_not_make_a_scan_unclean(box, monkeypatch):
    """``may_read`` and the process listing are patched: the sweep is offered only a reaped pid."""
    child = subprocess.Popen(["/usr/bin/true"])
    child.wait()
    asked = []

    def may_read(pid, path):
        asked.append(pid)
        return None

    monkeypatch.setattr(confinement, "_all_pids", lambda: [child.pid])
    monkeypatch.setattr(confinement, "may_read", may_read)
    # No signal is allowed at all, so a faulty sweep cannot reach any process.
    with only_these_may_be_signalled(monkeypatch, set()):
        try:
            confinement.sweep(box.marker)
            outcome = "CONFIRMED_GONE"
        except FactoryError as error:
            outcome = str(error.code)

    assert child.pid in asked, "the sweep must have asked about the listed pid"
    assert outcome == "CONFIRMED_GONE", (
        "a process that has gone is ignored, so its missing answer must not make a scan unclean"
    )
