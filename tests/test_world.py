"""A baked world as a game sees it: the course, and where a car is on it."""

import dataclasses
import json
import math
import os

import numpy as np
import pytest
from OpenGLContext.loaders.tiles3d.sample import build_sample_tileset
from OpenGLContext.scenegraph.props import Prop, props_table
from OpenGLContext.scenegraph.road import SIGHT_REACH
from OpenGLContext.scenegraph.roadworks import BoreCut, TunnelProfile
from OpenGLContext.scenegraph.terrain import HeightField
from OpenGLContext.testing import physics as engine

from glisteel import game
from glisteel.car import Car
from glisteel.traffic import TrafficCar
from glisteel.world import (
    Course,
    RaceWorld,
    Structure,
    clear_of_roads,
    courses_in,
    load_courses,
    standalone_physics,
    static_ground,
)


class TestWhereALapBegins:
    """A world says where its own start line is, and the game has to put the
    car on it.

    The baker writes the station its chequered line and its gantry are built
    at. Ignored, the car is stood at whatever point of the centreline the array
    happens to begin at -- which on a circuit routed through a landscape is
    somewhere else entirely, and quite possibly half on the shoulder -- while
    the line the lap is timed across is drawn a kilometre away.
    """

    def _ring(self, start=0.0, points=64, radius=100.0):
        angle = np.linspace(0.0, 2 * math.pi, points, endpoint=False)
        line = np.stack([radius * np.cos(angle), np.zeros(points),
                         radius * np.sin(angle)], axis=-1)
        return courses_in({'extras': {'roads': [{
            'name': 'ring', 'centreline': line.tolist(), 'closed': True,
            'length': 2 * math.pi * radius, 'start': start}]}})[0]

    def test_a_world_that_names_one_is_taken_at_its_word(self) -> None:
        course = self._ring(start=300.0)
        assert course.stations[course.start_index] == pytest.approx(300.0,
                                                                    abs=12.0)

    def test_and_a_world_that_does_not_starts_where_its_line_does(self) -> None:
        assert self._ring().start_index == 0

    def test_the_car_is_stood_on_the_line_the_world_drew(self) -> None:
        course = self._ring(start=300.0)
        at, _heading = course.grid_position(course.start_index)
        along = course.stations[course.nearest(at)[0]]
        assert float(along) == pytest.approx(300.0, abs=12.0)


class TestHowFarOffTheLineACarIs:
    """Measured to the road, not to the nearest point written down for it. A
    course is a shape sampled every few metres, and a car exactly on the line
    but half way between two samples is on the line."""

    def _straight(self, spacing=8.0, points=40):
        line = np.stack([np.arange(points) * spacing, np.zeros(points),
                         np.zeros(points)], axis=-1)
        return Course(name='straight', centreline=line, carriageway_width=7.2,
                      total_width=10.6, closed=False,
                      length=float((points - 1) * spacing))

    def test_a_car_on_the_line_is_on_the_line(self) -> None:
        course = self._straight()
        for along in (0.0, 1.0, 4.0, 7.9, 12.0, 100.0):
            assert course.nearest((along, 0.0, 0.0))[1] \
                == pytest.approx(0.0, abs=1e-6)

    def test_a_car_beside_it_is_that_far_beside_it(self) -> None:
        course = self._straight()
        assert course.nearest((12.0, 0.0, 3.0))[1] == pytest.approx(3.0)

    def test_height_does_not_count(self) -> None:
        """A car in the air over the track is still on the track."""
        course = self._straight()
        assert course.nearest((12.0, 40.0, 0.0))[1] == pytest.approx(0.0, abs=1e-6)

    def test_the_index_is_still_a_point_of_the_line(self) -> None:
        course = self._straight()
        index, _off = course.nearest((12.0, 0.0, 0.0))
        assert 0 <= index < len(course.centreline)

    def test_it_is_the_nearer_of_the_two_it_lies_between(self) -> None:
        course = self._straight(spacing=8.0)
        assert course.nearest((17.0, 0.0, 0.0))[0] == 2

    def test_a_closed_course_measures_across_its_join(self) -> None:
        angle = np.linspace(0.0, 2 * math.pi, 64, endpoint=False)
        line = np.stack([100.0 * np.cos(angle), np.zeros(64),
                         100.0 * np.sin(angle)], axis=-1)
        course = Course(name='ring', centreline=line, carriageway_width=7.2,
                        total_width=10.6, closed=True, length=628.0)
        # Between the last point and the first, on the circle.
        between = 0.5 * (line[-1] + line[0])
        between *= 100.0 / np.linalg.norm(between[[0, 2]])
        assert course.nearest(between)[1] < 0.2

    def test_an_open_course_does_not_join_its_ends(self) -> None:
        course = self._straight(points=10, spacing=8.0)
        far = (36.0, 0.0, 400.0)
        assert course.nearest(far)[1] == pytest.approx(400.0, abs=0.1)

    def test_on_road_follows_it(self) -> None:
        course = self._straight()
        assert course.on_road((12.0, 0.0, 0.0))
        assert not course.on_road((12.0, 0.0, 9.0))


class TestTheRoadsOwnSection:
    """A game builds the carriageway's collider itself, because tile geometry
    changes resolution under a car and the surface must not. The cut comes with
    the world."""

    def _course(self, **profile):
        line = np.stack([np.arange(20) * 8.0, np.zeros(20), np.zeros(20)],
                        axis=-1)
        return Course(name='r', centreline=line, carriageway_width=7.2,
                      total_width=10.6, closed=False, length=152.0,
                      profile=profile)

    def test_a_course_without_one_still_has_a_profile(self) -> None:
        """An older world says only how wide it is; the cut is inferred from
        that rather than refused."""
        found = self._course().road_profile()
        assert found.carriageway_width == pytest.approx(7.2)
        assert found.total_width == pytest.approx(10.6, abs=0.1)

    def test_the_numbers_a_world_gives_are_the_ones_used(self) -> None:
        found = self._course(laneWidth=3.0, lanes=2, shoulderWidth=0.5,
                             shoulderDrop=0.04, vergeWidth=0.8, vergeDrop=0.3,
                             crossfall=0.025, textureLength=20.0)
        profile = found.road_profile()
        assert profile.lane_width == pytest.approx(3.0)
        assert profile.verge_drop == pytest.approx(0.3)
        assert profile.total_width == pytest.approx(3.0 * 2 + 2 * (0.5 + 0.8))

    def test_it_is_read_out_of_a_baked_world(self, tmp_path) -> None:
        line = [[float(i) * 8.0, 0.0, 0.0] for i in range(20)]
        document = {'asset': {'version': '1.1'}, 'geometricError': 1.0,
                    'root': {'boundingVolume': {'box': [0] * 12},
                             'geometricError': 0.0},
                    'extras': {'roads': [{
                        'name': 'r', 'closed': False, 'length': 152.0,
                        'carriagewayWidth': 7.2, 'totalWidth': 10.6,
                        'centreline': line,
                        'profile': {'laneWidth': 3.0, 'lanes': 2,
                                    'shoulderWidth': 0.5, 'shoulderDrop': 0.04,
                                    'vergeWidth': 0.8, 'vergeDrop': 0.3,
                                    'crossfall': 0.025, 'textureLength': 20.0}}]}}
        path = tmp_path / 'tileset.json'
        path.write_text(json.dumps(document))
        course = load_courses(str(path))[0]
        assert course.road_profile().lane_width == pytest.approx(3.0)


class TestWhereTheGroundIsOpened:
    """A bore runs inside a hill and the hill's surface is still drawn over it,
    so the collider has to be cut for the road to pass. The cut has to start
    before the portal: the ground beside a portal is a cutting sampled on a
    grid metres wide, and where the two meet it rides over the carriageway."""

    def _course(self):
        line = np.stack([np.arange(200) * 8.0, np.zeros(200), np.zeros(200)],
                        axis=-1)
        return Course(name='r', centreline=line, carriageway_width=7.2,
                      total_width=10.6, closed=False, length=1592.0,
                      structures=(Structure('tunnel', 400.0, 800.0),))

    def test_the_ground_over_the_bore_is_cut(self) -> None:
        course = self._course()
        assert bool(course.inside('tunnel', np.array([600.0]),
                                  np.array([0.0]))[0])

    def test_the_ground_well_before_it_is_not(self) -> None:
        course = self._course()
        assert not bool(course.inside('tunnel', np.array([100.0]),
                                      np.array([0.0]))[0])

    def test_the_cut_reaches_back_up_the_approach(self) -> None:
        course = self._course()
        just_before = np.array([390.0])
        assert not bool(course.inside('tunnel', just_before, np.array([0.0]))[0])
        assert bool(course.inside('tunnel', just_before, np.array([0.0]),
                                  along=30.0)[0])

    def test_it_reaches_past_the_far_portal_too(self) -> None:
        course = self._course()
        assert bool(course.inside('tunnel', np.array([810.0]), np.array([0.0]),
                                  along=30.0)[0])

    def test_it_does_not_reach_further_than_it_is_told(self) -> None:
        course = self._course()
        assert not bool(course.inside('tunnel', np.array([300.0]),
                                      np.array([0.0]), along=30.0)[0])

    def test_a_kind_the_road_does_not_have_cuts_nothing(self) -> None:
        course = self._course()
        assert not course.inside('bridge', np.array([600.0]),
                                 np.array([0.0])).any()


class TestTheObstaclesInAWorld:
    """A boulder on the verge is a thing to hit, and a thing to hit has to be
    there whether or not the tile it is drawn in happens to be loaded. So the
    props travel in the tileset's extras and the world stands them up itself,
    the same way it does the road."""

    def test_a_world_reads_the_props_it_carries(self, tmp_path) -> None:
        assert len(_race(_world_with_props(tmp_path)).props.props) == 2

    def test_a_world_with_none_is_not_an_error(self, tmp_path) -> None:
        assert _race(build_sample_tileset(str(tmp_path))).props.props == []

    def test_they_are_not_in_the_physics_world_until_it_streams(self, tmp_path) -> None:
        world = _race(_world_with_props(tmp_path))
        assert world.props.standing == []

    def test_streaming_near_one_stands_it_up(self, tmp_path) -> None:
        world = _race(_world_with_props(tmp_path))
        world.stream((0.0, 2.0, 0.0), 1080.0)
        assert [one.kind for one in world.props.standing] == ['rock']

    def test_streaming_away_takes_it_down(self, tmp_path) -> None:
        world = _race(_world_with_props(tmp_path))
        world.stream((0.0, 2.0, 0.0), 1080.0)
        world.stream((4000.0, 2.0, 4000.0), 1080.0)
        assert world.props.standing == []


class TestTheStoneUnderfoot:
    """Loose stone is *ground*, not an obstacle: walk onto one and you stand on
    it. It travels in its own channel because the two are held at different
    reaches -- a boulder has to stop a car from a long way off, and a stone
    matters where a wheel is."""

    def test_a_world_reads_the_stone_it_carries(self, tmp_path) -> None:
        assert len(_race(_world_with_stones(tmp_path)).stones.props) == 2

    def test_a_world_with_none_is_not_an_error(self, tmp_path) -> None:
        assert _race(build_sample_tileset(str(tmp_path))).stones.props == []

    def test_a_world_carrying_its_stone_as_a_table_reads_it(self, tmp_path) -> None:
        """A baked world's stone is tens of thousands, written as a table
        beside the tileset with only its name and count in the extras."""
        world = _race(_world_with_stones(tmp_path, table=True))
        assert [one.kind for one in world.stones.props] == ['stone0', 'stone1']
        world.stream((0.0, 2.0, 0.0), 1080.0)
        assert [one.kind for one in world.stones.standing] == ['stone0']

    def test_streaming_near_one_stands_it_up(self, tmp_path) -> None:
        world = _race(_world_with_stones(tmp_path))
        world.stream((0.0, 2.0, 0.0), 1080.0)
        assert [one.kind for one in world.stones.standing] == ['stone0']

    def test_a_stone_is_held_closer_than_a_boulder(self, tmp_path) -> None:
        """A world's stone is thousands of bodies where its boulders are
        hundreds, and what a stone has to be there for is the wheel on it."""
        world = _race(_world_with_stones(tmp_path))
        assert world.stones.reach < world.props.reach

    def test_and_it_is_a_dome_rather_than_a_block(self, tmp_path) -> None:
        world = _race(_world_with_stones(tmp_path))
        world.stream((0.0, 2.0, 0.0), 1080.0)
        handle = next(one for one in world.sources if one.source is world.stones)
        bodies = list(handle.bodies.values())
        assert bodies and all(engine.shape_kind(world.physics, body) == 'sphere' for body in bodies)

    def test_streaming_away_takes_it_down(self, tmp_path) -> None:
        world = _race(_world_with_stones(tmp_path))
        world.stream((0.0, 2.0, 0.0), 1080.0)
        world.stream((4000.0, 2.0, 4000.0), 1080.0)
        assert world.stones.standing == []


def _race(path):
    """A race world on a tileset, torn down by the test that made it."""
    return RaceWorld(path)


def _world_with_stones(directory, table=False):
    """A sample tileset with two stones: in its extras, or in a table beside
    it that its extras name."""
    path = build_sample_tileset(str(directory))
    document = json.load(open(path))
    stones = [
        {'kind': 'stone0', 'at': [0.0, 0.0, 6.0], 'radius': 0.4,
         'height': 0.45, 'shape': 'dome'},
        {'kind': 'stone1', 'at': [900.0, 0.0, 900.0], 'radius': 0.3,
         'height': 0.33, 'shape': 'dome'}]
    if table:
        with open(os.path.join(os.path.dirname(path), 'stones.npz'), 'wb') as out:
            out.write(props_table([Prop.from_json(one) for one in stones]))
        stones = {'table': 'stones.npz', 'count': 2}
    document.setdefault('extras', {})['stones'] = stones
    json.dump(document, open(path, 'w'))
    return path


def _world_with_props(directory):
    """A sample tileset with two boulders written into its extras."""
    path = build_sample_tileset(str(directory))
    document = json.load(open(path))
    document.setdefault('extras', {})['props'] = [
        {'kind': 'rock', 'at': [0.0, 0.0, 6.0], 'radius': 1.0, 'height': 1.5},
        {'kind': 'boulder', 'at': [900.0, 0.0, 900.0], 'radius': 2.0,
         'height': 3.0}]
    json.dump(document, open(path, 'w'))
    return path


class TestKeepingToALane:
    """A road with traffic coming the other way is a road you drive on a side
    of. The lane a car keeps is the same "right" everything swept along the road
    uses, so the driving line, the grid and the traffic all agree about which
    side is which."""

    def _course(self, count=101, length=1000.0):
        z = np.linspace(0.0, length, count)
        return Course(name='road', centreline=np.stack(
            [np.zeros(count), np.zeros(count), z], axis=-1),
            carriageway_width=7.2, total_width=10.6, closed=False,
            length=length)

    def test_the_centreline_is_the_lane_of_no_offset(self) -> None:
        course = self._course()
        assert np.allclose(course.lane_point(10, 0.0), course.point(10))

    def test_a_positive_offset_is_the_road_s_own_right(self) -> None:
        """Which for a course running towards +Z is -X."""
        course = self._course()
        assert float(course.lane_point(10, 2.0)[0]) < -1.0

    def test_and_a_negative_one_the_other_side(self) -> None:
        course = self._course()
        assert float(course.lane_point(10, -2.0)[0]) > 1.0

    def test_it_stays_on_the_road_along_its_length(self) -> None:
        course = self._course()
        for index in (0, 25, 50, 99):
            offset = course.lane_point(index, 1.8)
            assert course.nearest(offset)[1] < 2.0

    def test_the_driving_lane_is_a_quarter_of_the_carriageway(self) -> None:
        course = self._course()
        assert course.driving_lane == pytest.approx(1.8)

    def test_the_grid_can_be_put_in_it(self) -> None:
        course = self._course()
        middle, _heading = course.grid_position()
        lane, _again = course.grid_position(lane=course.driving_lane)
        assert float(np.linalg.norm(lane - middle)) == pytest.approx(1.8,
                                                                     abs=0.01)

    def test_and_it_is_the_same_side_traffic_keeps(self) -> None:
        course = self._course()
        car = TrafficCar(course=course, station=100.0, heading=1, limit=20.0)
        lane, _heading = course.grid_position(index=10,
                                              lane=course.driving_lane)
        assert float(np.sign(car.position()[0])) == float(np.sign(lane[0]))


class TestTheGridFacesDownTheRoad:
    """A car put on the grid faces the way the road runs. The heading the grid
    hands out and the heading the physics reads it back as are the same
    convention -- the one a yaw about the vertical actually turns the car
    through -- so the driver starts looking down the track rather than across
    it. A road square to an axis never tells them apart; one running diagonally
    does."""

    def _diagonal(self, count=60, spacing=6.0):
        step = spacing / math.sqrt(2.0)
        t = np.arange(count) * step
        return Course(name='diagonal', centreline=np.stack(
            [t, np.zeros(count), t], axis=-1),
            carriageway_width=7.2, total_width=10.6, closed=False,
            length=float((count - 1) * spacing))

    def test_a_placed_car_faces_along_the_road(self) -> None:
        course = self._diagonal()
        start, heading = course.grid_position(index=0, height=1.0)
        world = standalone_physics()
        static_ground(world, size=2000.0)
        car = Car(world, position=start, heading=heading)
        along = course.point(1) - course.point(0)
        along = along / np.linalg.norm(along)
        assert float(np.dot(car.forward(), along)) > 0.99, \
            "the car faces %r, the road runs %r" % (car.forward(), along)


class TestTheWayAcrossAClosedRoad:
    """A closed course's last point is its first, so the segment between them
    has no length and no direction. Asking which way is across the road there
    has to look on to the next one that does, or the answer is a fallback with
    the wrong sign in it -- and everything that keeps a side of the road ends up
    on the other one for the length of a tile."""

    def _ring(self, count=61, radius=200.0):
        angle = np.linspace(0.0, 2.0 * np.pi, count)
        line = np.stack([np.cos(angle) * radius, np.zeros(count),
                         np.sin(angle) * radius], axis=-1)
        steps = np.linalg.norm(np.diff(line, axis=0), axis=1)
        return Course(name='ring', centreline=line, carriageway_width=7.2,
                      total_width=10.6, closed=True, length=float(steps.sum()))

    def test_the_seam_agrees_with_the_point_before_it(self) -> None:
        course = self._ring()
        assert float(np.dot(course.across(len(course.centreline) - 1),
                            course.across(len(course.centreline) - 2))) > 0.9

    def test_and_with_the_point_after_it(self) -> None:
        course = self._ring()
        assert float(np.dot(course.across(len(course.centreline) - 1),
                            course.across(0))) > 0.9

    def test_a_lane_does_not_jump_sides_at_the_seam(self) -> None:
        course = self._ring()
        last = len(course.centreline) - 1
        assert float(np.linalg.norm(course.lane_point(last, 1.8)
                                    - course.lane_point(0, 1.8))) < 0.5

    def test_it_is_still_a_unit_vector(self) -> None:
        course = self._ring()
        for index in (0, 30, len(course.centreline) - 1):
            assert float(np.linalg.norm(course.across(index))) \
                == pytest.approx(1.0, abs=1e-9)


class TestAskingForAWorldThatIsNotThere:
    """A missing world is an error a caller can catch.

    ``RaceWorld`` is a library class: a test builds one, a menu builds one for
    whichever track was picked, and a tool builds one to measure. Raising
    ``SystemExit`` from a constructor takes the interpreter down through every
    ``except Exception`` on the way, so the one caller who *is* a command line
    cannot be the only one who gets to decide.
    """

    def test_it_raises_something_ordinary_code_can_catch(self, tmp_path) -> None:
        missing = str(tmp_path / 'nowhere' / 'tileset.json')
        with pytest.raises(Exception) as caught:
            RaceWorld(missing)
        # Which is the whole point: SystemExit is a BaseException and would
        # pass straight through the caller below.
        assert isinstance(caught.value, Exception)

    def test_it_is_a_missing_file(self, tmp_path) -> None:
        missing = str(tmp_path / 'nowhere' / 'tileset.json')
        with pytest.raises(FileNotFoundError):
            RaceWorld(missing)

    def test_it_says_where_it_looked_and_what_to_do(self, tmp_path) -> None:
        missing = str(tmp_path / 'nowhere' / 'tileset.json')
        with pytest.raises(FileNotFoundError, match='glisteel-bake'):
            RaceWorld(missing)

    def test_a_caller_can_go_on_afterwards(self, tmp_path) -> None:
        # What a menu does: try the track, say so, and stay running.
        said = []
        try:
            RaceWorld(str(tmp_path / 'nowhere' / 'tileset.json'))
        except Exception as error:  # noqa: BLE001 -- what a caller writes
            said.append(str(error))
        assert said and 'nowhere' in said[0]


class TestHowFarDownTheRoadADriverCanSee:
    """What decides whether there is room to pass: a straight can be looked
    along, and a bend cannot be looked round."""

    def _ring(self, radius=200.0, points=256):
        angle = np.linspace(0.0, 2 * math.pi, points, endpoint=False)
        line = np.stack([radius * np.cos(angle), np.zeros(points),
                         radius * np.sin(angle)], axis=-1)
        return Course(name='ring', centreline=line, carriageway_width=7.2,
                      total_width=10.6, closed=True,
                      length=float(2 * math.pi * radius))

    def _straight(self, points=200, spacing=8.0):
        line = np.stack([np.arange(points) * spacing, np.zeros(points),
                         np.zeros(points)], axis=-1)
        return Course(name='straight', centreline=line, carriageway_width=7.2,
                      total_width=10.6, closed=False,
                      length=float((points - 1) * spacing))

    def test_a_straight_is_seen_as_far_as_a_driver_plans(self) -> None:
        course = self._straight()
        assert course.sight_ahead(0) == pytest.approx(SIGHT_REACH)

    def test_a_bend_is_seen_only_as_far_as_the_view_stays_clear(self) -> None:
        """The chord between two cars, bowing out of the road by the width
        cleared beside it: `sqrt(8 * r * clear)`, which for a 200 m bend and a
        road 10.6 m across is a little over ninety metres."""
        course = self._ring()
        assert course.sight_ahead(0) == pytest.approx(
            math.sqrt(8.0 * 200.0 * 10.6 / 2.0), rel=0.15)

    def test_it_is_the_same_answer_wherever_a_ring_is_asked_about(self) -> None:
        course = self._ring()
        found = [course.sight_ahead(index) for index in (0, 40, 90, 200)]
        assert max(found) - min(found) < 1.0

    def test_a_point_past_the_end_of_the_line_wraps_like_every_other(self) -> None:
        course = self._ring(points=64)
        assert course.sight_ahead(70) == pytest.approx(course.sight_ahead(6))


class TestHowFarAlongTheRoadSomethingIs:
    """Between the points, not at the nearest one. A course is a line sampled
    every few metres, and anything that watches a distance along it -- what the
    car is driving through, how far off the car in front is -- moves in those
    steps unless the answer is worked out between them."""

    def _straight(self, spacing=10.0, points=41):
        line = np.stack([np.arange(points) * spacing, np.zeros(points),
                         np.zeros(points)], axis=-1)
        return Course(name='straight', centreline=line, carriageway_width=7.2,
                      total_width=10.6, closed=False,
                      length=float((points - 1) * spacing))

    def test_a_point_on_a_sample_is_that_sample(self) -> None:
        course = self._straight()
        assert course.station_of((30.0, 0.0, 0.0)) == pytest.approx(30.0)

    def test_and_one_between_two_is_between_them(self) -> None:
        course = self._straight()
        assert course.station_of((34.0, 0.0, 0.0)) == pytest.approx(34.0, abs=0.1)

    def test_it_moves_as_smoothly_as_the_thing_it_is_asked_about(self) -> None:
        course = self._straight()
        found = [course.station_of((along, 0.0, 0.0))
                 for along in np.arange(20.0, 60.0, 1.0)]
        steps = np.diff(found)
        assert steps.max() < 1.5, 'the answer jumps by %.1f m' % steps.max()

    def test_being_off_to_one_side_does_not_move_it_along(self) -> None:
        course = self._straight()
        assert course.station_of((34.0, 0.0, 3.0)) == pytest.approx(34.0, abs=0.1)

    def test_a_closed_course_measures_across_its_join(self) -> None:
        angle = np.linspace(0.0, 2 * math.pi, 64, endpoint=False)
        line = np.stack([100.0 * np.cos(angle), np.zeros(64),
                         100.0 * np.sin(angle)], axis=-1)
        course = Course(name='ring', centreline=line, carriageway_width=7.2,
                        total_width=10.6, closed=True, length=628.3)
        found = course.station_of(line[-1] * 1.0)
        assert 0.0 <= found <= course.length


class TestHowFarItStaysSeeable:
    """A driver deciding to pass needs the road to stay open for as long as
    getting back out of it takes -- not to be open at the instant they look.
    A pass begun on the last of a straight is a pass abandoned in the bend
    after it."""

    def _road(self, points=200, spacing=8.0, bend_from=100):
        """Straight, then a bend tight enough to shut the view down."""
        along, across = [], []
        angle = 0.0
        x = z = 0.0
        for step in range(points):
            along.append(x)
            across.append(z)
            if step >= bend_from:
                angle += spacing / 60.0
            x += spacing * math.cos(angle)
            z += spacing * math.sin(angle)
        line = np.stack([np.array(along), np.zeros(points),
                         np.array(across)], axis=-1)
        return Course(name='into a bend', centreline=line,
                      carriageway_width=7.2, total_width=10.6, closed=False,
                      length=float((points - 1) * spacing))

    def test_on_the_straight_it_is_what_can_be_seen_from_there(self) -> None:
        course = self._road()
        assert course.sight_over(0, 0.0) == pytest.approx(course.sight_ahead(0))

    def test_but_near_the_bend_it_is_what_will_be_seen_in_it(self) -> None:
        course = self._road()
        near = 95                                # a few points short of the bend
        assert course.sight_over(near, 200.0) < course.sight_ahead(near)

    def test_and_it_is_never_more_than_the_road_offers_anywhere_in_it(self):
        course = self._road()
        for index in (0, 40, 90, 99, 120):
            over = course.sight_over(index, 160.0)
            assert over <= min(course.sight_ahead(index + step)
                               for step in range(0, 20))

    def test_a_stretch_of_nothing_is_the_road_underfoot(self) -> None:
        course = self._road()
        assert course.sight_over(50, -5.0) == pytest.approx(
            course.sight_ahead(50))


class TestWhatStandsBesideEachStretch:
    """The wood that stops a driver seeing round a bend is not there on a
    viaduct: the railing is see-through and the drop beyond it holds nothing,
    so a span is seen along however it curves. Inside a bore the opposite --
    the wall is at the road's edge, and what is not in the tube is not seen.
    """

    def _course(self, structures=()):
        angle = np.linspace(0.0, 2 * math.pi, 400, endpoint=False)
        line = np.stack([250.0 * np.cos(angle), np.zeros(400),
                         250.0 * np.sin(angle)], axis=-1)
        steps = np.linalg.norm(np.diff(line, axis=0), axis=1)
        return Course(name='ring', centreline=line, carriageway_width=7.2,
                      total_width=10.6, closed=True,
                      length=float(steps.sum() * 400 / 399),
                      structures=tuple(structures))

    def test_a_wood_is_what_the_road_runs_through_by_default(self) -> None:
        course = self._course()
        assert np.allclose(course._clear, course.total_width / 2.0)  # noqa: SLF001 the clear half-width the course caches per point

    def test_a_span_has_nothing_beside_it_to_see_past(self) -> None:
        course = self._course([Structure('bridge', 300.0, 700.0)])
        on_it = course.station_of(course.lane_point(
            int(500.0 / course._spacing), 0.0))  # noqa: SLF001 the point spacing the course caches
        assert 300.0 < on_it < 700.0
        assert course._clear[int(500.0 / course._spacing)] > 10.0 * (  # noqa: SLF001 the clear half-width the course caches per point; the point spacing the course caches
            course.total_width / 2.0)

    def test_and_a_bore_has_its_own_wall(self) -> None:
        course = self._course([Structure('tunnel', 300.0, 700.0)])
        inside = int(500.0 / course._spacing)  # noqa: SLF001 the point spacing the course caches
        assert course._clear[inside] < course.total_width / 2.0  # noqa: SLF001 the clear half-width the course caches per point

    def test_so_a_span_is_seen_along_where_the_wood_is_not(self) -> None:
        wood = self._course()
        span = self._course([Structure('bridge', 300.0, 700.0)])
        at = int(500.0 / wood._spacing)  # noqa: SLF001 the point spacing the course caches
        assert span.sight_ahead(at) > 3.0 * wood.sight_ahead(at)


class TestHowTightABendIsMeasuredOverARealLength:
    """The circle through a point and its two neighbours is exact for a circle
    and noisy for a road: at six metres a sample the arc is written down as
    chords, and one point a hand's breadth off its arc reads as a corner half
    the radius of the one it is on. A driver reading that brakes to 125 km/h
    for a bend worth 158.

    So curvature is taken over a length of road rather than between adjacent
    samples -- long enough that the sampling washes out, short enough to
    resolve the corner it is about.
    """

    def _arc(self, radius=200.0, spacing=6.0, jitter=0.0, seed=7):
        angle = np.arange(0.0, 2.0 * math.pi, spacing / radius)
        line = np.stack([radius * np.cos(angle), np.zeros_like(angle),
                         radius * np.sin(angle)], axis=-1)
        if jitter:
            wobble = np.random.default_rng(seed).normal(0.0, jitter, len(line))
            line[:, 0] *= 1.0 + wobble / radius
            line[:, 2] *= 1.0 + wobble / radius
        steps = np.linalg.norm(np.diff(line, axis=0), axis=1)
        return Course(name='arc', centreline=line, carriageway_width=7.2,
                      total_width=10.6, closed=True,
                      length=float(steps.sum() * len(line) / (len(line) - 1)))

    def test_a_clean_bend_reads_as_the_bend_it_is(self) -> None:
        assert self._arc(radius=200.0).radii.min() == pytest.approx(200.0,
                                                                   rel=0.05)

    def test_and_a_bend_written_down_untidily_still_does(self) -> None:
        """A tenth of a metre of wobble on a 200 m arc is not a 90 m corner."""
        found = self._arc(radius=200.0, jitter=0.1).radii
        assert found.min() > 0.6 * 200.0, (
            'a %.0f m corner where the road is 200 m' % found.min())

    def test_a_tighter_bend_still_reads_tighter(self) -> None:
        assert self._arc(radius=80.0).radii.min() < \
            self._arc(radius=400.0).radii.min()

    def test_and_a_straight_is_still_a_straight(self) -> None:
        line = np.stack([np.arange(120) * 6.0, np.zeros(120),
                         np.zeros(120)], axis=-1)
        course = Course(name='straight', centreline=line,
                        carriageway_width=7.2, total_width=10.6, closed=False,
                        length=714.0)
        assert course.radii.min() > 1e5


class TestTheHillABoreRunsThrough:
    """The ground is drawn with the opening the car drives through.

    The drawn mesh takes the same ``holes`` the collider takes -- the same
    object, so the surface seen and the surface driven on are the same surface.
    """

    def test_the_terrain_is_given_the_holes_the_collider_got(self, tmp_path):
        """The same object, not an equal one: two closures over the same
        courses would answer alike today and drift apart on any change."""
        world = _race(build_sample_tileset(str(tmp_path)))
        assert world.terrain.holes is world.bores
        if world.ground is not None:
            assert world.ground.holes is world.bores
        if world.terrain.cover is not None:
            # What grows on the ground is a reader of it too: seated on the
            # height field alone, a clump stands in the portal in mid-air.
            assert world.terrain.cover.holes is world.bores

    def test_a_world_with_no_bore_asks_for_no_holes(self, tmp_path):
        """`_bores()` answers None where nothing tunnels, and None is right:
        every triangle is drawn, and nothing is tested per triangle."""
        world = _race(build_sample_tileset(str(tmp_path)))
        if not any(one.kind == 'tunnel'
                   for road in world.courses for one in road.structures):
            assert world.terrain.holes is None

    def test_the_ground_still_has_its_mesh(self, tmp_path):
        """A hole that swallowed the whole field would pass the check above."""
        world = _race(build_sample_tileset(str(tmp_path)))
        if world.terrain.field is not None:
            assert world.terrain.field.mesh(holes=world.terrain.holes)[1].size


class TestTheMaskThatOpensABore:
    """The opening at a portal, and the hill that is left standing.

    A height field is a surface, so the hill a bore runs inside is drawn as a
    hill and driven on as one -- which at the portal puts the hillside where the
    carriageway is. This mask is what comes out of it, and it is handed to the
    drawn terrain and to the collider alike. What it has to cover is the *mouth*
    -- the hillside standing where the portal's face stands -- and not the hill
    over the rest of the bore, which is a hill.

    A real course with a real bore and a real hill over it, built here: the
    sample tileset tunnels through nothing, and a case that skips is a case that
    says nothing.
    """

    #: Where the bore runs, in metres along a four-kilometre road.
    BORE = (1000.0, 2000.0)

    def world(self, ground=None):
        """A world with one tunnelled road and a landscape to cut."""
        line = np.stack([np.linspace(0.0, 4000.0, 401), np.zeros(401),
                         np.zeros(401)], axis=-1)
        course = Course(name='road', centreline=line, carriageway_width=7.0,
                        total_width=12.0, closed=False, length=4000.0,
                        structures=(Structure(kind='tunnel', start=self.BORE[0],
                                              end=self.BORE[1]),))
        world = RaceWorld.__new__(RaceWorld)
        world.courses = [course]
        world.field = self.ridge() if ground is None else ground
        return world

    def ridge(self, res=401, extent=8000.0):
        """A ridge across the bore: level with the road at each portal, forty
        metres over the middle of it, and under the road out in the open."""
        axis = np.linspace(-extent / 2.0, extent / 2.0, res)
        x, _z = np.meshgrid(axis, axis)
        low, high = self.BORE
        over = np.clip((x - low) / (high - low), 0.0, 1.0)
        height = 40.0 * np.sin(np.pi * over) - 2.0
        return HeightField((height + 2.0) / 42.0, extent=extent, relief=42.0,
                           base=-2.0)

    def bores(self, ground=None):
        found = self.world(ground)._bores()  # noqa: SLF001 the bore holes the world cuts in its ground
        assert found is not None, 'a world with a bore in it needs a mask'
        return found

    def test_it_opens_the_mouth_of_a_bore(self) -> None:
        """Where the ridge stands over the carriageway but not yet over the
        arch, the ground is inside the bore."""
        at = self.BORE[0] + 40.0
        assert bool(np.asarray(self.bores()(np.array([at]), np.array([0.0])))[0])

    def test_it_leaves_the_hill_over_the_bore_standing(self) -> None:
        """Forty metres of hillside is a hill, and the defect this is here for:
        a mask that took the whole corridor cut a canyon through it."""
        middle = sum(self.BORE) / 2.0
        assert not bool(np.asarray(self.bores()(np.array([middle]),
                                                np.array([0.0])))[0])

    def test_it_clears_the_carriageway_on_the_run_up_to_a_portal(self) -> None:
        """Where the cutting meets the hillside the ground steps between two
        samples, and the step is drawn across the road. The carriageway covers
        what is cleared under it."""
        at = self.BORE[0] - 30.0
        assert bool(np.asarray(self.bores()(np.array([at]),
                                            np.array([0.0])))[0])

    def test_and_leaves_the_ground_beside_it_alone(self) -> None:
        """Past the surfaced width nothing covers a hole, so a hole there is a
        slot beside the carriageway to see the sky through."""
        at = self.BORE[0] - 30.0
        assert not bool(np.asarray(self.bores()(np.array([at]),
                                                np.array([8.0])))[0])

    def test_it_leaves_the_open_road_alone(self) -> None:
        """A mask true everywhere would pass the rest of these and delete the
        world."""
        assert not bool(np.asarray(self.bores()(np.array([3000.0]),
                                                np.array([0.0])))[0])

    def test_and_leaves_the_country_either_side_alone(self) -> None:
        at = self.BORE[0] + 40.0
        assert not bool(np.asarray(self.bores()(np.array([at]),
                                                np.array([400.0])))[0])

    def test_the_mouths_are_the_ones_the_world_recorded(self) -> None:
        """The bake cut the tiles with the figures it wrote beside the road;
        the collider is cut with the same, not with defaults of its own."""
        cut = BoreCut(tunnel=TunnelProfile(portal_border=6.0), approach=90.0)
        world = self.world()
        world.courses[0] = dataclasses.replace(world.courses[0],
                                               bores=cut.to_json())
        course = world.courses[0]
        expected = cut.openings(course.runs('tunnel'), world.field.sample,
                                profile=course.road_profile())
        x = np.linspace(self.BORE[0] - 120.0, self.BORE[0] + 60.0, 181)
        z = np.zeros_like(x)
        found = world._bores()(x, z)  # noqa: SLF001 the bore holes the world cuts in its ground
        assert np.array_equal(found, expected(x, z))
        # 90 m of approach clears the road further out than six cells would.
        assert bool(found[np.searchsorted(x, self.BORE[0] - 80.0)])

    def test_a_road_record_carries_its_cut_into_the_course(self) -> None:
        document = {'extras': {'roads': [{
            'name': 'r', 'centreline': [[0, 0, 0], [10, 0, 0]], 'length': 10.0,
            'bores': {'portalBorder': 5.0, 'approach': 12.0}}]}}
        assert courses_in(document)[0].bores == {'portalBorder': 5.0,
                                                 'approach': 12.0}

    def test_a_world_with_no_landscape_asks_for_no_holes(self) -> None:
        """Nothing to cut, so nothing to say: a scenario's road stands on a
        field the world was given or on nothing at all."""
        world = self.world()
        world.field = None
        assert world._bores() is None  # noqa: SLF001 the bore holes the world cuts in its ground


class TestABoreAcrossTheStartOfACircuit:
    """A baked circuit writes a structure that its start falls inside as two,
    one ending at the last point and one beginning at the first. The bore is
    one bore: one pair of portals, and the hill over the seam left standing."""

    RADIUS = 600.0
    #: How far round from the start each half of the bore reaches, in radians.
    HALF = 0.8

    def course(self):
        angle = np.linspace(0.0, 2.0 * np.pi, 721)[:-1]
        line = np.stack([self.RADIUS * np.cos(angle), np.zeros(len(angle)),
                         self.RADIUS * np.sin(angle)], axis=-1)
        course = Course(name='ring', centreline=line, carriageway_width=7.0,
                        total_width=12.0, closed=True,
                        length=2.0 * np.pi * self.RADIUS)
        last = float(course.stations[-1])
        course.structures = (
            Structure(kind='tunnel', start=0.0,
                      end=self.RADIUS * self.HALF),
            Structure(kind='tunnel',
                      start=last - self.RADIUS * self.HALF, end=last))
        return course

    def hill(self, res=401, extent=2000.0):
        """Forty metres over the start of the ring, level with the road at
        each portal and under it out in the open."""
        axis = np.linspace(-extent / 2.0, extent / 2.0, res)
        x, z = np.meshgrid(axis, axis)
        round_from_start = np.abs(np.arctan2(z, x))
        over = np.clip(1.0 - round_from_start / self.HALF, 0.0, 1.0)
        height = 42.0 * np.sin(0.5 * np.pi * over) - 2.0
        return HeightField((height + 2.0) / 42.0, extent=extent, relief=42.0,
                           base=-2.0)

    def test_the_two_halves_are_one_run_in_road_order(self) -> None:
        course = self.course()
        [run] = course.runs('tunnel')
        stepped = np.linalg.norm(np.diff(run, axis=0), axis=1)
        assert stepped.max() < 2.0 * float(np.median(stepped)), 'a jump'
        assert len(run) > 2 * int(self.HALF / (2.0 * np.pi) * 720) - 4

    def test_the_hill_over_the_start_is_left_standing(self) -> None:
        world = RaceWorld.__new__(RaceWorld)
        world.courses = [self.course()]
        world.field = self.hill()
        opened = world._bores()  # noqa: SLF001 the bore holes the world cuts in its ground
        assert opened is not None
        # Just short of the start, on the road, under the hill.
        angle = -0.03
        at = self.RADIUS * np.array([np.cos(angle), np.sin(angle)])
        assert not bool(np.asarray(opened(at[:1], at[1:]))[0])

    def test_a_road_that_is_not_a_circuit_keeps_them_apart(self) -> None:
        course = self.course()
        course.closed = False
        assert len(course.runs('tunnel')) == 2


class TestNeitherWritingModeIsPacedByADisplay:
    """`--capture` and `--record` both draw N frames and write a file.

    A compositor throttles the buffer swap to its own frame callback, and a
    window it is not presenting never gets one -- so `swap_buffers` blocks for
    ever, the first frame never finishes, and the run produces no error, no
    output and no end. Found with `faulthandler` on a capture that had sat for
    100 seconds without drawing five frames.

    **Both**, because the first fix went into `--capture` alone and left its
    sibling with the defect: a ten-second recording then sat for ten minutes on
    twelve seconds of CPU. The reason belongs to the pair, so it is written down
    once in `game._unpaced` and both call it, and these ask both.
    """

    @pytest.mark.parametrize('mode', ['capture', 'record'])
    def test_it_asks_for_no_vsync(self, monkeypatch, mode) -> None:
        monkeypatch.delenv('OPENGLCONTEXT_NO_VSYNC', raising=False)
        _run_writing_setup(monkeypatch, mode)
        assert os.environ.get('OPENGLCONTEXT_NO_VSYNC') == '1'

    @pytest.mark.parametrize('mode', ['capture', 'record'])
    def test_a_machine_that_wants_pacing_still_gets_it(self, monkeypatch, mode
                                                       ) -> None:
        """`setdefault`: somebody watching one on a real desktop may want it
        paced, and saying so has to keep working."""
        monkeypatch.setenv('OPENGLCONTEXT_NO_VSYNC', '0')
        _run_writing_setup(monkeypatch, mode)
        assert os.environ.get('OPENGLCONTEXT_NO_VSYNC') == '0'


class TestNeitherWritingModeDrawsTheDeveloperOverlay:
    """A file written to be looked at is a picture of the game, not of its
    frame counters.

    The developer overlay is up by default and fills the left third of the
    window, so every reference recording made so far carries the renderer's
    row of numbers across the road. `OPENGLCONTEXT_DISABLE_FPS_DISPLAY` is
    what the engine's capture harness has always set for a clean frame, and a
    recording wants the same thing for the same reason.
    """

    @pytest.mark.parametrize('mode', ['capture', 'record'])
    def test_it_asks_for_a_clean_frame(self, monkeypatch, mode) -> None:
        monkeypatch.delenv('OPENGLCONTEXT_DISABLE_FPS_DISPLAY', raising=False)
        _run_writing_setup(monkeypatch, mode)
        assert os.environ.get('OPENGLCONTEXT_DISABLE_FPS_DISPLAY') == '1'

    @pytest.mark.parametrize('mode', ['capture', 'record'])
    def test_and_somebody_who_wants_the_numbers_keeps_them(self, monkeypatch,
                                                           mode) -> None:
        """Recording a run to show what the counters did is a real thing to
        want, and saying so has to keep working."""
        monkeypatch.setenv('OPENGLCONTEXT_DISABLE_FPS_DISPLAY', '')
        _run_writing_setup(monkeypatch, mode)
        assert os.environ.get('OPENGLCONTEXT_DISABLE_FPS_DISPLAY') == ''


def _run_writing_setup(monkeypatch, mode='capture'):
    """`_capture` or `_record` up to the window, and no further."""
    class _Stop(Exception):
        pass

    class _Context:
        @classmethod
        def ContextMainLoop(cls, **named):  # noqa: ARG003 the engine's ContextMainLoop
            raise _Stop()

    monkeypatch.setattr(game, 'GlisteelContext', _Context)
    argument, entry = {
        'capture': (['--capture', 'x.png'], game._capture),  # noqa: SLF001 which window entry main picks
        'record': (['--record', 'x.mp4'], game._record),  # noqa: SLF001 which window entry main picks
    }[mode]
    options = game.build_parser().parse_args(argument)
    try:
        entry(options, 320, 180)
    except _Stop:
        pass


class TestAMalformedRoad:
    """A value a world's road gets wrong costs that value, reported, not the world."""

    LINE = ((0.0, 0.0, 0.0), (100.0, 0.0, 0.0))

    def road(self, **named):
        return courses_in({'extras': {'roads': [dict(centreline=[list(point) for point in self.LINE], **named)]}})[0]

    def test_a_flag_written_as_a_word_reads_as_the_word_says(self):
        assert self.road(closed='false').closed is False

    def test_a_width_that_is_not_a_number_takes_the_default(self, caplog):
        road = self.road(carriagewayWidth='wide', posted=float('inf'))
        assert (road.carriageway_width, road.posted) == (7.0, 0)
        assert 'carriagewayWidth' in caplog.text

    def test_a_structure_with_a_bad_end_keeps_its_start(self):
        road = self.road(structures=[{'kind': 'bridge', 'from': 10.0, 'to': 'far'}])
        assert (road.structures[0].start, road.structures[0].end) == (10.0, 0.0)

    def test_a_section_missing_a_figure_takes_the_engine_s_default(self):
        profile = self.road(profile={'laneWidth': 3.5, 'lanes': 'three'}).road_profile()
        assert (profile.lane_width, profile.lanes, profile.crossfall) == (3.5, 2, 0.02)


class TestNoPlantOnTheRoad:
    def test_the_carriageway_is_cleared_where_the_road_lies_on_the_land(self) -> None:
        profile = type('Profile', (), {'total_width': 10.0})()
        line = np.array([[0.0, 0.0, 0.0], [50.0, 0.0, 0.0], [100.0, 40.0, 0.0], [150.0, 40.0, 0.0]])
        road = type('Road', (), {'centreline': line, 'widening': np.zeros(0), 'closed': False,
                                 'road_profile': lambda _: profile})()
        land = type('Land', (), {'sample': lambda _, x, z: np.zeros(np.broadcast(x, z).shape)})()
        clear = clear_of_roads([road], land)
        assert clear(25.0, 4.0) and not clear(25.0, 6.0)
        assert not clear(125.0, 0.0)          # on a deck, over land that keeps its grass
