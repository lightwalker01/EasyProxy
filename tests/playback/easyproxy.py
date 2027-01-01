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
    master, mode = HLSProxyDualMixin._dual_master, os.environ.get("SONDA_MASTER", "")

    def changed(result):
        import re
        lines = master(result).split("\n")
        for n, line in enumerate(lines):
            if "TYPE=AUDIO" in line and "DEFAULT=NO" in line:
                if mode == "auto":
                    lines[n] = line.replace("AUTOSELECT=NO", "AUTOSELECT=YES")
                if mode == "senza-lingua":
                    lines[n] = re.sub(',LANGUAGE="[^"]*"', "", line)
        if mode.startswith("start"):
            lines.insert(2, f"#EXT-X-START:TIME-OFFSET={mode[5:]}")
        return "\n".join(lines)

    if mode:
        HLSProxyDualMixin._dual_master = staticmethod(changed)
    web.run_app(app.create_app(), host="127.0.0.1", port=int(os.environ["PORT"]), print=None)
