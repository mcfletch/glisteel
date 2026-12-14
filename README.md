# GLinting Steel

A racing game on [OpenGLContext](https://github.com/mcfletch/openglcontext): a
car, a forest road, and a world too big to load. The world streams in around the
player as they drive it.

```bash
pip install glisteel glisteel-editor
glisteel-bake --output /tmp/world
glisteel /tmp/world/tileset.json
```

The first command bakes a world: hill country under half a million trees, and an
eight-kilometre circuit routed through it — on the ground where the ground
allows, on a walled causeway over the low ground, on a viaduct over the valleys
and through a bore where it does not. The second drives it.

## Driving

| | |
|---|---|
| `up` / `w` | throttle |
| `down` / `s` | brake, and reverse once stopped |
| `left` `right` / `a` `d` | steer, and see "Ways of driving it" below |
| `space` | handbrake |
| mouse | steer, with `--mouse`, under any way of driving |
| `c` | cockpit / chase / bonnet camera |
| `r` | put the car back on the track |
| `n` | a fresh race, from the grid |
| `escape` | the menu |
| `F2` | screenshot |

Menu → Driving offers the five ways of driving, each in its own words, and
changes it under the car rather than at the next race — a way of driving is
something to feel, and being told to restart to find out is being told to judge
it from memory. `--control lanes` is the same choice from the command line, and
the section below says what each is. `glisteel --autopilot` drives itself, which is the quickest way to see a lap and
the same code an opponent car would use; `--view chase` starts in a view other
than the driver's seat.

### Choosing a car

Menu → Car offers the game's own car, GLinting Steel GT, and every car of the
vehicle packs installed on this machine. A choice made during a race starts the
race again in that car, and is remembered for the next run. `--car NAME` picks
one for a run (`--car gt` is the game's own), and `--paint NAME` paints an
installed car in one of its colours: `white`, `silver`, `black`, `red`, `blue`,
`green` or `yellow` for the cars of
[blender-vehicles](https://github.com/mcfletch/blender-vehicles).

```bash
glisteel --car wagon79 --paint red --view chase
```

A pack's car drives by its own figures: its mass, power, brakes, drag, tyre
grip and springs, which are a real car's of its kind. From the driver's seat you
see its own interior, steering wheel, instruments and speed needle, and the
chase view stands off by its size. Its brake and reversing lamps light.

Vehicle packs are content packs installed in a store of their own
(`OpenGLContext.contentpacks.vehicles`). A blender-vehicles checkout builds and
installs its cars with `./release-assets.py --install`.

Naming a world that is not there is a message and a non-zero status, which is
what a script wants. Picking one from the track chooser that cannot be raced —
moved since it was listed, or baked without a circuit in it — puts the reason on
the menu and leaves the game running, which is what a player wants.

### Ways of driving it

What a steering key means is a choice, and Driving is that choice. The
keyboard says a key is down or it is not; what the game makes of that decides
how hard the car is to place on the road. These are being tried against each
other rather than settled — see
[plans/CONTROL-SCHEMES.md](plans/CONTROL-SCHEMES.md).

| `--control` | The steering key means | The car |
|---|---|---|
| `wheel` | turn the front wheels, and hold the line between inputs | the default, and what the game has always had |
| `loose` | turn the front wheels, with nothing put in for you | as the physics has it; `--assist 0` by another name |
| `line` | move the car across the road, and stay there | placed where you mean, with the road held for you |
| `lanes` | take the lane over, and hold it | you drive the pedals and decide when to pass |
| `chauffeur` | anything you touch takes the car | it drives itself until you interrupt, and hands back after two seconds |

`line` and `lanes` steer by **where the car is across the road** rather than by
how far its wheels are turned, which is the difference that makes a tap a step
across the road instead of a permanent change of direction. Both work in the
road's own **drivable zone** — its width, its lanes, and which of them have
something coming the other way — so a road with four lanes offers four, and the
lane taken is counted from the one the car is in.

The lane switch does the steering and nothing else. A press asks for the
lane over; held down it goes on taking lanes, one at a time, and stops where the
road does. It does not touch the pedals, it does not look for what is coming the
other way, and it will not stop you arriving at a corner too fast: a driver can
still crash the car, but not because of the steering.

A press with somebody alongside is kept, not thrown away. Ask for a lane
there is no room in and the car does not move over -- and does not forget you
asked. It takes the lane the moment there is room, which is once you have made
that room: lift off and drop in behind them, or stay on it and go by. The
pedals are yours, so the timing is yours; what the switch guarantees is that
the press always meant something. A lane asked for is let go of after six
seconds, so a press nobody remembers making does not move the car later.

A lane change is a manoeuvre, and it is speed aware. The line the car is
held on travels to the new lane as a raised cosine — no sideways speed at either
end, so the car leaves one lane and arrives in the next rather than swerving and
being caught — and how long it takes is set by what the car can actually do
there: never more than a fifth of a g sideways, and never more than half of what
the front wheels could ask for at the speed it is doing. At walking pace, where
the steering lock buys a much smaller sideways push than it does at eighty, the
same change takes longer.

In `lanes` the road's own advice is on the HUD. The car reads the corners
ahead the way the signs beside the road do, and more than 20 km/h over what the
sign advises reads `SLOW TO 60` over the speedometer. The other ways of driving
leave the signs to speak for themselves.

`--mouse` is a *source*, not a way of driving, so it goes with any of them:
under `wheel` where the pointer is across the window is where the steering wheel
is, and under `line` and `lanes` how far it is from the middle is how fast the
car moves across the road.

`--assist` is the strength of the line-holding aid, and it is the difficulty dial
for `wheel`. `loose` turns it off and `line` and `lanes` use all of it, since
under those the aid *is* the steering.

`--autopilot` drives the way you would. With a `--control` that steers for
the driver, the car is driven by a *stand-in*: something that presses the same
keys a player would — the pedals, and the lane key when there is something worth
getting past — rather than reaching past the controls and steering. That is what
makes a lap driven by the machine worth watching: what it shows is the way of
driving, not the road. Where the steering *is* the wheel (`wheel`, `loose`)
there is nothing to show in pressing a key to wind one, and it steers directly.

Either way the driver knows about the traffic it is in. It sits a **time** back
from whatever is in front rather than a fixed length of road — a gap that is
comfortable at a crawl is a third of a second at speed, and a driver keeping it
spends the lap surging up to the car in front and braking off it again. It
pulls out for something slower where there is room, sized by how long the
pass will take and by the speed things close on the other side of a two-way road
at, and comes back in as soon as it is past or the way through closes. And with
a wheel off the carriageway it **lifts and rejoins** rather than driving on at
road speed in whatever direction it happens to be pointing.

```bash
glisteel /tmp/world/tileset.json --autopilot --control lanes \
    --record lap.mp4 --record-seconds 130
```

`--pace` is how hard it drives, as a fraction of what the road and the racing
speed allow. It is the dial to turn to find how fast a way of driving *can* be
driven. On a 4 km world of 178-to-482 m bends, posted at 80, at the default
pace: a clear lap is 1:34.6 at a 141 km/h average, and a lap through the
default traffic is 1:52.9 with nine cars passed. The target is 200 km/h; what a
road gives is what its corners hold, and this one holds 199 at the limit of
grip and 141 driven properly.

The checks a pass needs are the driver's, not the lane switch's. The
stand-in pulls out only when the lane it is going to is clear, when the gap in
front is long enough to get across in before it is arrived at, and — on a road
with traffic coming the other way — when there is road enough in *sight* to
finish in. It asks again every frame against what is *left* of the pass, and
gives it up and comes back the moment that stops being true — up to the point
where the two cars are alongside, after which coming back across the crown is
coming back onto the other car and finishing is the only way out. That is
exactly the job the mode leaves to a player, done by something that is not one.

A pass is an acceleration. Held at the following distance all the way past,
a car sits out in the other lane at the speed of the thing it is passing until
the road runs out; so the gap it keeps while getting by is a racing one
(`PASSING_GAP`) rather than the two seconds it keeps behind something it means
to stay behind. It still has the room to stop in, so a pass that goes wrong is a
pass given up rather than a car driven into the back of.

Coming back in is done with the right foot. There is no gap beside a car
you are level with; one has to be made. Past it, the way in is forward and the
stand-in stays on the throttle until the gap is there; still beside it, the way
in is backward and it lifts off and drops in behind. Five seconds is all it
gives to making the gap -- one that has not opened by then is not going to --
after which it drives the road again and asks for the lane when it comes. It is
the same thing a player does in `lanes`, which is why the stand-in does it
rather than the steering.

It looks as far up the road as it would take to stop. Stopping from 200 km/h
takes a quarter of a kilometre, so a driver watching a fixed hundred metres
meets a stopped car with no room left however early it brakes: the look-ahead is
the braking distance from the speed it is doing plus the road covered while
deciding, and never less than the road a pass is decided over.

**And what is in front is in front *on the road*.** A straight line from the
nose leaves the road at the first bend, so a car two hundred metres up a curving
road is off that line and reads as nothing in front — until the bend swings it
onto the line all at once, inside braking distance. Traffic is looked for along
the course, which is what a driver looking at a road actually sees.

### Recording a drive

```bash
glisteel /tmp/world/tileset.json --autopilot --record lap.mp4 \
    --record-seconds 20 --record-fps 60 --size 1280x720
```

writes an H.264 video of the drive and exits when it is done. The frame goes
from the framebuffer into a texture the GPU's video encoder reads in place, so
recording costs a blit rather than a read back through host memory.

The recording drives the clock. The world is advanced by exactly one frame
of time for every frame written, so the video is smooth whatever the frame rate
was and the same drive records the same way twice. That means a recorded run is
not real time — a heavy frame takes as long as it takes — which is why it is a
mode rather than something the game does while someone is playing it.
`--record-delay` (six seconds by default) lets the world stream in before the
recording starts, so the video is of a world that has arrived; `--record-bitrate`
overrides what the encoder picks from the frame size and rate.

Recording needs the engine's video extra, `pip install OpenGLContext[video]`, and
an encoder it can reach — today an NVIDIA card on Linux.

### Recording and diagnosing a run

A run can be written down as it is driven, so a race that went wrong can be
read back afterwards:

```bash
glisteel /tmp/world/tileset.json --telemetry /tmp/run.jsonl
glisteel /tmp/world/tileset.json --telemetry     # a dated file under your own directory
python -m OpenGLContext.telemetry /tmp/run.jsonl # read it back
```

The file is the engine's session journal (see OpenGLContext's
`docs/telemetry.rst`), with the game's own marks in it:

| Mark | Written when |
|---|---|
| `drive-ended` | a run fails: why, where and how fast |
| `crash`, `hit-a-car` | the car meets another, ending the run or not |
| `hit-the-world` | the car meets a parapet, portal or tree |
| `left-the-road`, `back-on-the-road` | a wheel leaves the road and comes back |
| `driving` | every half second: where the car is across the road, its lane and line, speed, pedals and what it is following |
| `pass-started`, `pass-done`, `pass-given-up` | the autopilot's passes |
| `pass-wanted` | a stretch where the autopilot wanted to pass and could not: why, from where (`at`) to where (`until`), for how long, and any other reason that came and went inside it |
| `crawled` | a stretch driven far under what the road allows |

`glisteel-diagnose` drives a world with the autopilot and no window and prints
what happened from the same marks: how the run ended and where, the pace, how
many of each mark, and how long each reason for not passing held.

```bash
glisteel-diagnose /tmp/world/tileset.json          # a baked world
glisteel-diagnose oval --traffic 6 --marks         # a scenario, every mark listed
glisteel-diagnose /tmp/world/tileset.json --seeds 5   # five sets of traffic
```

`--seconds` bounds each run (900 by default), `--pace` is how hard the
autopilot drives, and `--traffic` how many other cars (the road decides by
default). One run is noise: a lap is chaotic, so compare a change with
`--seeds`, which reports how many of the runs finished and a line for each.

The way of driving chosen from Menu → Driving is kept in `preferences.json`
under your own glisteel directory (`$XDG_CONFIG_HOME/glisteel/`, or
`%APPDATA%\glisteel\` on Windows), beside the track library and the times
table. `--control` outranks it for one run without replacing it. A file that
cannot be read is ignored, and one that cannot be written is logged and the
choice kept for the run.

### Taking a picture, twice the same

```bash
glisteel /tmp/world/tileset.json --autopilot --view chase --no-hud \
    --capture shot.png --capture-delay 6 --drive-seconds 22
```

renders one frame once the world has settled and exits. `--capture-delay` waits
for the world to stream in and `--drive-seconds` drives the car first, so the
picture is of a car going somewhere rather than of a standing start.

Both are a wall clock, which puts the car *near* a place rather than on it: how
far it gets in twenty-two seconds depends on how the frames fell. Two things
make the same command give the same picture:

- **`--capture-frame N`** captures on frame N instead of after a delay, and a
  frame count is where the drive has got to.
- **Replaying a recorded session** feeds the engine's clock the recorded frame
  times and puts the session's randomness back, so the drive plays out the same
  way it did when it was recorded.

```bash
OPENGLCONTEXT_TELEMETRY_REPLAY=sessions/doc-lap.jsonl \
  glisteel baked-world/tileset.json --size 1600x900 --view chase --no-hud \
  --autopilot --capture-frame 1297 --capture viaduct.png
```

Two runs of that write the same bytes. [sessions/](sessions/) holds the recorded
lap and the frames worth knowing in it; `OPENGLCONTEXT_TELEMETRY=<path>` is what
records a new one.

The default view is the driver's seat. A route is a thing you drive
*through*, and a forest read from seven metres up and behind reads as scenery
rather than as trees you are passing between. `c` cycles cockpit, chase and
bonnet; the chase view is what a player catching a slide wants. For the cockpit
view the player's own bodywork is left out of the frame — the eye is inside it —
and the interior and the canopy stay, because they are what that view is *of*: a
dashboard, a wheel that turns as you steer, and the road seen through glass the
light bends going through. The cockpit and bonnet views bank with the car, so on
a banked road the car stays square in the frame and the world tilts; the chase
view stays level.

## Getting it as a binary

The releases page carries two builds of each tagged version, neither of which
needs Python installed:

* **`glisteel-<version>-windows-x64.zip`** — unzip it anywhere. `glisteel.exe`
  drives, and `glisteel-bake.exe` beside it bakes a world to drive.
* **`glisteel_<version>_amd64.deb`** — installs the game and the Python that
  runs it under `/opt/glisteel`, with `glisteel` and `glisteel-bake` in
  `/usr/games`, and puts the game in the desktop menu. `apt install
  ./glisteel_*.deb` rather than `dpkg -i`, so that the OpenGL and X11 libraries
  it asks the machine for are resolved.

No world travels with either. A baked track is 22 MB and the four this
release carries are 90 MB together with the art they share, which is not a
wheel: the archives are attached to a GitHub release and fetched from the game.

The cars are a content pack as well (`glisteel/cars`). The package carries a
copy of them, which the game reads while that pack is not installed. Where
neither is present, the game asks before its menu to fetch the pack, showing
its size and terms, with a bar and a Stop button; closing that screen without
it leaves the game, since every car is drawn from that art.

Four tracks are on offer. **Tracks → Get more** says what each is, how big it
is and whose it is, and fetches the one chosen along with the art it shares:

| | | |
|---|---|---|
| **Ashdown** | 22 MB | 7.2 km lap; 895 m of viaduct, 289 m of bore |
| **Tidewater** | 22 MB | 7.3 km lap with the valleys flooded; 773 m of causeway |
| **Beacon** | 9 MB | 3.0 km hill climb, point to point; more than half inside the hill |
| **Steelbowl** | 5 MB | 1.7 km banked oval, nothing carried |

Each needs `glisteel/forest-art` (32 MB), which is the same art in every track:
it is downloaded once and unpacked under each track that needs it, since every
path inside a baked world resolves against that world's own root.
`OPENGLCONTEXT_CONTENT` points a packaged, offline or CI run at a local copy
instead, and nothing is fetched.

Building that content is one command, `./release-assets.py`: it bakes every
recipe, archives it, and writes a registry of the archives it built into
`dist/content/`. With `--push` it attaches them to the release the registry
names and writes `glisteel/packs.json`, the registry the game ships;
`--write-registry` writes that file without pushing. `--install` puts them
straight into this machine's store, which is how a content release is driven
before it is a release. `--install` keeps a pack that is already installed;
`--reinstall` replaces it with the one just built.

The bake captures each place's environment by rendering it, so the command
needs a GPU with an OpenGL 3.3 core context (a window or EGL); see
[glisteel-editor's Baking section](https://github.com/mcfletch/glisteel-editor#places-and-their-environments).
Each world's manifest records the date of this repository's last commit
(`SOURCE_DATE_EPOCH`, unless it is already set), so an archive rebuilt from a
tag has the digest the registry names.

Or bake your own, which is what [glisteel-editor](https://github.com/mcfletch/glisteel-editor)
is for:

```bash
glisteel-bake --output my-world --forest tiles
glisteel my-world/tileset.json
```

`--forest tiles` is what makes a world the binaries can bake: the default forest
is drawn with the tree art the [forest
demo](https://github.com/mcfletch/openglcontext-forest) packages, which is not
in either build, and `tiles` grows its trees from geometry instead.

### Building them yourself

Both builds are cut by a tag — `dist/v0.1.0a1` builds the distributions for
`0.1.0a1` and attaches them to a release — and the version in the tag has to be
the one in `glisteel/__init__.py`. Pushing to `main` builds nothing: these
artifacts are hundreds of megabytes. `.github/workflows/dist.yml` runs both, and
`workflow_dispatch` builds them from whatever is checked out without spending a
version number.

`packaging/` holds what either build needs:

| File | Holds |
|---|---|
| `requirements-stack.txt` | where the engine stack comes from, which is the one place either build says so |
| `entry.py` | the commands a bundle offers, and what each one runs |
| `glisteel.spec` | the PyInstaller bundle |

To build them by hand, in an environment with the game installed **not**
editable — PyInstaller follows import statements and cannot see through an
editable install's import hook:

```bash
pip install -r packaging/requirements-stack.txt . pyinstaller
pyinstaller packaging/glisteel.spec --noconfirm     # dist/glisteel/

uv python install --install-dir runtime 3.12
oglc-deb --project . --runtime runtime \
    --requirement packaging/requirements-stack.txt \
    --command glisteel --command glisteel-bake --output dist
```

Almost nothing about the engine is in the spec file: PyOpenGL and OpenGLContext
carry their own PyInstaller hooks, which PyInstaller finds by itself. `oglc-deb`
is part of the engine too. Both are documented in [Packaging an
application](https://github.com/mcfletch/openglcontext/blob/main/docs/packaging.html).

## What is where

The game is deliberately thin. Streaming, rendering, roads and physics belong to
the engine underneath, `OpenGLContext`, and what is here is
what makes it a *game*.

| Module | Holds |
|---|---|
| `world.py` | a baked world: its tiles, its physics, and the roads it carries |
| `car.py` | the car — its body, its wheels, and how it is drawn (the *art* is generated: see below) |
| `vehicle.py` | the car's vehicle in the physics service, read the way the race reads a car |
| `models.py` | which model is which, and the names the game drives one by |
| `tools/cars.py` | the Blender script that **generates** the hero car, its wheels and all five traffic vehicles |
| `reflections.py` | what the car reflects, and how that follows the road |
| `camera.py` | where the player watches from |
| `garage.py` | the cars on offer, and a car from an installed vehicle pack |
| `driver.py` | the autopilot: pure pursuit, a speed the corner allows, and a stand-in that drives through the controls |
| `race.py` | lap timing that a shortcut does not fool, and leaving the road |
| `run.py` | which part of the race this is, and what it lets through to the car |
| `assist.py` | the steering the game puts in while the player is not steering |
| `schemes.py` | the ways of driving, and the switch between them |
| `zone.py` | the road as somewhere to be: its width, its lanes, and which way they go |
| `lighting.py` | what lights a bore, and what the car carries into one |
| `tracks.py` | the worlds a player can choose between, and where their files live |
| `records.py` | the best times driven on each track |
| `menu.py` | the screens around the outside of the race |
| `hud.py` | what the driver is told, and where on the screen it goes |
| `session.py` | the run: the loop, the clock, and the rules about both |
| `scenarios.py` | small pieces of road to drive, for testing and for tuning |
| `scripted.py` | a drive written down: which controls are held, and when |
| `trace.py` | what a drive did, as numbers, and the measures over them |
| `game.py` | the window, the keys, and what is drawn |

**No vehicle in this game is hand-modelled — every one is generated by a Python
script.** The player's car, its two wheels and the five traffic vehicles are
seven assets out of one run of `tools/cars.py`. Change what a car *looks like*
and the change belongs in that script, not in a `.blend` and not in the
scenegraph; the `.glb` files are build output. What the game may legitimately do
at mount time is place a generated model relative to the physics body, which is
what `CarSpec.mass_drop` is.

The car is a model, and so is everything else on the road. The vehicles in
`glisteel/assets/cars/` are ours, built by `tools/cars.py` — a Blender script
that writes `models/cars.blend` for editing and the `.glb` files the game
loads. Each carries its bodywork, its interior and its glass as three named
subtrees, and the player's car carries the travel of its steering wheel as an
animation clip the game poses at whatever fraction of lock the front wheels are
actually turned to. The canopy is refractive glass
(`KHR_materials_transmission`, with a thickness to bend the light through), so
the cabin you see through it is the cabin that is there. A model that will not
load leaves the car drawn from primitives and the game running: art is not
rules. To rebuild them:

```bash
/workspaces/OpenGL-dev/.venv-bpy/bin/python tools/cars.py   # any bpy-capable interpreter
```

A car reflects where it is. Painted metal is almost entirely its
surroundings, so a car lit by a bare sky gradient reads as a toy however
carefully it is modelled. The road already knows what it is running through —
its structures say where the bores and the bridges are, and everywhere else is
forest — so `reflections.py` hands the renderer a small panorama of that place:
a canopy overhead with sky broken through it, a bore with a lit portal fore and
aft, open sky over a treeline on a viaduct.

And it arrives over a stretch of road rather than at a line. A portal is a
line on the ground and the light does not change on it: coming out from under
the canopy the daylight arrives over the length of the approach, and going in
the shade closes over the car. So what the renderer is handed is the *mixture*
of places within 90 m — `mix_at` weights them by how near each is, `blended`
sums the panoramas in those proportions — and the engine's IBL probe is rebuilt
when that mixture has moved the light by a tenth. A handful of rebuilds over a
crossing, rather than one at the portal that changes the brightness of the whole
scene in a single frame. This environment lights the scene and not only the car,
and a forest and a viaduct differ by more than three times in how much light
they carry.

The road comes with the world. A pile of triangles does not say where a
track goes, so the baker writes the centreline, the cross-section, the lean of
each corner, how much wider it is where there is room to pass, and the
structures into the tileset's `extras` and the game reads them back. A
figure the world gets wrong (a width that is not a number, a section missing a
lane count) is logged and takes its default, so one bad value costs that value
rather than the world. A best lap that is not a finite, non-negative time is
not kept.
That is what puts the car on the grid, points it the right way, times
the lap, steers the autopilot, and — because it is a road and not a pile of
triangles — decides what is under the wheels.

The lap is not the same road all the way round. Its corners are drawn from
a mix, so there is a hairpin to brake hard for and a sweeper to carry flat as
well as a good many corners of the road's own kind — and everything else about
each stretch follows from the corner it is on and the land it crosses. A slow
stretch keeps the ground's own shape underneath it, where a fast one is ironed
flat; a hillside is climbed rather than stood off on an embankment; the bends a
driver most needs to see the exit of are the ones the trees are cut back from;
and the long climbs are built wide enough to get past whatever is labouring up
them. A lap laid out to one figure for everything is a lap you learn once.

Corners are banked, and the car feels it. A superelevated corner leans into
the turn, so part of the car's weight does the work of holding it on the line
and the tyres have that much less to find; the same corner is worth appreciably
more speed than it would be flat. It is road banking rather than an oval's —
one in ten at the steepest, taken up over the approach — and it is in the
collider as well as in what is drawn, because a flat surface under a leaning
road is a road the car falls through on the inside of every corner. Where a car
sits across the carriageway, which side of the crown it keeps and what its sign
says all follow the lean.

A deck has an edge, and the edge holds. Beside a bridge or a causeway there
is nothing but whatever it was built to cross, so the barrier those are drawn
with is in the collider as well — a solid wall along both edges, the drawn
barrier's own footprint taken to its full height. Drawn and not collided with,
it keeps nothing on anything: a car that runs wide goes through the railing and
off into the valley. A bore gets none, since what is beside a tunnel is the
hillside it is driven through.

What the car drives on is built here, not read off the tiles. Tile geometry
is level-of-detail geometry: two resolutions of one curve are the better part of
a metre apart, and a surface that steps under the wheels at a hundred and thirty
is a wall in the middle of an open road. So the carriageway is swept from the
centreline and the ground is cut from the landscape's own height field, each in
chunks held near the car. Nothing streams underneath it.

A chunk is cut out of the one road rather than built as a road of its own: the
frame a cross-section is swept along at a point comes from the points either
side of it, so the frames are worked out once for the whole centreline and each
chunk takes its slice. Two chunks meet exactly, and a circuit's seam — where the
start line is — is no different from anywhere else on it.

The grid is measured, not remembered. Where the car is stood at the start of
a race is a ray cast at the road under the start line, asked again for every
race rather than kept from when the world was opened: the world streams, so what
is under the line on the third race need not be what was under it on the first.
The ray looks past the car itself, so a car already parked there is not what the
next one is stood on top of.

The road warns you, in Ontario's language. A generated road knows its own
curvature, its own grade and where its tunnels are, so the signs beside it are
worked out from the alignment rather than placed by hand: a bend tighter than
the design speed allows, a dip, a crest, a bore ahead. Each is a black symbol on
a yellow diamond and stands a stopping distance before what it is about.

A bend's sign says how fast it is worth. The road works out what its own
radius and lean will hold — `sqrt(g · r · (grip + bank) / (1 − grip · bank))` —
and the tab under the diamond carries
60% of it, rounded down to 10 km/h, because a plate carrying the limit is a
plate that is wrong for a wet road or a cold tyre. **And the road is posted**:
`MAXIMUM 80 km/h` on a white plate, repeated every 1500 m, skipping anywhere a
warning already stands.

And there are things to hit. Boulders lie on the verges and in the trees
either side, close enough that a car leaving the road meets one. They come out
of the tileset rather than out of the tiles, so a rock is solid whether or not
the tile it is drawn in happens to be loaded.

Leaving the road ends the run. A forest road is as wide as it is and the
forest starts at the verge. A wheel on the grass loses most of its grip and picks
up drag; a car that stays off for a couple of seconds is mired, and one that goes
a long way off is gone. `r` puts it back on the grid.

The lap has a line. A chequered banner on a beam spans the road where the
lap begins and ends, with a chequered line painted across the tarmac under it,
so the timer turning over is something a driver saw coming. Its two legs are
solid: clip one and the run ends the way hitting anything else does.

The world says where that line is, as a distance along the centreline, and
it is where the car is stood on the grid and where the clock turns over. A world
that names none begins where its centreline does.

There is a map. The whole circuit, bottom left, with the car on it and the
traffic marked, so a driver knows what is round the next bend and how much of
the lap is left.

`--traffic` puts other people on the road. They drive at the road's own
posted limit, keep their own side, and decide for themselves: a car brakes for
something its driver can see and you cannot, or pulls off the road altogether.
None of them will drive through the car in front, and that includes yours -- a
car on the grid is a car in the road. They are placed and driven by distance
along the course rather than simulated as vehicles, which is why there can be
eight of them for nothing measurable.

Meet one head-on in its own lane and its driver gets out of your way. Not a
lane change — a driver with a second or two does not signal and ease across at
a metre a second — but a swerve for the verge and whatever is past it, braking
the whole way, and back on the road a few seconds later. That is the manoeuvre
a two-way road exists to make possible: the lane you overtake in is the lane
somebody is coming down.

A car coming up from behind is an overtake, not a threat. A driver being
caught expects to be passed, and at sixty-five km/h over they are on the bumper
by the time the mirror has been looked at — so a car being caught holds its
line, which is what stops traffic spending the lap in the ditch. Nor does a car
in the *other* lane react, which is every oncoming car on an ordinary lap.

It does not always work. A driver takes a beat to
get from seeing you to moving the wheel, and the car then has to gather itself
against the grip it has — so somebody who sees you at four seconds is clear
long before you arrive, somebody who sees you at one has not moved when you get
there, and in between is a swerve that half works.

Which way they go is what kind of road it is. A closed course is a circuit
and a circuit is raced one way round; an open road carries traffic both ways.
It matters because passing on a two-lane road means using the lane the oncoming
traffic is in, and how much road that takes grows with speed: getting by an
80 km/h car at 200 needs the best part of half a kilometre of clear road, which
is further than any bend allows a driver to see. A race on a circuit is a lane
change, and is not judged as the other manoeuvre.

How many of them there are is worked out rather than picked. A car lives
from the far edge of the reach in front to the far edge behind, and one is put
out the moment one goes -- so how often the racer catches one is how long a car
lasts divided by how many are out there. `cars_for()` turns "one to pass every
ten seconds" into a count for the speeds actually in play; `--traffic` overrides
it, and `--traffic 0` is an empty circuit, which is what a timed lap is.

They join the road out beyond where it is drawn, in a band at the edge of
the reach, and drive in from there. A car placed any nearer is a car that was
not there a moment ago, which is a pop-in to look at and a lie to anyone
deciding whether the road ahead is clear.

They ride the road's own surface, at the height its centreline runs at,
leaning with it and dropped by whatever camber the lean leaves at the distance
across they keep -- through a bore, over a deck and on the ground alike. One
pulled off stands with its outer side on the edge of the verge, overhanging the
carriageway by the part of the car the 1.7 m of shoulder and verge cannot hold.

Nobody leaves a road that is carried. A bore is lined at the road's edge and
a deck or a causeway carries a parapet there, so there is no verge on one to
pull onto and nothing past it but the hillside or the water the structure was
built to cross. A driver inside a bore or out on a viaduct has no turning, gate
or lay-by to stop at and goes on driving; one that has to get out of somebody's
way there brakes and moves over as far as the carriageway allows. Otherwise a
car that pulled off stands in the wall, which is what a player sees for as long
as the structure lasts.

The steering keys wind a wheel on and off. Left and right are a key each, so
the raw input is full lock or none; held straight to the car that is a spin at
speed. The keys drive a wheel that eases toward the held lock and back to centre
instead, so a tap is a nudge and a hold builds to lock.

And the lock the front wheels reach falls with the square of the speed. Full
lock is a car park — five metres of turning circle — and the same input at a
hundred and fifty is a request for a corner no tyre will hold. Falling this way
(`steer_falloff_speed`, in the engine's `VehicleTuning`), what full lock asks for
settles at about two g rather than growing with the speedometer: the turning
circle is 5 m standing, 10 m at thirty-six km/h, 49 m at a hundred and ten, and
87 m flat out. A touch of a key at speed is a lane change, and the same touch of
the other key puts the car back.

`--mouse` steers with the pointer:
where it is across the window is where the wheel is, the way mouse-look turns a
head, and it gives a position rather than a rate. The keys override the pointer
while one is down.

The drivetrain is electric. All of the force from a standstill and constant
*power* from twenty-one metres a second on, so the pull falls away as the speed
rises rather than shoving as hard at a hundred and sixty as at thirty. Four
hundred and twenty kilowatts in something that weighs 1180 kg: a hundred in
under two seconds, a hundred to a hundred and sixty in two, and half a g still
in hand at a hundred and forty -- which is what a pass is actually made of,
since getting by somebody is a speed difference built in the road you can see.
What decides the top speed is the air: a little under two hundred and eighty,
clear of the two hundred the circuits are laid out for.

The car is a vehicle of the physics service (`Physics.add_vehicle`): a
dynamic chassis on four wheels, each a ray cast down from its mount, a spring
pushing the body up off what it finds, and a tyre driving, braking and steering
at the contact, solved by the engine on its world thread every tick.
`glisteel/vehicle.py` holds it (`CarVehicle`). The car's tuning is stated in
newtons and car weights per metre (`CarTuning`, `car_wheels`) and mapped onto
the engine's settings by `VehicleSettings.from_tuning`; `CarSpec` adds one
setting of its own, the tyres' sideways grip at three quarters of the wheels'
`grip`: 1.43 g against the 1.52 g the car tips at, so steering, braking and
the handbrake together, at any speed on flat tarmac, end in a slide rather
than a roll.
Everything about how *this* car feels is in `CarSpec`.

Physics runs at a fixed 120 Hz and the controls are sampled inside that
loop, not once a frame. A steering loop that only runs when a frame is drawn is
a controller at the frame rate, and on a slow frame it holds full lock for a
quarter of a second and puts the car on its roof.

The world is stepped by OpenGLContext's `Physics` service, inline, with `tickHz`
120, `maxCatchUp` 0.1 and no scenery colliders (`glisteel.world.physics_definition`).
In the game it is the window's own service, `context.physics`: the context's
frame steps it after `OnIdle`, and the window finishes the run's frame from a
render-queue frame function added after it (`Session.finish_frame`). A world
built with no service makes a standalone one (`standalone_physics`), which holds
no GL and needs no window, so `trace.drive`, `glisteel-diagnose` and the tests
advance it with `Session.advance`: the service's frame, whole steps with the
rest carried to the next frame, then `finish_frame`. The run's rules are the
service's step handlers: the driver, the race clock and the car's forces run in
`before-step`, and the crash and bump reads run in `after-step`, on the step that
made the contact. Inputs the car is given in `before-step` drive that tick.

What the car meets is bodies of the service, each with a `Body` handle, so a ray
answers with the body it hit and a recorded session journals their collisions.
The road, the ground, the boulders and the loose stone are the engine's collider
sources (`RoadColliders`, `HeightFieldColliders`, `PropSource`), streamed in and
out around the point `RaceWorld.stream` was last given. Each traffic car is a
kinematic body of the service. The car's chassis is a dynamic body of the service
too (`Car.chassis`).

The race names no engine: it runs on the engine's default, Jolt. The car, the
traffic and the road are bodies of the one world, and the race uses nothing but
the service's handles.

## How fast it runs

Measured in this container on an RTX-class GPU, driving the autopilot, twenty
seconds each:

| World | Instances per tile | 1000×560 | 1920×1080 |
|---|---|---|---|
| 2048 m, depth 3, no trees | 0 | 147 fps | |
| 2048 m, depth 3 | 40 | 111 fps | |
| 2048 m, depth 4 | 24 | 74 fps | 57 fps |
| 2048 m, depth 4 | 240 | 61 fps | |

The shipped 4096 m world — 575k trees, ground cover, and a shaded canopy —
drives at 62–80 fps at 1080p on the same machine, an autopilot lap of 3:32 over
8.3 km.

The vehicles are a few thousand triangles against half a million trees, and
where the world sets the frame rate they do not show up in it at all. Where it
does not — the driver's own view, which pulls in far less of the world than a
camera seven metres up — ten traffic vehicles cost a few milliseconds a frame,
because each is its own copy of a model so that each can be painted its own
colour.

The frame rate is set by how much of the world is on screen and how finely it is
drawn. `--sse` trades sharpness for speed (higher is coarser); a shallower world
(`glisteel-bake --depth 3`) draws fewer tiles.

At 1080p a frame is about 10 ms of drawing, 5 ms of physics and 3 ms of
everything else. Getting there took four things, each in the engine underneath
rather than here: a glTF instancing node became *one* scenegraph node holding
every placement instead of one per tree; the same image loaded by a hundred
tiles became one texture, so the hundred draws it forced became one; a car's
four wheels are cast into the world together rather than one at a time; and a
landscape's bodies are no longer asked every step whether they have moved. The
rest of the way to 60 fps at 1080p is §I of
[GLISTEEL-WORLD-AUTHORING.md](https://github.com/mcfletch/openglcontext/blob/main/plans/GLISTEEL-WORLD-AUTHORING.md).

## Developing

```bash
pip install -e ".[dev]"
pytest
```

The suite runs headless and without a window: a car is numbers, a lap is
numbers, and a camera is numbers. `tests/test_driver.py` puts a real car on a
real circuit and asserts that the autopilot gets round it.

A drive is driven once. Most of what the suite costs is simulated seconds --
a minute of an open road is a minute of physics whatever is asked about it -- so
a run that several tests ask different questions of is made once and shared.
`tests/test_feel.py` remembers a scripted drive by its arguments (a fixed step, a
script and no traffic make it deterministic, and a `Scenario` compares as the
description it is); `tests/test_standin.py` drives one watched lap and writes
down what happened at each mark. Where the shared thing is *mutable* -- a live
`Session` -- the readings are taken in the fixture and the numbers are what the
tests get, so no test can be changed by the one before it.

`tests/support.py` holds what the tests make up and none of them is about: a ring
or a straight centreline, how long one is, and `counting(owner, name)` for the
tests that assert how often a frame asks something.

The run is separate from the window. `Session` holds the game -- fixed-step
physics with the controls sampled inside it, the camera, the lap timing, and the
rules about leaving the road and getting stuck -- and imports no OpenGL. A
world built with no service has a standalone `Physics` service
(`world.physics`), with no window or context either. Build one, advance it a
frame at a time, and read it back:

```python
from glisteel import scenarios
from glisteel.session import Session

session = Session(scenarios.chicane().world())
for _ in range(600):
    session.advance(1.0 / 60.0)
print(session.readout().speed_kph, session.timing.current)
```

`game.py` is the window around that: it builds a session, hands it the keyboard,
points the view where the session says and draws the result.

### The race has parts

A race is not one long moment of driving, and `Run` is which part of it is
happening. Each part decides two things -- what reaches the car, and whether the
lap clock runs:

| | the car | the clock |
|---|---|---|
| `countdown` | held on the grid, brake down | stopped |
| `racing` | everything the driver asks for | running |
| `finished` | brought to a stop | stopped |
| `ended` | brought to a stop | stopped |

The start rig is five lamps a second apart, holding for 1.4 s with all five lit
and then going out -- 6.4 s from the grid to the green. `--laps` is how many
laps the race is, one by default, which is what a timed lap is; `--laps 0`
drives on with no finish. A run that is over stays over: the car is not picked
up and put back on the road, because a race that has ended and a car still being
driven round the circuit are not both true. `r` puts the car back and carries
on, `n` starts a fresh race from the grid.

```python
from glisteel.run import Run

run = Run(laps=3)
run.update(1.0 / 120.0, laps=len(session.timing.laps), ended=session.ended)
throttle, brake, steer = run.allow(*whatever_the_driver_asked_for)
```

A scripted drive (`glisteel.trace.drive`) begins at the green light: what it
measures is the car, and a start sequence in front of it would put every hold in
the script six seconds later than it reads.

### What ends a run

Three things, in `glisteel.race`. Two are about where the car is: off the
carriageway for `PATIENCE` seconds (2.5 — long enough to slide a wheel wide and
gather it up) ends it *mired off the road*, and getting `LOST` road-widths from
the centreline ends it *off the road* the moment it happens, because there is no
gathering that up.

The third is hitting another car. **A crash is contact**, asked of the physics
rather than worked out from how near two cars are: they touched or they did not.
How hard is the speed the two were closing at along the contact when they met,
and above `SURVIVABLE` (9 m/s) the run ends with `HIT A CAR`. Below it, a car
brushed at walking pace or caught up to and nudged is a scrape, and the race
carries on.

Both go in the journal. What ends the run is written as `crash`; a contact
driven away from is written as `hit-a-car`, at most one line per touch, and both
carry the same facts — how hard, which car, which side of the road each of them
was on, whether it was coming the other way, and whether a pass was under way.
Contact with anything that is not a car is `hit-the-world`. So a recorded lap
says what the car met whether or not the rule above ended it.

Two things follow from asking the physics rather than the geometry. The speed is
the one between the *pair*, so a car ahead doing 100 km/h that you touch at 105
has been hit at five, not at a hundred and five. And the reading is taken inside
the fixed physics step, on the step that made the contact: an `after-step` hook
of the physics service reads the vehicle's heaviest blow of that step
(`Vehicle.impact`) through `Car.struck`, which answers the `Body` struck. Resolving
a contact cancels the velocity that measures how hard it was, so read a step
later a square-on impact measures as nothing while a glancing one measures
almost undiminished, and whether a crash registered would come down to where the
frames happened to fall.

### Steering, and what the game does about it

A keyboard says a key is down or it is not, and a real driver's hands say a
great deal more than that. Two things bridge the gap:

The wheel winds. A key does not put the car on full lock; it moves the wheel
toward that lock at `WIND_ON` (0.9) of its travel a second, so a tap is a nudge
and a hold builds. The rate is deliberately slower than the shortest input a
player can give, which is one frame — at ten frames a second that is a tenth of
the wheel.

The game straightens what the player is not steering. Between the deliberate
inputs, a real driver puts in a continuous small correction holding the car on
the line, and a keyboard cannot express it. Without that, every tap is a
*permanent* change of direction: the wheel centres, the car keeps the heading,
and it crosses the road until the road runs out. A crowned road does the same
thing more slowly and in one direction, since the surface falls away to each
side so that it drains. So with nothing held, the wheel is put where it needs to
be to hold the car on the line it is on (`glisteel.assist`).

The line is the player's. Whatever the car is on when the wheel is let go is
what gets held, drawn back inside the carriageway's edge by half a car and no
further. Steering out and letting go is how a lane is changed, and the aid then
holds the new one — which is what makes a pass something you can hold rather
than something you fight the wheel through. An aid with a line of its own, the
middle of the road or the middle of a lane, pulls the car across the road under
a player who put it somewhere else on purpose.

`--assist` is how much of that correction is used, and it is the steering
difficulty dial: **0 hands the car back entirely** and is the car as the physics
has it; 1 holds the line for you. What a 0.3 s tap — about the shortest input at
the frame rates a full world runs at — leaves behind, driven flat out on a
straight:

| speed at the tap | `--assist 0` | `--assist 0.55` |
|---|---|---|
| 32 km/h | 6.2 m off the line | **0.4 m** |
| 86 km/h | 7.0 m off the line | **0.4 m** |
| 86 km/h, 0.6 s hold | 16.5 m | **2.2 m** |

The carriageway is 7.2 m wide. With the aid on those are where the car *settles*
and stays; without it they are where it had got to by the time it stopped, still
crossing the road.

### Lights, and the eight of them there are

A renderer binds eight lights in a frame and a tunnel has one every
twenty-five metres, so a bore is lit **twice**:

- **The lining lights itself.** The pool each luminaire throws is baked onto its
  vertices when the world is built, so the whole length of a bore is lit at any
  distance and costs nothing to draw.
- **The few fittings the car is among become real lights.** That is what the
  lamp positions in the tileset's `extras` are for: a car under a lamp has no
  idea it is under one, and a baked pool cannot tell it. Each is dimmed by how
  far off it is (`Luminaires.burning`), so a fitting is already out by the time
  it stops being one of the nearest and the next one arrives dark — bound and
  dropped at full strength instead, and a bore twenty-five metres a lamp is a
  bore that flickers its whole length. They are dim rather than bright for the
  same reason the lining carries its own pool: anything a real light adds to the
  walls is that lamp counted twice.

The budget divides two for the sun and its sky fill, four for the luminaires,
one for the headlights — seven of eight, with one left for whatever a world
wants next. `--no-headlights` drives without them; they come on where it is
dark, which in this world means inside a bore.

### What it sounds like, and where the sound comes from

Nothing is a recording. A GLinting Steel car is an EV, and an EV's noise is
three things a physics step already knows: a motor whine whose pitch is the road
speed, tyres whose hiss is how fast they are rolling and whose roar is how much
they are scrubbing, and wind that goes as the square of how fast the body is
being pushed through the air. Each is an `omi_audio.synth` clip — a tone with a
harmonic series, and noise with the top or the bottom taken off — played round
and round with its gain and its playback rate written every frame.

So the car's sound ships in the wheel at the size of the code that makes it,
with no licence, no attribution and no download. Only the world's ambience —
birdsong, water — is recorded, and that is a content pack.

| | |
|---|---|
| Motor | pitch is road speed: one reduction gear and no clutch, so there are no shifts to hear. Quiet coasting, loud under power |
| Tyres | rolling with speed, and **scrubbing much louder** when the car lets go. Silent with the wheels off the ground |
| Wind | speed squared, which is most of what makes speed feel like speed |
| Impacts | every contact with a car, and each blow against a parapet, portal or tree hard enough to write down, at the closing speed the physics measures. A scrape is quieter than a crash, and a nudge at walking pace is nothing |

It reads the car rather than being told about it. The engine reports each
wheel's `slip` — the sideways speed at the contact patch — for its own reasons,
and it is the number a game makes tyre noise from. Nothing here is
scripted to a lap or hung off an event, so the car sounds like whatever it is
actually doing, including things nobody wrote a case for.

Which also bounds what it can tell you. The tyres hold without slipping up to
their friction, so slip stays near zero until a tyre breaks away. Averaged over
the four wheels, a clean lap peaks at 0.14 m/s, and a held turn at full lock
from 30 m/s settles at 0.15, since the lock at that speed is 3 degrees and the
tyres hold it. Turning in at full lock from 30 m/s peaks at 0.59, and flicking
lock to lock at 30 m/s runs at 0.43. The scrub comes in from 0.2 m/s and is
full at 0.8 (`glisteel.sound.TUNING`), so what you hear is the car **letting
go**, not a warning that it is about to.

Every gain is rate-limited: full scale takes `SETTLE` seconds, because one wheel
catching a kerb changes slip by metres a second between two frames and a gain
that jumps is a click. The emitter is `global` rather than placed — the listener
is *in* this car, and panning the driver's own motor across their head as the
car turns would be wrong.

`OPENGLCONTEXT_AUDIO=0` turns it off, and a machine with no sound device plays
the game unchanged: the nodes traverse, there is no engine, and nothing sounds.

### Tracks, and the times driven on them

Starting the game with no arguments is a reasonable thing to do: with no world
named on the command line it offers whatever is in the library, and with exactly
one world in it, drives that.

A world is a directory of tiles plus a `world.json` manifest beside them, which
`glisteel-bake` writes: what the world is called, how long its road is, how much of
that is viaduct, bore and causeway, and which picture shows it. The library is
every such directory under

```
$XDG_CONFIG_HOME/glisteel/tracks/      # or %APPDATA%\glisteel\tracks on Windows
```

which is `OpenGLContext.userpaths` — the same rule the engine's settings and
asset cache follow. Bake into it and the game offers it:

```bash
glisteel-bake --output ~/.config/glisteel/tracks/ashdown-forest --seed 11
glisteel-bake --output ~/.config/glisteel/tracks/beacon-hill --seed 23 --extent 3072
glisteel                       # both are offered, by their own pictures
```

A track takes its own picture. `glisteel <tileset> --picture` drives the
world, photographs the car on it from behind, and writes the picture's name into
the manifest, which is what the chooser then shows.

Best times are kept per track in `times.json` beside the library — five per
track, quickest first, with the day each was driven. A lap is offered to the
table when a race finishes and the table answers where it came, which is what
the finish screen says.

```python
from glisteel.records import Records
table = Records()
table.offer('ashdown forest', 239.407)     # 1, if it is the quickest so far
table.save()
```

Whoever is driving is a `Controller` -- one method, handed the session and
the length of the step, answering with the throttle, the brake and the wheel.
The autopilot is one, `KeyboardDriver` is one, and so is anything a test
scripts. Setting `session.driver` mid-run hands the car over.

### Scenarios

A scenario is a few hundred metres of road with one question in it -- does the
wheel come back to centre, does the car stay on the deck through a chicane, does
it get over a crest with its wheels down -- built in the time a test can afford.
Everything in one is the real thing: the same `Course` a baked world hands over,
the engine's own swept carriageway collider, and a height field cut into chunks
the way a field world's ground is. What is left out is the drawing, which is
what makes one cost milliseconds rather than seconds.

| Scenario | Road | What it is for |
|---|---|---|
| `straight` | 400 m, level | steering feel, centring, top speed, drag |
| `verge` | a straight with boulders either side | surfaces, being mired, hitting something |
| `sweeper` | 120 m radius | steady-state cornering, holding a line |
| `chicane` | a left and a right | transient response, catching a slide |
| `hairpin` | a straight into 28 m radius | braking, and what the car does at the apex |
| `crest` | a rise the road goes over | whether the wheels stay down at the top |
| `dip` | a hollow it runs through | the compression at the bottom |
| `circuit` | 800 m closed | laps, sectors, the map, and traffic |

```python
scenarios.named('crest').world(traffic=4)   # a world to drive it in
```

### Driving to a script, and measuring what happened

A player's input is a square wave — a key is down or it is not — and what makes
that feel like a car is everything between the key and the road. `Script` writes
a drive down and replays it through the same `KeyboardDriver` the window fills,
so the wheel winds on and centres exactly as it does for a person:

```python
from glisteel.scripted import Script
from glisteel.trace import drive

trace = drive(session, Script.parse('throttle 0..12; left 6..6.15'), seconds=12.0)
print(trace.report())
```

`drive` records a row for every physics step — where the car was, what the driver
asked for, where the wheel and the front wheels were, where the camera looked,
how far off the line it ran — and returns it as numpy columns. Recording at the
step rather than at a frame rate is what makes the same script give the same
numbers twice; passing `step=1/60` is how a measure is shown not to depend on the
frame rate.

| Measure | Is | In |
|---|---|---|
| `steering_rate` | the quickest the wheel moved | wheel units a second |
| `time_to_centre` | how long the wheel took to come back to straight | seconds |
| `camera_yaw_rate` | how fast the view swings | radians a second |
| `camera_yaw_jerk` | how sharply that swing changes | radians a second squared |
| `camera_bounce` | the eye's vertical acceleration | metres a second squared |
| `lateral_g` | the hardest the car cornered | g |
| `heading_change` | what a steering input actually bought | degrees |
| `worst_off_line` | the furthest it ran from the middle of the road | metres |

The noisy ones are read at the 95th percentile rather than at their peak, because
what a driver feels is what happens nearly all the time and not one step of one
bump. `tests/test_feel.py` writes budgets against them: each test is a drive
somebody complained about, and the ones marked `xfail` are the defects still
open — see `plans/GAMEPLAY-TEST-HARNESS.md`.

## Licence

BSD-3-Clause; see [license.txt](license.txt).
