from pathlib import Path
import json
import re
import tempfile

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from music21 import pitch

from main import load_original_score, measure_bounds, rearrange_score

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend"
ALLOWED_SUFFIXES = {".xml", ".musicxml", ".mxl", ".mid", ".midi"}
app = FastAPI()
app.mount("/static", StaticFiles(directory=FRONTEND), name="static")


@app.get("/")
def index():
    return FileResponse(FRONTEND / "index.html")


@app.post("/api/analyze")
async def analyze(file: UploadFile = File(...)):
    filename = file.filename or "score"
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise HTTPException(
            status_code=400,
            detail="Upload a MusicXML, MXL, or MIDI file.",
        )

    payload = await file.read()
    if not payload:
        raise HTTPException(status_code=400, detail="That file is empty.")

    with tempfile.TemporaryDirectory() as tmp:
        score_path = Path(tmp) / f"originalScore{suffix}"
        score_path.write_bytes(payload)
        try:
            original_score = load_original_score(score_path)
        except Exception as error:
            raise HTTPException(
                status_code=400,
                detail=f"Could not read that score: {error}",
            ) from error

        parts = describe_parts(original_score)
        if not parts:
            raise HTTPException(
                status_code=400,
                detail="No parts were found in that score.",
            )

        first_bar, last_bar = measure_bounds(original_score)
        return {
            "filename": filename,
            "partCount": len(parts),
            "parts": parts,
            "duration": float(original_score.duration.quarterLength),
            "firstBar": first_bar,
            "lastBar": last_bar,
        }


@app.post("/api/reduce")
def reduce(
    file: UploadFile = File(...),
    partslist: str = Form(...),
    constantParts: str = Form("[]"),
    transpositions: str = Form(...),
    arrangedKeys: str = Form("[]"),
    startBar: int | None = Form(None),
    endBar: int | None = Form(None),
):
    filename = file.filename or "score"
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise HTTPException(
            status_code=400,
            detail="Upload a MusicXML, MXL, or MIDI file.",
        )

    try:
        roles = json.loads(partslist)
        constants = json.loads(constantParts)
        keys = json.loads(transpositions)
        arranged_keys = json.loads(arrangedKeys)
    except json.JSONDecodeError as error:
        raise HTTPException(status_code=400, detail="The arrangement settings were not valid.") from error

    if not isinstance(roles, list) or not roles or any(role not in {"S", "A", "B"} for role in roles):
        raise HTTPException(status_code=400, detail="Choose at least one soprano, alto, or bass part.")
    if not isinstance(constants, list) or any(not isinstance(index, int) for index in constants):
        raise HTTPException(status_code=400, detail="Constant parts must be a list of part indexes.")
    if not isinstance(keys, list) or not keys:
        raise HTTPException(status_code=400, detail="Transpositions must be a list of keys.")
    if not isinstance(arranged_keys, list) or len(arranged_keys) != len(roles):
        raise HTTPException(
            status_code=400,
            detail="Choose a written key for each arranged part.",
        )

    payload = file.file.read()
    if not payload:
        raise HTTPException(status_code=400, detail="That file is empty.")

    tmp = tempfile.TemporaryDirectory()
    try:
        score_path = Path(tmp.name) / f"originalScore{suffix}"
        score_path.write_bytes(payload)
        try:
            reduced = rearrange_score(
                score_path,
                roles,
                constants,
                keys,
                arranged_keys,
                start_bar=startBar,
                end_bar=endBar,
            )
        except Exception as error:
            raise HTTPException(
                status_code=400,
                detail=f"Could not rearrange that score: {error}",
            ) from error

        output_path = Path(tmp.name) / download_name(filename)
        reduced.write("musicxml", fp=str(output_path))
        return FileResponse(
            output_path,
            media_type="application/vnd.recordare.musicxml+xml",
            filename=download_name(filename),
            background=_cleanup(tmp),
        )
    except HTTPException:
        tmp.cleanup()
        raise
    except Exception:
        tmp.cleanup()
        raise


def download_name(source):
    stem = Path(source).stem or "arrangement"
    return f"{stem}-chamber.musicxml"


def _cleanup(tmp):
    from starlette.background import BackgroundTask
    return BackgroundTask(tmp.cleanup)


def describe_parts(original_score):
    parts = []
    for index, part in enumerate(original_score.parts):
        name = part_name(part, index)
        suggestion = suggested_transposition(part, name)
        parts.append({
            "index": index,
            "name": name,
            "transposing": suggestion["transposing"],
            "transposition": suggestion["pitch"],
        })
    return parts


def part_name(part, index):
    if part.partName:
        return str(part.partName).strip()
    instrument = None
    try:
        instrument = part.getInstrument(returnDefault=False)
    except Exception:
        instrument = None
    if instrument is not None:
        label = instrument.instrumentName or instrument.partName
        if label:
            return str(label).strip()
    return f"Part {index + 1}"


def suggested_transposition(part, name):
    instrument = None
    try:
        instrument = part.getInstrument(returnDefault=False)
    except Exception:
        instrument = None

    if instrument is not None and instrument.transposition is not None:
        sounding = pitch.Pitch("C4").transpose(instrument.transposition)
        key = sounding.name
        if sounding.pitchClass == 0:
            return {"transposing": False, "pitch": "C"}
        return {"transposing": True, "pitch": key}

    guessed = guess_transposition_from_name(name)
    if guessed and guessed != "C":
        return {"transposing": True, "pitch": guessed}
    return {"transposing": False, "pitch": "C"}


def guess_transposition_from_name(name):
    text = (
        str(name)
        .replace("♭", "b")
        .replace("♯", "#")
        .replace("–", "-")
    )
    key_match = re.search(
        r"\bin\s*(c#|db|d#|eb|e|f#|gb|g#|ab|a#|bb|cb|[cdefgab])(?:\b|[.\s]|$)",
        text,
        flags=re.IGNORECASE,
    )
    if key_match:
        return normalize_key(key_match.group(1))

    lowered = text.lower()
    if re.search(r"clarinet|clarinetto|clarinetti|tromba|trombe|trumpet|cornet", lowered):
        return "B-"
    if re.search(r"\b(corno|corni|horn|horns)\b", lowered):
        return "F"
    if re.search(r"english horn|cor anglais|corno inglese", lowered):
        return "F"
    if re.search(r"alto sax", lowered):
        return "E-"
    return "C"


def normalize_key(raw):
    token = raw.strip().lower().replace("♭", "b").replace("♯", "#")
    aliases = {
        "c": "C",
        "c#": "C#",
        "db": "D-",
        "d": "D",
        "d#": "D#",
        "eb": "E-",
        "e": "E",
        "f": "F",
        "f#": "F#",
        "gb": "G-",
        "g": "G",
        "g#": "G#",
        "ab": "A-",
        "a": "A",
        "a#": "A#",
        "bb": "B-",
        "b": "B-",
        "cb": "B",
    }
    # Bare "B" in orchestral part names almost always means B-flat.
    return aliases.get(token, "C")
