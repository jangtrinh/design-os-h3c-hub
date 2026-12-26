"""Keep printer access codes on the local network."""
from __future__ import annotations

import ipaddress
import os
import socket

ALLOW_PUBLIC_ENV = "BAMBU_HUB_ALLOW_PUBLIC_IP"
_LOCAL_IPV6 = tuple(ipaddress.ip_network(net) for net in ("::1/128", "fe80::/10", "fc00::/7"))


class PublicAddressError(OSError):
    """The printer address is outside the local network."""


def _is_local(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if ip.version == 6 and ip.ipv4_mapped is None:
        return any(ip in net for net in _LOCAL_IPV6)
    ip = getattr(ip, "ipv4_mapped", None) or ip
    # "Not global" also covers carrier-grade NAT, which VPNs such as Tailscale use.
    return not ip.is_global and not ip.is_multicast


def printer_address(host: str) -> str:
    """Return the address to connect to, or raise PublicAddressError if the access code would leave the local network.

    A host name is resolved here and the checked address is returned, so the connection cannot resolve it again.
    """
    host = (host or "").strip()
    if os.environ.get(ALLOW_PUBLIC_ENV, "").strip() == "1":
        return host
    try:
        ipaddress.ip_address(host)
        addresses = [host]
    except ValueError:
        if not host:
            raise OSError("The printer has no IP address") from None
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        addresses = [str(info[4][0]) for info in sorted(infos, key=lambda info: info[0] != socket.AF_INET)]
    for address in addresses:
        if not _is_local(address):
            raise PublicAddressError(
                f"{host} is not on the local network, so the access code was not sent. "
                f"Set {ALLOW_PUBLIC_ENV}=1 to allow it."
            )
    return addresses[0]
