"""The car: a body to render, a body to simulate, and the tuning between them.

The physics is a vehicle of the race's physics service
(:class:`~glisteel.vehicle.CarVehicle`): a rigid chassis on four sprung wheels,
cast against the world and driven by the engine every tick. What is here is
everything that makes it *this* car: the shape it is drawn as, the numbers that
give it its handling, and the scenegraph nodes that follow the simulation each
frame.

The chassis is a dynamic body of the service, with a
:class:`~OpenGLContext.physics.body.Body` handle (:attr:`Car.chassis`), and the
vehicle is the engine's :class:`~OpenGLContext.physics.vehicles.Vehicle` on it.

The car is drawn from the model :mod:`glisteel.models` names -- bodywork,
interior and canopy as three named subtrees, and its wheels from their own
files, so that four of them turn and roll. A model that will not load leaves
the primitive car in :func:`car_body_mesh` and :func:`wheel_mesh` drawn in its
place: art is not rules, and a game that would not start without its ``.glb``
files has made a picture into a dependency.
"""
from __future__ import annotations

import logging
import math
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from OpenGLContext.physics.body import Body
from OpenGLContext.physics.proxy import Proxy
from OpenGLContext.physics.service import Physics
from OpenGLContext.scenegraph.appearance import Appearance
from OpenGLContext.scenegraph.pbrmesh import PBRMesh
from OpenGLContext.scenegraph.physicalmaterial import PhysicalMaterial
from OpenGLContext.scenegraph.shape import Shape
from OpenGLContext.scenegraph.switch import Switch
from OpenGLContext.scenegraph.transform import Transform

from glisteel import models
from glisteel.interfaces import Mounts
from glisteel.vehicle import CarTuning, CarVehicle, car_wheels

log = logging.getLogger(__name__)

__all__ = ['Car', 'CarSpec', 'car_body_mesh', 'car_nodes',
           'wheel_mesh']

#: The car's own dimensions, in metres: a low sports car seating two in single file.
BODY_LENGTH = 4.2
BODY_WIDTH = 1.85
BODY_HEIGHT = 0.62
CABIN_HEIGHT = 0.19

#: The primitive car's glass and tyres, as linear base colours.
_GLASS_COLOUR = (0.10, 0.13, 0.16)
_RUBBER_COLOUR = (0.045, 0.045, 0.05)


@dataclass
class CarSpec:
    """What kind of car this is.

    ``mass`` and the wheels decide how it behaves; ``paint`` decides how it
    looks -- though the bodywork itself is a **generated** asset: the shells
    this loads (``models.HERO`` and the traffic's) are written by
    ``tools/cars.py``, a Blender script, and are build output. Anything about
    the shape of a car belongs there; what belongs here is how it behaves and
    where the art is hung relative to the body (:attr:`mass_drop`).

    The tuning defaults are an electric supercar: enough power to spin
    the wheels out of a slow corner and to make a pass a manoeuvre rather than
    a wait, enough brake to stop it, and a steering lock that eases off as the
    speed rises.
    """

    mass: float = 1180.0
    wheelbase: float = 2.55
    track: float = 1.70
    wheel_radius: float = 0.33
    ride_height: float = 0.14
    #: How far below the middle of the shell the car's mass sits, in metres.
    #:
    #: A body tips when the sideways pull passes ``(track / 2) / h``, and ``h``
    #: is this. With the mass at the middle of the bodywork the car tipped at
    #: 1.1 g and went over from a steering input on flat ground; the mass of
    #: this one is where an electric car's is, in the floor between the axles,
    #: which lifts that to 1.5 g and leaves the car sliding instead.
    #:
    #: The simulation has no separate centre of mass -- a body's origin is its
    #: mass, its collider and what the art hangs off -- so this is spent by
    #: hanging the wheels and the bodywork that much higher on the body: see
    #: :meth:`wheels` and :meth:`_build_nodes`. That is also what bounds it.
    #: The wheels have to stay *below* the mass they carry, and they are
    #: mounted ``ride_height`` under the middle of the shell, so anything past
    #: about 0.17 lifts them over it and the car pivots on its springs on
    #: landing rather than settling. Going lower than that wants the chassis's
    #: centre of mass set apart from its collider, which the service's bodies
    #: do not take.
    mass_drop: float = 0.15
    paint: tuple[float, float, float] = (0.62, 0.09, 0.07)
    tuning: CarTuning = field(default_factory=lambda: CarTuning(
        engine_force=20000.0, brake_force=16000.0, maximum_steer=0.52,
        steer_speed=3.2, rolling_resistance=0.02, downforce=6.0,
        # Full lock is half a radian, which is a car park; at speed the same
        # input has to be a gentler turn or every touch of a key is a spin. The
        # lock falls with the square of the speed against this
        # (:meth:`~OpenGLContext.physics.vehicles.CarTuning.steer_lock`), and this
        # number is chosen so that full lock at the top end asks for about two
        # g -- hard cornering, and inside what the tyres and the wings have.
        steer_falloff_speed=10.0,
        # An electric drivetrain: all of it from a standstill, and constant
        # power from here on, so the pull falls away as the speed rises instead
        # of shoving just as hard at a hundred and sixty. Where that begins is
        # what sets the power for a given thrust, and the thrust is what the
        # rear tyres will take off the line -- asking for more only spins them,
        # and a car that cannot launch is slower everywhere. So the top end is
        # bought here rather than there: four hundred and twenty kilowatts in
        # something that weighs this little, which is a hundred to a hundred
        # and sixty in two seconds. What a pass is made of is the thrust left
        # at the speed the pass happens at, and this leaves half a g at a
        # hundred and forty.
        base_speed=21.0,
        # The air, and what actually decides how fast this car will go: a
        # little under two hundred and eighty, well clear of the two hundred
        # the circuits are laid out for, so the driver runs out of road and
        # nerve before the car runs out of top end.
        drag=0.9))

    #: The tyres' sideways grip against their slip angle in degrees, as a
    #: share of the wheels' ``grip``: three quarters at every angle. The limit
    #: of a corner has to be the tyres and not the car tipping. The car tips at
    #: 1.52 g (``(track / 2) / h``, h the settled 0.56 m), and three quarters
    #: of 1.9 is 1.43 g; downforce raises both alike. Full lock from 20 to 27.5
    #: m/s asks for about 1.4 g of the car's weight, so tyres holding more than
    #: the tip leave the car on two wheels, and braking or the handbrake with
    #: the lock rolls it. Jolt's tyres limit braking and sideways grip apart,
    #: with no share of one budget between them. At three quarters braking and
    #: lock together lean the car at most 1.4 degrees from 10 to 60 m/s, and
    #: full lock at 27 m/s pulls 1.80 g. At 0.8 the car rolls; at 0.7 the
    #: autopilot, put 6 m off the line, swings across it without settling.
    lateral_friction: tuple[tuple[float, float], ...] = ((0.0, 0.75), (90.0, 0.75))

    def build(self, physics: Physics, position: Any = (0.0, 2.0, 0.0), heading: float = 0.0) -> Car:
        """This kind of car, standing in ``physics``."""
        return Car(physics, self, position=position, heading=heading)

    def collider(self) -> tuple[float, float, float]:
        """The box the chassis collides as: the lower body, not the whole car.

        A collider is centred on the body it belongs to, so a box tall enough to take in the canopy would reach as far
        below the floor as the canopy stands above it and catch on the road the wheels are holding the car off.
        """
        return (BODY_WIDTH, BODY_HEIGHT, BODY_LENGTH)

    def changes(self, gravity: float) -> dict[str, Any]:  # noqa: ARG002 another kind of car states its springs by its weight
        """What the vehicle is given beyond its tuning and wheels."""
        return {'lateral_friction': self.lateral_friction}

    def mounts(self) -> Mounts | None:
        """Where this car's cameras are, or None for the game's own car's (:mod:`glisteel.camera`)."""
        return None

    def wheels(self) -> list[Any]:
        """The four wheels, rear-driven, front-steered."""
        return car_wheels(wheelbase=self.wheelbase, track=self.track,
                          height=(-BODY_HEIGHT / 2.0 + self.ride_height
                                  + self.mass_drop),
                          drive='rear', radius=self.wheel_radius,
                          suspension_travel=0.22, suspension_stiffness=26.0,
                          suspension_damping=0.55, grip=1.9)


class Car:
    """A car in a world: its physics, its scenegraph, and its controls.

    Add it to a :class:`~glisteel.world.RaceWorld`'s physics service, mount
    :attr:`node` in the scene, drive it with :meth:`control` from a
    ``'before-step'`` handler, and call :meth:`follow` once per frame.
    Simulation and presentation are separate on purpose: physics runs at a fixed
    step and drawing runs at whatever the display manages.
    """

    def __init__(self, physics: Physics, spec: CarSpec | None = None,
                 position: Any = (0.0, 2.0, 0.0), heading: float = 0.0) -> None:
        self.spec = spec or CarSpec()
        #: The physics service this car is simulated in -- not the
        #: :class:`~glisteel.world.RaceWorld` it is driven in, which the car
        #: does not know about.
        self.physics = physics
        #: The chassis, as a body of the service.
        self.chassis = physics.add_dynamic(
            None, Proxy.box(self.spec.collider()),
            mass=self.spec.mass, linear_damping=0.0, angular_damping=0.4,
            translation=tuple(float(v) for v in position))
        gravity = float(np.linalg.norm(physics.gravity)) or 9.81
        self.vehicle = CarVehicle(physics, self.chassis, self.spec.wheels(), self.spec.tuning,
                                  gravity=gravity, **self.spec.changes(gravity))
        self.vehicle.place(position, heading)
        #: Where its cameras are, or None for the game's own car's.
        self.mounts = self.spec.mounts()
        #: What poses the steering wheel, or None where the model carries no
        #: ``steer`` clip -- the primitive car, or a model exported without it.
        self._steering: Any = None
        #: The rim the clip turns, for anything that wants to look at it.
        self.rim: Any = None
        self.node, self._shell, self._wheel_nodes = self._build_nodes()
        self._wheel_spin = [0.0] * len(self.vehicle.wheels)

    # -- driving ---------------------------------------------------------------

    def control(self, throttle: float = 0.0, brake: float = 0.0,
                steer: float = 0.0) -> None:
        """The driver's inputs, held until the next call; given in a before-step handler they drive that step."""
        self.vehicle.control(throttle=throttle, brake=brake, steer=steer)

    def place(self, position: Any, heading: float = 0.0) -> None:
        self.vehicle.place(position, heading)

    @property
    def position(self) -> np.ndarray:
        return self.vehicle.position()

    def speed(self) -> float:
        return self.vehicle.speed()

    def speed_kph(self) -> float:
        return self.vehicle.speed() * 3.6

    def forward_speed(self) -> float:
        """How fast it is going along its own nose, in metres per second.

        Signed, so a car reversing reads negative -- which is the question
        anything deciding between a brake and a reverse is actually asking.
        """
        return float(self.vehicle.forward_speed())

    def velocity(self) -> np.ndarray:
        """How fast it is going and which way, in metres per second.

        What deciding a crash needs: the severity of one is the relative
        velocity along the line between the two, and a scalar speed cannot say
        whether the other car is coming or going.
        """
        return self.vehicle.velocity()

    def struck(self, among: Iterable[Body] | None = None,
               above: float = 0.0) -> tuple[Body | None, float] | None:
        """What struck the chassis in the last step, and how fast the two closed.

        ``among`` is the bodies to ask about, or None for any; the answer is
        the body struck and the closing speed in metres a second, or None for
        nothing closing faster than ``above``
        (:meth:`~glisteel.vehicle.CarVehicle.struck`). The body is
        None for something in the world with no handle of the service.
        """
        return self.vehicle.struck(among, above=above)

    def remove(self) -> None:
        """Take the vehicle and its chassis out of the physics service."""
        self.vehicle.remove()

    def forward(self) -> np.ndarray:
        return self.vehicle.forward()

    def to_world(self, offset: Any) -> np.ndarray:
        """Where a point of the car, x to the right, y up and z back of the chassis's origin, is in the world."""
        return np.asarray(self.position + np.asarray(offset, dtype='d') @ self.chassis.matrix[:3, :3], dtype='d')

    def upside_down(self) -> bool:
        """Whether the car has ended up on its roof."""
        return bool(self.vehicle.up()[1] < 0.1)

    # -- presentation ----------------------------------------------------------

    def follow(self, dt: float) -> None:
        """Move the scenegraph onto the simulation, and turn the wheels."""
        self.node.translation = tuple(float(v) for v in self.position)
        self.node.rotation = tuple(float(v) for v in self.vehicle.chassis.rotation)
        self._pose(dt)

    def _pose(self, dt: float) -> None:
        """Turn what moves on the car: the wheels on their springs and the steering wheel."""
        for index, (wheel, node) in enumerate(
                zip(self.vehicle.wheels, self._wheel_nodes, strict=True)):
            local = np.asarray(wheel.spec.position, dtype='d')
            drop = wheel.spec.suspension_travel - wheel.compression
            node.translation = (float(local[0]), float(local[1] - drop),
                                float(local[2]))
            # Roll the wheel at the speed the car is going, and steer the ones
            # that steer. A wheel that does not turn makes a car look towed.
            # Kept inside one turn. The angle only ever grows otherwise, and a
            # long race is tens of thousands of revolutions -- far enough out
            # that the float it is drawn with can no longer tell one degree of
            # wheel from the next.
            self._wheel_spin[index] = math.remainder(
                self._wheel_spin[index] - self.vehicle.forward_speed() * dt
                / max(wheel.spec.radius, 1e-3), 2.0 * math.pi)
            node.rotation = (0.0, 1.0, 0.0, wheel.steer_angle)
            node.children[0].rotation = (1.0, 0.0, 0.0, self._wheel_spin[index])
        self._turn_the_rim()

    def _turn_the_rim(self) -> None:
        """Pose the steering wheel at the fraction of lock the front wheels are at.

        The rim's travel is a clip in the model rather than an angle here, so
        how far it turns is the artist's decision: this only says how far
        through that travel the car is. The fraction comes from the wheels
        rather than from the driver's input because the steering lock eases off
        with speed -- a rim driven from the key would show full lock at a
        hundred and eighty while the front wheels were barely turned.
        """
        if self._steering is None:
            return
        lock = max(float(self.spec.tuning.maximum_steer), 1e-6)
        steered = [wheel.steer_angle for wheel in self.vehicle.wheels
                   if wheel.spec.steering]
        if not steered:                          # pragma: no cover - four fixed wheels
            return
        fraction = max(-1.0, min(1.0, float(np.mean(steered)) / lock))
        # The clip runs from full left at its first key to full right at its
        # last, and a positive steer angle is a turn to the left.
        self._steering.evaluate((0.5 - 0.5 * fraction) * self._steering.duration)

    @property
    def hidden(self) -> bool:
        """Whether the car is being looked out of rather than at.

        From the driver's seat the car is drawn as **the steering wheel and
        nothing else**: what a driver needs in front of them is the road and
        the wheel turning in it, and bodywork seen from a point inside it is
        bodywork in the way of that. From anywhere outside, the whole car is
        drawn.

        The node stays in the scene either way and keeps following the physics,
        so nothing is added or removed as the player changes view.
        """
        return bool(self._shell.whichChoice < 0)

    @hidden.setter
    def hidden(self, value: bool) -> None:
        self._shell.whichChoice = -1 if value else 0
        self._cabin.whichChoice = 1 if value else 0

    def _build_nodes(self) -> tuple[Transform, Switch, list[Transform]]:
        """The scenegraph the car is drawn as: shells, wheels, and the rim.

        Two switches, because a car has two audiences. The **shell** carries
        everything that is only worth drawing from outside -- the bodywork and
        the wheels -- and the **cabin** chooses between the whole inside of the
        car and the steering wheel on its own, which is what the view from the
        driver's seat is.
        """
        wheels = [Transform(children=[Transform(children=self._wheel_art(spec))])
                  for spec in self.vehicle.wheels]
        exterior, inside, steering = self._shell_art()
        # The wheels are switched with the bodywork rather than with the
        # interior: they belong to the outside of the car, and four wheels
        # without the arches around them are discs rolling along in mid-air.
        # They keep following the suspension either way; a switch that is off
        # simply does not draw them.
        # The bodywork rides :attr:`CarSpec.mass_drop` above the body's origin,
        # which is where the mass is; the wheels do not, because the springs
        # they hang from were raised by the same amount and they are already
        # where the road put them.
        lifted = (0.0, self.spec.mass_drop, 0.0)
        shell = Switch(choice=[Transform(children=[
            Transform(translation=lifted, children=exterior), *wheels])],
                       whichChoice=0)
        # The steering column is part of the interior as well as being the
        # cockpit's whole subject, and a node in two places in a scenegraph is
        # drawn wherever it is reached -- so the same one serves both choices.
        cabin = Switch(choice=[Transform(translation=lifted, children=inside),
                               Transform(translation=lifted, children=steering)],
                       whichChoice=0)
        self._cabin = cabin
        return Transform(children=[shell, cabin]), shell, wheels

    def _shell_art(self) -> tuple[list[Any], list[Any], list[Any]]:
        """What is drawn outside the car, inside it, and from the seat.

        Three answers because there are three views of one car. Outside is the
        bodywork; inside is the whole cabin, seen through the glass from
        anywhere else; and from the seat it is the steering column alone, which
        is the one part of a car a driver wants between them and the road.
        """
        scene = models.ART.load(models.HERO)
        if scene is not None:
            outside = [scene.getDEF(models.BODY)]
            inside = [scene.getDEF(models.INTERIOR), scene.getDEF(models.GLASS)]
            if all(node is not None for node in outside + inside):
                bonnet = scene.getDEF(models.BONNET)
                if bonnet is not None:
                    inside.append(bonnet)
                self._steering = scene.player_named(models.STEER_CLIP, loop=False)
                self.rim = scene.getDEF(models.RIM)
                column = scene.getDEF(models.COLUMN)
                return outside, inside, [column] if column is not None else []
            log.warning('%s is missing one of its named shells', models.HERO)
        paint = _finish(self.spec.paint, metallic=0.55, roughness=0.32)
        glass = _finish(_GLASS_COLOUR, metallic=0.1, roughness=0.08)
        # Drawn from primitives there is no wheel to leave in the frame, so the
        # driver's seat is the road and nothing else.
        return ([_painted(car_body_mesh(), paint)],
                [_painted(cabin_mesh(), glass)], [])

    def _wheel_art(self, spec: Any) -> list[Any]:
        """One wheel's geometry: the shipped model, or a cylinder.

        Both sides of an axle are the one model, mounted twice: a wheel is the
        same wheel wherever it is bolted on.
        """
        front = float(spec.spec.position[2]) < 0.0
        scene = models.ART.shared(models.HERO_WHEEL_FRONT if front
                                  else models.HERO_WHEEL_REAR)
        if scene is not None:
            return [scene.group]
        rubber = _finish(_RUBBER_COLOUR, metallic=0.0, roughness=0.85)
        return [_painted(wheel_mesh(spec.spec.radius, 0.24), rubber)]


def car_nodes(paint: tuple[float, float, float] = (0.62, 0.09, 0.07),
              wheel_radius: float = 0.33) -> Transform:
    """A car to look at: body, cabin and four wheels, and nothing to drive it.

    What a car standing in the world is made of, without the physics that makes
    one the player's. Traffic is drawn with this: its wheels do not turn and its
    suspension does not move, which nobody driving past at speed reads, and it
    costs a transform apiece instead of a vehicle.
    """
    body = _finish(paint, metallic=0.55, roughness=0.32)
    glass = _finish(_GLASS_COLOUR, metallic=0.1, roughness=0.08)
    rubber = _finish(_RUBBER_COLOUR, metallic=0.0, roughness=0.85)
    tyre = wheel_mesh(wheel_radius, 0.24)
    half_track, half_base = 1.58 / 2.0, 2.55 / 2.0
    wheels = [
        Transform(children=[_painted(tyre, rubber)],
                  translation=(side * half_track,
                               -BODY_HEIGHT / 2.0 + wheel_radius,
                               end * half_base))
        for side in (-1.0, 1.0) for end in (-1.0, 1.0)]
    return Transform(children=[_painted(car_body_mesh(), body),
                               _painted(cabin_mesh(), glass), *wheels])


def _finish(colour: tuple[float, float, float], metallic: float,
            roughness: float) -> Appearance:
    """An appearance for the primitive car: one metal/roughness material."""
    return Appearance(material=PhysicalMaterial(
        baseColor=colour, metallic=metallic, roughness=roughness))


def _painted(mesh: PBRMesh, appearance: Appearance) -> Shape:
    """A mesh in a Shape drawn with ``appearance``.

    The meshes carry geometry alone; the material they are drawn with is the
    Shape's ``Appearance``, and shapes painted alike share one.
    """
    return Shape(geometry=mesh, appearance=appearance)


def car_body_mesh() -> PBRMesh:
    """The car's lower body: a box drawn in at the nose and tail."""
    half_w, half_h = BODY_WIDTH / 2.0, BODY_HEIGHT / 2.0
    nose, tail = -BODY_LENGTH / 2.0, BODY_LENGTH / 2.0
    taper = 0.72
    return _box_mesh(
        bottom=[(-half_w * taper, -half_h, nose), (half_w * taper, -half_h, nose),
                (half_w, -half_h, tail * 0.2), (half_w * 0.86, -half_h, tail),
                (-half_w * 0.86, -half_h, tail), (-half_w, -half_h, tail * 0.2)],
        height=BODY_HEIGHT)


def cabin_mesh() -> PBRMesh:
    """The greenhouse: a shorter, narrower box sitting on the body."""
    half_w = BODY_WIDTH / 2.0 * 0.78
    base = BODY_HEIGHT / 2.0
    front, back = -0.35, BODY_LENGTH / 2.0 * 0.62
    return _box_mesh(
        bottom=[(-half_w * 0.8, base, front), (half_w * 0.8, base, front),
                (half_w, base, back * 0.5), (half_w * 0.9, base, back),
                (-half_w * 0.9, base, back), (-half_w, base, back * 0.5)],
        height=CABIN_HEIGHT)


def wheel_mesh(radius: float = 0.33, width: float = 0.24,
               sides: int = 16) -> PBRMesh:
    """A wheel: a cylinder lying on its side, its axis across the car."""
    angle = np.linspace(0.0, 2.0 * math.pi, sides, endpoint=False)
    circle = np.stack([np.zeros(sides), np.sin(angle) * radius,
                       np.cos(angle) * radius], axis=-1)
    left = circle - np.array([width / 2.0, 0.0, 0.0])
    right = circle + np.array([width / 2.0, 0.0, 0.0])
    points = np.vstack([left, right])
    # Wound so every triangle faces out of the tyre. The render pass takes
    # counter-clockwise as the front face and culls the rest, and :func:`_mesh`
    # takes the shading normals off the same winding, so a wheel wound the other
    # way is neither drawn nor lit.
    faces: list[tuple[int, int, int]] = []
    for i in range(sides):
        j = (i + 1) % sides
        faces += [(i, sides + i, j), (j, sides + i, sides + j)]
    for i in range(1, sides - 1):                # the two discs
        faces.append((0, i, i + 1))                          # the left face
        faces.append((sides, sides + i + 1, sides + i))       # the right face
    return _mesh(points, faces)


def _box_mesh(bottom: list[tuple[float, float, float]],
              height: float) -> PBRMesh:
    """A prism: a closed outline extruded upward by ``height``.

    The outline runs **counter-clockwise seen from above** -- which is the
    order the car's own sections are written in -- and every triangle here is
    wound so that it faces out of the solid. That matters twice over: the
    render pass draws counter-clockwise front faces and culls the rest, and
    :func:`_mesh` takes the shading normals off the same winding, so a face
    wound inward is neither drawn nor lit.
    """
    floor = np.asarray(bottom, dtype='d')
    roof = floor + np.array([0.0, height, 0.0])
    points = np.vstack([floor, roof])
    count = len(floor)
    faces: list[tuple[int, int, int]] = []
    for i in range(count):
        j = (i + 1) % count
        faces += [(i, count + i, j), (j, count + i, count + j)]
    for i in range(1, count - 1):
        faces.append((0, i, i + 1))                          # the floor
        faces.append((count, count + i + 1, count + i))      # the roof
    return _mesh(points, faces)


def _mesh(points: np.ndarray, faces: list[tuple[int, int, int]]) -> PBRMesh:
    """A flat-shaded mesh: every triangle gets its own vertices and normal.

    A car body has creases, and sharing vertices between the panels either side
    of one rounds it off into a bar of soap.
    """
    indices = np.asarray(faces, dtype=np.int64)
    corners = points[indices.ravel()].astype('f')
    a, b, c = corners[0::3], corners[1::3], corners[2::3]
    face_normals = np.cross(b - a, c - a)
    lengths = np.linalg.norm(face_normals, axis=1, keepdims=True)
    lengths[lengths == 0] = 1.0
    normals = np.repeat(face_normals / lengths, 3, axis=0).astype('f')
    return PBRMesh(positions=corners, normals=normals,
                   indices=np.arange(len(corners), dtype=np.uint32))
