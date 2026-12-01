# NeoMissile

2D missile guidance and interception simulator in Python and Pygame, based on [Proportional Navigation](https://en.wikipedia.org/wiki/Proportional_navigation) and expanded from [ProNav2D-Pygame](https://github.com/phillipfu96/ProNav2D-Pygame).

Uses 240 Hz RK4 integration with boost/sustain/coast motor stages, aerodynamic drag, seeker gimbal limits, and chaff/flare countermeasures.

![Interface](docs/screenshot.png)

## Running

Download `NeoMissile.exe` from [Releases](https://github.com/phillipfu96/NeoMissile/releases), or run from source:

```bash
pip install -r requirements.txt
python main.py
```

## Controls

- `Arrows` / `WASD`: Steer target (`Shift` for boost)
- `C`: Release chaff / flares
- `Space`: Fire defensive rounds (or pause outside manual mode)
- `Left-click`: Launch missile from cursor (or select track)
- `Right-drag` / `Scroll`: Pan and zoom
- `R`: Reset scenario
- `P`: Pause / resume
- `1`-`7`: Switch scenarios
- `Tab`: Toggle options panel (telemetry plots, guidance laws, physics sliders)

## Guidance Laws

`TPN` (True PN), `APN` (Augmented PN), `PPN` (Pure PN), `OGL` (Optimal Guidance), `ZEM` (Zero-Effort Miss), `LP` (Lead Pursuit), and `PP` (Pure Pursuit), including a 4-way comparison mode.
