from copy import deepcopy
from pathlib import Path
import subprocess

from music21 import clef, converter, instrument, interval, key, meter, pitch, stream

from rearrange import chamberMusicReduction

MUSESCORE = Path("/Applications/MuseScore 4.app/Contents/MacOS/mscore")


def load_original_score(path):
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in {".mid", ".midi"}:
        try:
            parsed = converter.parse(str(path))
        except Exception:
            xml_path = path.with_suffix(".musicxml")
            if not MUSESCORE.exists():
                raise
            subprocess.run(
                [str(MUSESCORE), str(path), "-o", str(xml_path)],
                check=True,
                capture_output=True,
            )
            parsed = converter.parse(str(xml_path))
    else:
        parsed = converter.parse(str(path))
    return as_score(parsed)


def as_score(parsed):
    if isinstance(parsed, stream.Score):
        return parsed
    if isinstance(parsed, stream.Opus):
        scores = list(parsed.scores)
        if scores:
            return scores[0]
    if isinstance(parsed, stream.Part):
        score = stream.Score()
        score.insert(0, parsed)
        return score
    if hasattr(parsed, "parts"):
        return parsed
    raise ValueError("That file did not contain a score.")


def measure_bounds(score):
    numbers = []
    for part in score.parts:
        for measure in part.getElementsByClass(stream.Measure):
            if measure.number is not None:
                numbers.append(int(measure.number))
    if not numbers:
        score.makeMeasures(inPlace=True)
        for part in score.parts:
            for measure in part.getElementsByClass(stream.Measure):
                if measure.number is not None:
                    numbers.append(int(measure.number))
    if not numbers:
        return 1, 1
    return min(numbers), max(numbers)


def excerpt_bars(score, start_bar=None, end_bar=None):
    first_bar, last_bar = measure_bounds(score)
    if start_bar is None:
        start_bar = first_bar
    if end_bar is None:
        end_bar = last_bar
    start_bar = int(start_bar)
    end_bar = int(end_bar)
    if start_bar > end_bar:
        raise ValueError("The start bar must come before the end bar.")
    if start_bar < first_bar or end_bar > last_bar:
        raise ValueError(f"Choose bars between {first_bar} and {last_bar}.")
    if start_bar == first_bar and end_bar == last_bar:
        return score
    excerpt = as_score(score.measures(start_bar, end_bar))
    restore_excerpt_context(score, excerpt, start_bar)
    return excerpt


def restore_excerpt_context(original, excerpt, start_bar):
    # Mid-piece excerpts often lose the time signature, key, and clef
    # that were written on an earlier bar.
    for original_part, excerpt_part in zip(original.parts, excerpt.parts):
        start_measure = None
        for measure in original_part.getElementsByClass(stream.Measure):
            if measure.number == start_bar:
                start_measure = measure
                break
        excerpt_measures = list(excerpt_part.getElementsByClass(stream.Measure))
        if start_measure is None or not excerpt_measures:
            continue
        first = excerpt_measures[0]
        for kind in (meter.TimeSignature, key.KeySignature, clef.Clef):
            if first.getElementsByClass(kind):
                continue
            found = start_measure.getContextByClass(kind)
            if found is not None:
                first.insert(0, deepcopy(found))


def rearrange_score(
    path,
    partslist,
    constant_parts,
    transpositions,
    arranged_keys=None,
    start=0,
    end=None,
    start_bar=None,
    end_bar=None,
):
    original_score = load_original_score(path)
    original_names = [
        part.partName or f"Part {index + 1}"
        for index, part in enumerate(original_score.parts)
    ]
    original_score = excerpt_bars(original_score, start_bar, end_bar)
    if end is None:
        end = float(original_score.duration.quarterLength)
    reduced = chamberMusicReduction(
        original_score,
        len(partslist),
        partslist,
        start,
        end,
        constant_parts,
        transpositions,
    )
    name_arranged_parts(reduced, partslist, constant_parts, original_names)
    write_arranged_keys(reduced, constant_parts, arranged_keys or ["C"] * len(partslist))
    return reduced


def name_arranged_parts(score, partslist, constant_parts, original_names):
    parts = list(score.parts)
    constant_parts = list(constant_parts or [])
    # Constant parts are inserted at 0, so they appear in reverse order.
    for index, original_index in enumerate(reversed(constant_parts)):
        parts[index].partName = original_names[original_index]

    arranged = parts[len(constant_parts):]
    for index, part in enumerate(arranged):
        label = "Piano" if len(arranged) == 1 else f"Piano {index + 1}"
        make_piano_part(part, label)


def write_arranged_keys(score, constant_parts, arranged_keys):
    arranged = list(score.parts)[len(constant_parts or []):]
    if len(arranged_keys) != len(arranged):
        raise ValueError("arrangedKeys must have one key for each arranged part.")
    for part, key in zip(arranged, arranged_keys):
        transpose_to_written_key(part, key)


def transpose_to_written_key(part, key):
    sounding = pitch.Pitch(str(key))
    if sounding.name == "C":
        return part
    # Concert pitch to written pitch: the opposite of transpose_score.
    steps = 12 - sounding.pitchClass
    part.transpose(steps, inPlace=True)
    written_c = pitch.Pitch("C4")
    sounding_c = written_c.transpose(sounding.pitchClass - 12)
    transposition = interval.Interval(written_c, sounding_c)
    inst = part.getInstrument(returnDefault=False)
    if inst is None:
        inst = instrument.Piano()
        part.insert(0, inst)
    inst.transposition = transposition
    label = part.partName or "Piano"
    part.partName = f"{label} in {sounding.name.replace('-', '♭').replace('#', '♯')}"
    inst.partName = part.partName
    return part


def make_piano_part(part, label):
    part.partName = label
    for existing in list(part.getInstruments(recurse=True)):
        site = existing.activeSite
        if site is not None:
            site.remove(existing)
    piano = instrument.Piano()
    piano.partName = label
    part.insert(0, piano)


if __name__ == "__main__":
    import time

    name = "haydn671.mid"
    original_score = load_original_score(
        name.replace(".mid", ".musicxml") if Path(name.replace(".mid", ".musicxml")).exists() else name
    )
    start_time = time.perf_counter()
    rearrange_score(
        name.replace(".mid", ".musicxml") if Path(name.replace(".mid", ".musicxml")).exists() else name,
        ["S", "A", "B"],
        [],
        ["C"] * len(original_score.parts),
        start=0,
        end=original_score.duration.quarterLength,
    ).show()
    print(time.perf_counter() - start_time)
