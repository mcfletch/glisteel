"""The car's vehicle: a vehicle of the race's physics service, read the way the race reads a car.

The engine's :class:`~OpenGLContext.physics.vehicles.Vehicle` casts the
wheels, springs the suspension and drives the tyres on the world thread every
tick. :class:`CarVehicle` puts the car's tuning on it
(:meth:`~OpenGLContext.physics.vehicles.VehicleSettings.from_tuning`) and
answers what the race, the driver, the camera and the soundtrack ask of a car:
where it is and which way it faces, its speed, its wheels, what it struck.

Inputs given from a ``'before-step'`` handler drive that tick; the session
gives them there. Reads inside a step handler are the world as that tick left
it, and reads in a frame are the chassis drawn between the last two ticks.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from OpenGLContext.physics.body import Body
from OpenGLContext.physics.service import Physics
from OpenGLContext.physics.vehicles import (
    TARMAC,
    CarTuning,
    CarWheel,
    Surface,
    VehicleSettings,
    car_wheels,
)

__all__ = ['CarTuning', 'CarVehicle', 'CarWheel', 'Surface', 'WheelReading', 'car_wheels']

#: The chassis's own axes: -Z is its nose, +Y its roof, +X its right.
FORWARD = np.array([0.0, 0.0, -1.0])
UP = np.array([0.0, 1.0, 0.0])


@dataclass(frozen=True)
class WheelReading:
    """One wheel: how it is mounted (``spec``) and what the newest tick did to it.

    ``compression`` is metres up from full droop, ``steer_angle`` radians
    (positive left), ``slip`` the sideways speed across the tyre in m/s.
    """
    spec: CarWheel
    compression: float = 0.0
    steer_angle: float = 0.0
    grounded: bool = False
    slip: float = 0.0


class CarVehicle:
    """A car's chassis, on the wheels its tuning describes, in a physics service.

    ``chassis`` is the dynamic body of the car; ``wheels`` and ``tuning``
    say how it drives. ``changes`` replace fields of the
    :class:`~OpenGLContext.physics.vehicles.VehicleSettings` the tuning maps
    to, for what the race asks of this car beyond its tuning.
    """

    def __init__(self, physics: Physics, chassis: Body, wheels: Sequence[CarWheel],
                 tuning: CarTuning | None = None, gravity: float = 9.81,
                 **changes: Any) -> None:
        self.physics = physics
        self.chassis = chassis
        self.tuning = tuning or CarTuning()
        self.specs = list(wheels)
        #: What the engine was given.
        self.settings = VehicleSettings.from_tuning(self.tuning, self.specs, chassis.mass,
                                                    gravity, **changes)
        #: The engine's vehicle.
        self.handle = physics.add_vehicle(chassis, self.settings)
        self._surface = TARMAC
        self.throttle = 0.0
        self.brake = 0.0
        self.steer = 0.0

    # -- the driver ---------------------------------------------------------
    def control(self, throttle: float = 0.0, brake: float = 0.0, steer: float = 0.0) -> None:
        """The driver's inputs: throttle -1..1 (negative reverses), brake 0..1, steer -1..1 (positive left)."""
        self.handle.set_input(throttle=throttle, steer=steer, brake=brake)
        self.throttle, self.brake, self.steer = (self.handle.throttle, self.handle.brake,
                                                 self.handle.steer)

    @property
    def surface(self) -> Surface:
        """What the car as a whole is on: grip and rolling resistance for every wheel."""
        return self._surface

    @surface.setter
    def surface(self, surface: Surface) -> None:
        self._surface = surface
        self.handle.set_surface(surface)

    def place(self, position: Any, heading: float = 0.0) -> None:
        """Put the car at ``position``, level, facing ``heading`` radians round from -Z, still."""
        self.handle.place(position, heading)

    def remove(self) -> None:
        """Take the vehicle and its chassis out of the service."""
        self.handle.remove()
        self.chassis.remove()

    # -- where it is -----------------------------------------------------------
    def position(self) -> np.ndarray:
        return np.asarray(self.chassis.position, dtype='d')

    def velocity(self) -> np.ndarray:
        return np.asarray(self.chassis.velocity, dtype='d')

    def speed(self) -> float:
        """How fast it is going, in m/s, whichever way that is."""
        return float(np.linalg.norm(self.velocity()))

    def forward_speed(self) -> float:
        """How fast it is going along its nose, in m/s: negative when reversing."""
        return float(np.dot(self.velocity(), self.forward()))

    def orientation(self) -> np.ndarray:
        """The chassis's turn as an ``(x, y, z, w)`` quaternion."""
        x, y, z, angle = (float(v) for v in self.chassis.rotation)
        length = math.sqrt(x * x + y * y + z * z)
        if length < 1e-12:
            return np.array([0.0, 0.0, 0.0, 1.0])
        half = math.sin(angle / 2.0) / length
        return np.array([x * half, y * half, z * half, math.cos(angle / 2.0)])

    def rotation(self) -> np.ndarray:
        """The chassis's turn as a 3x3 matrix."""
        x, y, z, w = (float(v) for v in self.orientation())
        return np.array([
            [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
            [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
            [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]])

    def forward(self) -> np.ndarray:
        return np.asarray(self.rotation() @ FORWARD, dtype='d')

    def up(self) -> np.ndarray:
        return np.asarray(self.rotation() @ UP, dtype='d')

    # -- the wheels ---------------------------------------------------------
    @property
    def wheels(self) -> list[WheelReading]:
        """Each wheel, in the order of :attr:`specs`; at rest before the first tick."""
        states = self.handle.wheels
        if not states:
            return [WheelReading(spec) for spec in self.specs]
        return [WheelReading(spec, compression=state.compression, steer_angle=state.steer,
                             grounded=state.grounded, slip=state.slip)
                for spec, state in zip(self.specs, states, strict=True)]

    @property
    def grounded(self) -> bool:
        """Whether any wheel is on the ground."""
        return self.handle.grounded

    def wheelbase(self) -> float:
        """Front axle to rear axle, in metres."""
        return float(self.settings.wheelbase())

    def turning_radius(self, speed: float = 0.0) -> float:
        """The tightest circle the car holds at ``speed`` m/s, in metres (``wheelbase / tan(lock)``)."""
        lock = self.tuning.steer_lock(speed)
        if lock <= 0.0:
            return float('inf')
        return self.wheelbase() / math.tan(lock)

    # -- what it met -----------------------------------------------------------
    def struck(self, among: Iterable[Body] | None = None,
               above: float = 0.0) -> tuple[Body | None, float] | None:
        """The heaviest blow the chassis took in the newest tick, and how fast the two closed.

        ``among`` is the bodies to ask about, or None for any: the tick's
        heaviest blow is the answer when it is against one of them. The
        answer is the body struck and the closing speed in m/s, or None for
        nothing closing faster than ``above``. The body is None for something
        the service holds no handle for.
        """
        found = self.handle.impact(among=among, above=above)
        if found is None:
            return None
        return found.body, float(found.closing)
