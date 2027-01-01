"""Avvia EasyProxy com'è, con le fonti locali ammesse e i sottotitoli a parte presi dal link."""
import os
import sys

PASSWORD = "prova-locale-123"

if __name__ == "__main__":
    sys.path.insert(0, os.getcwd())
    sys.path.remove(os.path.dirname(os.path.abspath(__file__)))

    from aiohttp import web

    import app
    from services.proxy_dual import HLSProxyDualMixin

    async def public(*_, **__):
        return True

    for module in list(sys.modules.values()):
        if getattr(module, "__name__", "").startswith("services"):
            if hasattr(module, "resolves_publicly"):
                module.resolves_publicly = public
            if hasattr(module, "valid_public_url"):
                module.valid_public_url = lambda *_, **__: True

    resolve = HLSProxyDualMixin._resolve_dual_spec

    async def with_subtitles(self, spec, *arguments, **options):  # con Movy li trova l'estrattore
        return {**await resolve(self, spec, *arguments, **options), "subtitles": spec.get("subtitles") or []}

    HLSProxyDualMixin._resolve_dual_spec = with_subtitles
    mode = os.environ.get("SONDA_MASTER", "")
    if mode:
        from services.dual import tracks
        fragment = tracks.Mp4Splitter._fragment

        def zero(self, box, header):
            out = bytearray(fragment(self, box, header))
            traf = tracks._find(out, (0, len(out) - 8), b"moof", b"traf")
            if traf[0] == traf[1]:
                return bytes(out)
            time, run = tracks._find(out, traf, b"tfdt")[0], tracks._find(out, traf, b"trun")[0]
            flags, count, at = tracks._u32(out, run) & 0xffffff, tracks._u32(out, run + 4), run + 8
            if not flags & 0x800:
                return bytes(out)  # audio
            at += 4 * bool(flags & 1) + 4 * bool(flags & 4)
            step = 4 * sum(bool(flags & bit) for bit in (0x100, 0x200, 0x400, 0x800))
            first = at + step - 4
            delay = tracks._u32(out, first) * 7 // 8
            begin = int.from_bytes(out[time + 4:time + (12 if out[time] else 8)], "big")
            if mode == "v3":
                out[run] = 1
                for field in range(first, first + step * count, step):
                    out[field:field + 4] = (tracks._u32(out, field) - delay).to_bytes(4, "big", signed=True)
            elif begin == 0:
                out[first:first + 4] = (tracks._u32(out, first) - delay).to_bytes(4, "big")
            return bytes(out)

        tracks.Mp4Splitter._fragment = zero
        if mode in ("v2", "v3"):
            link = HLSProxyDualMixin._audio_url_with_sync
            HLSProxyDualMixin._audio_url_with_sync = staticmethod(lambda url, sync, clock=0.0: link(url, sync, 0.0))
    web.run_app(app.create_app(), host="127.0.0.1", port=int(os.environ["PORT"]), print=None)
