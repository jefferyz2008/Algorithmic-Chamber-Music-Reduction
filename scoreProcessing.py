from music21 import *
import copy
def getAllParts(originalScore):
    """extracts only the musical parts from a score"""
    #modifies originalScore returns nothing
    for line in originalScore:
        if type(line)!=stream.Part:
            originalScore.remove(line)

def giveWeightToOrnaments(score):
    """
    For every note in the score, add a hasOrnament property.
    True if the note has an ornament, False otherwise.
    Modifies the score in place.
    """

    for part in score.parts:
        for n in part.recurse().notes:
            n.hasOrnament = False

        for n in part.recurse().notes:
            if n.duration.isGrace:
                continue

            # Check for ornament expressions attached to the note
            if any(isinstance(exp, expressions.Ornament)
                   for exp in n.expressions):
                n.hasOrnament = True
 
def removeUnpitched(score):
    """
    Remove unpitched elements and percussion parts (including timpani)
    from a Score, in place.
    """

    for part in list(score.parts): 
        # Remove percussion instrument parts entirely
        instruments = part.getInstruments()
        #remove timpani, bc they're parts aren't appropriate for chamber reduction
        if any(isinstance(inst, instrument.UnpitchedPercussion)
               or isinstance(inst, instrument.Timpani) 
               for inst in instruments):
            score.remove(part)
            continue 
        # Remove individual unpitched notes from remaining parts
        for measure in part.getElementsByClass('Measure'):
            for el in list(measure.getElementsByClass(note.Unpitched)):
                measure.remove(el)

def transpose_transposing_instruments(score, to_concert=True ):
    """Convert transposing parts between written and concert (sounding) pitch.

    to_concert=True:  written -> concert pitch (e.g. Bb clarinet sounds a M2 lower)
    to_concert=False: concert -> written pitch
    """ 
    for part in score.parts:
        inst = part.getInstrument(returnDefault=False)
        if inst is None or inst.transposition is None:
            continue  # non-transposing or unknown instrument

        # Avoid transposing twice. 'unknown' is treated as "still written".
        already_concert = (part.atSoundingPitch is True)
        if to_concert == already_concert:
            continue

        # inst.transposition is the interval from written pitch to sounding pitch
        interval_to_apply = (inst.transposition if to_concert
                             else inst.transposition.reverse())
        part.transpose(interval_to_apply, inPlace=True)
        part.atSoundingPitch = to_concert


def transpose(part, note):
    """Convert a transposing instrument part into concert pitch."""
    transposition = interval.Interval(pitch.Pitch(note), pitch.Pitch('C'))
    return part.transpose(-transposition)

def transpose_score(score,transpositions):
    """transpositions is a list of notes [A,B-,C#] corresponding to each part in the score.
    indices that are C will not be transposed. transpositions must have the same length as the number of parts in the score.
    """
    if len(transpositions) != len(score.parts):
        raise ValueError("transpositions must have the same length as the number of parts in the score.")
    for part, written in zip(score.parts, transpositions):
        sounding = pitch.Pitch(str(written))
        if sounding.name == "C":
            continue
        # Written C sounds as this pitch, so move the part down onto concert pitch.
        steps = sounding.pitchClass - 12
        part.transpose(steps, inPlace=True)
    return score
   
def createNewScore(originalScore, numParts, fillRests=False):
    """
    Given the original score and a number of parts, create a new score with
    `numParts` empty parts. The only content is the time signature at every
    measure where it changes.
    """
    # Use the first part as the reference for measure layout. In a normal
    # score every part shares the same barlines and time signatures.
    refMeasures = list(originalScore.parts[0].getElementsByClass(stream.Measure))

    newScore = stream.Score()

    for _ in range(numParts):
        newPart = stream.Part()
        lastRatio = None

        for refMeasure in refMeasures:
            newMeasure = stream.Measure(number=refMeasure.number)

            # The time signature in effect for this measure (may have been
            # set several measures earlier).
            ts = refMeasure.timeSignature or refMeasure.getContextByClass(
                meter.TimeSignature
            )

            # Only insert when it is the first measure or the meter changes
            if ts is not None and ts.ratioString != lastRatio:
                newMeasure.insert(0, copy.deepcopy(ts))
                lastRatio = ts.ratioString

            # Use the real measure length so pickups / short final bars match
            length = refMeasure.duration.quarterLength
            if fillRests and length > 0:
                newMeasure.insert(0, note.Rest(quarterLength=length))

            newPart.insert(refMeasure.offset, newMeasure)

        newScore.insert(0, newPart)

    return newScore
    
    
def strip_ornaments_from_part(part: stream.Part) -> stream.Part:
    """Remove grace notes, ornaments (trills, turns, mordents, tremolos...)
    and trill/tremolo spanners from a whole part, in place."""

    # 1. Grace notes (collect first, then remove, to avoid mutating while iterating)
    graces = [n for n in part.recurse().notes if n.duration.isGrace]
    for g in graces:
        part.remove(g, recurse=True)

    # 2. Ornament expressions attached to notes/chords
    for n in part.recurse().notes:
        n.expressions[:] = [e for e in n.expressions
                            if not isinstance(e, expressions.Ornament)]

    # 3. Spanners (trill extension lines, multi-note tremolos).
    #    These live at the Part level, so this is where the part-wide version helps.
    spanner_types = (expressions.TrillExtension, expressions.TremoloSpanner)
    for sp in list(part.recurse().getElementsByClass(spanner_types)):
        part.remove(sp, recurse=True)

    return part  # modified in place; returned for convenience

def stripTies(score: stream.Stream) -> stream.Stream:
    """
    Remove every tie from a music21 score, in place. 
    """
    for el in score.recurse().getElementsByClass(note.NotRest):
        el.tie = None
        # Chords keep a tie on each member note as well
        for member in getattr(el, "notes", ()):
            member.tie = None
    return score


def _ornamentFlag(el):
    return bool(getattr(el, "hasOrnament", False))

def chordify(part):
    """Return a new part where everything sounding together is one note or chord. 
    A note keeps the hasOrnament value of the note it came from.  
    """
    sounding = []
    for el in part.recurse().notes:
        if el.duration.isGrace or el.quarterLength <= 0:
            continue
        start = float(el.getOffsetInHierarchy(part))
        end = start + float(el.quarterLength)
        if el.isChord:
            for member in el.notes:
                sounding.append((start, end, member.pitch, _ornamentFlag(member)))
        else:
            sounding.append((start, end, el.pitch, _ornamentFlag(el)))

    newPart = stream.Part()
    newPart.partName = part.partName
    inst = part.getInstrument(returnDefault=False)
    if inst is not None:
        newPart.insert(0, copy.deepcopy(inst))

    measures = list(part.getElementsByClass(stream.Measure))
    spans = []
    bounds = set()
    for measure in measures:
        start = float(measure.offset)
        length = measure.barDuration.quarterLength or measure.duration.quarterLength
        end = start + float(length)
        spans.append((measure, start, end))
        bounds.add(start)
        bounds.add(end)
        newMeasure = stream.Measure(number=measure.number)
        for kind in (clef.Clef, key.KeySignature, meter.TimeSignature):
            for el in measure.getElementsByClass(kind):
                newMeasure.insert(el.offset, copy.deepcopy(el))
        newPart.insert(start, newMeasure)
    for start, end, pitch, flag in sounding:
        bounds.add(start)
        bounds.add(end)

    bounds = sorted(bounds)
    for left, right in zip(bounds, bounds[1:]):
        if right <= left:
            continue
        heard = {}
        for start, end, pitch, flag in sounding:
            if start <= left and end > left:
                midi = pitch.midi
                heard[midi] = (pitch, heard.get(midi, (None, False))[1] or flag)
        if not heard:
            continue
        pitches = [heard[midi][0] for midi in sorted(heard)]
        flags = [heard[midi][1] for midi in sorted(heard)]
        flagByMidi = {pitch.midi: flag for pitch, flag in zip(pitches, flags)}
        if len(pitches) == 1:
            made = note.Note(pitches[0])
            made.hasOrnament = flags[0]
        else:
            made = chord.Chord(pitches)
            made.hasOrnament = any(flags)
            for member in made.notes:
                member.hasOrnament = flagByMidi[member.pitch.midi]
        made.quarterLength = right - left
        placed = False
        for measure, start, end in spans:
            if start <= left < end:
                for newMeasure in newPart.getElementsByClass(stream.Measure):
                    if abs(float(newMeasure.offset) - start) < 1e-6:
                        newMeasure.insert(left - start, made)
                        placed = True
                        break
                break
        if not placed:
            newPart.insert(left, made)
    return newPart
 
def _partLabel(part):
    """Staff name, from the part or from its instrument."""
    if part.partName:
        return part.partName
    inst = part.getInstrument(returnDefault=False)
    if inst is None:
        return ""
    return inst.partName or inst.instrumentName or ""

def _maxSimultaneous(chordPart):
    """Most notes sounding at once in a chordified part."""
    width = 1
    for el in chordPart.recurse().notes:
        if el.isChord:
            width = max(width, len(el.pitches))
    return width

def _writeSplitNote(container, el, k):
    """Keep the k-th highest pitch of a simultaneity, or a rest if it has fewer."""
    offset = el.offset
    ql = el.quarterLength
    if ql <= 0:
        container.remove(el)
        return
    if el.isChord:
        ordered = sorted(el.notes, key=lambda n: n.pitch.ps, reverse=True)
        container.remove(el)

        if k < len(ordered):
            src = ordered[k]
            kept = note.Note(src.pitch)
            kept.quarterLength = ql
            kept.hasOrnament = _ornamentFlag(src)
            container.insert(offset, kept)
        else:
            container.insert(offset, note.Rest(quarterLength=ql))
    elif k > 0:
        container.remove(el)
        container.insert(offset, note.Rest(quarterLength=ql))

def splitMultipleNotes(score): 
    """Chords, voices, and overlapping notes all count. Each part becomes at
    most two parts, highest pitch first. A staff named "Violin 1" becomes
    "Violin 1 1" and "Violin 1 2". Any pitch below those two is dropped.
    A moment with only one note stays on the first part; the other rests.
    """

    #let the parent be the higher part(1st part) and the child be the lower part
    #(2nd part) 

    #newParts is a list of tuples strucutred as (1st part, 2nd part) 
    newParts = [[None,None] for i in 
                range(len(score.getElementsByClass (stream.Part)))]
    
    for index in range(len(list(score.parts))):
        # chordify turns every simultaneity into a chord, whatever its origin
        part=list(score.parts)[index]
        chordPart = chordify(part)
      
        width = min(_maxSimultaneous(chordPart), 2) 
         
        label = _partLabel(part)
        for k in range(width):
            #we append as many parts as there are width
            splitPart = copy.deepcopy(chordPart)
            newName = f"{label} {k + 1}" if label else str(k + 1)
            splitPart.partName = newName
            inst = splitPart.getInstrument(returnDefault=False)
            if inst is not None:
                inst.partName = newName
                inst.instrumentName = newName
            # for every measure in the copied part
            for measure in splitPart.getElementsByClass(stream.Measure):
                #for the measure, and every voice in the measure 
                for el in list(measure.notes):
                    _writeSplitNote(measure, el, k)
            newParts[index][k]=splitPart
  
    def isSubstantial(parent, child, threshold):
        """Returns True if child has at least 1/threshold of parent's note count."""
        parentCount = len(parent.flatten().notes)
        childCount = len(child.flatten().notes)
        if parentCount == 0:
            return False 
        return childCount >= parentCount / threshold
       
    for part in list(score.parts):
        score.remove(part)
    
    for part in newParts:
        score.insert(0,part[0])
        if part[1]!=None and isSubstantial(part[0],part[1],3):
            score.insert(0,part[1])

def shiftIntoRange(score, list_of_ranges):
    """
    list_of_ranges: list of (min_midi, max_midi), one per instrument you are
    arranging for. The ranges are treated as a group, not matched to source
    parts by index. 
    """

    def nearest_playable(midi):
        best = None
        for lo, hi in list_of_ranges:
            #if it fits in any range, keep it
            if lo <= midi <= hi:
                return midi                      # already playable
            first = lo + ((midi - lo) % 12)      # lowest same-pitch-class note >= lo
            for m in range(first, hi + 1, 12):   # every same-pitch-class note in range
                if best is None or abs(m - midi) < abs(best - midi):
                    best = m
        return best                              # None if no range can hold this pitch class

    for el in score.flatten().notes:
        for p in el.pitches:                     # works for Notes and Chords
            target = nearest_playable(p.midi)
            if target is None or target == p.midi:
                continue
            p.transpose(target - p.midi, inPlace=True)

def expressibleDurations(part): 
    """Snap offsets and durations onto 32nds or eighth-note triplets.
    chordify cuts notes at every attack, and the leftover slices can be
    shorter than any duration MusicXML can store. Quantizing removes those.
    """ 
    part.quantize((8, 3), processOffsets=True, processDurations=True,
                  inPlace=True, recurse=True)
    for el in list(part.recurse().notesAndRests):
        if el.quarterLength <= 0 and el.activeSite is not None:
             el.activeSite.remove(el)
 