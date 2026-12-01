# NeoMissile

2D missile guidance and interception simulator written in Python and Pygame, expanded from [ProNav2D-Pygame](https://github.com/phillipfu96/ProNav2D-Pygame).

Simulates proportional navigation and related guidance laws with 240 Hz RK4 physics, boost/sustain/coast motor stages, aerodynamic drag, seeker gimbal limits, and chaff/flare countermeasures.

## Setup

```bash
pip install -r requirements.txt
python main.py
```

## Controls

- `Arrows` / `WASD` — Steer target (`Shift` for boost)
- `C` — Release chaff / flares
- `Space` — Fire defensive rounds (or pause outside manual mode)
- `Left-click` — Launch missile from cursor (or select track)
- `Right-drag` / `Scroll` — Pan and zoom
- `R` — Reset scenario
- `P` — Pause / resume
- `1`–`7` — Switch scenarios
- `Tab` — Toggle options, telemetry plots, guidance laws, and physics sliders

## Guidance Laws

Includes True PN (`TPN`), Augmented PN (`APN`), Pure PN (`PPN`), Optimal Guidance (`OGL`), Zero-Effort Miss (`ZEM`), Lead Pursuit (`LP`), and Pure Pursuit (`PP`), plus a 4-way side-by-side comparison scenario.
