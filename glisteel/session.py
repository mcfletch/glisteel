"""A run: a car on a course, somebody driving it, and the rules about both.

This is the game's loop, and it has nothing to do with a window. Physics runs at
a fixed step with the controls sampled *inside* it, the camera follows, the lap
is timed, the world streams around the car, and the rules about leaving the road
and getting stuck are applied. What draws any of that is somebody else's
business: :class:`~glisteel.game.GlisteelContext` builds a session, feeds it the
keyboard and draws what it says.

The world is stepped by the physics service the
:class:`~glisteel.world.RaceWorld` was built on, with the session's rules as
its ``before-step`` and ``after-step`` handlers. In a context the context's
frame steps it, after ``OnIdle``, and the game calls :meth:`Session.finish_frame`
from a frame function added after it. A world with a standalone service is
advanced by :meth:`Session.advance`, which runs the service's frame and then
:meth:`Session.finish_frame`.

    >>> from glisteel import scenarios
    >>> from glisteel.session import Session
    >>> session = Session(scenarios.circuit().world())
    >>> session.advance(1.0 / 60.0)                          # doctest: +ELLIPSIS
    CameraPose(...)

Whoever is driving is a :class:`Controller`: one method, handed the session
and the length of the step, answering with the throttle, the brake and the
wheel. :class:`~glisteel.driver.Autopilot` is one, the keyboard is one
(:class:`~glisteel.steering.KeyboardDriver`), and so is anything a test scripts.
Swapping :attr:`Session.driver` mid-run hands the car over.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

import numpy as np
from OpenGLContext.physics.callbacks import physics_callback
from OpenGLContext.physics.records import Step
from OpenGLContext.telemetry import NOT_RECORDING

from glisteel.assist import STRENGTH, Straighten
from glisteel.camera import VIEWS, CameraPose, ChaseCamera
from glisteel.car import CarSpec
from glisteel.race import Collisions, OffRoad, RaceTiming, off_course
from glisteel.reflections import Reflections, world_is_zoned
from glisteel.run import COUNTDOWN, FINISHED, Run
from glisteel.sound import Soundtrack
from glisteel.traffic import IN_THE_WAY

log = logging.getLogger(__name__)

__all__ = ['Controller', 'HoldOff', 'Readings', 'Result', 'Session',
           'AHEAD_REACH',
           'BUMPED', 'BUMP_AGAIN', 'MAXIMUM_CATCHUP', 'PHYSICS_RATE', 'PHYSICS_STEP',
           'RACE_LAPS', 'SAMPLE_SECONDS', 'STUCK_SECONDS', 'STUCK_SPEED']

#: The physics rate, in steps a second, and the step it makes. Fixed, and finer
#: than a frame: a vehicle held up by springs is stiff, and integrating it at
#: whatever the display manages makes the car bounce on a fast machine and sink
#: through the road on a slow one.
PHYSICS_RATE = 120.0
PHYSICS_STEP = 1.0 / PHYSICS_RATE

#: The most simulation one frame may catch up on. Past this the game runs slow
#: rather than spiralling: a frame that tries to make up a lost second takes
#: longer than a second and loses more.
MAXIMUM_CATCHUP = 0.1

#: How far up the road a driver looks for something to run into, in metres.
AHEAD_REACH = 140.0

#: How far up the road a driver looks for something coming the other way when
#: the road has no opinion, in metres. Further than :data:`AHEAD_REACH`,
#: because two cars approaching close at the sum of their speeds: at a hundred
#: each this is under five seconds. What is normally used instead is the road's
#: own :meth:`~glisteel.world.Course.sight_ahead`, since what a driver can see
#: coming is what the bend in front of them allows.
ONCOMING_REACH = 260.0

#: How far ahead and how far behind a lane has to be clear before a car may move
#: into it, in metres. Behind as well as ahead, because what a driver coming back
#: in after a pass is asking about is beside and just behind them.
LANE_AHEAD = 24.0
LANE_BEHIND = 14.0

#: A car that has stopped somewhere it should not be -- wedged against a bank,
#: on its roof, off the map -- is put back on the road after this long. Long
#: enough that a driver who has stopped on purpose is left alone, short enough
#: that nobody sits looking at a hillside.
STUCK_SECONDS = 3.0
STUCK_SPEED = 1.0

#: How much throttle counts as asking to be moving, and how little brake. A
#: driver easing off is not asking for anything; one with the pedal down and
#: the car not moving is one the world is holding.
STUCK_THROTTLE = 0.05

#: How far up its own lane another car holds this one in a queue, in metres.
#: A car asking to go with one this close in front is waiting for it rather
#: than stuck, and is not put back on the road.
QUEUED = 20.0

#: How hard the car has to meet the world before a run writes it down, in
#: metres per second of closing speed, and how long one bump keeps the next
#: from being written, in seconds.
#:
#: A parapet, a portal, a tree: what a run hits that is not another car, and
#: what explains a car that loses speed faster than its brakes can take it.
#: Above a scrape, because kerbs and hedges happen all lap; held off for a
#: moment afterwards, because a car wedged against a wall is closing on it on
#: every step.
BUMPED = 2.0
BUMP_AGAIN = 0.5

#: How often a run writes down what the car is doing, in seconds.
#:
#: A journal of events alone says a run went off the road and not what the car
#: was doing on the way there. Half a second is close enough to watch a line
#: diverge from the lane it was asked for -- at racing speed that is twenty
#: metres of road -- and far enough apart that a four-minute run is five
#: hundred lines rather than thirty thousand.
SAMPLE_SECONDS = 0.5

#: How high over the grid a car is put before it is dropped onto it, in metres,
#: and the longest it is left to settle. The player is handed a car that is
#: already standing on its wheels rather than one still falling; the settle
#: stops as soon as it is standing, so this is a limit rather than a cost.
GRID_HEIGHT = 6.0
SETTLE_SECONDS = 1.5

#: How slowly the car has to be moving to count as standing, in metres per
#: second. Not zero: a car resting on springs is never exactly still, and
#: waiting for exactly nothing is waiting for the whole budget every time.
SETTLED_SPEED = 0.05

#: How far over the road the car is put when the world can say where its road
#: is, in metres. Enough that the wheels are clear of the surface and the
#: suspension drops onto it rather than starting compressed; short enough that
#: the fall is over in a few frames of simulation rather than a second of it.
GRID_DROP = 0.9

#: How many laps a race is unless a caller says otherwise. One: an empty
#: circuit and a single lap is what a timed lap is, and it is what a record
#: (:mod:`glisteel.run`) is kept against.
RACE_LAPS = 1

#: The viewport a session assumes until it is told otherwise. Streaming needs a
#: height to measure screen-space error against and an aspect to cull with.
VIEWPORT = (1280, 720)


class HoldOff:
    """At most one of something in any ``seconds`` of the drive's clock.

    :meth:`tick` runs it down on every physics step whether or not anything
    happened on that step, so a second event after a clear gap is let through
    however long the first one lasted.
    """

    def __init__(self, seconds: float) -> None:
        self.seconds = float(seconds)
        #: Seconds until the next one is let through; nought when it would be.
        self.left = 0.0

    def tick(self, dt: float) -> None:
        """Let ``dt`` seconds of the drive pass."""
        self.left = max(self.left - float(dt), 0.0)

    def take(self) -> bool:
        """True, and hold off the next one, if one is let through now."""
        if self.left > 0.0:
            return False
        self.left = self.seconds
        return True

    def clear(self) -> None:
        """Let the next one through, as at the start of a race."""
        self.left = 0.0


def _rounded(value: Any, places: int = 2) -> float | None:
    """``value`` to ``places``, or None where there is nothing to round.

    A driver need not have a lane or a line -- the keyboard has neither -- and
    a journal saying so is better than one that leaves the field out on some
    lines and not others.
    """
    return None if value is None else round(float(value), places)


@runtime_checkable
class Controller(Protocol):
    """Whoever is driving: the pedals and the wheel, once per physics step.

    Handed the session so a driver may look at the car, the road and what is in
    front of it, and ``dt`` because a wheel that winds on over time needs to
    know how much time has passed. The answer is ``(throttle, brake, steer)``,
    each from -1 to 1 as :meth:`glisteel.car.Car.control` takes them.
    """

    def controls(self, session: Session, dt: float
                 ) -> tuple[float, float, float]:
        ...                                      # pragma: no cover - a protocol


@dataclass(eq=False)
class Readings:
    """What a run looks like from outside it, once a frame.

    Compared by identity (``eq=False``): :attr:`at` and the positions in
    :attr:`others` are arrays, and a generated ``__eq__`` would raise on being
    asked whether an array of answers is true.

    Everything the HUD is told and everything a recorded run is measured
    against, in one place: the speed, the clocks, whether the car is off the
    road, why the run ended, and where the car and the traffic are.
    """

    speed_kph: float = 0.0
    timing: Any = None
    off: bool = False
    ended: str | None = None
    at: Any = None
    others: list = field(default_factory=list)
    #: Which part of the race this is, one of :data:`glisteel.run.PHASES`.
    phase: str = COUNTDOWN
    #: Lamps burning on the start rig, and how many there are in it.
    lit: int = 0
    lights: int = 0
    #: How fast the road ahead is worth, in km/h, as the sign before it says.
    #: Zero for an open road, and for a driver whose way of driving does not
    #: ask (:attr:`glisteel.schemes.ControlScheme.advises`).
    caution: int = 0


@dataclass
class Result:
    """How a run came out, once there is an answer.

    ``outcome`` is why it stopped being a race, or None for one driven home;
    ``seconds`` is the quickest lap of it, or None where none was completed --
    a run can end without a time, and that is a result too.
    """

    outcome: str | None = None
    seconds: float | None = None
    laps: int = 0

    @property
    def finished(self) -> bool:
        """Whether the race was driven home rather than stopped."""
        return self.outcome is None


class Session:
    """One run of the game: build it, then advance it a frame at a time.

    ``world`` is what is being driven (:class:`~glisteel.world.RaceWorld`);
    ``driver`` is whoever is at the controls, and may be left out and set later.
    The car is placed on the grid and dropped onto it as the session is built,
    so what a caller gets back is a car standing on the road ready to go.

    ``view`` names the camera the run starts in; a caller changes it through
    :attr:`camera`.

    A frame is the service's frame (the steps, with the controls, the car's
    forces and the race's rules run inside each) followed by
    :meth:`finish_frame`. :meth:`advance` makes both calls, for a world whose
    service nothing else frames; :meth:`close` takes the car and the handlers
    out of a service that goes on running.
    """

    def __init__(self, world: Any, spec: CarSpec | None = None,
                 view: str = VIEWS[0], driver: Any = None,
                 viewport: tuple[int, int] = VIEWPORT,
                 laps: int = RACE_LAPS, assist: float = STRENGTH) -> None:
        course = world.course
        if course is None:
            raise ValueError(
                "the world carries no roads, so there is nothing to race on")
        self.world = world
        self.course = course
        #: Whoever is driving, or None for a car nobody is touching.
        self.driver = driver
        #: The window's size, which streaming measures detail against.
        self.viewport = viewport
        self.camera = ChaseCamera(view)
        self.lane = course.driving_lane if world.traffic is not None else 0.0
        self.grid = course.start_index
        #: The car, once there is one. Named before it is built because the
        #: grid is measured first and has to be able to say there is no car to
        #: look past yet.
        self.car: Any = None
        position, heading = self._grid_placement()
        self.car = (spec or CarSpec()).build(world.physics, position=position,
                                             heading=heading)
        #: What the car is lit and reflected by, which follows the road -- or,
        #: in a world whose places carry zones, the sky those zones stand in.
        self.reflections = Reflections(course, zoned=world_is_zoned(world))
        self.timing = RaceTiming(course)
        self.watch = OffRoad(course)
        self.crashes = Collisions()
        #: What the car sounds like. Mount :attr:`Soundtrack.node` in the scene
        #: and it plays; leave it out and everything here still runs, because a
        #: node nobody traverses is never asked for audio.
        self.sound = Soundtrack()
        #: Which part of the race this is, and what it lets through to the car.
        self.run = Run(laps=laps)
        #: The steering the game puts in while the player is not steering.
        self.assist = Straighten(course, strength=assist)
        #: The service that steps the world, inline, with the run's rules as
        #: its before-step and after-step handlers.
        self.physics = world.physics
        self._wanted: tuple[float, float, float] = (0.0, 0.0, 0.0)
        self._failure: Exception | None = None
        self._before: Callable[[Step], None] = self._drive_the_step
        self._after: Callable[[Step], None] = self._rule_on_the_step
        self._handlers = [
            self.physics.addEventHandler('before-step', function=self._before_step),
            self.physics.addEventHandler('after-step', function=self._after_step)]
        self._stuck_for = 0.0
        self._ended_at: str | None = None
        #: Where this run writes down what it did, for a failure nobody
        #: watched to be read back afterwards
        #: (:mod:`OpenGLContext.telemetry`). Marks go nowhere until a caller
        #: hands over a recording, so the drive marks unconditionally and a
        #: run nobody asked to record pays a call.
        self.telemetry: Any = NOT_RECORDING
        self._sampled = 0.0
        #: One line in the journal per blow against the world, and one per
        #: car touched, rather than one per step of the contact.
        self._bumped = HoldOff(BUMP_AGAIN)
        self._touched = HoldOff(BUMP_AGAIN)
        self._settle()

    # -- the state of the run --------------------------------------------------

    @property
    def ended(self) -> str | None:
        """Why the run **failed**, or None -- finishing included.

        The rules that end a run stop applying once it has been *finished*,
        because they are about the race and there is no race left to lose. A
        run ended by one of them is still ended by it -- that is what put the
        race in that state.

        A hill climb finishes at the end of its road, so the car crosses the
        line at racing speed with nothing in front of it but scenery; it is
        brought to a stop and the stopping takes a couple of hundred metres it
        has not got, which is not a failure of the climb.
        """
        if self.run.phase == FINISHED:
            return None
        for watcher in (self.watch, self.crashes):
            if watcher.ended:
                return str(watcher.ended)
        return None

    def _mark_the_end(self) -> None:
        """Write down how the run finished, once.

        The line a reader looks for first: a session record four minutes long
        is read from its end, and what ended the drive is the question the
        rest of it is evidence for. The driver writes down whatever stretches
        it still has open at the same moment, finished or failed, since a run
        that ends while the car is crawling is the run that mark explains.
        """
        why = self.ended
        if self._ended_at is not None or (why is None and not self.run.over):
            return
        self._ended_at = why or self.run.phase
        flush = getattr(self.driver, 'flush', None)
        if flush is not None:
            flush(self)
        if why is None:
            return
        index, _distance = self.course.nearest(self.car.position)
        self.telemetry.mark(
            'drive-ended', why=why, speed=round(self.car.speed_kph(), 1),
            across=round(self.across(), 2),
            station=round(float(self.course.stations[index]), 1),
            lap=len(self.timing.laps))

    def across(self) -> float:
        """How far to the road's own right the car is, in metres.

        Where it *is*, rather than which lane it was asked for: a car that has
        stopped halfway between the two is the thing worth writing down.
        """
        at = np.asarray(self.car.position, dtype='d').reshape(-1)[:3]
        index, _distance = self.course.nearest(at)
        return float(np.dot(at - self.course.point(index),
                            self.course.across(index)))

    def readout(self) -> Readings:
        """This frame's numbers, for a HUD or for a recorded run."""
        others = (self.world.traffic.cars
                  if self.world.traffic is not None else ())
        return Readings(
            speed_kph=self.car.speed_kph(), timing=self.timing,
            off=self.watch.off, ended=self.ended, at=self.car.position,
            others=[car.position() for car in others],
            phase=self.run.phase, lit=self.run.lit, lights=self.run.lights,
            caution=self.caution())

    def caution(self) -> int:
        """How fast the road ahead is worth, in km/h, or 0 for nothing to say.

        Only for a driver who is being advised: a player steering the car
        themselves is reading the signs beside the road, and a second copy of
        what they say on the screen is the game talking over them.
        """
        if not getattr(self.driver, 'advises', False):
            return 0
        index, _distance = self.course.nearest(self.car.position)
        return int(self.course.caution_ahead(index, self.car.speed()))

    def in_the_dark(self) -> bool:
        """Whether the car is somewhere it needs its own light.

        Inside a bore, which is the only dark this world has: it is one
        afternoon everywhere else. What acts on it is the window, which turns
        the headlights on (:mod:`glisteel.lighting`).
        """
        at = self.car.position
        return bool(self.course.inside('tunnel', at[0], at[2], margin=2.0))

    def result(self) -> Result | None:
        """How the run came out, or None while it is still a race.

        What a finish screen is made of and what a record is offered from, so
        neither has to reach into the clocks and the watchers to work out what
        happened.
        """
        if not self.run.over:
            return None
        best = self.timing.best
        return Result(outcome=self.run.outcome,
                      seconds=best.seconds if best is not None else None,
                      laps=len(self.timing.laps))

    @property
    def two_way(self) -> bool:
        """Whether anything on this road comes the other way.

        What decides how much road a pass needs: getting by something on a
        circuit everybody laps the same way is a lane change, and getting by
        something on a road is a manoeuvre in the lane the oncoming traffic
        is in. A road with nothing on it is neither, and says so as a road.
        """
        traffic = self.world.traffic
        # A property of the road rather than of who happens to be on it: a road
        # with nobody on it still has two sides, and a driver who forgot that
        # on an empty lap would have to remember it on a busy one.
        return True if traffic is None else bool(traffic.two_way)

    def sight(self, over: float = 0.0) -> float:
        """How far down the road the car can see, in metres.

        The road's own answer (:meth:`~glisteel.world.Course.sight_ahead`):
        a straight is looked along and a bend is not looked round.

        ``over`` asks for the least that will be seen anywhere in the next that
        many metres, which is what a driver deciding on a manoeuvre needs: the
        road has to stay open for as long as the manoeuvre takes, and a pass
        begun on the last of a straight is a pass abandoned in the bend after
        it.
        """
        index, _distance = self.course.nearest(self.car.position)
        if over > 0.0:
            return float(self.course.sight_over(index, over))
        return float(self.course.sight_ahead(index))

    def car_ahead(self, reach: float = AHEAD_REACH) -> Any:
        """The nearest car in front **going the same way**, or None.

        The car itself rather than a distance to it, for a driver that has to
        keep track of *which* one: somebody part-way past a car has nothing in
        front of them any more -- what they pulled out for is beside them, and
        whether they may come back in is a question about that car and no
        other.

        Something head-on is not in front in the sense anybody drives by. This
        is what a driver keeps station on and what it decides to overtake, and
        a car coming the other way is neither: the gap to it shuts at the sum
        of both speeds, so a driver sitting behind it brakes for a gap that
        closes however hard it brakes, in a lane the other car is entitled to.
        What that question wants is :meth:`oncoming`, which answers as a
        closing speed.
        """
        if self.world.traffic is None:
            return None
        forward = self.car.forward()
        ahead = self.world.traffic.ahead_of(self.car.position, forward,
                                            reach=reach)
        for car in ahead:
            if float(np.dot(car.forward(), forward)) > 0.0:
                return car
        return None

    def along(self, other: Any) -> float:
        """How far up the road something is from the car, in metres.

        Negative for something behind it. Measured along the car's own nose, so
        it is the answer to "is that thing past me yet" whatever lane either of
        them is in.
        """
        offset = np.asarray(other.position(), dtype='d') - self.car.position
        return float(np.dot(offset, self.car.forward()))

    def traffic_ahead(self, reach: float = AHEAD_REACH
                      ) -> tuple[float, float] | None:
        """What is in front in this lane: how far, and how fast it is going.

        None for an open road. A driver who knows the corners and not the
        traffic drives into the back of the first car it catches, so this is
        what a :class:`Controller` asks before deciding its speed.
        """
        first = self.car_ahead(reach)
        if first is None:
            return None
        offset = np.asarray(first.position(), dtype='d') - self.car.position
        return float(np.linalg.norm(offset)), float(first.speed)

    def lane_clear(self, across: float, ahead: float = LANE_AHEAD,
                   behind: float = LANE_BEHIND) -> bool:
        """Whether the lane at that offset is clear to move into.

        ``across`` is metres to the road's own right, as everything across a
        road is measured here. Looks both ways along it, because moving into a
        lane is as much about what is beside and just behind as about what is in
        front of it -- a driver coming back in after a pass is asking exactly
        that.

        What the lane switch asks about a lane already asked for
        (:class:`~glisteel.schemes.Lanes`), and what a player in easy mode is
        looking at when they decide to come back in. It answers whether there
        is *room*, not whether to pass: the decision stays the driver's, and so
        do the pedals that make the room.
        """
        if self.world.traffic is None:
            return True
        forward = self.car.forward()
        width = float(self.course.carriageway_width)
        near = (self.world.traffic.ahead_of(self.car.position, forward,
                                            reach=ahead, width=width)
                + self.world.traffic.ahead_of(self.car.position, -forward,
                                              reach=behind, width=width))
        return not any(abs(one.side() - float(across)) < IN_THE_WAY
                       for one in near)

    def lane_ahead(self, across: float, reach: float = AHEAD_REACH
                   ) -> tuple[float, float] | None:
        """What is up the lane at that offset: how far, and how fast.

        ``across`` is metres to the road's own right, as everything across a
        road is measured here; None for a lane with nothing in it. What a
        driver asks before moving into a lane, whether pulling out to pass or
        coming back in afterwards: a lane is clear enough to move into when
        there is room in it to shed the speed being carried into it, and that
        is a question about a distance and a speed rather than about a window.
        """
        if self.world.traffic is None:
            return None
        found = self.world.traffic.ahead_of(
            self.car.position, self.car.forward(), reach=reach,
            width=float(self.course.carriageway_width))
        for car in found:
            if abs(car.side() - float(across)) >= IN_THE_WAY:
                continue
            offset = np.asarray(car.position(), dtype='d') - self.car.position
            return float(np.linalg.norm(offset)), float(car.speed)
        return None

    def oncoming(self, reach: float | None = None
                 ) -> tuple[float, float] | None:
        """What is coming the other way: how far off, and how fast it closes.

        None for a clear road. What a driver asks before pulling out to pass on
        a two-lane road, where the only lane to pass in is the one with the
        traffic coming towards you in it. The closing speed is the sum of the
        two, which is what makes the answer different from
        :meth:`traffic_ahead`: a car alongside at the same speed is not
        approaching at all, and one head-on at the same speed is approaching
        twice as fast as it looks.

        ``reach`` is how far to look; left out, it is as far as the road lets
        the car see (:meth:`sight`), because a driver cannot be told about
        something round a bend they are not looking round.
        """
        if self.world.traffic is None:
            return None
        reach = self.sight() if reach is None else float(reach)
        forward = self.car.forward()
        found = self.world.traffic.ahead_of(
            self.car.position, forward, reach=reach,
            width=float(self.course.carriageway_width))
        for car in found:
            if float(np.dot(car.forward(), forward)) >= 0.0:
                continue                         # going my way: not oncoming
            offset = np.asarray(car.position(), dtype='d') - self.car.position
            return (float(np.linalg.norm(offset)),
                    float(self.car.speed() + abs(car.speed)))
        return None

    # -- the frame -------------------------------------------------------------

    def advance(self, elapsed: float) -> CameraPose:
        """One frame of a world whose physics service nothing else frames.

        Runs the service's frame and then :meth:`finish_frame`, and returns
        where to watch the run from. ``elapsed`` is the time since the last
        frame, clamped to :data:`MAXIMUM_CATCHUP` so a slow frame leaves the
        game running slow rather than spiralling. The service steps the world
        by it: whole steps of :data:`PHYSICS_STEP`, the rest carried to the
        next frame, and the controls sampled inside each step.
        """
        elapsed = min(max(float(elapsed), 0.0), MAXIMUM_CATCHUP)
        self.physics.frame(elapsed)
        return self.finish_frame(elapsed)

    def finish_frame(self, elapsed: float) -> CameraPose:
        """The rest of a frame, once the service has stepped the world: the car
        followed, the traffic, the camera, the timing and the streaming.

        Returns where to watch the run from. ``elapsed`` is the time the frame
        stepped, in seconds. A step's handlers that raised stop the frame here,
        with what they raised.
        """
        elapsed = min(max(float(elapsed), 0.0), MAXIMUM_CATCHUP)
        self._raise_what_a_step_raised()
        self.car.follow(elapsed)
        # After the steps, so it hears the car as the frame leaves it, and on
        # the frame's own elapsed time rather than the fixed step: gains move
        # at so much a second, and running them several times a frame would
        # make how quickly the car got loud depend on the frame rate.
        self.sound.update(elapsed, self.car)
        if self.world.traffic is not None:
            if self.run.over:
                # Said rather than left unsaid: the cars' bodies carry their
                # velocity, so traffic that stops being driven and is not told
                # to stop goes on integrating down a road nobody is putting it
                # on, and the collider parts company with what draws it.
                self.world.traffic.halt()
            else:
                self.world.traffic.update(self.car.position, elapsed,
                                          speed=self.car.speed())
        self._recover_if_stuck(elapsed)
        self._mark_the_end()
        pose = self.camera.update(self.car, elapsed)
        self.car.hidden = self.camera.inside
        changed = self.reflections.update(self.car.position)
        if changed is not None:
            log.info('the road is %s now: rebuilding what the car reflects',
                     changed)
        if self.run.timed:
            self.timing.update(self.car.position, elapsed)
        self._stream(pose)
        if self.car.position[1] < self.world.floor:
            # Through the floor of the world: put it back rather than let the
            # player watch it fall for ever. A run that is already over stays
            # over -- the car is recovered, the result is not.
            self._replace()
            if not self.run.over:
                self._carry_on()
        return pose

    # -- the fixed step ---------------------------------------------------------

    @physics_callback
    def _before_step(self, step: Step) -> None:
        """Run what happens before the world steps: the controls and the car's forces."""
        if self._failure is None:
            self._guarded(self._before, step)

    @physics_callback
    def _after_step(self, step: Step) -> None:
        """Run what is asked of the step just made, before the next one resolves it away."""
        if self._failure is None:
            self._guarded(self._after, step)

    def _guarded(self, hook: Callable[[Step], None], step: Step) -> None:
        """Run a hook and keep what it raises; the service would log it and carry on."""
        try:
            hook(step)
        except Exception as error:  # noqa: BLE001 kept and raised again by _raise_what_a_step_raised
            self._failure = error

    def _raise_what_a_step_raised(self) -> None:
        failure, self._failure = self._failure, None
        if failure is not None:
            raise failure

    def _drive_the_step(self, step: Step) -> None:
        """The race's half of a step before the world moves.

        The controls are sampled here, inside the fixed step, not once a frame.
        A steering loop that only runs when a frame is drawn is a controller at
        the frame rate, and on a slow frame it holds full lock for a quarter of
        a second and puts the car on its roof.
        """
        dt = step.dt
        self._read_the_ground(dt)
        self._wanted = wanted = self._controls(dt)
        # The race's own state, stepped on the physics clock so a start
        # sequence counts the same on any machine, and asked *before* the
        # controls are applied so the step the flag falls on is already
        # being driven.
        self.run.update(dt, laps=len(self.timing.laps), ended=self.ended)
        self.car.control(*self.run.allow(*wanted))

    def _rule_on_the_step(self, step: Step) -> None:
        """The race's half of a step once the world has moved.

        Inside the step, and immediately after it: what the car hit is
        answered by the step that resolved it, and a frame is several
        steps. Asked once a frame instead, a crash registers or does not
        according to where the frames happened to fall.
        """
        self._bumped.tick(step.dt)
        self._touched.tick(step.dt)
        self._watch_for_a_crash()
        self._watch_for_a_bump()
        self._sample_the_drive(step.dt, self._wanted)

    def _hold_the_car_on_its_brake(self, step: Step) -> None:  # noqa: ARG002 a before-step hook takes the step
        """Settling: the car dropped onto the grid is held on the brake, with no driver."""
        self.car.control(brake=1.0)

    def _nothing_after(self, step: Step) -> None:
        """Settling asks nothing of the race after a step."""

    def close(self) -> None:
        """Take the car and the session's handlers out of the physics service.

        For a run ended in a context whose service goes on running; the world
        releases its own bodies (:meth:`glisteel.world.RaceWorld.release`).
        Closing twice is harmless.
        """
        for handler in self._handlers:
            if handler is not None:
                handler.cancel()
        self._handlers = []
        self.car.remove()

    def return_to_track(self) -> None:
        """Put the car back on the road, facing the right way, stopped.

        The race carries on from there: this is what a player asks for when the
        car is somewhere it cannot drive out of, not a request for a new race.
        A race already won is not reopened by it.
        """
        self._replace()
        self._carry_on()

    def restart(self) -> None:
        """A fresh race, from the grid, on the lights."""
        self.grid = self.course.start_index
        position, heading = self._grid_placement()
        self._stand_the_car(position, heading)
        self.timing.restart()
        self.watch.restart()
        self.crashes.restart()
        self.run.restart()
        self._stuck_for = 0.0
        # Nothing of the last race carries into this one: a part-step left over
        # would be simulated the moment the new one starts, and a hold-off or
        # a sample clock would pass over the new race's first seconds.
        self.physics.drop_remainder()
        self._sampled = 0.0
        self._bumped.clear()
        self._touched.clear()
        self._ended_at = None
        restart = getattr(self.driver, 'restart', None)
        if restart is not None:
            restart()
        self.reflections.context = None
        self._settle()

    # -- inside the frame ------------------------------------------------------

    def _grid_placement(self) -> tuple[Any, float]:
        """Where to put the car to start, and which way to face it.

        Just over the road where the world knows where its road is, and
        :data:`GRID_HEIGHT` over the grid where it does not. The difference is a
        second of free fall that has to be simulated before the player sees the
        car -- once when the session is built and again on every restart, which
        is the one the player waits for.
        """
        position, heading = self.course.grid_position(
            self.grid, height=GRID_HEIGHT, lane=self.lane)
        ground = self._grid_ground()
        if ground is not None:
            position = np.asarray(position, dtype='d').copy()
            position[1] = float(ground) + GRID_DROP
        return position, heading

    def _grid_ground(self) -> float | None:
        """Where the grid's own surface is, or None where nothing is under it.

        Asked again every time the car is put back rather than remembered from
        when the session was built: a world streams, so what is under the start
        line on the third race is not necessarily what was under it on the
        first, and a height remembered from then is one the road may no longer
        be at. None where the world cannot say, and the car is then dropped
        from a height as it always was.

        About the road's own surface rather than the slot six metres over it,
        because what a settled world means is that there is ground where the
        car is going to land -- and past the car standing there, since the
        answer is where the *road* is and a ray stopped on a roof would stand
        the next race on top of the last one.
        """
        standing, _ = self.course.grid_position(self.grid, height=1.0,
                                                lane=self.lane)
        if not self.world.settled(tuple(float(v) for v in standing)):
            log.warning("the ground under the grid has not loaded; "
                        "the car may fall")
        found = self.world.ground_under(standing, skip=self._car_bodies())
        return None if found is None else float(found)

    def _car_bodies(self) -> tuple[Any, ...]:
        """The bodies the car occupies, for a ray that must not stop on it."""
        return () if self.car is None else (self.car.chassis,)

    def _replace(self) -> None:
        """Stand the car on the road nearest where it got to, stopped."""
        index, _ = self.course.nearest(self.car.position)
        position, heading = self.course.grid_position(index, height=1.5,
                                                      lane=self.lane)
        self._stand_the_car(position, heading)
        self.camera.reset()

    def _stand_the_car(self, position: Any, heading: float) -> None:
        """Put the car down there, with the world brought in around it first.

        The surfaces a car meets are held near it and dropped behind it
        (:meth:`glisteel.world.RaceWorld.stream`), so a place the car is not is
        a place with nothing under it: a grid the player left a kilometre back
        has no road, and a car put on it falls through the world and goes on
        falling. Streaming the world around the spot before the car arrives is
        what puts the ground there to land on.
        """
        where = tuple(float(v) for v in np.asarray(position, dtype='d')[:3])
        if not self.world.settled(where):
            log.warning('the ground at %.0f, %.0f has not loaded; '
                        'the car may fall', where[0], where[2])
        self.car.place(position, heading)
        # The line the aid was holding was a line on the road the car was on
        # before it was picked up, which is not where it is now.
        self.assist.release()

    def _carry_on(self) -> None:
        """Let the race go on: the lap is abandoned, the race is not."""
        self._ended_at = None
        self.timing.restart()
        self.watch.restart()
        self.crashes.restart()
        self.run.resume()

    def _controls(self, dt: float) -> tuple[float, float, float]:
        """Whoever is driving, or nothing at all where nobody is.

        What the driver asks for goes through :class:`~glisteel.assist.Straighten`
        on its way to the wheel, which puts in the small correction a driver's
        hands make continuously and a keyboard cannot say. A driver already
        steering -- the autopilot, or a player with a key down -- is left alone.
        """
        if self.driver is None:
            return 0.0, 0.0, 0.0
        throttle, brake, steer = self.driver.controls(self, dt)
        return float(throttle), float(brake), self.assist.steer(self, steer)

    def _watch_for_a_bump(self) -> None:
        """Note the car meeting the world: a parapet, a portal, a tree.

        :meth:`_watch_for_a_crash` asks about the traffic, because what ends a
        run is other cars. This asks about everything else, and writes it down
        and sounds it without ending the run: a car that clipped a parapet and
        drove on has driven on, and the journal says why it lost the speed.

        The wheels are on the road on every step and the body is not, so a
        blow to the body is something beside the road rather than the road.
        """
        if self.run.over:
            return
        traffic = self.world.traffic
        struck = self.car.struck(above=BUMPED)
        if struck is None:
            return
        body, closing = struck
        if traffic is not None and body in traffic.bodies:
            return                               # _watch_for_a_crash's question
        self._note_a_bump(closing)

    def _note_a_bump(self, closing: float) -> None:
        """Write down and sound one blow against the world, at most one a moment.

        Heard at the same rate it is written down, since a car held against a
        wall is closing on it on every step and one bang is what it made.
        """
        if float(closing) < BUMPED or not self._bumped.take():
            return
        self.sound.hit(closing)
        index, off = self.course.nearest(self.car.position)
        self.telemetry.mark(
            'hit-the-world', closing=round(float(closing), 1),
            station=round(float(self.course.stations[index]), 1),
            across=round(self.across(), 2), off=round(float(off), 2),
            speed=round(self.car.speed_kph(), 1))

    def _sample_the_drive(self, dt: float,
                          wanted: tuple[float, float, float]) -> None:
        """Write down what the car is doing, every :data:`SAMPLE_SECONDS`.

        Where it is across the road against the lane it chose and the line it
        is on the way to, and what it is asking of the road: the decision, the
        manoeuvre and the result, which are three different numbers and only
        together say whether a car two metres wide of its lane meant to be
        there.

        Inside the fixed step, so the sample is on the drive's own clock and a
        slow frame does not thin it out.
        """
        self._sampled += float(dt)
        if self._sampled < SAMPLE_SECONDS:
            return
        self._sampled = 0.0
        index, off = self.course.nearest(self.car.position)
        driver = self.driver
        ahead = self.traffic_ahead()
        throttle, brake, steer = wanted
        self.telemetry.mark(
            'driving',
            station=round(float(self.course.stations[index]), 1),
            across=round(self.across(), 2), off=round(float(off), 2),
            lane=_rounded(getattr(driver, 'lane', None)),
            line=_rounded(getattr(driver, 'line', None)),
            speed=round(self.car.speed_kph(), 1),
            steer=round(float(steer), 3), throttle=round(float(throttle), 2),
            brake=round(float(brake), 2),
            # What it is keeping station on. A car stopped on an open road is
            # either waiting for something or stuck, and without this the
            # record cannot tell the two apart.
            gap=_rounded(ahead[0] if ahead else None, 1),
            theirs=_rounded((ahead[1] * 3.6) if ahead else None, 1),
            bank=_rounded(self.course.bank_at(index), 3)
            if hasattr(self.course, 'bank_at') else None,
            width=round(float(self.course.width_at(index)), 2),
            off_road=bool(self.watch.off))

    def _read_the_ground(self, dt: float) -> None:
        """What the wheels are on, and whether the run is over.

        Inside the fixed step rather than once a frame: the surface decides the
        forces, and a surface sampled at the frame rate would change under the
        car in jumps on a slow frame.
        """
        was = self.watch.off
        reason = self.watch.update(self.car.position, dt)
        self.car.vehicle.surface = self.watch.surface()
        if bool(self.watch.off) != bool(was):
            # Both edges, because what a reader wants is the *stretch*: it left
            # the road here and came back there, or did not. A run that ends
            # mired says only where it stopped, and where it stopped is rarely
            # where it went wrong.
            index, off = self.course.nearest(self.car.position)
            self.telemetry.mark(
                'left-the-road' if self.watch.off else 'back-on-the-road',
                station=round(float(self.course.stations[index]), 1),
                across=round(self.across(), 2), off=round(float(off), 2),
                speed=round(self.car.speed_kph(), 1),
                surface=str(self.watch.surface()))
        if reason is not None:
            log.info("run over: %s", reason)

    def _watch_for_a_crash(self) -> None:
        """End the run if the car met another one hard enough.

        The car's own collider against theirs, asked of the physics rather than
        worked out from how near the two are and how fast: they touched or they
        did not, and how hard is the speed they were closing at along the
        contact when they met
        (:meth:`~glisteel.car.Car.struck`).

        That moment is the only one the number survives -- resolving a contact
        is exactly cancelling the velocity that measures it, so a square-on
        impact read even one step later measures as nothing while a glancing
        one measures almost undiminished. It is also why this runs inside the
        fixed step: contacts belong to the step that made them.

        Two cars passing in their own lanes never touch, so nothing here has to
        decide how far apart is far enough. A scrape along a wing is a contact
        too, and one the car survives, because the speed *across* the contact
        is not the speed into it.

        Asked about the traffic and nothing else, because what ends a run here
        is other cars: the road is under the wheels on every step, and a car
        that clipped a parapet and a rival in the same one would otherwise be
        told about the parapet and drive on.
        """
        traffic = self.world.traffic
        if traffic is None or self.run.over:
            return
        struck = self.car.struck(among=traffic.bodies)
        if struck is None:
            return
        body, closing = struck
        # Every contact is audible, not only the ones that end a run: a scrape
        # along a wing is something the car did and something the player should
        # hear. How gentle is too gentle to be a bang is the soundtrack's own
        # question, and it answers it with silence.
        self.sound.hit(closing)
        other = traffic.car_of(body)
        if self.crashes.update(closing) is not None:
            self._mark_the_car('crash', other, closing)
        else:
            self._note_a_touch(other, closing)

    def _note_a_touch(self, other: Any, closing: float) -> None:
        """Write down one car met and driven away from, at most one a moment.

        A contact under :class:`~glisteel.race.Collisions`' rule for ending a
        run is written as ``hit-a-car``, so a recorded lap says the car met
        somebody whether or not the run ended there. Two cars stay in contact
        for as long as they are touching, so this is held off as a blow
        against the world is (:meth:`_note_a_bump`) rather than written on
        every step of the scrape.
        """
        if self._touched.take():
            self._mark_the_car('hit-a-car', other, closing)

    def _mark_the_car(self, name: str, other: Any, closing: float) -> None:
        """Write down what the car met, on the step it met it.

        A run that ends in a crash is read backwards from here, and the
        question is always the same one: what was it and where did it come
        from. So the record carries the other car's side of the road and
        whether it was coming the other way, alongside the car's own -- two
        cars nose to nose in the same lane and one clipped coming back in are
        the same closing speed and different bugs. A contact driven away from
        is written down under its own name and says all of the same things,
        because the question a reader brings to it is the same.
        """
        between = np.asarray(other.position(), dtype='d').reshape(-1)[:3] \
            - np.asarray(self.car.position, dtype='d').reshape(-1)[:3]
        facing = float(np.dot(np.asarray(self.car.forward(),
                                         dtype='d').reshape(-1)[:3],
                              np.asarray(other.forward(),
                                         dtype='d').reshape(-1)[:3]))
        self.telemetry.mark(
            name, closing=round(float(closing), 1),
            gap=round(float(np.linalg.norm(between)), 1),
            across=round(self.across(), 2),
            theirs=round(float(other.side()), 2),
            oncoming=facing < 0.0,
            speed=round(self.car.speed_kph(), 1),
            their_speed=round(float(other.speed) * 3.6, 1),
            passing=bool(getattr(self.driver, 'overtaking', False)))

    def _recover_if_stuck(self, elapsed: float) -> None:
        """Put the car back on the road if it has got itself stuck.

        Wedged against a bank, upside down, through the floor of the world, or
        stopped against something and unable to start again: all of them end
        with a car that is not going anywhere, and after :data:`STUCK_SECONDS`
        of that it is put back on the road.

        Asking to go and not going is the general case: the throttle down, the
        brake up and the car under :data:`STUCK_SPEED`, on the carriageway and
        the right way up. It is the throttle that decides, so a driver on the
        brake, or asking for nothing, is left where they are for as long as
        they like, and so is one queued behind another car
        (:meth:`_asking_to_go`).
        """
        stuck = (not self.run.over and self.car.speed() < STUCK_SPEED
                 and (self._off_course() or self.car.upside_down()
                      or self._asking_to_go()))
        self._stuck_for = self._stuck_for + elapsed if stuck else 0.0
        if self._stuck_for > STUCK_SECONDS:
            self._stuck_for = 0.0
            self.return_to_track()

    def _asking_to_go(self) -> bool:
        """Whether whoever is driving wants to be moving and nothing but the
        world is stopping them.

        The throttle down and the brake up, which for a car that is not moving
        is a car that cannot rather than one that will not -- unless another
        car is within :data:`QUEUED` in front of it, which is a queue that
        moves on.
        """
        vehicle = self.car.vehicle
        if not (abs(float(vehicle.throttle)) > STUCK_THROTTLE
                and float(vehicle.brake) <= STUCK_THROTTLE):
            return False
        return self.world.traffic is None or self.car_ahead(QUEUED) is None

    def _off_course(self) -> bool:
        return bool(off_course(self.course, self.car.position))

    def _stream(self, pose: CameraPose) -> None:
        """Bring the world in around wherever the camera is going to be."""
        width, height = self.viewport
        self.world.stream(
            tuple(float(v) for v in pose.position), float(height or 1),
            view_projection=self.world.view_projection(
                pose.position, pose.target, (width or 1) / (height or 1)))

    def _settle(self) -> None:
        """Drop the car onto the grid before the player gets it.

        On the brake all the way down, because what is being handed over is a
        car standing on the grid: one that lands on a slope with the brake off
        is already rolling by the time anybody sees it, and a car rolling when
        the player takes it is a car they did not put in motion.

        It runs until the car has *stopped*, rather than for a fixed time.
        :data:`SETTLE_SECONDS` is the longest it will wait -- for a car that
        landed badly, or has nothing under it -- but a car dropped onto flat
        road is standing within a fraction of that, and the rest was a machine
        simulating a car that was already still. That is spent once when a
        session is built and again on every restart, where it is a hitch the
        player sees.

        The service's frame is run here one step at a time, in the call that
        builds or restarts the session, because the car is handed over standing
        rather than dropped in front of the player over the next frames.
        """
        self._before, self._after = self._hold_the_car_on_its_brake, self._nothing_after
        try:
            for _ in range(int(SETTLE_SECONDS / PHYSICS_STEP)):
                self.physics.frame(PHYSICS_STEP)
                self._raise_what_a_step_raised()
                if self._standing_still():
                    break
        finally:
            self._before, self._after = self._drive_the_step, self._rule_on_the_step
        self.car.control()
        self.car.follow(PHYSICS_STEP)
        self.camera.reset()

    def _standing_still(self) -> bool:
        """Whether the car has stopped moving, in any direction.

        Both parts matter: a car that has come to rest horizontally may still be
        dropping onto its springs, and one whose suspension has taken up may
        still be rolling down a slope.
        """
        return bool(self.car.speed() < SETTLED_SPEED
                    and abs(float(self.car.velocity()[1])) < SETTLED_SPEED)
