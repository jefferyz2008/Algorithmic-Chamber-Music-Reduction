from music21 import * 
from instruments import *
from heuristics import *
from slidingFrame import *
from scoreProcessing import *
from scoreCleaning import*
import copy
from fractions import Fraction 
from bisect import bisect_left
from phrases import * 
import heapq  
import math
import sys
 
def cleanUp(originalScore):
    getAllParts(originalScore)
    removeUnpitched(originalScore)  
    strip_ornaments_from_part(originalScore)   
    giveWeightToOrnaments(originalScore)
    splitMultipleNotes(originalScore) 
 
def standardize_scores(scores_dict):
    """
    Rescales pitchEntropy and ioiEntropy to a 0-10 scale, modifying `scores` in place. 
    """
    # Find the max of each entropy across all attack times and parts
    max_pitch = max(
        (pe for parts in scores_dict.values() for (pe, _), _ in parts.values()),
        default=0,
    )
    max_ioi = max(
        (ie for parts in scores_dict.values() for (_, ie), _ in parts.values()),
        default=0,
    )

    def scale(value, max_value):
        return 10 * value / max_value if max_value > 0 else 0.0

    # Replace each entry in place (the entropy pair is an immutable tuple,
    # so we reassign the value stored in the inner dict)
    for parts in scores_dict.values():
        for part_index, ((pe, ie), note) in parts.items():
            parts[part_index] = ((scale(pe, max_pitch), scale(ie, max_ioi)), 
                                 note)
 
def getAttackTimes(score, precision=4):
    """Returns a sorted list of every offset (in quarter notes from the start
    of the piece) at which at least one note begins. Simultaneous attacks
    across parts and voices appear once. Rests, grace notes, and tie
    continuations are skipped."""
    flat = score.flatten()
    times = set()
    for el in flat.notes:
        if el.duration.isGrace:
            continue 
        tie = el.tie
        if not is_new_attack(tie):
            continue
        times.add(round(float(flat.elementOffset(el)), precision))
    return sorted(times)

 
def _attacksByTime(flatPart, precision=4):
    """{time: element} for each new attack in an already-flattened part.
    If several notes start together (voices), keeps the one with the highest
    pitch."""
    attacks = {}
    for el in flatPart.notes:
        if el.duration.isGrace:
            continue
        top =el
        if not is_new_attack(top.tie):
            continue
 
        t = float(round( Fraction(flatPart.elementOffset(el)).limit_denominator(240), 
                  precision))
        if t not in attacks or top.pitch.ps > topNote(attacks[t]).pitch.ps:
     
            attacks[t] = el
    return attacks
 
 
def getScoresDict(score,length=4,):

    """
    Returns {attackTime: {partIndex: ((pitchEntropy, ioiEntropy), noteObject)}}. 
    partIndex 0 is the first part in the score. A part appears under an
    attackTime only if it has a new attack at that time.  
    """ 
    allNotes = {}
    allAttacks = getAttackTimes(score, 4)
 
    # flatten each part once, and index its attacks by time
    flatParts = [p.flatten() for p in score.parts]
    #[{time:element,time2:element2}... for every instrument]
    attackTables = [_attacksByTime(fp, 4) for fp in flatParts]
 

    for attackTime in allAttacks:
        allNotes[attackTime] = {}
        for i, flatPart in enumerate(flatParts):
            el = attackTables[i].get(attackTime)
  
            if el is None:
             
                   continue   
 
            frame = getFrame(flatPart, length, attackTime)#when it attacks
           
            #h is pitch,IOI
            h = getEntropies(frame)
            ornamentBonus=0
            if el.hasOrnament:
                ornamentBonus+=1 
                             #slightly favor higher notes
            allNotes[attackTime][i]= ((h[0]+ ornamentBonus,
                                   h[1]+ornamentBonus), el)
 
    return allNotes       

def getPartsDict(scoresDict):
    """
    Returns {partIndex: {attackTime: ((pitchEntropy, ioiEntropy), noteObject)}}.
    Same entries as scoresDict, grouped by part instead of by attack time.
    """
    partsDict = {}
    for attackTime, parts in scoresDict.items():
        for partIndex, entry in parts.items():
            if partIndex not in partsDict:
                partsDict[partIndex] = {}
            partsDict[partIndex][attackTime] = entry
    return partsDict



   
def build_frame(scores_dict, start_time, end,weight,rangeTup,partToBuild,numParts,
                beam=9,fillRests=True):
    """dynamic programming to find the best sequence of notes to keep in a frame
    """ 
    def modify_recursion_limit(numTimes):
             old_limit = sys.getrecursionlimit()
             needed = numTimes + 200
             if needed > old_limit:
                 sys.setrecursionlimit(needed)
       
                 if needed>10000:
                     raise Exception("piece too long")
    
    #this a list of the times of attack
    allAttackTimes = sorted(scores_dict) 
     
    modify_recursion_limit(len(allAttackTimes))

    choice = {}   
     # (idx, prev_part, prev_pitch) -> (next_idx, next_part, next_pitch, note_or_None)
    cache={}
    
    def best(idx, prev_part, prev_pitch_group):
         
        if idx >= len(allAttackTimes) or allAttackTimes[idx] >= end:
            cache[(idx, prev_part, prev_pitch_group)] = 0.0
            return 0.0                      # terminal: no choice stored

        if (idx, prev_part, prev_pitch_group) in cache:
            return cache[(idx, prev_part, prev_pitch_group)]
        
        t = allAttackTimes[idx]
      
            
        best_score = float('-inf') 
        best_move = None
     
        # option 2: take a candidate note
         
        cands = scores_dict[t].items()
          
        if prev_pitch_group is not None:

            cands = heapq.nsmallest(
                beam, cands,            #we divided by 3 when we made the groups
                key=lambda kv: abs(kv[1][1].pitch.midi - (prev_pitch_group*3+1)))
            if prev_part is not None and prev_part in scores_dict[t]:
                if not any(part == prev_part for part, _ in cands):
                    cands.append((prev_part, scores_dict[t][prev_part]))  
        for part, ((pitch_entropy, ioi_entropy),note_) in cands: 
            gain=0
            #if its out of range and we switch parts, skip
            if note_.pitch.midi < rangeTup[0] or note_.pitch.midi > rangeTup[1]:
                if prev_part is None or part != prev_part:
                    continue
            entropy=(pitch_entropy+ioi_entropy*weight)/(weight+1)
             
            #we punish parts that have no notes
           
            if prev_part is not None and part != prev_part:
                #switching out of high entropy parts is penalized 
                gain -= entropy
            else:
                gain += entropy
            cutoff = round(float(t + note_.duration.quarterLength), 4) 

            nxt = bisect_left(allAttackTimes, cutoff)
            total = gain + best(nxt, part, note_.pitch.midi//3 )
            
            if total > best_score:
                best_score = total 
                best_move = (nxt, part, note_.pitch.midi//3 , note_)
        
        moveOnScore = best(idx + 1,prev_part, prev_pitch_group)  
            
        if moveOnScore>best_score:
             best_score=moveOnScore
             best_move=(idx + 1, prev_part, prev_pitch_group, None)
        
        #the successor of the current state is the best move
        cache[(idx, prev_part, prev_pitch_group)] = best_score
        choice[(idx, prev_part, prev_pitch_group)] = best_move
        return best_score
    ##########################################
    ##########################################
    ##########################################
     
    # Solve
    state = (bisect_left(allAttackTimes, start_time), None, None)
    best(*state)
    
    # Reconstruct by walking the stored decisions forward
    
    #while the state has a successor 
    while state in choice: 
        next_idx, part, pitch_group, note_ = choice[state] 
        if note_ is not None:
 
            #copy note ensures that it doesn't error because the 
            #original note is the same object
            copyNote=note.Note(note_.pitch.midi)
            copyNote.duration = note_.duration 
            absolute_time = allAttackTimes[state[0]]
            del scores_dict[absolute_time][part] 
            for measure in partToBuild.getElementsByClass(stream.Measure):
                start = measure.offset
                barLength = measure.barDuration.quarterLength 

                local = Fraction(absolute_time - start).limit_denominator(240)
                if start <= absolute_time < start + barLength:
                    measure.insert(local, copyNote)
                    break 
        state = (next_idx, part, pitch_group)
    if fillRests: 
        partToBuild.makeRests(fillGaps=True, inPlace=True) 
    return partToBuild
 
def chamberMusicReduction(originalScore,numParts,partslist,start,end,
                          constantParts,transpositions):
    #Partslist refers to a list containing ["S","A","B"] for s represents
    #soprano, b represents bass, a represents alto. Give them respective ranges.
    #S, trebel, A Alto clef, B Bass Clef. Create the parts to have
    #their respective staffs. Go through every part,

    #constantParts are kept as written and are not arranged.
    #transpositions match the original score's parts, before cleanup splits them.
    print("Starting chamber music reduction...")
    constantParts = list(constantParts or [])
    transpositions = list(transpositions or ["C"] * len(originalScore.parts))
    if len(transpositions) != len(originalScore.parts):
        raise ValueError(
            "transpositions must have the same length as the number of parts in the original score."
        )
    transpose_score(originalScore, transpositions)
    kept_in_score = [originalScore.parts[i] for i in constantParts]
    kept = []
    for part in kept_in_score:
        copied = copy.deepcopy(part)
        copied.partName = part.partName
        kept.append(copied)
     
    for part in kept_in_score:
        originalScore.remove(part)
    #entirely mutating
    cleanUp(originalScore)
    #tenative score
    newScore=createNewScore(originalScore,numParts)
     
    def modifyRangeList(partslist):
        ranges = {
            "S": (60, 127),
            "A": (55, 74),
            "B": (10, 60)
        }

        # Group indices by instrument
        groups = {
            instrument: [i for i, p in enumerate(partslist) if p == instrument]
            for instrument in ranges
        }

        # Interleave instruments in S, A, B order
        ordered = []
        max_length = max((len(group) for group in groups.values()), default=0)

        for i in range(max_length):
            for instrument in ("S", "A", "B"):
                if i < len(groups[instrument]):
                    ordered.append(instrument) 
        return [ranges[p] for p in ordered]
              
    newRangeList=modifyRangeList(partslist)
    clefForRole = {
        "S": clef.TrebleClef(),
        "A": clef.AltoClef(),
        "B": clef.BassClef(),
    }
    for index, role in enumerate(partslist):
        firstMeasure = newScore.parts[index].getElementsByClass(stream.Measure)[0]
        firstMeasure.insert(0, clefForRole[role])

    scores_dict=getScoresDict(originalScore)
    standardize_scores(scores_dict)
    
    def modify_scores_dict(originalScore,part,scoresDict):
        attackTimes = sorted(scoresDict)
        for note_ in part.flatten().getElementsByClass(note.Note):
            offset = float(round( note_.offset , 4)) 

            #adjust offset to account for error
            closestIndex = bisect_left(attackTimes, offset)
            if closestIndex == 0:
                offset = attackTimes[0]
            elif closestIndex == len(attackTimes):
                offset = attackTimes[-1]
            else:
                before = attackTimes[closestIndex - 1]
                after = attackTimes[closestIndex]
                if abs(offset - before) <= abs(after - offset):
                    offset = before
                else:
                    offset = after
            notesAtTime = scoresDict[offset]
            partFrame = getFrame(part, 3, offset)
            for index, scorePart in enumerate(originalScore.parts):
                if index not in notesAtTime: 
                    continue
                scoreFrame = getFrame(scorePart, 3, offset)
                onsetScore, pitchScore = similarity(partFrame, scoreFrame)
             
                heuristic, noteObj = notesAtTime[index]
                if not (heuristic[0] and heuristic[1]):
                    continue
                #we only want to punish if the onset similarity is unusually high
                if onsetScore>0.6:
                    scoresDict[offset][index] = ((heuristic[0]- onsetScore*3,
                                            heuristic[1]- pitchScore*3), noteObj
                                        )
                   
    newRangeList=modifyRangeList(partslist)
    shiftIntoRange(originalScore, newRangeList)
    print("building_parts")
    #build the frame for each part
    for index in range(numParts): 
        #soprano parts prioritize higher onset entropy 
        weight=10 if index%3==0 else(1 if index%3==1 else 1/10)
        if numParts==2:
            weight=10 if index==0 else 1/10
        build_frame(scores_dict, start, end,weight,
                                newRangeList[index],
                                newScore.parts[index], numParts,
                                fillRests=True)
        if index!=numParts-1:
           modify_scores_dict(originalScore,newScore.parts[index],scores_dict)
    for part in kept:
        newScore.insert(0, part)
    return newScore

 
 