"""HypnoMix: mixing and mastering help for Ableton Live, REAPER and HypnoMix Studio."""
import os

__version__ = "2.3.0"

# OpenBLAS (numpy's and scipy's maths library) keeps a thread pool and a fork handler that waits for it.
# Tools such as Rubber Band run from our worker threads (subprocess forks), and a fork landing while that
# pool is busy can hang the handler forever while it holds Python's lock: a scan froze for hours in the
# vocals step this way. Our work is already parallel across threads, so one BLAS thread costs little.
# Set before numpy loads; an explicit setting wins.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

# librosa's compiled code (numba) is kept in a folder named for the versions that built it, and saved one writer
# at a time; see hypnomix/core/numbacache.py. Set before numba loads; your own NUMBA_CACHE_DIR wins.
from hypnomix.core import numbacache as _numbacache  # noqa: E402

_numbacache.setup()

from hypnomix.core import fastviterbi as _fastviterbi  # noqa: E402

_fastviterbi.install()      # librosa's pitch decoding, same answers with far less work (HYPNOMIX_FAST_VITERBI=0: off)

from hypnomix.core import fastpyin as _fastpyin  # noqa: E402

_fastpyin.install()      # librosa's pitch candidates for all frames at once, the same numbers (HYPNOMIX_FAST_PYIN=0: off)

from hypnomix.core.tools import add_bundled_bin as _add_bundled_bin  # noqa: E402

_add_bundled_bin()      # the installed app's own ffmpeg and Rubber Band (Resources/bin, <app>/bin) come first on PATH

from hypnomix.extras import add_to_path as _add_extras  # noqa: E402

_add_extras()      # the optional extras the app's Setup installed (~/.hypnomix/extras), when there are any
