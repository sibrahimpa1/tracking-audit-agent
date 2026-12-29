"""The purchase watch: it finds a break fast, and stays quiet when nothing is wrong."""
import math
import random

from trackaudit.watch import SLOT, headline, scan


def poisson(rng, mean):
    limit, n, p = math.exp(-mean), 0, rng.random()
    while p > limit:
        n, p = n + 1, p * rng.random()
    return n


def slots(rng, days, per_slot, rate=lambda i: 1.0):
    """Orders arrive at random, 2% never reach the thank-you page, and rate says how often a purchase is sent."""
    out = []
    for i in range(days * 48):
        n = poisson(rng, per_slot(i))
        good = sum(rng.random() < .98 for _ in range(n))
        r = rate(i)
        out.append({"at": i * SLOT, "expected": n, "counted": round(good * r) if r >= 1 else sum(rng.random() < r for _ in range(good))})
    return out


def day(i):  # a small shop, almost nothing at night
    return 6 * max(0, math.sin((i % 48) / 48 * 2 * math.pi - 1.5)) + .2


def test_no_false_alarm_in_two_years_of_normal_days():
    rng = random.Random(7)
    assert sum(len(scan(slots(rng, 73, day))) for _ in range(10)) == 0


def test_doubles_and_silence_are_found_the_same_day():
    rng = random.Random(3)
    for rate, kind in ((2.0, "over"), (0.0, "under"), (.3, "under")):
        for _ in range(20):
            got = scan(slots(rng, 12, day, lambda i: rate if 48 * 5 + 20 <= i < 48 * 9 else 1.0))
            assert [g["kind"] for g in got] == [kind]
            began, seen, over = (got[0]["from"] / SLOT, got[0]["seen"] / SLOT, got[0]["to"] / SLOT)
            assert 48 * 5 + 10 <= began <= 48 * 5 + 40 and seen - (48 * 5 + 20) <= 36 and 48 * 9 - 16 <= over  # nights have almost no orders to tell from
            assert over <= 48 * 10


def test_an_open_incident_and_its_headline():
    s = [{"at": i * SLOT, "expected": 5, "counted": 5 if i < 10 else 0} for i in range(20)]
    [i] = scan(s)
    assert i["to"] is None and i["from"] == 10 * SLOT and i["expected"] == 50 and headline(i) == "GA4 gets no purchases"
    assert headline({"kind": "over", "expected": 10, "counted": 20}) == "GA4 counts 2.0 purchases per order"
    assert headline({"kind": "under", "expected": 10, "counted": 4}) == "GA4 misses 60% of purchases"


def test_quiet_hours_and_no_data_say_nothing():
    assert scan([]) == [] and scan([{"at": i * SLOT, "expected": 0, "counted": 0} for i in range(500)]) == []
