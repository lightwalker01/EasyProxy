"""DNS, profili WireGuard, decompressione e JavaScript compresso."""

import asyncio
import gzip

import pytest

from extractors.sportsonline import extract_unpack
from services import cloudflare_dns, proxy_core, wg_tunnels


class _Answer(list):
    rrset = None


class _Record:
    address = "203.0.113.7"


def _resolver(resolve):
    resolver = cloudflare_dns.CloudflareResolver()

    class Upstream:
        async def resolve(self, host, record_type):
            return await resolve(record_type)

    class Fallback:
        async def resolve(self, host, port, family):
            return [("system", port)]

    resolver._resolver, resolver._fallback = Upstream(), Fallback()
    cloudflare_dns._cache.clear()
    return resolver


def test_dns_cache_keeps_requested_port():
    async def answer(record_type):
        return _Answer([_Record()]) if record_type == "A" else _Answer()

    async def main():
        resolver = _resolver(answer)
        ports = [(await resolver.resolve("cdn.example.com", port))[0]["port"] for port in (443, 8443, 443)]
        assert ports == [443, 8443, 443]
    asyncio.run(main())


def test_dns_negative_cache_uses_system_resolver():
    async def fail(record_type):
        raise OSError("nxdomain")

    async def main():
        resolver = _resolver(fail)
        for _ in range(2):
            assert await resolver.resolve("nas.example.com", 80) == [("system", 80)]
    asyncio.run(main())


PROFILE = "[Interface]\nPrivateKey = k\nAddress = 10.0.0.2/32\n[Peer]\nPublicKey = p\nEndpoint = {}\n"


@pytest.mark.parametrize("endpoint", ["vpn.example.com:51820", "203.0.113.4:443", "[2001:db8::1]:51820"])
def test_profile_endpoint_valid(endpoint):
    assert f"Endpoint = {endpoint}" in wg_tunnels.validate_profile(PROFILE.format(endpoint))


@pytest.mark.parametrize("endpoint", ["vpn.example.com", "vpn.example.com:0", "vpn.example.com:99999", "a b:1", "host:12x", "-host:1"])
def test_profile_endpoint_invalid(endpoint):
    with pytest.raises(wg_tunnels.TunnelError):
        wg_tunnels.validate_profile(PROFILE.format(endpoint))


def test_tunnel_bind_is_local():
    assert wg_tunnels.set_bind("custom", "127.0.0.1:1082") == "127.0.0.1:1082"
    for bind in ("0.0.0.0:1082", "192.168.1.5:1082"):
        with pytest.raises(wg_tunnels.TunnelError):
            wg_tunnels.set_bind("custom", bind)


def test_gunzip_limit(monkeypatch):
    data = b"\x47" * 1000
    assert proxy_core._gunzip(gzip.compress(data)) == data
    monkeypatch.setattr(proxy_core, "MAX_UNWRAPPED_BYTES", 999)
    with pytest.raises(ValueError):
        proxy_core._gunzip(gzip.compress(data))


def test_packed_script():
    packed = (
        "eval(function(p,a,c,k,e,d){while(c--)if(k[c])p=p.replace(1);return p}"
        r"('0 1=\'2://3.4/5.6\';',10,7,'var|src|https|cdn|example|live|m3u8'.split('|'),0,{}))"
    )
    assert extract_unpack(packed) == "var src='https://cdn.example/live.m3u8';"
    for other in ("}(print(1),10,1,'a'.split('|'),0,{}))", "nothing"):
        with pytest.raises(ValueError):
            extract_unpack(other)
