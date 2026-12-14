"""Where the player watches from.

A racing camera is not a rigid mount. Bolted to the car it turns as fast as the
car does, and a spin becomes unwatchable; pinned to the world it tells the
driver nothing about which way they are pointing. So the camera *chases*: it
wants to be a set distance behind and above the car, and it gets there over
time rather than at once, which turns a flick of oversteer into a slide the
player can read and catch.

Three views, because they answer different questions. The **cockpit** view is
where the driver is, and is what the game is for: a route is a thing you drive
*through*, and a forest read from seven metres up and behind reads as scenery
rather than as trees you are passing between. The **chase** view shows what the
car is doing, which is what a player catching a slide needs. The **bonnet** view
shows exactly where the front wheels are. :class:`ChaseCamera` is all three,
with :attr:`mode`.

The cockpit's eye is a point inside the bodywork, so :attr:`ChaseCamera.inside`
says so and the game hides the player's own car for that view -- see
:attr:`glisteel.car.Car.hidden`.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from OpenGLContext import quaternion

from glisteel.car import BODY_HEIGHT, BODY_LENGTH
from glisteel.geometry import yaw_of
from glisteel.interfaces import CarLike, Mounts

__all__ = ['CameraPose', 'ChaseCamera']

UP = np.array([0.0, 1.0, 0.0])

#: The chase camera's resting place, and how far ahead of the car it looks.
#:
#: A metre back of the rear bumper and a metre over it, derived from the
#: bodywork rather than written down, so a car of another size puts the camera
#: in the same place relative to itself. Measured from the middle of the
#: bodywork, which is what :meth:`ChaseCamera._wanted` works in.
#:
#: Close, and low. Seven and a half metres back and two and a half up is a
#: helicopter shot, and on a road with trees meeting over it -- which is most
#: of this world -- it puts the camera inside the canopy for most of a lap,
#: looking at the car through branches. The view a player wants is over the
#: boot.
CHASE_BACK = BODY_LENGTH / 2.0 + 1.0
CHASE_UP = BODY_HEIGHT / 2.0 + 1.0
CHASE_AHEAD = 9.0

#: Where a driver's eyes are, measured from the **middle of the bodywork**: a
#: little back of it and above it. Not from the car's origin, which is where
#: its mass is and sits lower than the shell
#: (:attr:`~glisteel.car.CarSpec.mass_drop`); :meth:`ChaseCamera._wanted` adds
#: that drop back on, so retuning where the mass sits moves the car on its
#: springs without moving the driver in their seat. The car seats two in single
#: file down the centreline, so the eye goes there too: ``glisteel.models``
#: names the column the model puts the wheel on, and
#: ``tests/test_car_and_camera.py`` holds the two together.
COCKPIT_BACK = 0.10
COCKPIT_UP = 0.40
COCKPIT_SIDE = 0.0

#: Where the bonnet camera sits, ahead of the centre and lower.
BONNET_AHEAD = 1.1
BONNET_UP = 0.55

#: How far down the road a view from inside the car looks. Far enough that the
#: aim point does not swing with every bump, near enough that it is on the road
#: rather than on the horizon.
AHEAD_VIEW = 60.0

#: How far below the car's own level a driver's seat looks, in radians, in a car with an inside: enough for the
#: wheel, the instruments and the hood to be in the picture rather than the roof lining.
COCKPIT_DIP = math.radians(7.0)

#: The views, in the order the key cycles them.
VIEWS = ('cockpit', 'chase', 'bonnet')

#: How quickly the camera closes on where it wants to be, as a fraction of the
#: remaining gap per second. High enough to keep up with a fast car, low enough
#: that the car moves within the frame rather than being nailed to its centre.
CHASE_RESPONSE = 6.0

#: The camera is pushed back as the car speeds up, which is what makes speed
#: read on screen: metres per metre per second, and the most it ever adds.
#:
#: Modest, because the resting place is over the boot: six metres of pull-back
#: would put a car at racing speed high and far behind, in the canopy. A metre
#: and a half reads as speed without leaving the car.
SPEED_PULL_BACK = 0.03
MAXIMUM_PULL_BACK = 1.5


@dataclass
class CameraPose:
    """Where the camera is, what it is looking at and which way is up on its screen."""

    position: np.ndarray
    target: np.ndarray
    up: np.ndarray = field(default_factory=lambda: UP.copy())

    def heading(self) -> float:
        """Yaw in radians from -Z, for a view platform that wants angles."""
        return yaw_of(self.target - self.position)

    def pitch(self) -> float:
        """Pitch in radians, positive looking up."""
        forward = self.target - self.position
        length = float(np.linalg.norm(forward))
        if length < 1e-9:                        # pragma: no cover - same point
            return 0.0
        return math.asin(float(forward[1]) / length)

    def roll(self) -> float:
        """How far :attr:`up` leans from upright about the line of sight, in radians, positive to the right."""
        forward = self.target - self.position
        right = np.cross(forward, UP)
        length = float(np.linalg.norm(right))
        if length < 1e-9:                        # pragma: no cover - looking straight up or down
            return 0.0
        right = right / length
        upright = np.cross(right, forward / np.linalg.norm(forward))
        return math.atan2(float(np.dot(self.up, right)), float(np.dot(self.up, upright)))

    def orientation(self) -> Any:
        """The rotation a view platform is given to look this way."""
        return (quaternion.fromXYZR(0, 0, 1, self.roll())
                * quaternion.fromXYZR(1, 0, 0, -self.pitch())
                * quaternion.fromXYZR(0, 1, 0, self.heading()))


class ChaseCamera:
    """A camera that follows a car, and can sit on its bonnet instead.

    Call :meth:`update` once a frame with the car and the time since the last
    one; it returns the pose to put the view at. The chase position is smoothed
    and the aim is not, so the camera lags the car's *position* while always
    looking where the car is going -- which is what stops a corner from
    swinging the whole frame.
    """

    #: One of :data:`VIEWS`.
    mode: str

    def __init__(self, mode: str = VIEWS[0]) -> None:
        self.mode = mode
        self._position: np.ndarray | None = None

    @property
    def inside(self) -> bool:
        """Whether the eye is within the car's own shell.

        A view from in there draws the inside of the bodywork and nothing else,
        so the car it belongs to is not drawn for it.
        """
        return self.mode == 'cockpit'

    @property
    def onboard(self) -> bool:
        """Whether the camera is bolted to the car rather than chasing it."""
        return self.mode != 'chase'

    def cycle(self) -> str:
        """Move to the next view, and say which it now is."""
        found = VIEWS.index(self.mode) if self.mode in VIEWS else -1
        self.mode = VIEWS[(found + 1) % len(VIEWS)]
        self._position = None
        return self.mode

    def reset(self) -> None:
        """Forget where the camera was: the next frame snaps into place.

        For a car that has just been put back on the grid, where following it
        smoothly would mean sweeping across the whole map to catch up.
        """
        self._position = None

    def update(self, car: CarLike, dt: float) -> CameraPose:
        wanted, target, up = self._wanted(car)
        if self.onboard or self._position is None or dt <= 0:
            self._position = wanted
        else:
            # Exponential approach, framed so the rate is per second and the
            # result does not change with the frame rate.
            blend = 1.0 - math.exp(-CHASE_RESPONSE * dt)
            self._position = self._position + (wanted - self._position) * blend
        return CameraPose(position=self._position.copy(), target=target, up=up)

    def _wanted(self, car: CarLike) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        mounts = getattr(car, 'mounts', None)
        if mounts is not None:
            return self._mounted(car, mounts)
        position = np.asarray(car.position, dtype='d')
        # Up onto the middle of the bodywork: what the car is drawn around,
        # and what the views below are measured from. The body's own origin is
        # its mass, which rides lower than the shell it is wrapped in.
        position = position + UP * float(
            getattr(getattr(car, 'spec', None), 'mass_drop', 0.0))
        flat = _level(np.asarray(car.forward(), dtype='d'))
        if self.mode == 'cockpit':
            # On the car's own centreline: it seats two in single file, so
            # there is no side for the driver to sit on.
            eye = position - flat * COCKPIT_BACK + UP * COCKPIT_UP
            return eye, eye + flat * AHEAD_VIEW, UP
        if self.mode == 'bonnet':
            eye = position + flat * BONNET_AHEAD + UP * BONNET_UP
            return eye, eye + flat * AHEAD_VIEW, UP
        eye = position - flat * _pulled_back(CHASE_BACK, car) + UP * CHASE_UP
        return eye, position + flat * CHASE_AHEAD + UP * 0.8, UP

    def _mounted(self, car: Any, mounts: Mounts) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """The pose for a car that says where its cameras are.

        The views from the car are bolted to the chassis and bank with it; the chase view stays level behind it.
        """
        forward = np.asarray(car.forward(), dtype='d')
        if self.mode in ('cockpit', 'bonnet'):
            x, y, z = mounts.bonnet if self.mode == 'bonnet' else mounts.cockpit
            eye = car.to_world((x, y, z))
            up = car.to_world((x, y + 1.0, z)) - eye
            if self.mode == 'bonnet':
                return eye, eye + forward * AHEAD_VIEW, up
            aim = forward * math.cos(COCKPIT_DIP) - up * math.sin(COCKPIT_DIP)
            return eye, eye + aim * AHEAD_VIEW, up
        flat = _level(forward)
        position = np.asarray(car.position, dtype='d')
        eye = position - flat * _pulled_back(mounts.chase_back, car) + UP * mounts.chase_up
        return eye, position + flat * CHASE_AHEAD + UP * mounts.chase_aim, UP


def _level(forward: np.ndarray) -> np.ndarray:
    """``forward`` in the ground plane, as a unit vector; -Z for a car pointing straight up or down."""
    flat = forward - UP * float(np.dot(forward, UP))
    length = float(np.linalg.norm(flat))
    return flat / length if length > 1e-6 else np.array([0.0, 0.0, -1.0])


def _pulled_back(resting: float, car: CarLike) -> float:
    """How far behind a chasing camera stands at the car's speed, from ``resting`` at a standstill."""
    return min(resting + car.speed() * SPEED_PULL_BACK, resting + MAXIMUM_PULL_BACK)
