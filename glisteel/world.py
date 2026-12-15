"""The world a race is held in: a baked tileset, its physics, and its roads.

A world arrives as a directory someone baked -- a ``tileset.json``, a ``.glb``
per tile, and the textures they share. The game streams it through
:class:`~OpenGLContext.scenegraph.tilesterrain.TilesTerrain`, which pages tiles
in around the car and hands each one to the physics world as a static collider,
so the car drives on the same triangles the player sees.

The roads come with it. A pile of triangles does not say where a track goes,
so the baker writes the centreline into the tileset's ``extras`` and
:class:`Course` reads it back. That is what puts the car on the grid, decides
which way it faces, and tells the timing where the lap begins.
"""
from __future__ import annotations

import dataclasses
import functools
import logging
import math
import os
from dataclasses import dataclass
from typing import Any

import numpy as np
from OpenGLContext.loaders import resolver
from OpenGLContext.loaders.documentvalues import (
    DocumentValues,
    JSONObject,
    parse_object,
    require_numbers,
    require_object,
)
from OpenGLContext.loaders.tiles3d import fetch
from OpenGLContext.loaders.tiles3d.frustum import view_projection as frustum_matrix
from OpenGLContext.loaders.tiles3d.props import baked_props
from OpenGLContext.physics.body import Body
from OpenGLContext.physics.heightfield import HeightFieldColliders
from OpenGLContext.physics.props import PropSource
from OpenGLContext.physics.proxy import Proxy
from OpenGLContext.physics.road import RoadColliders
from OpenGLContext.physics.service import Physics
from OpenGLContext.physics.settings import PhysicsDefinition
from OpenGLContext.scenegraph.road import (
    CAUTION,
    RoadProfile,
    advisory_speed,
    corner_speed,
    cornering_radius,
    sight_distances,
)
from OpenGLContext.scenegraph.roadcourse import RoadCourse, Tracker
from OpenGLContext.scenegraph.roadworks import (
    BORE_APPROACH_CELLS,
    BoreCut,
)
from OpenGLContext.scenegraph.tilesterrain import TilesTerrain
from OpenGLContext.scenegraph.vegetation.roadside import RoadClearance, either

from glisteel.geometry import yaw_to_face
from glisteel.lighting import Luminaires
from glisteel.session import MAXIMUM_CATCHUP, PHYSICS_RATE
from glisteel.traffic import SPEED_LIMIT, Traffic, cars_for
from glisteel.zone import LANES

__all__ = ['Course', 'RaceWorld', 'courses_in', 'load_courses']

log = logging.getLogger(__name__)

#: How much memory the streamer may hold in tiles. A racing camera sees a long
#: way and returns to the same ground every lap, so a circuit is worth keeping
#: resident where a walking demo would page.
DEFAULT_MEMORY = 768 * 1024 * 1024

#: Screen-space error the streamer refines to. Lower is sharper and costs more;
#: at speed the road ahead matters more than the hillside beside it.
DEFAULT_SSE = 12.0

#: The camera's vertical field of view, and how far it sees. The streamer has
#: to agree with the renderer about both or it prepares tiles for a frame that
#: is not the one drawn.
FOV = math.radians(55.0)
VIEW_DISTANCE = 4000.0

#: How far under a starting position its ground may be, in metres, before the
#: world counts as settled. A grid slot sits about a metre over the surface it
#: is on; anything much further down is a different surface.
SETTLE_DROP = 4.0

#: How far in from the end of an open road a car is put, in metres. Longer than
#: a car, so all four wheels are on the surface rather than the back two hanging
#: over the end of it.
GRID_SETBACK = 12.0

#: How far under the world's own datum a car has to be to have left it, in
#: metres. Far enough that a viaduct's valley is not "gone" -- a car on the deck
#: has ninety metres of air under it and has fallen nowhere.
LOST_BELOW = 500.0

#: How far up the road a driver is told about a bend: this much, plus this many
#: seconds of it at the speed they are doing. The same shape as the distance a
#: sign is placed at -- what a driver can still act on -- rather than a fixed
#: reach, which is either useless at speed or a warning about somewhere else at
#: a crawl.
CAUTION_METRES = 40.0
CAUTION_SECONDS = 3.5

#: The fastest anything drives here, in m/s. What it settles is which bends are
#: worth a caution: one nothing on the road could take too fast is a straight as
#: far as a sign is concerned.
TOP_SPEED = 55.0

#: Over how much road a bend's radius is measured, in metres.
#:
#: The circle through a point and its two neighbours is exact for a circle and
#: noisy for a road: an alignment written down every few metres carries its
#: arcs as chords, and a point a hand's breadth off its arc reads as a corner
#: half the radius of the one it is on. A driver reading that brakes for a
#: corner nobody built. Long enough that the sampling washes out; short enough
#: to resolve the corner it is about.
CURVE_BASELINE = 20.0

#: How far to the side the view is clear where nothing stands beside the road,
#: in metres. A span has no wood beside it and nothing under the railing to see
#: past, so what limits the view along one is how far a driver is planning
#: rather than what is in the way; this is large enough to say so.
OPEN_SIGHT = 400.0

#: What stands beside the road on each sort of structure, in metres, where it
#: is not the wood the road was cut through. A bore is the tight case: the wall
#: is at the road's edge, so nothing outside the tube is seen at all.
BESIDE = {'bridge': OPEN_SIGHT, 'causeway': OPEN_SIGHT, 'tunnel': 3.6}

#: How far from the focus loose stone is stood up in the physics world, in
#: metres. Much shorter than a boulder's reach: a stone is not something to be
#: stopped by from a distance, it is what is under the wheel, and a world of
#: them is thousands of bodies where a world's boulders are hundreds. Two
#: seconds of road at the speed a circuit is posted at, which is further than
#: anything reaches between one update and the next.
STONE_REACH = 60.0

#: The most lamps a world may declare. A bore has one every twenty-five metres,
#: so a world of them is thousands rather than millions: past this the number is
#: not a world but an allocation, and a tileset is something a player may have
#: been handed by somebody else.
MOST_LUMINAIRES = 1_000_000


#: The kinds of structure a road is **carried** on rather than laid on. Every
#: one of them ends at the carriageway: a bore is lined at the road's edge, a
#: deck and a causeway carry a parapet there, and there is no verge on any of
#: them to pull onto (:meth:`Course.standing_room`).
CARRIED = frozenset(('bridge', 'causeway', 'tunnel'))

#: The kinds of structure a road is carried on that have an **edge**: run wide
#: on one and there is nothing beside it. A bore is carried too and has no edge,
#: since what is beside it is the hill it is in.
CARRIED_ON_AN_EDGE = frozenset(('bridge', 'causeway'))


@dataclass(frozen=True)
class Structure:
    """A stretch of a road that is built rather than laid.

    ``kind`` is what it is -- a bridge, a tunnel, a causeway -- and ``start``
    and ``end`` are distances along the centreline, in metres.
    """

    kind: str
    start: float
    end: float

    def holds(self, station: Any, along: float = 0.0) -> Any:
        """Whether each of these distances along the road falls inside it.

        ``along`` extends it that far up each approach, for a caller that needs
        the stretch leading to a structure as well as the structure itself.
        """
        distance = np.asarray(station, dtype='d')
        return ((distance >= self.start - along)
                & (distance <= self.end + along))


# ``eq=False`` throughout the array-carrying dataclasses here and in
# :mod:`glisteel.trace`, :mod:`glisteel.session` and :mod:`glisteel.scenarios`:
# a generated ``__eq__`` compares field by field, and comparing two numpy arrays
# gives an array of answers rather than one, so asking whether it is true
# raises. A course is a *thing* rather than a value -- the road this race is on
# -- so it is itself and no other, which is what identity comparison says and
# what lets one go in a set or be looked for in a list.
@dataclass(eq=False)
class Course:
    """A road out of a baked world: where it goes and how wide it is.

    Compared by identity: two courses are the same course when they are the same
    road, not when they happen to have been read from the same file twice.
    """

    name: str
    centreline: np.ndarray
    carriageway_width: float
    total_width: float
    closed: bool
    length: float
    #: How far along the centreline the lap begins, in metres -- where the
    #: world drew its own start line and stood its gantry. Zero for a road with
    #: no line on it, which is where its own start is anyway.
    start: float = 0.0
    structures: tuple[Structure, ...] = ()
    #: The road's cross-section as the world wrote it, or empty for a world
    #: that only said how wide the road is.
    profile: dict[str, Any] = dataclasses.field(default_factory=dict)
    #: What the road is posted at, in km/h; 0 for one that says nothing. What
    #: the signs beside it say, as a number rather than as furniture.
    posted: int = 0
    #: How far the road leans at each point of the centreline, as a fraction and
    #: signed the way
    #: :func:`~OpenGLContext.scenegraph.road.plan_curvature` is -- positive
    #: where the road turns right, which is where its right-hand side is the low
    #: one. Empty for a world whose corners are flat, which is what a road laid
    #: out without a design speed has.
    bank: np.ndarray = dataclasses.field(
        default_factory=lambda: np.zeros(0, dtype='d'))
    #: How much more carriageway the road has at each point of the centreline,
    #: in metres. Empty for a road of one width; a lane's worth on a stretch
    #: built to be passed on, which is where getting by whatever is in front
    #: does not depend on the driver in front allowing it.
    widening: np.ndarray = dataclasses.field(
        default_factory=lambda: np.zeros(0, dtype='d'))
    #: How the road's bores were cut out of the ground when the world was
    #: baked, as the world wrote it
    #: (:class:`~OpenGLContext.scenegraph.roadworks.BoreCut`), or empty for a
    #: world that did not say.
    bores: dict[str, Any] = dataclasses.field(default_factory=dict)

    @property
    def lanes(self) -> int:
        """How many lanes are marked across the carriageway.

        Out of the section the world wrote, where it wrote one. A road that
        only said how wide it is has one lane each way, which is what a road
        with a crown and something coming the other way is
        (:data:`glisteel.zone.LANES`).
        """
        found = self.profile.get('lanes')
        return int(found) if found else LANES

    def bank_at(self, index: int) -> float:
        """How far the road leans at that point of the line, as a fraction.

        Zero for a road that does not lean, which is every road a world wrote
        no lean for: a course half described is a course driven flat, not one
        that rears up on the first corner.
        """
        if not len(self.bank):
            return 0.0
        return float(self.bank[index % len(self.bank)])

    def widening_at(self, index: int) -> float:
        """How much wider the carriageway is there, in metres.

        Zero for a road that never widens, which is every road a world wrote no
        widening for.
        """
        if not len(self.widening):
            return 0.0
        return float(self.widening[index % len(self.widening)])

    def width_at(self, index: int) -> float:
        """How far across the carriageway is there, in metres.

        What a driver has to work with: the road's own carriageway, plus
        whatever a stretch built to be passed on adds to it.
        """
        return float(self.carriageway_width) + self.widening_at(index)

    def edges(self) -> tuple:
        """The stretches with an edge to fall off, as ``(from, to)`` metres.

        A deck and a causeway: beside those there is nothing but whatever the
        structure was built to cross. A **bore** is carried too and is not one
        of these -- what is beside a tunnel is the hillside it is driven
        through, and a wall inside it would be a wall in the middle of the road.
        """
        return tuple((one.start, one.end) for one in self.structures
                     if one.kind in CARRIED_ON_AN_EDGE)

    def runs(self, kind: str) -> list[np.ndarray]:
        """The centreline under each structure of ``kind``, in road order.

        A baked circuit writes a structure its start falls inside as two, one
        ending at the last point and one beginning at the first. On a closed
        course those come back as one run across the start, so a caller
        building along it -- a bore's two portals -- sees one structure.
        """
        stations = self.stations
        found = [np.flatnonzero(np.asarray(one.holds(stations), dtype=bool))
                 for one in self.structures if one.kind == kind]
        found = [one for one in found if len(one)]
        last = len(stations) - 1
        ending = [i for i, one in enumerate(found) if one[-1] == last]
        starting = [i for i, one in enumerate(found) if one[0] == 0]
        if self.closed and ending and starting and ending[0] != starting[0]:
            joined = np.concatenate([found[ending[0]], found[starting[0]]])
            found = [one for i, one in enumerate(found)
                     if i not in (ending[0], starting[0])] + [joined]
        return [self.centreline[one] for one in found]

    def carried(self, station: Any) -> Any:
        """Whether the road is built rather than laid there.

        A bore, a deck or a causeway: the road is held up by a structure and
        the land is somewhere else. What is beside it is the structure's own
        edge -- a lining, a parapet -- and past that the hillside it was driven
        through or the water it was built over, so nothing beside such a
        stretch is ground to put anything on.

        Vectorised over ``station``, since the traffic asks it of every car on
        the road at once.
        """
        along = np.asarray(station, dtype='d')
        built = np.zeros(along.shape, dtype=bool)
        for one in self.structures:
            if one.kind in CARRIED:
                built |= np.asarray(one.holds(along))
        return built if built.ndim else bool(built)

    def standing_room(self, station: Any) -> Any:
        """How far from the crown something may stand there, in metres.

        The road answering what it has beside it. On the ground that is its
        whole width: the carriageway, the shoulder and the verge, which is made
        ground a car can pull onto, with the forest floor past it.

        Where the road is :meth:`carried` it is the carriageway and no more.
        Anything placed by how far across the road it is asks this before it
        leaves the carriageway.
        """
        beside = np.where(self.carried(station),
                          float(self.carriageway_width) / 2.0,
                          float(self.total_width) / 2.0)
        return beside if beside.ndim else float(beside)

    def road_profile(self) -> Any:
        """The cut across the road, as the engine's own profile.

        What a collider for the carriageway is swept from. A world that did not
        write its section gets one built from the two widths it did write, which
        is the shape of the road even if not every drop of it.
        """
        found = self.profile
        if found:
            values = DocumentValues(logger=log)
            standard = RoadProfile()

            def width(key: str, default: float) -> float:
                return values.number(found.get(key), default, 'road %s' % (key,),
                                     minimum=0.0)

            return RoadProfile(
                lane_width=width('laneWidth', standard.lane_width),
                lanes=values.integer(found.get('lanes'), standard.lanes, 'road lanes',
                                     minimum=1),
                shoulder_width=width('shoulderWidth', standard.shoulder_width),
                shoulder_drop=width('shoulderDrop', standard.shoulder_drop),
                verge_width=width('vergeWidth', standard.verge_width),
                verge_drop=width('vergeDrop', standard.verge_drop),
                crossfall=values.number(found.get('crossfall'), standard.crossfall,
                                        'road crossfall'),
                texture_length=values.number(found.get('textureLength'),
                                             standard.texture_length,
                                             'road textureLength', minimum=0.01))
        beside = max(self.total_width - self.carriageway_width, 0.0) / 2.0
        return RoadProfile(lane_width=self.carriageway_width / self.lanes,
                           lanes=self.lanes,
                           shoulder_width=beside * 0.4,
                           verge_width=beside * 0.6)

    @functools.cached_property
    def _section(self) -> Any:
        """This road's cross-section, worked out once.

        A baked world's road does not change shape, and this is asked about
        every vehicle on it every frame.
        """
        return self.road_profile()

    def surface_offset(self, across: Any, bank: Any = 0.0) -> Any:
        """How far below the crown the road's surface is, that far out.

        ``across`` is one distance from the centreline or an array of them, in
        metres. What puts anything placed by how far along and how far across
        the road it is -- a traffic car, a marker -- at the height the road
        actually is there, rather than at the height of its crown.

        ``bank`` is how far the road leans there (:meth:`bank_at`). It is the
        *camber* the lean accounts for and nothing else: the tilt itself is in
        :meth:`across`, so something placed by ``lane_point`` and dropped by
        this lands on the surface once rather than twice.
        """
        return self._section.section_offset(across, bank)

    @functools.cached_property
    def road(self) -> RoadCourse:
        """The engine's runtime queries on this centreline
        (:class:`~OpenGLContext.scenegraph.roadcourse.RoadCourse`)."""
        return RoadCourse(self.centreline, closed=self.closed,
                          bank=self.bank if len(self.bank) else None)

    @functools.cached_property
    def stations(self) -> np.ndarray:
        """Distance along the road to each centreline point.

        Worked out once. A course is read from a baked world and does not move
        after that; call :meth:`moved` if the line is ever replaced under it.
        """
        found: np.ndarray = self.road.stations
        return found

    @property
    def segments(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """The road's segments on the ground: where each starts, where it goes,
        and the square of how long it is (:attr:`RoadCourse.segments`)."""
        found: tuple[np.ndarray, np.ndarray, np.ndarray] = self.road.segments
        return found

    @functools.cached_property
    def radii(self) -> np.ndarray:
        """The radius of the bend at each point of the line, in metres.

        The circle through each point and its two neighbours, measured on the
        ground. Pure geometry, and therefore settled the moment the course is:
        how fast a bend may be taken depends on the driver, but how tight it is
        does not. A straight gives an enormous radius rather than an infinite
        one, which whatever reads it then caps -- the alternative is a special
        case in every caller.

        What reads it is :meth:`glisteel.driver.Autopilot.target_speed`, which
        wants the tightest bend within braking distance and would otherwise work
        out sixty of these per driver per frame.

        Measured over :data:`CURVE_BASELINE` of road rather than between
        neighbouring samples. The three-point circle is exact for a circle and
        noisy for a road: a line written down every few metres carries an arc
        as chords, and one point a hand's breadth off its arc reads as a corner
        half the radius of the one it is on -- which a driver brakes for. Over
        a real length of road the sampling washes out and the corner does not.
        """
        line = self.ground_line
        apart = max(int(round(CURVE_BASELINE / max(self._spacing, 1e-6))), 1)
        before = np.roll(line, apart, axis=0)
        after = np.roll(line, -apart, axis=0)
        if not self.closed:
            # An open road has no bend at its ends: hold the first and last to
            # their neighbours rather than wrapping onto the other end of the
            # world.
            before[:apart], after[-apart:] = line[0], line[-1]
        first = np.linalg.norm(line - before, axis=1)
        second = np.linalg.norm(after - line, axis=1)
        third = np.linalg.norm(after - before, axis=1)
        side, other = line - before, after - before
        area2 = np.abs(side[:, 0] * other[:, 1] - side[:, 1] * other[:, 0])
        return np.where(area2 < 1e-9, 1e6,
                        first * second * third / (2.0 * np.maximum(area2, 1e-30)))

    #: The last position :meth:`nearest` was asked about and what it answered.
    _last_nearest: tuple[tuple[float, float], tuple[int, float]] | None = None
    _tracker: Tracker | None = dataclasses.field(default=None, repr=False)

    def corner_speed(self, index: int) -> float:
        """How fast the bend at that point of the road may be taken, in m/s.

        The road's own radius there and the grip a tyre has on it
        (:func:`~OpenGLContext.scenegraph.road.corner_speed`) -- the same rule
        the world was signed by, so what the game says about a corner and what
        the plate beside it says are the same number.
        """
        radii = self.radii
        return float(corner_speed(float(radii[index % len(radii)]),
                                  bank=self.bank_at(index)))

    @functools.cached_property
    def caution_speeds(self) -> np.ndarray:
        """What a sign before each point of the road would say, in km/h.

        Well inside what each bend allows
        (:func:`~OpenGLContext.scenegraph.road.advisory_speed`), because that is
        what an advisory speed is: a number a careful driver beats rather than a
        bound they must not cross. How far the bend leans counts towards what it
        allows, so the plate on a superelevated corner reads the higher number
        the road is actually holding the car to. Zero where the road is straight
        enough to want no sign at all.

        For the whole road at once and kept, like :attr:`radii` underneath it: a
        driver asks about a stretch of road every frame, and the road does not
        change shape between frames.
        """
        radii = self.radii
        found = np.zeros(len(radii), dtype=int)
        for at in np.nonzero(radii < self.straight_radius)[0]:
            found[at] = advisory_speed(float(radii[at]),
                                       bank=self.bank_at(int(at)))
        return found

    def caution_speed(self, index: int) -> int:
        """What a sign before that bend says, in km/h; 0 where it is straight."""
        found = self.caution_speeds
        return int(found[index % len(found)])

    @functools.cached_property
    def straight_radius(self) -> float:
        """How wide a bend has to be before it is a straight, in metres.

        The radius at which the caution speed reaches the fastest thing that
        drives here: past that a sign would be advising a speed nothing on the
        road can reach, which is a sign about nothing.
        """
        return float(cornering_radius(TOP_SPEED) / CAUTION / CAUTION)

    @functools.cached_property
    def _clear(self) -> np.ndarray:
        """How far to the side of each point of the road the view is clear.

        What a driver sees past on a bend, and it is not one figure for the
        whole road. Through the wood it is the road's own width and no more:
        beyond the verge stands what the road was cut through. On a span there
        is nothing to see past -- the railing is see-through and the drop
        beyond it holds nothing -- so a viaduct is looked along however it
        curves. Inside a bore it is the carriageway alone, because the wall is
        at the road's edge and what is not in the tube is not seen.
        """
        clear = np.full(len(self.centreline), self.total_width / 2.0)
        stations = self.stations
        for structure in self.structures or ():
            clear[np.asarray(structure.holds(stations), dtype=bool)] = (
                BESIDE.get(structure.kind, OPEN_SIGHT))
        return clear

    @functools.cached_property
    def _sight(self) -> np.ndarray:
        """How far down the road can be seen from each point of the line.

        The road's own geometry against what stands beside it
        (:attr:`_clear`,
        :func:`~OpenGLContext.scenegraph.road.sight_distances`).

        Worked out once, because the road does not move and a driver asks
        about it every frame.
        """
        found: np.ndarray = sight_distances(
            self.centreline, clear=self._clear, closed=self.closed)
        return found

    def sight_ahead(self, index: int) -> float:
        """How far down the road a driver at that point can see, in metres.

        The stretch in front that stays on the carriageway: a straight is seen
        along to the limit of what is worth planning for, and a bend is seen
        only as far as it holds the line the car is pointing down. What decides
        whether there is room to get past something -- an empty look-ahead on
        a bend is a road nobody has seen, not a road with nothing on it.
        """
        sight = self._sight
        return float(sight[index % len(sight)])

    def sight_over(self, index: int, metres: float) -> float:
        """The least that can be seen anywhere in the next ``metres``.

        What a driver deciding on a manoeuvre needs, rather than what they can
        see from where they are standing: the road has to stay open for as long
        as the manoeuvre takes, and a pass begun on the last of a straight is a
        pass abandoned in the bend after it. Zero or less is the road underfoot,
        which is :meth:`sight_ahead`.
        """
        return float(self._sight[self._ahead(index, metres)].min())

    @functools.cached_property
    def _spacing(self) -> float:
        """How far apart the points of the line are, in metres."""
        steps = np.linalg.norm(np.diff(self.centreline, axis=0), axis=1)
        return float(np.mean(steps)) if len(steps) else 1.0

    def _ahead(self, index: int, metres: float) -> np.ndarray:
        """The points of the line from ``index`` on, over the next ``metres``.

        Round the join for a circuit, which has no end to run out of, and no
        further than the last point of a road that has one: what is past the end
        of a stage is nothing rather than its own beginning, and a driver
        arriving at the finish is not arriving at the first corner.

        Never empty -- the point asked about is always in it -- so a caller may
        take a minimum over what comes back without a special case for the last
        metre of the road.
        """
        count = len(self.centreline)
        points = int(round(max(float(metres), 0.0) / max(self._spacing, 1e-6)))
        found = int(index) % count + np.arange(points + 1)
        return found % count if self.closed else found[found < count]

    def caution_ahead(self, index: int, speed: float) -> int:
        """The lowest caution speed within reach of that point, in km/h.

        ``speed`` is how fast the car is going, and what it decides is how far
        ahead to look: a driver at forty metres a second needs to know about a
        corner a long way before a driver at ten does. Zero for a road with
        nothing on it worth slowing for.

        The *lowest* of what is coming, because a driver braking for a corner is
        braking for the tightest part of it rather than for the gentle bit they
        meet first.
        """
        reach = CAUTION_METRES + max(float(speed), 0.0) * CAUTION_SECONDS
        found = self.caution_speeds[self._ahead(index, reach)]
        wanted = found[found > 0]
        return int(wanted.min()) if len(wanted) else 0

    def moved(self) -> None:
        """The line has been replaced: forget what was worked out from it.

        Nothing in the game does this -- a baked world's road is what it is --
        but a tool that edits a course in place has to be able to say so, and a
        cache with no way to clear it is a trap rather than a saving.
        """
        for name in ('road', 'stations', 'ground_line', 'radii',
                     '_section', 'start_index', '_spacing', '_clear', '_sight',
                     'caution_speeds'):
            self.__dict__.pop(name, None)
        self._last_nearest = None
        self._tracker = None

    @functools.cached_property
    def ground_line(self) -> np.ndarray:
        """The centreline seen from above, which is what distances are taken in."""
        found: np.ndarray = self.centreline[:, [0, 2]]
        return found

    def inside(self, kind: str, x: Any, z: Any, margin: float = 0.0,
               along: float = 0.0) -> Any:
        """Which of these ground positions lie over a structure of ``kind``.

        What a bore needs from the ground it runs through: the surface is still
        drawn over a tunnel, and a collider left there is a wall across the
        road. ``margin`` widens the answer beyond the road's own width, so the
        opening clears the bore rather than grazing it, and ``along`` extends it
        up the approaches: the ground beside a portal is a cutting sampled on a
        grid metres wide, and where that meets the untouched hillside it rides
        over the carriageway by the better part of a step.
        """
        wanted = [one for one in self.structures if one.kind == kind]
        found = np.zeros(np.shape(np.asarray(x, dtype='d')), dtype=bool)
        if not wanted:
            return found
        reach = self.total_width / 2.0 + margin
        stations = self.stations
        line = self.ground_line
        points = np.stack([np.asarray(x, 'd').ravel(),
                           np.asarray(z, 'd').ravel()], axis=-1)
        flat = found.reshape(-1)
        for one in wanted:
            run = one.holds(stations, along=along)
            if not run.any():
                continue
            near = line[run]
            self._within(points, near, reach, flat)
        return found

    #: How many ground samples are measured against a structure at a time. The
    #: work is samples times road points, and a field terrain asks about a whole
    #: chunk at once against a road that may be thousands of points long -- so
    #: the whole product is never held, only a slice of it. Large enough that
    #: numpy is doing the work rather than the loop around it.
    CHUNK = 4096

    def _within(self, points: np.ndarray, near: np.ndarray, reach: float,
                found: np.ndarray) -> None:
        """Mark every point within ``reach`` of any of ``near``, in place.

        Distance to the run's own points rather than to its segments: the
        centreline is written densely enough that the difference is under a
        metre, and the margin is metres.

        Two things keep this off the point-by-point matrix it reads as. Only the
        samples inside the run's own bounding box, grown by ``reach``, can be
        near it at all -- which on a road that crosses a landscape is nearly all
        of them ruled out by two comparisons. What is left is measured
        :attr:`CHUNK` samples at a time, so the largest array in flight is a
        slice rather than the product.
        """
        low = near.min(axis=0) - reach
        high = near.max(axis=0) + reach
        maybe = np.flatnonzero(np.all((points >= low) & (points <= high), axis=1))
        for start in range(0, len(maybe), self.CHUNK):
            batch = maybe[start:start + self.CHUNK]
            gaps = points[batch][:, None, :] - near[None, :, :]
            close = np.einsum('ijk,ijk->ij', gaps, gaps).min(axis=1) <= reach ** 2
            found[batch[close]] = True

    def point(self, index: int) -> np.ndarray:
        """One point of the centreline, wrapping round a closed circuit."""
        point: np.ndarray = self.centreline[index % len(self.centreline)]
        return point

    def heading_at(self, index: int) -> float:
        """Which way the road runs there, as a yaw about the vertical.

        The direction from this point to the next, as the angle that turns a
        car to face it. A yaw of ``t`` sends the nose, which points down -Z, to
        ``(-sin t, 0, -cos t)`` -- so the angle is read off the *negated*
        direction. Taken from the direction itself the car ends up square
        across the road, which is what any road not lying along an axis finds.
        """
        return yaw_to_face(self.point(index + 1) - self.point(index))

    def nearest(self, position: Any) -> tuple[int, float]:
        """The nearest centreline point's index, and how far off the *road* it is.

        Distance is to the line, not to the points written down for it, and
        measured across the ground, so a car in the air over the track is
        still on it. The index is the nearer end of the segment the position
        is beside.

        Searched near the last answer (:class:`~OpenGLContext.scenegraph.roadcourse.Tracker`),
        and the last answer is kept: within one physics step the lap timing,
        the off-road watch, whoever is driving and the steering aid all ask
        about the same car.
        """
        wanted = np.asarray(position, dtype='d').reshape(-1)
        key = (float(wanted[0]), float(wanted[2]))
        if self._last_nearest is not None and self._last_nearest[0] == key:
            found: tuple[int, float] = self._last_nearest[1]
            return found
        if self._tracker is None:
            self._tracker = self.road.tracker()
        index, off = self._tracker.nearest(wanted)
        answer = (int(index), float(off))
        self._last_nearest = (key, answer)
        return answer

    def station_of(self, position: Any) -> float:
        """How far along the road something is, in metres, between the samples.

        Searched near the last answer, as :meth:`nearest` is.
        """
        if self._tracker is None:
            self._tracker = self.road.tracker()
        return float(self._tracker.station_of(position))

    def on_road(self, position: Any) -> bool:
        """Whether a point is on the carriageway rather than beside it."""
        return self.nearest(position)[1] <= self.carriageway_width / 2.0

    @property
    def driving_lane(self) -> float:
        """How far from the centreline a car keeps, on a road with two ways.

        The middle of its own half of the carriageway, which is where a driver
        sits when something may be coming the other way.
        """
        return float(self.carriageway_width) / 4.0

    def across(self, index: int) -> np.ndarray:
        """The unit vector across the road there, pointing to its own right.

        Rolled by however far the road leans there, so anything that goes out
        from the crown -- a driving line, a grid slot, a car keeping its own
        side -- follows the surface (:meth:`RoadCourse.across`). The same frame
        everything swept along a road uses
        (:func:`OpenGLContext.scenegraph.road.sweep_frames`).
        """
        found: np.ndarray = self.road.across(index)
        return found

    def lane_point(self, index: int, offset: float = 0.0) -> np.ndarray:
        """A point of the road's surface, ``offset`` metres to its right.

        Out along the road as it leans (:meth:`across`) and then down by
        whatever camber the lean has left (:meth:`surface_offset`), so the point
        is on the carriageway and not above or below it.
        """
        found = self.point(index) + self.across(index) * float(offset)
        found[1] += float(self.surface_offset(abs(float(offset)),
                                              self.bank_at(index)))
        return found

    @functools.cached_property
    def start_index(self) -> int:
        """Which point of the line a car is put on to begin with.

        The point nearest :attr:`start`, which is where the world drew its
        chequered line and stood its gantry: a car stood anywhere else is a car
        on a grid the lap is not timed from, and on a circuit routed through a
        landscape that is as likely to be a shoulder on a bend as a straight.

        An open road has no line, and its first point is a place where half the
        car hangs over the end with nothing under the back wheels, so the grid
        is set back far enough along it for a car to stand on the road.
        """
        wanted = max(float(self.start), 0.0 if self.closed else GRID_SETBACK)
        found = int(np.searchsorted(self.stations, wanted))
        if self.closed:
            return found % len(self.centreline)
        return min(found, max(len(self.centreline) - 2, 0))

    def grid_position(self, index: int = 0, height: float = 1.0,
                      offset: float = 0.0, lane: float = 0.0
                      ) -> tuple[np.ndarray, float]:
        """Where to put a car on the grid, and the heading to give it.

        ``offset`` moves it across the road, for a second car on the row.
        ``lane`` moves it to its own side of a road with traffic on it.
        """
        point = self.lane_point(index, lane)
        heading = self.heading_at(index)
        return (point + np.array([0.0, height, 0.0])
                + self.across(index) * offset), heading


def load_courses(tileset_path: str) -> list[Course]:
    """The roads a baked world carries, or an empty list if it has none."""
    return courses_in(_read_tileset(tileset_path))


def _read_tileset(tileset_path: str) -> JSONObject:
    """The tileset a caller names, checked once and parsed."""
    return parse_object(fetch.read_bytes(resolver.checked_source(tileset_path)),
                        tileset_path)


def courses_in(document: JSONObject) -> list[Course]:
    """The roads in a tileset document already read.

    Separate from :func:`load_courses` because a world wants the roads, the
    obstacles and the lamps out of one file, and reading it three times to get
    them is three parses of a document that can be large.
    """
    values = DocumentValues(logger=log)
    roads = values.array(values.mapping(document.get('extras'), 'the tileset extras')
                         .get('roads'), 'the roads')

    def number(entry: JSONObject, key: str, default: float) -> float:
        return values.number(entry.get(key), default, 'road %s' % (key,), minimum=0.0)

    out = []
    for raw in roads:
        road = require_object(raw, 'a road')
        points = values.array(road.get('centreline'), 'road centreline')
        line = np.asarray([require_numbers(point, 'a centreline point', 3)
                           for point in points], dtype='d').reshape(-1, 3)
        if len(line) < 2:
            continue
        out.append(Course(
            name=values.text(road.get('name'), 'road', 'road name'),
            centreline=line,
            carriageway_width=number(road, 'carriagewayWidth', 7.0),
            total_width=number(road, 'totalWidth', 12.0),
            closed=values.flag(road.get('closed'), False, 'road closed'),
            length=number(road, 'length', 0.0),
            start=number(road, 'start', 0.0),
            posted=values.integer(road.get('posted'), 0, 'road posted', minimum=0),
            profile=dict(values.mapping(road.get('profile'), 'road profile')),
            bank=_along_of(road, 'bank', len(line)),
            widening=_along_of(road, 'widening', len(line)),
            bores=dict(values.mapping(road.get('bores'), 'road bores')),
            structures=tuple(
                Structure(kind=values.text(one.get('kind'), 'dirt', 'structure kind'),
                          start=number(one, 'from', 0.0),
                          end=number(one, 'to', 0.0))
                for one in (require_object(entry, 'a road structure') for entry in
                            values.array(road.get('structures'), 'road structures')))))
    return out


def _along_of(road: JSONObject, name: str, points: int) -> np.ndarray:
    """One of a road's per-point figures out of a tileset, or nothing.

    A figure that does not match the line it belongs to is dropped rather than
    stretched to fit: a world describing half a road is a road to drive as the
    plain one, and guessing the rest of it puts the car on a corner nobody
    built.
    """
    raw = road.get(name)
    found = (np.asarray(require_numbers(raw, 'road %s' % (name,), len(raw)), dtype='d')
             if isinstance(raw, list) and raw else np.zeros(0, dtype='d'))
    return found if len(found) == points else np.zeros(0, dtype='d')


def _baked_props(extras: JSONObject, base: str = '') -> list:
    """The obstacles a world carries, out of its tileset's ``extras``.

    Not off the tiles: tile geometry is level-of-detail geometry that arrives
    and leaves as the car moves, and a collider built from it would be a boulder
    the car drives through at the moment the tile behind it swaps. The baker
    writes them into ``extras`` for exactly this, and the engine reads them
    (:func:`~OpenGLContext.loaders.tiles3d.props.baked_props`).
    """
    found: list = baked_props(extras, 'props', base)
    return found


def _baked_stones(extras: JSONObject, base: str) -> list:
    """The loose stone a world carries: the table beside its tileset that its
    ``extras.stones`` names, read by the engine.

    Its own channel rather than the world's ``props``, because the two are held
    at different reaches: a boulder has to stop a car from a long way off, and
    a stone is what is under the wheel.
    """
    found: list = baked_props(extras, 'stones', base)
    return found


def _baked_luminaires(extras: JSONObject) -> Any:
    """Where the lamps hang in a world's bores, out of its tileset's ``extras``.

    The pool each throws is baked onto the lining and needs nothing from the
    game. These are for lighting what is *in* the bore -- the car, and the road
    under it -- which the lining cannot do.
    """
    wanted = DocumentValues(logger=log).array(extras.get('luminaires'), 'the luminaires')
    if len(wanted) > MOST_LUMINAIRES:
        raise ValueError(
            'this world declares %d luminaires, which is more than a world has '
            '(the limit is %d)' % (len(wanted), MOST_LUMINAIRES))
    try:
        found = np.asarray(wanted, dtype='d')
    except (TypeError, ValueError) as error:
        raise ValueError('the luminaires in this world are not numbers: %s'
                         % (error,)) from error
    if found.size % 3 or (found.size and found.ndim not in (1, 2)):
        raise ValueError(
            'the luminaires in this world are %d numbers, which is not a whole '
            'number of points' % found.size)
    return found.reshape(-1, 3)


def physics_definition() -> PhysicsDefinition:
    """How the physics of a race steps: inline, at :data:`PHYSICS_RATE`, with no scenery colliders.

    Inline, so the frame runs the ticks it owes in lockstep and the race's
    before-step and after-step handlers run at every tick: the controls drive
    each tick and a blow is read in the tick that made it, whatever the frame
    rate. No scenery colliders, because
    what a car meets is built from the road, the field and the props
    (:meth:`RaceWorld._assemble`) rather than from the tiles that are drawn.
    The game declares this as its context's physics; a world built with no
    service makes a standalone one from it.
    """
    return PhysicsDefinition(enabled=True, mode='inline', tickHz=PHYSICS_RATE,
                             maxCatchUp=MAXIMUM_CATCHUP, colliders='none')


def standalone_physics(gravity: float = 9.81) -> Physics:
    """A physics service of its own, for a world or a car with no context to run in.

    Nothing frames it: its owner advances it with
    :meth:`~OpenGLContext.physics.service.Physics.frame`.
    """
    physics = Physics(physics_definition())
    # Not through the definition: its gravity is a single-precision field,
    # and 9.81 stored as one is 9.8100004.
    physics.gravity = (0.0, -abs(gravity), 0.0)
    physics.flush()
    return physics

#: A road this far above or below the land is on a deck or in a bore, in metres,
#: and the land there keeps its cover.
OFF_THE_LAND = 3.0


def clear_of_roads(courses: Any, field: Any) -> RoadClearance | None:
    """Where no plant grows because a road is there: its whole width, where it lies on the land."""
    roads = []
    for road in courses:
        line = np.asarray(road.centreline, dtype='d')
        reach = road.road_profile().total_width / 2.0
        if len(road.widening):
            reach = reach + np.abs(np.asarray(road.widening, dtype='d').reshape(len(line), -1)).sum(axis=1)
        lies = (np.ones(len(line), bool) if field is None
                else np.abs(np.asarray(field.sample(line[:, 0], line[:, 2])) - line[:, 1]) < OFF_THE_LAND)
        roads.append((line, reach, lies))
    if not roads:
        return None
    return RoadClearance(roads, closed=all(road.closed for road in courses))



class RaceWorld:
    """A baked world, streaming, with a physics world under it.

    Build one, mount :attr:`terrain` in a scenegraph, and call :meth:`stream`
    once a frame with wherever the camera is. The colliders are streamed around
    the same point, so physics only ever holds the ground near it -- which is
    why :meth:`settled` exists: a car dropped where nothing has been streamed
    falls through the world.

    The bodies are those of ``physics``, a
    :class:`~OpenGLContext.physics.service.Physics` defined by
    :func:`physics_definition`: the game's context's own service, or, where
    none is given, a standalone one (:func:`standalone_physics`) that a
    :class:`~glisteel.session.Session` advances itself. The road, the field,
    the props and the stone are collider sources of that service
    (:mod:`OpenGLContext.physics.sources`), focused on the point :meth:`stream`
    was last given, so each body has a handle, its events and its marks in a
    recorded session.

    A world whose ground is a *field* rather than a tree of tiles brings its own
    colliders: the landscape is one height field, cut into chunks and held near
    the focus. It settles the moment it is built, because there is nothing to
    wait for.

    ``traffic`` is how many other cars are on the road at once; zero is an empty
    circuit. They are kept near the player and topped up as they pass, so a lap
    meets a road's worth of traffic without a world's worth existing.
    """

    #: Where this world was read from, or None for one built from a course.
    path: str | None
    #: The tile tree that streams, or None for a world with no tiles.
    terrain: Any

    def __init__(self, tileset_path: str = '', memory: int = DEFAULT_MEMORY,
                 max_sse: float = DEFAULT_SSE, gravity: float = 9.81,
                 traffic: int | None = 0, physics: Physics | None = None,
                 _nothing_to_stream: bool = False) -> None:
        # A world built from a course has nothing to read and nothing to
        # stream, and says so here rather than by being constructed around
        # ``__init__`` -- which left two places that had to agree about what a
        # half-built world looks like. See :meth:`from_course`.
        self.path = None
        self.terrain = None
        if _nothing_to_stream:
            return
        if not os.path.exists(tileset_path) and not fetch.is_url(tileset_path):
            # An ordinary exception rather than SystemExit: this is a library
            # class, and a menu that offered a world which has since been moved
            # has to be able to say so and stay running. Turning it into an exit
            # is the command line's decision, and it makes it in
            # :func:`glisteel.game.main`.
            raise FileNotFoundError(
                "no world at %s -- bake one with 'glisteel-bake --output %s'"
                % (tileset_path, os.path.dirname(tileset_path) or 'world'))
        self.path = tileset_path
        # No colliders from the tiles: tile geometry is level-of-detail
        # geometry, and a surface that changes resolution under the wheels is a
        # step to hit at speed. The two surfaces a car meets are built here
        # instead, each from the thing itself rather than from a drawing of it.
        self.terrain = TilesTerrain(tileset_path, memory_budget=memory,
                                    max_sse=max_sse)
        # One read and one parse. The roads, the obstacles and the lamps are
        # three readers of one file, and a tileset for a world worth driving is
        # not a small one.
        document = _read_tileset(tileset_path)
        extras = DocumentValues(logger=log).mapping(document.get('extras'),
                                                    'the tileset extras')
        base = fetch.dir_of(tileset_path)
        self._assemble(courses_in(document), field=self.terrain.field,
                       props=_baked_props(extras, base), traffic=traffic,
                       gravity=gravity, luminaires=_baked_luminaires(extras),
                       stones=_baked_stones(extras, base), physics=physics)
        # The same holes the collider got -- the same object, not an equal one
        # -- so the hill a bore runs through is drawn with the opening the car
        # drives through rather than cut down to road level to fake one. Set
        # after `_assemble` because only the courses know where the bores are,
        # and in time because the ground's mesh is not built until the first
        # draw.
        self.terrain.holes = self.bores
        # The cover is kept off the carriageway as well: the splat map that says
        # where it grows is coarser than a lane.
        if self.terrain.cover is not None:
            self.terrain.cover.holes = either(
                self.bores, clear_of_roads(self.courses, self.terrain.field))

    @classmethod
    def from_course(cls, courses: Any, field: Any = None, props: Any = (),
                    traffic: int | None = 0, gravity: float = 9.81,
                    physics: Physics | None = None) -> RaceWorld:
        """A world made of a road and its ground, with no tiles to stream.

        Everything a car meets is here -- the carriageway swept from the
        centreline, the ground as a height field, the props standing on it and
        the traffic using the road -- and nothing is drawn. That is what a
        scenario is (:mod:`glisteel.scenarios`): a few hundred metres of road
        with one question in it, built in the time a test can afford.

        ``courses`` is one :class:`Course` or several, ``field`` the ground as
        a :class:`~OpenGLContext.scenegraph.terrain.heightfield.HeightField`,
        ``props`` whatever stands beside the road, and ``physics`` the service
        the bodies are in, as for the constructor.
        """
        world = cls(_nothing_to_stream=True)
        world._assemble(
            [courses] if isinstance(courses, Course) else list(courses),
            field=field, props=list(props), traffic=traffic, gravity=gravity,
            physics=physics)
        return world

    def _assemble(self, courses: list[Course], field: Any, props: list,
                  traffic: int | None, gravity: float,
                  luminaires: Any = None, stones: list | None = None,
                  physics: Physics | None = None) -> None:
        """Stand up the physics, the surfaces, the obstacles and the traffic."""
        if physics is None:
            physics = standalone_physics(gravity)
        else:
            physics.gravity = (0.0, -abs(gravity), 0.0)
        #: The physics service the bodies of this world are in.
        self.physics = physics
        #: Where the colliders are streamed around: the point :meth:`stream`
        #: was last given.
        self.focus: tuple[float, float, float] = (0.0, 0.0, 0.0)
        #: The handle of each collider source, in the order they are asked.
        self.sources: list[Any] = []
        self.courses = courses
        #: The landscape this world carries, or None where it has none.
        self.field = field
        #: The ground, when the world carries its landscape as a field. The
        #: chunks near the focus are bodies; the rest are not.
        self.ground: Any = None
        #: Where the ground is not there, because a road runs inside it. One
        #: callable, handed to everything that has to agree about it: what is
        #: drawn and what is driven on are the same surface, and sharing the
        #: answer is how that stays true.
        self.bores = self._bores()
        if field is not None:
            self.ground = self._source(HeightFieldColliders(field, holes=self.bores))
        #: The carriageway, built from the course rather than from the tiles.
        self.roads: list[Any] = []
        for road in self.courses:
            self.roads.append(self._source(RoadColliders(
                road.centreline, road.road_profile(),
                closed=road.closed,
                bank=road.bank if len(road.bank) else None,
                widening=road.widening if len(road.widening) else None,
                barriers=road.edges())))
        #: The obstacles: boulders and whatever else a world puts in the way.
        #: The ones near the focus are bodies; the rest are not.
        self.props = self._source(PropSource(props))
        #: The loose stone on the hillsides. Ground rather than obstacles: a
        #: wheel rides over one and a walker stands on it, so each is a dome
        #: rather than a block, and they are held only as far out as a car can
        #: reach before the next update -- a world's stone is thousands of
        #: bodies where its boulders are hundreds.
        self.stones = self._source(PropSource(stones or (), reach=STONE_REACH))
        #: The lamps in this world's bores, and which of them are worth a real
        #: light where the car is (:mod:`glisteel.lighting`).
        self.luminaires = Luminaires(luminaires)
        #: The other cars using the road, or None for a world with no course.
        self.traffic: Any = None
        if traffic is None and self.course is not None:
            traffic = self.cars_the_road_carries()
        if traffic and self.course is not None:
            self.traffic = Traffic(self.course, count=int(traffic),
                                   physics=self.physics)

    def _source(self, source: Any) -> Any:
        """Add a collider source to the service, focused on :attr:`focus`; returns the source."""
        self.sources.append(self.physics.add_collider_source(source, focus=lambda: self.focus))
        return source

    def cars_the_road_carries(self) -> int:
        """How much traffic this road takes when nobody says a number.

        Asked of the road rather than written down, because how many cars make
        a good lap depends on how long the lap is. Sized on how often a racer
        should meet somebody, and then bounded by whether there is room to get
        *past* them: a circuit shorter than a driver can see otherwise gets a
        whole reach's worth of traffic spread round the whole of it, with
        nowhere between the oncoming cars for a pass to fit (a 1695 m circuit
        takes six).
        """
        course = self.course
        if course is None:                       # pragma: no cover - no road
            return 0
        posted = float(getattr(course, 'posted', 0) or 0.0)
        return cars_for(limit=posted / 3.6 if posted > 0.0 else SPEED_LIMIT,
                        two_way=True, length=float(course.length))

    def _bores(self) -> Any:
        """Where the ground is not there, because a road runs inside it.

        The mouth of every bore in the world, and no more of the hill than that
        (:func:`~OpenGLContext.scenegraph.roadworks.bore_opening`): the hillside
        standing where the portal's face stands is what the road comes out
        through, and the hill closed over the rest of the bore is a hill, drawn
        and stood on. The lining the car drives along streams with the tile it
        is in.

        None for a world with no landscape to cut, and for one with nothing
        tunnelling through it.
        """
        field = self.field
        if field is None:
            return None
        spacing = float(field.extent) / max(int(field.res) - 1, 1)
        mouths = []
        for road in self.courses:
            # The cut the bake recorded, so the collider is opened where the
            # tiles were; a world that recorded none gets the engine's own
            # figures, clearing six cells of this field.
            cut = (BoreCut.from_json(road.bores) if road.bores
                   else BoreCut(approach=BORE_APPROACH_CELLS * spacing))
            opened = cut.openings(road.runs('tunnel'), field.sample,
                                  profile=road.road_profile())
            if opened is not None:
                mouths.append(opened)
        if not mouths:
            return None
        if len(mouths) == 1:
            return mouths[0]

        def either(x: Any, z: Any) -> Any:
            found = mouths[0](x, z)
            for mouth in mouths[1:]:
                found = found | mouth(x, z)
            return found
        return either

    @property
    def course(self) -> Course | None:
        """The road a race is run on: the longest one the world carries."""
        if not self.courses:
            return None
        return max(self.courses, key=lambda road: road.length)

    def stream(self, camera: Any, viewport_height: float,
               view_projection: Any = None) -> Any:
        """One streaming tick, from wherever the camera is.

        ``view_projection`` is what lets the streamer cull: without it every
        tile in the world is a candidate to refine and to draw, including the
        half of it behind the car.
        """
        at = np.asarray(camera, dtype='d').reshape(-1)
        self.focus = (float(at[0]), float(at[1]), float(at[2]))
        # Asked now as well as in the service's frame, so a car stood on the
        # spot a moment from now finds the ground there (:meth:`settled`).
        for handle in self.sources:
            handle.update()
        self.physics.flush()
        if self.terrain is None:
            return None
        return self.terrain.update_for_camera(
            camera, viewport_height, view_projection=view_projection)

    @property
    def floor(self) -> float:
        """The height below which the world has been left behind, in metres.

        A car that has gone through the ground has nothing left to land on and
        nothing left to look at, so a game puts it back rather than let the
        player watch it fall. The datum is whatever this world stands on -- the
        tileset's own middle, the field's base, or the road itself -- and the
        floor is well under it, because a viaduct's valley is a long way down
        and a car on the deck has not fallen anywhere.
        """
        if self.terrain is not None:
            return float(self.terrain.tileset.root.bounding_volume.center[1]) \
                - LOST_BELOW
        if self.field is not None:
            return float(self.field.base) - LOST_BELOW
        lowest = min(float(road.centreline[:, 1].min()) for road in self.courses)
        return lowest - LOST_BELOW

    def view_projection(self, eye: Any, target: Any, aspect: float,
                        fov: float = FOV, near: float = 0.5,
                        far: float | None = None) -> Any:
        """The matrix the streamer culls and measures screen-space error against.

        Built from where the camera *is going to be* this frame rather than read
        back from the renderer, because the streaming runs before the frame it
        is preparing tiles for.
        """
        return frustum_matrix(tuple(float(v) for v in eye),
                               tuple(float(v) for v in target), (0.0, 1.0, 0.0),
                               fov, aspect, near,
                               far if far is not None else VIEW_DISTANCE)

    def settled(self, camera: Any, viewport_height: float = 720.0,
                rounds: int = 24, timeout: float = 20.0,
                drop: float = SETTLE_DROP) -> bool:
        """Stream until there is ground within ``drop`` under ``camera``.

        A car placed on a road whose tile has not arrived falls through the
        world and keeps falling, so the grid waits for its ground.

        Within ``drop`` rather than anywhere below: a car on a viaduct has the
        valley floor ninety metres under it from the first frame, and a start
        that took that for its ground would drop the car off the deck.
        """
        for _ in range(rounds):
            self.stream(camera, viewport_height)
            if self._standing_on(camera, drop):
                return True
            if self.terrain is None:
                # Nothing is on its way: a world with no tiles has all of its
                # ground the moment it is built.
                return False
            self.terrain.runtime.wait_for_loads(timeout=timeout / rounds)
            self.stream(camera, viewport_height)
            if self._standing_on(camera, drop):
                return True
        return False

    def _standing_on(self, camera: Any, drop: float) -> bool:
        """Whether there is a surface close enough under a point to stand on."""
        found = self.ground_under(camera)
        if found is None:
            return False
        return bool(float(np.asarray(camera, dtype='d')[1]) - found <= drop)

    def ground_under(self, position: Any, reach: float = 200.0,
                     skip: Any = ()) -> float | None:
        """The height of the ground below a point, or None if nothing is there.

        ``skip`` names the :class:`~OpenGLContext.physics.body.Body` handles the
        ray passes through. **A car parked on the spot being asked about is one
        of them**: without it the answer is the roof of whatever is standing
        there, so a question asked twice about the same grid slot walks up the
        car each time it is asked.
        """
        point = np.asarray(position, dtype='d')
        hit = self.physics.raycast(point + np.array([0.0, 1.0, 0.0]),
                                   (0.0, -1.0, 0.0), max_distance=reach,
                                   skip=list(skip))
        return None if hit is None else float(hit.point[1])

    def release(self) -> None:
        """Take this world's bodies out of the physics service: its colliders and its traffic.

        For a world taken out of a context whose service goes on running.
        Releasing twice is harmless.
        """
        for handle in self.sources:
            handle.remove()
        self.sources = []
        if self.traffic is not None:
            self.traffic.release()

    def shutdown(self) -> None:
        """Stop the terrain's workers: the tile loaders and the cover's scatter."""
        if self.terrain is not None:
            self.terrain.shutdown()

    def dispose(self) -> None:
        """Delete the GL objects of the ground, the trees and the ground cover.

        With the context the world was drawn in current, when it is taken out
        of a scene that goes on being drawn.
        """
        if self.terrain is not None:
            self.terrain.dispose()


def static_ground(physics: Physics, size: float = 400.0,
                  height: float = 0.0) -> Body:
    """A flat floor, for a test or a shakedown with no world to load."""
    floor = physics.add_static(None, Proxy.box((size, 2.0, size)),
                               translation=(0.0, height - 1.0, 0.0))
    physics.flush()
    return floor
