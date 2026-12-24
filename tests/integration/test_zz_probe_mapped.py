"""TEMPORARY probe: which seatbelt rule refuses IPv4-mapped loopback on the CI runner. Removed next commit."""

import json
import re
import socket
import subprocess
import sys

import pytest

pytestmark = pytest.mark.macos

PROBE = """
import errno, json, socket, sys
port, out = int(sys.argv[1]), {}
for address in sys.argv[2:]:
    info = socket.getaddrinfo(address, 443 if address.endswith("1.1.1.1") else port, type=socket.SOCK_STREAM, flags=socket.AI_NUMERICHOST)[0]
    with socket.socket(info[0], socket.SOCK_STREAM) as client:
        client.settimeout(5)
        try:
            client.connect(info[4])
            out[address] = "OK"
        except OSError as error:
            out[address] = errno.errorcode.get(error.errno, type(error).__name__)
print(json.dumps(out))
"""

LOCAL = '(deny network-outbound (remote tcp "localhost:*") (remote udp "localhost:*"))'
ALL = "(deny network-outbound)"
BOTH4 = "(deny network-outbound (remote tcp4 \"localhost:*\") (remote udp4 \"localhost:*\"))"
BOTH6 = "(deny network-outbound (remote tcp6 \"localhost:*\") (remote udp6 \"localhost:*\"))"
VARIANTS = {
    "both4_and_6": LOCAL + BOTH4 + BOTH6,
    "only4_deny4": ALL + "(allow network-outbound (remote tcp4 \"*:*\") (remote udp4 \"*:*\"))" + BOTH4,
    "split_allow": ALL + "(allow network-outbound (remote tcp4 \"*:*\") (remote tcp6 \"*:*\"))" + BOTH4 + BOTH6,
    "current": LOCAL,
    "plus_remote_ip": LOCAL + '(deny network-outbound (remote ip "localhost:*"))',
    "plus_tcp6_localhost": LOCAL + '(deny network-outbound (remote tcp6 "localhost:*"))',
    "plus_tcp4_localhost": LOCAL + '(deny network-outbound (remote tcp4 "localhost:*"))',
    "allow_only_tcp4": ALL + '(allow network-outbound (remote tcp4 "*:*"))' + LOCAL,
    "allow_only_tcp6": ALL + '(allow network-outbound (remote tcp6 "*:*"))' + LOCAL,
    "deny_tcp6": LOCAL + '(deny network-outbound (remote tcp6 "*:*"))',
}


def test_probe():
    listing = subprocess.run(["/sbin/ifconfig"], capture_output=True, text=True, check=True).stdout
    own = [a for a in re.findall(r"^\s+inet (\S+)", listing, re.MULTILINE) if not a.startswith("127.")]
    addresses = ["127.0.0.1", "::1", "::ffff:127.0.0.1", *own[:1], *(f"::ffff:{a}" for a in own[:1]), "1.1.1.1", "::ffff:1.1.1.1"]
    report = []
    with socket.socket(socket.AF_INET6) as server:
        server.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        server.bind(("::", 0))
        server.listen(128)
        port = str(server.getsockname()[1])
        for name, rules in VARIANTS.items():
            done = subprocess.run(
                ["/usr/bin/sandbox-exec", "-p", f"(version 1)(allow default){rules}",
                 sys.executable, "-c", PROBE, port, *addresses],
                capture_output=True, text=True, timeout=60,
            )
            result = list(json.loads(done.stdout).values()) if done.returncode == 0 else done.stderr[:90]
            report.append(f"PROBE {name} {result}")
    pytest.fail("\n" + "\n".join(report))
