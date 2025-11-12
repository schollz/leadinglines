import math
from itertools import combinations, product
from scipy.optimize import linear_sum_assignment
import click
import subprocess
from pathlib import Path

note_to_midi = {
    'C': 0, 'C#': 1, 'Db': 1, 'D': 2, 'D#': 3, 'Eb': 3, 'E': 4,
    'F': 5, 'F#': 6, 'Gb': 6, 'G': 7, 'G#': 8, 'Ab': 8, 'A': 9,
    'A#': 10, 'Bb': 10, 'B': 11
}

def abs_cost(a, b):
    return abs(a - b)

def chord_to_pitches(symbol, base_octave=4):
    i = 1 + (len(symbol) > 1 and symbol[1] in ['#', 'b'])
    root_name = symbol[:i]
    quality = symbol[i:].lower()
    root = note_to_midi[root_name.upper()] + base_octave * 12
    if quality in ('m', 'min', 'minor'):
        intervals = [0, 3, 7]
    elif quality in ('dim', '°'):
        intervals = [0, 3, 6]
    elif quality in ('aug', '+'):
        intervals = [0, 4, 8]
    elif quality in ('sus2',):
        intervals = [0, 2, 7]
    elif quality in ('sus4',):
        intervals = [0, 5, 7]
    else:
        intervals = [0, 4, 7]
    return [root + i for i in intervals]

def generate_inversions(chord, center_pitch, max_spread=12):
    invs = []
    for oct_shifts in product([-12, 0, 12], repeat=len(chord)):
        inv = [chord[i] + oct_shifts[i] for i in range(len(chord))]
        inv.sort()
        if min(inv) >= center_pitch - max_spread and max(inv) <= center_pitch + max_spread:
            invs.append(inv)
    out = []
    for inv in invs:
        if inv not in out:
            out.append(inv)
    return out

def best_assignment(prev_voices, next_chord):
    V = len(prev_voices)
    best = None
    for subset_idx in combinations(range(len(next_chord)), V):
        subset = [next_chord[k] for k in subset_idx]
        cost_matrix = [[abs_cost(prev_voices[i], subset[j]) for j in range(V)] for i in range(V)]
        row_ind, col_ind = linear_sum_assignment(cost_matrix)
        total_cost = sum(cost_matrix[i][col_ind[i]] for i in range(V))
        if best is None or total_cost < best[0]:
            best = (total_cost, subset, col_ind)
    total, subset, assign = best
    new_pitches = [subset[assign[i]] for i in range(V)]
    return new_pitches, total

def voice_lead_three(chords, crossing_penalty=0.0, max_spread=12):
    first = sorted(chords[0])
    while len(first) < 3:
        first.append(first[-1])
    first = sorted(first[:3])
    best_cycle = None
    best_lines = None
    for first_inv in generate_inversions(first, 66):
        voices = first_inv[:3]
        lines = [[v] for v in voices]
        for t in range(1, len(chords) + 1):
            nxt = chords[t % len(chords)]
            prev_mean = sum(voices) / len(voices)
            invs = generate_inversions(nxt, prev_mean, max_spread=max_spread)
            best_total = math.inf
            best_voicing = None
            for inv in invs:
                new_voices, total = best_assignment(voices, inv)
                if crossing_penalty > 0:
                    for i in range(3):
                        for j in range(i + 1, 3):
                            if not ((voices[i] <= voices[j] and new_voices[i] <= new_voices[j]) or
                                    (voices[i] >= voices[j] and new_voices[i] >= new_voices[j])):
                                total += crossing_penalty
                if total < best_total:
                    best_total = total
                    best_voicing = new_voices
            voices = best_voicing
            if t < len(chords):
                for i in range(3):
                    lines[i].append(voices[i])
        total_cycle_cost = sum(abs_cost(lines[i][-1], lines[i][0]) for i in range(3))
        if best_cycle is None or total_cycle_cost < best_cycle:
            best_cycle = total_cycle_cost
            best_lines = lines
    return best_lines

def adjust_registers(lines):
    out = [[], [], []]
    for a, b, c in zip(*lines):
        x = a
        while x < 50:
            x += 12
        while x > 70:
            x -= 12
        y = b
        while y < 52:
            y += 12
        while y > 80:
            y -= 12
        z = c
        while z < 66:
            z += 12
        while z > 82:
            z -= 12
        out[0].append(x)
        out[1].append(y)
        out[2].append(z)
    return out


def midi_to_ly(n):
    names = ['c','cis','d','dis','e','f','fis','g','gis','a','ais','b']
    name = names[n % 12]
    octv = (n - 48) // 12
    if octv > 0:
        name += "'" * octv
    elif octv < 0:
        name += "," * (-octv)
    return name

def lines_to_ly(lines):
    lh = " ".join(midi_to_ly(n) + "4" for n in lines[0])
    rh1 = " ".join(midi_to_ly(n) + "4" for n in lines[1])
    rh2 = " ".join(midi_to_ly(n) + "4" for n in lines[2])
    return lh, rh1, rh2

def make_lilypond(lh, rh1, rh2, title="Voice Leading", tempo=80):
    return f"""
\\version "2.24.3"
\\header{{ title = "{title}" }}
musicLH = {{ \\clef bass {lh} }}
musicRHone = {{ \\voiceOne {rh1} }}
musicRHtwo = {{ \\voiceTwo {rh2} }}
\\score {{
  \\new PianoStaff <<
    \\new Staff = "RH" {{
      \\clef treble
      \\time 4/4
      \\tempo 4 = {tempo}
      <<
        \\new Voice = "one" {{ \\musicRHone }}
        \\\\
        \\new Voice = "two" {{ \\musicRHtwo }}
      >>
    }}
    \\new Staff = "LH" {{
      \\clef bass
      \\time 4/4
      \\musicLH
    }}
  >>
  \\layout{{}}
  \\midi{{}}
}}
""".strip()+"\n"

@click.command()
@click.argument('chords', nargs=-1)
@click.option('--outfile', default='voice_leading', help='Output basename (no extension)')
@click.option('--tempo', default=80, type=int)
@click.option('--render/--no-render', default=True)
def main(chords, outfile, tempo, render):
    chord_list = [chord_to_pitches(ch) for ch in chords]
    lines = voice_lead_three(chord_list, crossing_penalty=0.5)
    lines = adjust_registers(lines)
    lh, rh1, rh2 = lines_to_ly(lines)
    ly = make_lilypond(lh, rh1, rh2, title=" ".join(chords), tempo=tempo)
    ly_path = Path(f"{outfile}.ly")
    ly_path.write_text(ly, encoding="utf-8")
    if render:
        subprocess.run(["lilypond", "-o", outfile, str(ly_path)], check=True)

if __name__ == "__main__":
    main()
