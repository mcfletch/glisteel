"""The cars a player can choose: the game's own, and those of the installed vehicle packs.

A vehicle pack (:mod:`OpenGLContext.contentpacks.vehicles`) holds glTF cars that say what they weigh, how they drive,
where their wheels, lamps, dials and driver are (:mod:`OpenGLContext.loaders.gltf.vehicle`). :func:`choices` lists them
after the game's own, and :func:`spec` gives the :class:`~glisteel.car.CarSpec` that builds one: an :class:`AssetSpec`,
whose :class:`AssetCar` is simulated from the file's figures and drawn with its model.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from OpenGLContext.contentpacks import vehicles
from OpenGLContext.contentpacks.store import ContentStore
from OpenGLContext.loaders.gltf.vehicle import VehicleModel, load_vehicle
from OpenGLContext.physics.service import Physics
from OpenGLContext.scenegraph.switch import Switch
from OpenGLContext.scenegraph.transform import Transform

from glisteel.car import Car, CarSpec
from glisteel.interfaces import Mounts

__all__ = ['OWN', 'AssetCar', 'AssetSpec', 'Choice', 'choices', 'spec']

#: The name of the car the game is built around.
OWN = 'gt'
OWN_TITLE = 'GLinting Steel GT'

#: Below this, in m/s, a car with the throttle reversed is backing up.
BACKING = -0.5


@dataclass(frozen=True)
class Choice:
    """A car on offer: its ``name``, what the chooser calls it, and its picture's path or ''."""

    name: str
    title: str
    preview: str = ''


def choices(store: ContentStore | None = None) -> list[Choice]:
    """The game's own car, then every installed one by name."""
    found = vehicles.installed_vehicles(store or vehicles.vehicle_store())
    return [Choice(OWN, OWN_TITLE)] + [
        Choice(car.name, car.title, str(car.preview) if car.preview else '') for car in found if car.name != OWN]


def missing(name: str, offered: Sequence[Choice]) -> str:
    """What to say of a car that is not among ``offered``."""
    return 'there is no car called %r; there is %s' % (name, ', '.join(choice.name for choice in offered))


def spec(name: str, paint: str | None = None, store: ContentStore | None = None) -> CarSpec:
    """The car ``name``, to build. ``paint`` names one of an installed car's paint variants.

    :class:`ValueError` where there is no such car or paint, naming those there are.
    """
    if name == OWN:
        return CarSpec()
    store = store or vehicles.vehicle_store()
    for car in vehicles.installed_vehicles(store):
        if car.name == name:
            model = load_vehicle(str(car.model))
            if paint:
                try:
                    model.scene.select_variant(paint)
                except KeyError:
                    raise ValueError('%s has no paint %r; it has %s' % (name, paint, ', '.join(model.scene.variants))) from None
            return AssetSpec.of(model)
    raise ValueError(missing(name, choices(store)))


@dataclass
class AssetSpec(CarSpec):
    """A car as its file describes it. :meth:`of` makes one from a loaded model."""

    model: VehicleModel | None = None

    @classmethod
    def of(cls, model: VehicleModel) -> AssetSpec:
        car = model.car
        front, _, rear, _ = car.wheels
        return cls(mass=car.mass, wheelbase=rear.position[2] - front.position[2],
                   track=2.0 * abs(front.position[0]), wheel_radius=front.radius,
                   mass_drop=0.0, tuning=car.tuning(), model=model)

    @property
    def described(self) -> VehicleModel:
        assert self.model is not None, 'an AssetSpec is made by AssetSpec.of'
        return self.model

    def build(self, physics: Physics, position: Any = (0.0, 2.0, 0.0), heading: float = 0.0) -> AssetCar:
        return AssetCar(physics, self, position=position, heading=heading)

    def collider(self) -> tuple[float, float, float]:
        return self.described.car.chassis_box()

    def wheels(self) -> list[Any]:
        return self.described.car.car_wheels()

    def changes(self, gravity: float) -> dict[str, Any]:
        """Each spring's preload for this car's weight; the tyres keep the engine's curves."""
        car = self.described.car
        return {'preload': [car.preload(wheel, gravity) for wheel in car.wheels]}

    def mounts(self) -> Mounts:
        car = self.described.car
        _width, height, length = car.size
        side, up, back = car.driver_eye
        roof = height - car.ride_height
        return Mounts(cockpit=(side, up, back), bonnet=(0.0, up, back - 0.9),
                      chase_back=length / 2.0 + 2.0, chase_up=roof + 0.7, chase_aim=roof * 0.6)


class AssetCar(Car):
    """A car drawn with its own model, inside and out, its wheels, steering wheel, speed needle and lamps posed."""

    spec: AssetSpec

    def __init__(self, physics: Physics, spec: AssetSpec, position: Any = (0.0, 2.0, 0.0), heading: float = 0.0) -> None:
        #: The model the car is drawn as.
        self.model = spec.described
        self._lit: dict[str, bool] = {}
        super().__init__(physics, spec, position=position, heading=heading)

    def _build_nodes(self) -> tuple[Transform, Switch, list[Transform]]:
        shell = Switch(choice=[self.model.root], whichChoice=0)
        return Transform(children=[shell]), shell, []

    @property
    def hidden(self) -> bool:
        """Never: the car has an inside, which is what is seen from the driver's seat."""
        return False

    @hidden.setter
    def hidden(self, value: bool) -> None:
        pass

    def _pose(self, dt: float) -> None:
        speed = self.forward_speed()
        steered = []
        for index, wheel in enumerate(self.vehicle.wheels):
            x, y, z = wheel.spec.position
            self._wheel_spin[index] = math.remainder(
                self._wheel_spin[index] + speed * dt / max(wheel.spec.radius, 1e-3), 2.0 * math.pi)
            self.model.pose_wheel(index, (x, y - (wheel.spec.suspension_travel - wheel.compression), z),
                                  wheel.steer_angle, self._wheel_spin[index])
            if wheel.spec.steering:
                steered.append(wheel.steer_angle)
        lock = max(float(self.spec.tuning.maximum_steer), 1e-6)
        self.model.pose_steering(sum(steered) / len(steered) / lock if steered else 0.0)
        self.model.pose_needles(speed)
        self._light('tail', self.vehicle.brake > 0.0)
        self._light('reverse', speed < BACKING and self.vehicle.throttle < 0.0)

    def _light(self, lamps: str, on: bool) -> None:
        """Switch the lamps when what they show changes."""
        if self._lit.get(lamps) != on:
            self._lit[lamps] = on
            self.model.light(lamps, on)
