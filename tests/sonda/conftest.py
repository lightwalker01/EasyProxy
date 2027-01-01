"""Provvisorio. Filmati più lunghi del banco: il salto a 90 secondi deve finire fuori da ciò che è già scaricato."""
from tests.playback import media

media.SECONDS = 150
from tests.playback import sources as _sources  # noqa: E402

_sources.SECONDS = 150
from tests.playback.conftest import proxy, sources, work  # noqa: E402,F401
