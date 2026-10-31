"""The car's vehicle, on the omi_physics world under the race's physics service.

The engine's :class:`~OpenGLContext.physics.service.Physics` has no vehicle
yet; its vehicles are phase P6 of ``openglcontext/plans/NATIVE-PHYSICS.md``.
Until then the car is an ``omi_physics``
:class:`~omi_physics.vehicle.RaycastVehicle` driving the world the service
steps inline, and this module is the one place glisteel imports
``omi_physics`` or reaches under the service.

It reaches under through two private calls of the service,
``Physics._engine_world`` and ``Physics._slot_of``, the calls
:mod:`OpenGLContext.testing.physics` wraps. That module is for tests, and its
package imports ``coverage`` and ``multiprocessing``, which a game does not
ship with. Both calls raise RuntimeError for a service stepping on its own
thread, which is why the race's physics steps inline, and for a service on
the Jolt engine, which is why :func:`glisteel.world.physics_definition` names
omi_physics as the race's engine.

When the engine has vehicles, :class:`ServiceVehicle` becomes one of its
bodies and this module goes.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence

import numpy as np
from omi_physics.vehicle import (
    RaycastVehicle,
    Surface,
    VehicleTuning,
    WheelSpec,
    car_wheels,
)
from OpenGLContext.physics.body import Body
from OpenGLContext.physics.service import Physics

__all__ = ['ServiceVehicle', 'Surface', 'VehicleTuning', 'car_wheels']


class ServiceVehicle(RaycastVehicle):
    """A raycast vehicle whose chassis is a dynamic body of a physics service.

    ``chassis`` is the :class:`~OpenGLContext.physics.body.Body` the service
    handed back for the car's body; the vehicle drives that body's row of the
    service's inline world. Everything else is
    :class:`~omi_physics.vehicle.RaycastVehicle`'s.
    """

    def __init__(self, physics: Physics, chassis: Body, wheels: Sequence[WheelSpec],
                 tuning: VehicleTuning | None = None) -> None:
        super().__init__(
            physics._engine_world(),     # noqa: SLF001 the vehicle drives the service's world until the engine has vehicles (P6)
            physics._slot_of(chassis),   # noqa: SLF001 the chassis's row in that world
            wheels, tuning)
        self.physics = physics
        self.chassis = chassis
        #: The rows of the bodies :meth:`struck` was last asked about, by uid.
        #: A body keeps its row for as long as it is in the world.
        self._rows: dict[int, int] = {}

    def orientation(self) -> np.ndarray:
        """The chassis's orientation as the world holds it, an ``(x, y, z, w)`` quaternion."""
        return np.asarray(self.world.orientation[self.body], dtype='d')

    def struck(self, among: Iterable[Body] | None = None,
               above: float = 0.0) -> tuple[Body | None, float] | None:
        """The heaviest blow the chassis took in the last step, and how fast the two closed.

        ``among`` is the bodies to ask about, or None for any. The answer is
        the body struck and the closing speed in metres a second, or None for
        nothing closing faster than ``above``
        (:meth:`omi_physics.world.PhysicsWorld.impact_on`). The body is None
        for something in the world the service holds no handle for.
        """
        rows = None if among is None else set(self._rows_of(among).values())
        found: tuple[int, float] | None = self.world.impact_on(
            self.body, above=above, among=rows)
        if found is None:
            return None
        row, closing = found
        return self.physics._body_at(int(row)), float(closing)  # noqa: SLF001 the body in the row impact_on names

    def _rows_of(self, bodies: Iterable[Body]) -> dict[int, int]:
        """The rows of ``bodies`` by uid, looked up once a body; only these are kept."""
        known = self._rows
        self._rows = {body.uid: (known[body.uid] if body.uid in known
                                 else self.physics._slot_of(body))  # noqa: SLF001 the row impact_on's among takes
                      for body in bodies}
        return self._rows
