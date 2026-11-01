# The car rolled over instead of sliding

*2026-08-21 — fixed*

## What happened

A hard steering correction at speed put the car on its roof. Driven by the
autopilot from six metres off the line on a flat straight, it was upside down
within three seconds and never moved again. Full lock on flat ground rolled it
at 20, 25 and 30 metres a second — from 72 km/h upward, on tarmac, with nothing
to trip on but its own tyres.

## Why

A body tips when the sideways pull passes `(track / 2) / h`, where `h` is how
high its mass sits. The simulation has no separate centre of mass — a body's
origin *is* its mass, its collider and what the art hangs off — and the car's
origin was the middle of its bodywork, 0.710 m up. With a 1.58 m track that is
**1.11 g**, against tyres worth **1.90 g**. The car found the rollover well
before it found the limit of grip, so there was no slide to catch: the limit
was the car going over.

The same arithmetic said the chassis box was floating 0.40 m above the road —
40 cm of ground clearance on a supercar, which is the same mistake seen from
the other side.

It was not the engine tune. Every power level did it, including the 135 kW the
game shipped with; the faster car only reached the tipping point more often.

## The fix

Put the mass where an electric car's is — in the floor, between the axles —
and widen the track to what a 1.85 m body would really have:

| | before | after |
|---|---|---|
| mass sits at | 0.710 m | **0.560 m** |
| track | 1.58 m | **1.70 m** |
| tips above | 1.11 g | **1.52 g** |
| floor clears the road by | 0.40 m | 0.250 m |

Full lock at 20, 30, 45 and 60 metres a second now leaves the car on its
wheels; before, it went over at every one of them.

Spent as `CarSpec.mass_drop`: the wheels hang that much higher on the body, so
the body rides that much lower between them. The bodywork is hung the same
amount above the origin (`Car._build_nodes`) and the views are measured from
there (`camera.py`), so the car looks and is sat in exactly as before — what
moved is where its weight is. The generated models are untouched and keep their
own convention, origin at the centre of the chassis box.

## What still bounds it

1.52 g is not above the tyres' own peak — `grip` is 1.9 — so the arithmetic
still allows a tip if the car ever sustained everything the tyres have. It does
not, because the steering lock falls away with speed and the tyres break away
first, which is why the drive tests come back clean.

Going lower is not available today. The wheels have to hang **below** the mass
they carry: they are mounted `ride_height` under the middle of the shell, so a
drop past about 0.17 lifts them over the centre of mass and the car pivots on
its springs on landing instead of settling — measured, not guessed:

| drop | mass at | tips above | rolls at |
|---|---|---|---|
| 0.00 | 0.710 m | 1.20 g | 20, 25, 30, 40 m/s |
| 0.10 | 0.610 m | 1.39 g | 20, 25 m/s |
| **0.15** | **0.560 m** | **1.52 g** | **nothing** |
| 0.30 | 0.410 m | 2.07 g | nothing — but tumbles on landing |

What would close the gap properly is a real centre of mass: a body's origin is
currently its mass, its collider *and* what the art hangs off, so the mass
cannot go below the wheels without taking the collider with it.
`omi_physics` already carries `centerOfMass` on `model.Motion` and reads and
writes it through glTF — nothing in the solver uses it. Honouring it would let
the mass sit in the floor while the collider stayed around the bodywork, and
the tipping point would go wherever it was wanted.

Reducing `grip` instead would stop the rolling and cost every corner speed on
every circuit, which are laid out against the grip the car has.

## Where the cases live

`tests/test_feel.py::TestItSlidesRatherThanRolls` — the mass sits low enough to
corner on, and full lock at speed leaves the car on its wheels.
`tests/test_driver.py::TestHoldingTheLine::test_a_car_put_off_the_line_comes_back_to_it`
now asserts the car is upright; it used to pass while the car was on its roof,
because the wreck happened to stop inside the two metres it allowed.

## On Jolt: braking and steering together (2026-11-01, fixed)

On the engine's Jolt vehicle the tyres' sideways grip was 0.9 of `grip`,
1.71 g, above the 1.52 g the car tips at. Full lock alone held at most 1
degree of lean, because the steering lock decides the corner: from 20 to 27.5
m/s it asks for about 1.4 g of the car's weight once downforce is counted,
and the car ran on four wheels with 400 N left on the inside ones. Brake or
handbrake with the lock lifted the inside wheels to 0 N within 0.1 s, and the
car rolled over within 1.3 to 2.1 s. Jolt limits a tyre's braking and
sideways grip apart, so braking took nothing from the sideways grip;
`omi_physics` shared one budget between them and never leant past 1.5
degrees.

Grid on flat tarmac: 15 speeds from 10 to 60 m/s; brake 0, 0.25, 0.5, 0.75,
1; lock 0.5, 0.75, 1; handbrake on and off; both given at once, over 0.5 s and
over 1.5 s (1,350 drives).

| lateral share | tyres hold | most lean | rolled over |
|---|---|---|---|
| 0.9 | 1.71 g | 85.9 degrees | inputs at once from 20 to 27.5 m/s, lock 0.75 and up |
| 0.85 | 1.62 g | 85.8 | the same band |
| 0.8 | 1.52 g | 85.2 | handbrake, brake and full lock at 27.5 m/s |
| 0.78 | 1.48 g | 1.75 | none |
| **0.75** | **1.43 g** | **1.4** | **none** |
| 0.7 | 1.33 g | 1.3 | none |

The 0.85 and 0.8 rows ran a smaller grid: brake 0, 0.5, 1; lock 0.5, 1;
inputs given at once. Wound on over 0.5 s or more, 0.9 leant at most 3.1
degrees (handbrake, brake and full lock at 27.5 m/s) and did not roll.

0.75 rather than 0.7: at 0.7 `tests/test_driver.py`'s autopilot, put 6 m off
the line, swings 6 to 8 m across it for 16 s at 11 to 20 m/s without settling;
at 0.75 it settles within 10 s, as at 0.9 within 7 s. The tip is 5% above what
the tyres hold.

Anti-roll bars of 30 kN/m made it worse (rolled at 25 to 30 m/s with the
handbrake): they lift the inside wheel sooner. A centre of mass 0.15 m lower
(pyjoltphysics' `center_of_mass`, which the engine's bodies do not take) also
stopped the roll, but it cut the launch to 27.1 m/s at 2.3 s and the corner at
steer 0.5 to 0.61 g. A shared tyre budget in pyjoltphysics was not built: the
loaded outside wheels brake with 4 kN of about 19 kN of grip, which leaves 98%
of their sideways grip, and full lock alone with no brake runs at the same edge.

Handling at 0.75 against `omi_physics`' car (the differential scenarios of
openglcontext's `plans/NATIVE-PHYSICS.md`, P6a, from a settled start): launch
29.5, 45.1, 60.5 m/s (omi 30.2, 45.8, 61.0); braking distance over v squared
0.0370 (0.0362); cornering at steer 0.5, 0.3 and 1.0: 0.691, 0.548 and 1.800 g
(0.720, 0.546, 1.837), yaw rate 0.463, 0.195 and 0.643 rad/s (0.464, 0.190,
0.648). At 0.9 the cornering was 0.731, 0.555 and 1.875 g; launch and braking
do not change with the lateral share.

The cases: `tests/test_feel.py::TestItSlidesRatherThanRolls`, the tyres' hold
under 0.95 of the tip, and the brake, lock and handbrake grid at eleven speeds
(264 drives, about 35 s).
