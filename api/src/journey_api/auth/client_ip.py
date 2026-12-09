"""The client address that login failures are counted under, as nginx sends it (X-Client-IP).

Neither the address nor its key is ever logged: both name the person.
"""

import hashlib
import hmac
from ipaddress import IPv4Address, IPv6Address, IPv6Network, ip_address

# One bucket for every value that is not an address. nginx sends $remote_addr, so it does
# not happen; if it did, those logins would share one limit rather than have none
INVALID_BUCKET = "invalid"

# A client usually holds a whole /64 and can pick any address in it
IPV6_PREFIX = 64


def client_ip_bucket(header: str | None) -> str | None:
    """The text that is keyed, or None without an address."""
    if header is None or not header.strip():
        return None
    try:
        address = ip_address(header.strip())
    except ValueError:
        return INVALID_BUCKET
    if isinstance(address, IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if isinstance(address, IPv4Address):
        return str(address)
    # From the bytes: a scope (%eth0) is not part of the network
    return str(IPv6Network((address.packed, IPV6_PREFIX), strict=False))


def client_ip_hash(bucket: str, key: bytes) -> bytes:
    """HMAC-SHA256: without the key, a dump cannot be matched by trying every address."""
    return hmac.new(key, bucket.encode(), hashlib.sha256).digest()
