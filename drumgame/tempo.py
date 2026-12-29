"""Find the tempo and the beat of a piece of audio, for music with no chart.

It assumes one steady tempo. How much the sound changes from one moment to the
next (mostly drum hits) is searched for the beat period that repeats best; the
first bar is guessed from where the low end (kick, bass) is strongest. The
tempo is usually right or out by half or double; the first beat of the bar is
the shakiest part, and may come out as beat 3. No pygame in here.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

MIN_BPM, MAX_BPM = 60.0, 200.0
LIKELY_BPM = 125.0  # between two readings an octave apart, prefer the one nearer this
PRIOR_OCTAVES = 0.9
WINDOW = 1024
HOP = 256
LOW_HZ = 150.0  # below this is taken for kick and bass
MIN_SECONDS = 8.0


@dataclass(frozen=True, slots=True)
class Tempo:
    bpm: float
    first_beat_s: float  # where in the audio the first bar starts, under one bar in
    confidence: float  # 0 to 1: how much of the rhythm repeats at this tempo


def _onsets(pcm: np.ndarray, rate: int) -> tuple[np.ndarray, np.ndarray]:
    """(how much new sound starts in each hop, the same below LOW_HZ only)."""
    mono = pcm.astype(np.float32)
    if mono.ndim == 2:
        mono = mono.mean(axis=1)
    mono = np.concatenate([np.zeros(WINDOW // 2, np.float32), mono / 32768.0])
    count = max(0, (len(mono) - WINDOW) // HOP + 1)
    window = np.hanning(WINDOW).astype(np.float32)
    low_bins = max(2, int(LOW_HZ * WINDOW / rate) + 1)
    flux, low = np.zeros(count), np.zeros(count)
    previous = np.zeros(WINDOW // 2 + 1)
    for start in range(0, count, 2048):  # in blocks, to keep memory small
        frames = np.lib.stride_tricks.sliding_window_view(mono, WINDOW)[
            start * HOP : min(start + 2048, count) * HOP : HOP
        ]
        spectra = np.log1p(100 * np.abs(np.fft.rfft(frames * window, axis=1)))
        rise = np.maximum(np.diff(spectra, axis=0, prepend=previous[None, :]), 0)
        flux[start : start + len(frames)] = rise.sum(axis=1)
        low[start : start + len(frames)] = rise[:, :low_bins].sum(axis=1)
        previous = spectra[-1]
    return _sharpen(flux, rate), _sharpen(low, rate)


def _sharpen(flux: np.ndarray, rate: int) -> np.ndarray:
    """Keep what stands out from the half second around it."""
    size = max(1, int(0.5 * rate / HOP))
    around = np.convolve(flux, np.ones(size) / size, mode="same")
    return np.maximum(flux - around, 0)


def _autocorrelation(x: np.ndarray) -> np.ndarray:
    x = x - x.mean()
    spectrum = np.fft.rfft(x, 2 * len(x))
    return np.fft.irfft(spectrum * np.conj(spectrum))[: len(x)]


def _coarse_bpm(flux: np.ndarray, frame_rate: float) -> float:
    """The period that repeats best, to the nearest frame or so."""
    repeats = _autocorrelation(flux)
    bpms = np.arange(MIN_BPM, MAX_BPM + 0.01, 0.25)
    lags = 60.0 * frame_rate / bpms
    index = np.arange(len(repeats))
    # A real beat also repeats at two and four beats; that settles near misses.
    score = sum(np.interp(lags * k, index, repeats, right=0.0) for k in (1, 2, 4))
    prior = np.exp(-0.5 * (np.log2(bpms / LIKELY_BPM) / PRIOR_OCTAVES) ** 2)
    return float(bpms[np.argmax(np.maximum(score, 0) * prior)])


def _refine_bpm(flux: np.ndarray, frame_rate: float, coarse: float) -> float:
    """Over a whole song a tenth of a BPM drifts audibly: find it exactly by
    how well the onsets line up with beats across all of it."""
    times = np.arange(len(flux)) / frame_rate
    best, best_score = coarse, -1.0
    for bpm in np.arange(coarse * 0.98, coarse * 1.02, 0.01):
        # Beats, half beats and quarters, so that any steady pattern counts.
        turns = times * bpm / 60.0
        score = sum(abs(np.sum(flux * np.exp(-2j * np.pi * k * turns))) for k in (1, 2, 4))
        if score > best_score:
            best, best_score = float(bpm), score
    whole = round(best)
    return float(whole) if abs(best - whole) < 0.06 else round(best, 2)


def _first_beat(flux: np.ndarray, low: np.ndarray, frame_rate: float, bpm: float) -> float:
    period = 60.0 / bpm * frame_rate  # frames
    index = np.arange(len(flux))
    # The beat is where the kick is, rather than the off-beat hat. The low end is
    # only a few of the frequencies, so each is scaled to itself before adding.
    weight = flux / flux.mean() + 2 * low / max(low.mean(), 1e-9)

    def comb(x: np.ndarray, phase: float, step: float) -> float:
        return float(np.interp(np.arange(phase, len(x), step), index, x).mean())

    phase = max(np.arange(0, period, 0.25), key=lambda p: comb(weight, p, period))
    beat = max(range(4), key=lambda b: comb(low, phase + b * period, 4 * period))
    return float((phase + beat * period) / frame_rate)


def detect(pcm: np.ndarray, rate: int) -> Tempo:
    """The tempo of `pcm` (frames or frames x channels, int16). Raises
    ValueError for audio too short or too quiet to say anything about."""
    if len(pcm) < MIN_SECONDS * rate:
        raise ValueError(f"at least {MIN_SECONDS:g} seconds of audio are needed")
    flux, low = _onsets(pcm, rate)
    if not flux.any():
        raise ValueError("there is nothing to hear a beat in")
    frame_rate = rate / HOP
    bpm = _refine_bpm(flux, frame_rate, _coarse_bpm(flux, frame_rate))
    first = _first_beat(flux, low, frame_rate, bpm) % (4 * 60.0 / bpm)
    repeats = _autocorrelation(flux)
    at_beat = np.interp(60.0 * frame_rate / bpm, np.arange(len(repeats)), repeats)
    confidence = float(np.clip(at_beat / repeats[0], 0.0, 1.0))
    return Tempo(bpm, first, confidence)
