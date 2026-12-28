"""this file contains all the heuristics I will use to determine if a 
line is worth keeping in the score or cutting"""
from music21 import*
from instruments import*
from math import log2
from collections import Counter
from slidingFrame import*
from fractions import Fraction

def nthMeasure(part,n):
    """returns the nth measure of part"""
    return part.getElementsByClass('Measure')[n-1] #0th measure becomes first

def topNote(el):
    """Highest note of a chord, or the note itself."""
    return max(el.notes, key=lambda n: n.pitch.ps) if el.isChord else el


def is_new_attack(tie):
        # No tie object -> normal, un-tied note -> counts.
        # tie.type == 'start' -> first sounded note of the tie -> counts.
        # tie.type in ('continue', 'stop') -> same sustained note -> skip.
        return not tie or tie.type == 'start'
 

def pitchCount(frame, length=None):
    """counts number of each pitch in a frame, weighted
    by distance from center"""
    center=frame.duration.quarterLength/2
    count = Counter()
    for el in frame.flatten().notes:
        if el.duration.isGrace:
            continue
        n =el
        if not is_new_attack(n.tie):
            continue
        w = 1 if center is None else getWeight(el, frame)
        count[n.pitch.midi] += w
    return count
 
def ioiCount(frame,length=None):
    """Calculates the inter-onset interval (IOI) distribution of a frame."""
    count=Counter()
    center=frame.duration.quarterLength/2
    frame=frame.flatten()
    allNotes=frame.notes
    if not allNotes:
        return Counter([])
    lastOffset=allNotes[0].offset
    for index in range(1,len(allNotes)):
        currentNote=frame.notes[index]
        if not is_new_attack(currentNote.tie):
            continue
        if currentNote.duration.isGrace:
            continue
        currentIOI=currentNote.offset-lastOffset
        
        lastOffset+=currentIOI
        if not currentIOI:
              continue
        w = 1 if center is None else getWeight(currentNote
                                               , frame) 
        count[round(currentIOI,2)]+=w
         
     
    return count
          


def getEntropies(frame):
    """returns a tuple of (pitchEntropy, IOIEntropy) for a frame, """
    voices=frame.voices
    if not voices:
        return (getPitchEntropy(frame),getIOIEntropy(frame))
         
    return (sum([getPitchEntropy(voice) for voice in voices]),
            sum([getIOIEntropy(voice) for voice in voices])) 


def getPitchEntropy(frame): 
    """Calculates Shannon Entropy of a measure based on note pitch"""
    #if centered, it calculates a weighted entropy where notes near the center
    #are weighted more
    #center is an int representing the offset from the beginning of the frame
    pitches=pitchCount(frame, 4)
    #this is a counter
    totalNotes=sum(pitches.values())

    if totalNotes<=1:
        return 0
    total=0
    for p in pitches:
        pitch=pitches[p]
        total+=pitch/totalNotes*log2(pitch/totalNotes)
    assert(-total>=0)
    return -1*total
    
 

def getIOIEntropy(frame):
    """Calculates Shannon entropy (bits) of a measure based on time
    between notes."""
    #if centered, it calculates a weighted entropy where notes near the center
    #are weighted more
    #center is an int representing the offset from the beginning of the frame
    IOIs=ioiCount(frame,4)
    totalIntervals=sum(IOIs.values())
 
    if totalIntervals <=1:
        return 0.0
    total=0
    for interval in IOIs:
         
        p=IOIs[interval]/totalIntervals
        total+= p*log2(p)
    assert(-total>=0)
    return -total


  

def _onsets(s: stream.Stream) -> dict:
    """Map offset -> set of pitch classes sounding at that onset (rests ignored)."""
    onsets = {}
    for el in s.flatten().notes:  # Notes and Chords only
        if isinstance(el, note.Note):
            pcs = {el.pitch.pitchClass} 
        else:
            continue
        onsets.setdefault(round(float(el.offset), 4), set()).update(pcs)
    return onsets


def similarity(f1: stream.Stream, f2: stream.Stream) -> tuple[float, float]:
    """
    Returns:
        (onset_similarity, note_similarity)

    Onset similarity: proportion of f1's onsets also present in f2.
    Note similarity: proportion of f1's onsets whose pitch classes
                     exactly match those at the corresponding onset in f2.
    Both scores are divided by the number of distinct onsets in the stream
    that has more of them, so the result is symmetric
    (similarity(a, b) == similarity(b, a)) and extra onsets in either stream
    lower the score.
    """
    on1, on2 = _onsets(f1), _onsets(f2)
    denom = max(len(on1), len(on2))
    if denom == 0:
        return (0.0, 0.0) 

    onset_score = 0
    note_score = 0

    for offset, pcs1 in on1.items():
        if offset in on2:
            onset_score += 1

            if pcs1 == on2[offset]:
                note_score += 1 
    return (
        onset_score / denom,
        note_score / denom
    )

 