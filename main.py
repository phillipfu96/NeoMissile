"""Entry point for AEGIS-PN 2D Missile Guidance & Interception Simulator."""

from __future__ import annotations

import Setup
from src.app import AegisSimulatorApp


def run() -> None:
    app = AegisSimulatorApp(
        width=Setup.WINDOW_WIDTH,
        height=Setup.WINDOW_HEIGHT,
        fps=Setup.MAX_FPS,
    )
    app.run()


if __name__ == "__main__":
    run()
