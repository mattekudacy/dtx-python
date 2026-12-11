"""Slow a song down (or speed it up) without changing its pitch.

WSOLA, from the pure-Python `audiotsm` library: it slides short windows of the
song along, overlapping them where their waveforms line up best. Good for
0.5x to 1x; much slower than that and the drums start to smear.
"""

from __future__ import annotations

from fractions import Fraction

import numpy as np

MIN_SPEED, MAX_SPEED = 0.5, 1.0


def hops(speed: float, target_hop: int = 512) -> tuple[int, int]:
    """(analysis hop, synthesis hop), whole numbers whose ratio is exactly `speed`.

    WSOLA moves through the song a whole number of samples at a time, and by
    default rounds the analysis hop (round(512 * 0.7) = 358, a speed of 0.6992).
    That 0.1% error builds up steadily: on a 4-minute song the music ended
    0.4 s off the notes. Choosing hops with the exact ratio removes it.
    """
    ratio = Fraction(speed).limit_denominator(100)
    k = max(1, round(target_hop / ratio.denominator))
    return ratio.numerator * k, ratio.denominator * k


def stretch(music: np.ndarray, speed: float) -> np.ndarray:
    """(frames, 2) int16 at `speed` times the original speed, same pitch.

    A speed of 0.5 makes the result twice as long, exactly (round(len / speed)
    frames); 1.0 returns `music` itself.
    """
    if not MIN_SPEED <= speed <= MAX_SPEED:
        raise ValueError(f"speed must be between {MIN_SPEED} and {MAX_SPEED}")
    if speed == 1.0 or len(music) == 0:
        return music
    from audiotsm import wsola
    from audiotsm.io.array import ArrayReader, ArrayWriter

    channels = music.shape[1]
    analysis, synthesis = hops(speed)
    writer = ArrayWriter(channels)
    wsola(
        channels, frame_length=2 * synthesis, analysis_hop=analysis, synthesis_hop=synthesis
    ).run(ArrayReader(music.T.astype(np.float32) / 32768.0), writer)
    wanted = round(len(music) / speed)
    out = np.zeros((wanted, channels), dtype=np.int16)  # padded with silence if short
    got = min(wanted, writer.data.shape[1])
    out[:got] = np.clip(writer.data[:, :got].T * 32768.0, -32768, 32767)
    return out
