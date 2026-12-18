"""Tests for chart.py and judge.py:  python3 test_judge.py"""
from chart import parse, DON, KA
from judge import Judge

fails = 0
def check(cond, msg):
    global fails
    print(("PASS: " if cond else "FAIL: ") + msg)
    fails += 0 if cond else 1

ch = parse("""
# title: t
# bpm: 120
# lead_in: 1.0
d.k.D.K.
1020,
""")
check(ch.title == "t" and ch.bpm == 120 and len(ch.notes) == 6, "parse: 6 notes")
check([round(n.t, 3) for n in ch.notes] == [1.0, 1.5, 2.0, 2.5, 3.0, 4.0], "parse: note times")
check([(n.kind, n.big) for n in ch.notes[:4]] == [(DON, False), (KA, False), (DON, True), (KA, True)], "parse: kinds")

j = Judge(ch)
check(j.hit(DON, 1.02)[0] == "GOOD", "DON 20 ms late -> GOOD")
check(j.hit(KA, 1.5 - 0.12)[0] == "EARLY", "KA 120 ms early -> EARLY (ignored)")
check(not ch.notes[1].judged and j.combo == 1, "EARLY keeps the note open and the combo")
check(j.hit(KA, 1.5 - 0.08)[0] == "OK", "KA 80 ms early -> OK")
check(j.hit(KA, 1.98)[0] == "WRONG", "wrong drum on a DON -> WRONG (ignored)")
check(not ch.notes[2].judged and j.combo == 2, "WRONG keeps the note open and the combo")
check(j.hit(DON, 2.0, stick=0)[0] == "HALF", "big DON, one stick only -> HALF (not counted)")
check(not ch.notes[2].judged and j.combo == 2, "HALF keeps the big note open")
check(j.hit(DON, 2.01, stick=0)[0] == "HALF", "same stick again -> still HALF")
r, n = j.hit(DON, 2.03, stick=1)
check(r == "GOOD" and n.big and abs(n.error - 0.02) < 1e-9, "other stick within 40 ms -> GOOD, timing = mean of the two")
check(j.score == 300 + 150 + 600, "big hit scores double")
check(j.hit(KA, 2.5, stick=0)[0] == "HALF", "big KA, first stick -> HALF")
check(j.hit(KA, 2.56, stick=1)[0] == "HALF", "second stick 60 ms later -> too late, HALF again")
check(not ch.notes[3].judged, "one-handed big KA is not judged")
check(j.hit(DON, 3.5)[0] is None, "hit with no note nearby -> ignored")
missed = j.update(3.0 + 0.2)
check(ch.notes[3].judged == "MISS" and ch.notes[4].judged == "MISS", "one-handed big note and unhit note -> MISS")
check(j.hit(KA, 4.12)[0] == "BAD", "120 ms late -> BAD")
check(j.finished, "all notes judged")
check(j.counts == {"GOOD": 2, "OK": 1, "BAD": 1, "MISS": 2, "EARLY": 1, "WRONG": 1} and j.big_bonus == 1, f"counts {j.counts}")
check(abs(j.mean_error_ms() - (20 - 80 + 20) / 3) < 1e-6, f"mean error {j.mean_error_ms():.1f} ms")

# late BLE hit must still find its note if update() runs with a grace time
ch2 = parse("# bpm: 120\n# lead_in: 1.0\nd.......")
j2 = Judge(ch2)
j2.update(1.0 + 0.15 - 0.06)        # game loop at t=1.15 with 60 ms grace
check(j2.hit(DON, 1.11)[0] == "BAD", "hit 110 ms late, arriving later, still judged (BAD window)")

print("\nALL PASSED" if not fails else f"\n{fails} FAILED")
raise SystemExit(fails != 0)
