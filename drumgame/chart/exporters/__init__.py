"""Writing a chart out for other programs: MIDI, and DTX for DTXMania."""

from __future__ import annotations

from pathlib import Path

from drumgame.chart.model import Chart

SUFFIXES = (".mid", ".midi", ".dtx", ".json")


def export_chart(chart: Chart, path: str | Path) -> list[str]:
    """Write `chart` in the format `path` is named for. Returns warnings about
    anything the format could not hold. Raises ValueError for a format it does
    not know, or a chart the format cannot express."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in (".mid", ".midi"):
        from drumgame.chart.exporters.midi import export_midi

        return export_midi(chart, path)
    if suffix == ".dtx":
        from drumgame.chart.exporters.dtx import export_dtx

        return export_dtx(chart, path)
    if suffix == ".json":
        chart.save(path)
        return []
    raise ValueError(f"cannot export to {suffix or 'a file with no suffix'}: use {SUFFIXES}")
