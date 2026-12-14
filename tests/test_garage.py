"""The cars a player can choose: the game's own, and those of the installed vehicle packs."""

import json
import math

import numpy as np
import pytest
from OpenGLContext.contentpacks import publish, vehicles
from OpenGLContext.contentpacks.store import ContentStore
from OpenGLContext.move.viewplatform import ViewPlatform
from OpenGLContext.testing.vehicle import car_document, glb
from test_menu import widget

from glisteel import garage, menu
from glisteel.camera import COCKPIT_DIP, ChaseCamera
from glisteel.car import Car, CarSpec
from glisteel.interfaces import Mounts
from glisteel.options import Options
from glisteel.preferences import Preferences
from glisteel.world import standalone_physics, static_ground

STEP = 1.0 / 120.0


def _install(tmp_path):
    """A vehicle pack of one car, ``test77``, installed as its publisher's command would."""
    art = tmp_path / 'art'
    art.mkdir()
    (art / 'test77.glb').write_bytes(glb(car_document()))
    (art / 'test77.jpg').write_bytes(b'a picture')
    (art / vehicles.INDEX).write_text(json.dumps({'vehicles': [
        {'name': 'test77', 'title': 'A test wagon', 'file': 'test77.glb', 'preview': 'test77.jpg'}]}))

    def declare(build):
        return [build.entry('cars', build.archive(str(art), 'cars'), title='Cars', copyright='CC0', marker=vehicles.INDEX)]

    store = ContentStore(vehicles.STORE, root=str(tmp_path / 'store'))
    release = publish.Release(namespace='test-cars', url='https://example.invalid/%s/%s', catalog=str(tmp_path / 'packs.json'),
                              declare=declare, into=str(tmp_path / 'dist'), register=True, store=lambda: store)
    assert publish.main(release, ['--install']) == 0
    return store


@pytest.fixture
def installed(tmp_path, monkeypatch):
    store = _install(tmp_path)
    monkeypatch.setattr(vehicles, 'vehicle_store', lambda: store)
    return store


@pytest.fixture
def floor():
    world = standalone_physics()
    static_ground(world, size=4000.0)
    return world


def _drive(world, car, seconds, **controls):
    for _ in range(int(seconds / STEP)):
        car.control(**controls)
        world.frame(STEP)
        car.follow(STEP)


def _standing(world, name='test77'):
    car = garage.spec(name).build(world, position=(0.0, 1.5, 0.0), heading=0.0)
    _drive(world, car, 3.0)
    return car


class TestChoosing:
    def test_with_no_pack_installed_there_is_the_game_s_own_car(self):
        assert [choice.name for choice in garage.choices()] == [garage.OWN]
        assert type(garage.spec(garage.OWN)) is CarSpec

    @pytest.mark.usefixtures('installed')
    def test_an_installed_pack_s_cars_are_offered_after_it(self):
        own, wagon = garage.choices()
        assert own.name == garage.OWN
        assert (wagon.name, wagon.title) == ('test77', 'A test wagon')
        assert wagon.preview.endswith('test77.jpg')

    @pytest.mark.usefixtures('installed')
    def test_a_car_that_is_not_installed_is_refused_naming_those_that_are(self):
        with pytest.raises(ValueError, match='test77'):
            garage.spec('delorean')
        with pytest.raises(ValueError, match='test77'):
            Options(world='w', car='delorean')

    @pytest.mark.usefixtures('installed')
    def test_the_command_line_names_a_car(self):
        assert Options(world='w', car='test77').driving_car() == 'test77'
        assert Options(world='w').driving_car('test77') == 'test77'
        assert Options(world='w', car=garage.OWN).driving_car('test77') == garage.OWN

    def test_a_remembered_car_that_has_gone_gives_the_game_s_own(self):
        assert Options(world='w').driving_car('test77') == garage.OWN

    def test_the_choice_is_remembered(self, tmp_path):
        preferences = Preferences(str(tmp_path / 'preferences.json'))
        preferences.car = 'test77'
        preferences.save()
        assert Preferences(preferences.path).car == 'test77'

    @pytest.mark.usefixtures('installed')
    def test_the_menu_screen_offers_each_car_by_its_title(self):
        chosen = []
        panel = menu.car_screen(garage.choices(), chosen='test77', on_choose=chosen.append)
        assert widget(panel, 'car').optionLabels[1] == 'A test wagon'
        widget(panel, 'use').on_activate(widget(panel, 'use'))
        assert chosen == ['test77']


class TestACarFromAPack:
    @pytest.mark.usefixtures('installed')
    def test_it_is_the_car_the_file_describes(self, floor):
        car = garage.spec('test77').build(floor, position=(0.0, 1.5, 0.0), heading=0.0)
        assert car.chassis.mass == 1600.0
        assert car.spec.tuning.engine_force == 8000.0

    @pytest.mark.usefixtures('installed')
    def test_it_stands_on_its_wheels_at_the_height_it_was_built(self, floor):
        car = _standing(floor)
        described = car.model.car
        assert float(car.position[1]) == pytest.approx(described.ride_height, abs=0.04)
        for number, wheel in enumerate(described.wheels):
            mount = car.model.scene.node_transforms[wheel.node]
            # the node is in the model's frame, whose ground is at 0
            assert float(mount.translation[1]) == pytest.approx(wheel.radius, abs=0.05), number

    @pytest.mark.usefixtures('installed')
    def test_it_drives_and_its_wheels_roll(self, floor):
        car = _standing(floor)
        _drive(floor, car, 3.0, throttle=1.0)
        assert car.forward_speed() > 5.0
        assert float(car.position[2]) < -5.0
        assert car.model.node('car.wheel.front.left').rotation[3] != 0.0

    @pytest.mark.usefixtures('installed')
    def test_the_steering_wheel_and_lamps_follow_the_driver(self, floor, monkeypatch):
        car = _standing(floor)
        shown = []
        monkeypatch.setattr(car.model, 'light', lambda lamps, on: shown.append((lamps, on)))
        rest = tuple(car.model.node('car.steering').rotation)
        _drive(floor, car, 0.5, throttle=0.5, steer=1.0)
        assert tuple(car.model.node('car.steering').rotation) != pytest.approx(rest)
        _drive(floor, car, 0.2, brake=1.0)
        _drive(floor, car, 0.2)
        assert [on for lamps, on in shown if lamps == 'tail'] == [True, False]        # told when it changes, not every frame

    @pytest.mark.usefixtures('installed')
    def test_hard_cornering_at_speed_leaves_it_on_its_wheels(self, floor):
        car = _standing(floor)
        _drive(floor, car, 8.0, throttle=1.0)
        _drive(floor, car, 3.0, throttle=0.4, steer=1.0)
        assert car.vehicle.up()[1] > 0.9

    @pytest.mark.usefixtures('installed')
    def test_it_is_drawn_from_the_driver_s_seat_too(self, floor):
        car = _standing(floor)
        car.hidden = True
        assert not car.hidden
        assert car.node.children[0].whichChoice == 0


class _Banked:
    """A car heading down -Z, rolled ``bank`` radians with its right side low, as a camera sees one."""

    mounts = Mounts(cockpit=(-0.4, 0.7, 0.1), bonnet=(0.0, 0.7, -0.8), chase_back=4.5, chase_up=1.7, chase_aim=1.0)
    position = np.array([3.0, 2.0, 5.0])

    def __init__(self, bank):
        self.right = np.array([math.cos(bank), -math.sin(bank), 0.0])
        self.up = np.array([math.sin(bank), math.cos(bank), 0.0])

    def forward(self):
        return np.array([0.0, 0.0, -1.0])

    def speed(self):
        return 0.0

    def to_world(self, offset):
        x, y, z = offset
        return self.position + x * self.right + y * self.up - z * self.forward()


def _on_screen(pose, direction):
    """A world ``direction`` as the view platform aimed at ``pose`` shows it: right, up, towards the viewer."""
    platform = ViewPlatform()
    platform.setOrientation(pose.orientation())
    return (np.array([*direction, 0.0]) @ platform.modelMatrix())[:3]


class TestItsCameras:
    @pytest.mark.usefixtures('installed')
    def test_the_cockpit_eye_is_the_driver_s_and_rides_the_chassis(self, floor):
        car = _standing(floor)
        pose = ChaseCamera('cockpit').update(car, STEP)
        eye = np.asarray(car.model.car.driver_eye)
        turn = car.chassis.matrix[:3, :3]
        assert pose.position == pytest.approx(car.position + eye @ turn, abs=1e-6)
        ahead = (pose.target - pose.position) / np.linalg.norm(pose.target - pose.position)
        assert float(np.dot(ahead, car.forward())) == pytest.approx(math.cos(COCKPIT_DIP), abs=1e-6)
        assert ahead[1] < car.forward()[1]          # over the wheel and the hood, a little below level
        assert eye[0] < 0                                          # left-hand drive

    @pytest.mark.usefixtures('installed')
    def test_the_chase_view_stands_off_by_the_car_s_own_size(self, floor):
        car = _standing(floor)
        width, height, length = car.model.car.size
        pose = ChaseCamera('chase').update(car, 0.0)
        behind = pose.position - car.position
        assert float(np.dot(behind, car.forward())) == pytest.approx(-(length / 2.0 + 2.0), abs=0.05)
        ground = car.position[1] - car.model.car.ride_height
        assert pose.position[1] - ground > height                  # it looks over the roof

    @pytest.mark.parametrize('view', ['cockpit', 'bonnet'])
    def test_from_the_car_the_picture_banks_with_it(self, view):
        """The cabin stays upright on screen on a banked road, and the world is what tilts."""
        car = _Banked(math.radians(7.0))
        up = _on_screen(ChaseCamera(view).update(car, STEP), car.up)
        assert up[0] == pytest.approx(0.0, abs=1e-6) and up[1] > 0.9
        assert abs(_on_screen(ChaseCamera(view).update(car, STEP), (0.0, 1.0, 0.0))[0]) > 0.1

    def test_the_chase_view_stays_level_on_a_bank(self):
        pose = ChaseCamera('chase').update(_Banked(math.radians(7.0)), STEP)
        assert _on_screen(pose, (0.0, 1.0, 0.0))[0] == pytest.approx(0.0, abs=1e-6)

    def test_the_game_s_own_car_keeps_its_views(self, floor):
        car = Car(floor, position=(0.0, 1.0, 0.0))
        assert car.mounts is None
        assert math.isfinite(ChaseCamera('cockpit').update(car, STEP).position[1])
