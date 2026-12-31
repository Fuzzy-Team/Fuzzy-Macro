"""Catching Star Shower stars: finding the green disks, choosing between them, and a run of the whole pattern."""
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")

from modules.misc import ai_gather_common as agc
from modules.misc import star_shower
from modules.misc.settings_defaults import DEFAULT_GENERAL_SETTINGS

ROOT = Path(__file__).resolve().parents[1]
SIZES = [(1364, 732), (1440, 900), (1920, 1080)]
LIME = (60, 255, 70)
SPEED = 29 / 4


def _frame(size, disks, color=LIME):
    """A field with a disk of the given radius at every (right, forward, radius)."""
    width, height = size
    frame = np.full((height, width, 4), (60, 120, 50, 255), np.uint8)
    homography = agc.compute_homography(width, height)
    inverse = np.linalg.inv(homography)
    turn = np.linspace(0, 2 * np.pi, 60)
    for right, forward, radius in disks:
        x, y, w = inverse.dot(np.array(
            [right + radius * np.cos(turn), -(forward + radius * np.sin(turn)), np.ones_like(turn)]))
        cv2.fillPoly(frame, [np.stack([x / w, y / w], axis=1).round().astype(np.int32)], color + (255,))
    return frame, homography


def _assert_near(found, expected):
    assert len(found) == len(expected)
    for (x, y), (at_x, at_y) in zip(sorted(found), sorted(expected)):
        assert math.hypot(x - at_x, y - at_y) < 0.3


# --- finding the disks ---


@pytest.mark.parametrize("size", SIZES)
def test_disks_are_found_where_they_are_on_the_field(size):
    places = [(0, 0), (4, 3), (-6, 5), (2, -4), (-1, 11)]
    _assert_near(star_shower.find_disks(*_frame(size, [(x, y, 0.95) for x, y in places])), places)


@pytest.mark.parametrize("disks, color", [
    ([], LIME),
    ([(3, 4, 2.7)], LIME), # a falling coconut
    ([(3, 4, 0.3)], LIME), # a small green effect
    ([(3, 4, 0.95)], (60, 190, 70)), # grass
])
def test_other_green_things_are_not_stars(disks, color):
    assert star_shower.find_disks(*_frame(SIZES[1], disks, color)) == []


def test_a_half_covered_coconut_is_not_a_star():
    frame, homography = _frame(SIZES[1], [(3, 4, 2.7)])
    x, _, w = np.linalg.inv(homography).dot((2.8, -4, 1))
    frame[:, :int(x / w)] = 0  # a menu over most of it
    assert star_shower.find_disks(frame, homography) == []


def test_a_partly_covered_disk_and_two_touching_disks_are_found():
    frame, homography = _frame(SIZES[1], [(3, 4, 0.95), (-4, 4, 0.95), (-2.4, 4, 0.95)])
    x, y, w = np.linalg.inv(homography).dot((3.5, -4, 1))
    cv2.circle(frame, (int(x / w), int(y / w)), 12, (0, 200, 255, 255), -1)  # a bee
    _assert_near(star_shower.find_disks(frame, homography), [(3, 4), (-4, 4), (-2.4, 4)])


# --- choosing where to stand ---


def _anywhere(spot):
    return spot


def _shower(*disks):
    """Stars seen twice, given as (x, y, seconds until they land). The time is 0."""
    stars = star_shower.StarShower()
    for x, y, lands in sorted(disks, key=lambda disk: disk[2]):
        born = lands - star_shower.FALL_SECONDS
        stars._disks.append({"x": x, "y": y, "earliest": lands, "lands": lands, "seen": max(born, 0), "looked": 0,
                             "sightings": 2})
    return stars


def test_a_disk_counts_after_two_looks_and_goes_away_when_it_is_gone():
    stars = star_shower.StarShower()
    stars.see([], 9.9)
    stars.see([(2, 0)], 10.0)
    assert stars.next_spot(0, 0, SPEED, 10.0, _anywhere) is None
    stars.see([(2.2, 0)], 10.1)
    assert stars.next_spot(0, 0, SPEED, 10.1, _anywhere) == pytest.approx((2.1, 0))
    version = stars.version
    stars.see([], 10.5)
    assert stars.next_spot(0, 0, SPEED, 10.5, _anywhere) is not None  # a balloon can hide it for a moment
    stars.see([], 11.0)
    assert stars.next_spot(0, 0, SPEED, 11.0, _anywhere) is None
    assert stars.version != version


def test_a_disk_behind_the_edge_of_the_screen_is_remembered_until_its_star_lands():
    stars = star_shower.StarShower()
    for when in (10.0, 10.1):
        stars.see([(2, 0)], when)
    for when in (11.0, 12.0, 12.7):
        stars.see([], when, in_view=lambda x, y: False)
    assert stars.next_spot(1.8, 0, SPEED, 12.7, _anywhere) is not None
    stars.see([], 13.5, in_view=lambda x, y: False)
    assert stars._disks == []


def test_a_disk_that_just_came_into_view_may_be_about_to_go():
    stars = star_shower.StarShower()
    stars.see([], 9.9, in_view=lambda x, y: False)
    for when in (10.0, 10.1):
        stars.see([(8, 0)], when)
    # It lands by 12.8. Halfway there is too soon to get there without Haste.
    assert stars.next_spot(0, 0, SPEED * 0.7, 10.1, _anywhere) is None
    assert stars.next_spot(0, 0, SPEED, 10.1, _anywhere) == pytest.approx((8, 0))
    # Someone already standing there waits as long as the disk shows.
    for when in (11.5, 12.7, 13.0):
        stars.see([(8, 0)], when)
        assert stars.next_spot(8, 0, SPEED, when, _anywhere) is not None
    stars.see([], 13.3)
    assert stars.next_spot(8, 0, SPEED, 13.3, _anywhere) is None


def test_it_goes_to_the_star_that_leaves_time_for_the_others():
    # The one at the left lands last, so the right one comes first even though it's further away.
    assert _shower((-3, 0, 2.6), (4, 0, 1.0)).next_spot(0, 0, SPEED, 0.0, _anywhere) == (4, 0)


def test_a_star_that_cannot_be_reached_is_skipped():
    stars = _shower((10, 0, 0.5), (-2, 0, 2.0))
    assert stars.next_spot(0, 0, SPEED, 0.0, _anywhere) == (-2, 0)
    assert _shower((10, 0, 0.5)).next_spot(0, 0, SPEED, 0.0, _anywhere) is None
    # The same star is in reach with Haste.
    assert _shower((10, 0, 0.5)).next_spot(0, 0, SPEED * 4, 0.0, _anywhere) == (10, 0)


def test_two_stars_are_worth_more_than_one():
    # Going to the far one first leaves no time for the two near ones.
    stars = _shower((9, 0, 1.4), (-3, 0, 1.5), (-5, 0, 2.2))
    assert stars.next_spot(0, 0, SPEED, 0.0, _anywhere) == (-3, 0)


def test_it_stays_until_the_star_has_landed():
    here, next_one = (0, 0, 0.0), (3, 0, 1.5)
    assert _shower(here, next_one).next_spot(0, 0, SPEED, 0.1, _anywhere) == (0, 0)
    assert _shower(here, next_one).next_spot(0, 0, SPEED, 0.3, _anywhere) == (3, 0)


def test_a_star_outside_the_field_is_skipped():
    stars = _shower((3, 0, 1.0))
    assert stars.next_spot(0, 0, SPEED, 0.0, lambda spot: None) is None


def test_something_green_that_stays_is_ignored():
    stars = star_shower.StarShower()
    when = 10.0
    while when < 10.0 + star_shower.FALL_SECONDS + star_shower.LINGER_SECONDS + 0.2:
        stars.see([(2, 0)], when)
        when += 0.1
    assert stars.next_spot(0, 0, SPEED, when, _anywhere) is None
    # Bees hide it for a while and it comes back
    stars.see([], when + 5)
    for later in (6.0, 6.1, 6.2):
        stars.see([(2, 0)], when + later)
        assert stars.next_spot(0, 0, SPEED, when + later, _anywhere) is None


# --- the pattern ---


def _simulate(overrides, stars, seconds=20, tokens="[]", movespeed=29):
    """In a new process, because a run replaces the macro's modules."""
    script = f"""
import json, sys
sys.path.insert(0, {str(ROOT / "tools")!r})
import ai_gather_sim as sim
stars = [sim.Star(*star) for star in {stars!r}]
result = sim.simulate(0, seconds={seconds}, tokens={tokens}, movespeed={movespeed}, stars=stars, overrides={overrides!r})
print("RESULT" + json.dumps(result))
"""
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=300)
    lines = [line for line in done.stdout.splitlines() if line.startswith("RESULT")]
    assert lines, done.stderr[-2000:]
    return json.loads(lines[0][len("RESULT"):])


# The pretend field goes 11.25 tiles up and 7.65 right from its middle.
ON = {"catch_star_shower": True, "field_drift_compensation": True, "field_size": [23.0, 15.6]}
# x, y, when the disk shows
STARS = [(4, 5, 3.0), (-3, 6, 4.5), (-5, 2, 6.0), (0, -2, 7.5), (6.5, 0, 9.0)]


def test_the_setting_is_off_by_default():
    assert DEFAULT_GENERAL_SETTINGS["catch_star_shower"] is False


def test_the_pattern_catches_the_stars_and_goes_back_to_gathering():
    tokens = '[sim.Token("Haste", 1.0, 1.0, 14.0, 20.0)]'
    result = _simulate(ON, STARS, tokens=tokens)
    assert result["stars_caught"] == 5
    assert result["collected"] == 1


def test_the_pattern_ignores_the_stars_while_the_setting_is_off():
    result = _simulate({"field_drift_compensation": True}, STARS)
    assert result["stars_caught"] == 0
    assert result["distance_walked"] == _simulate({"field_drift_compensation": True}, [])["distance_walked"]


def test_the_pattern_stays_inside_the_field():
    # The middle of the first disk is on the field's edge, and the second is outside.
    result = _simulate(ON, [(7.4, 2, 3.0), (9, -2, 6.0)])
    assert result["seconds_at_edge"] == 0
    assert result["stars_caught"] == 1


def test_a_field_with_an_unknown_middle_keeps_the_stars_near_the_start():
    result = _simulate({"catch_star_shower": True, "field_center": None}, [(3, 3, 3.0), (0, 10.5, 6.0)])
    assert result["stars_caught"] == 1
    assert result["max_sprinkler_distance"] < 7
