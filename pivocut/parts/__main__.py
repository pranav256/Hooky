"""Run the Pivocut story-parts workflow with ``python -m Pivocut.parts``."""
import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main(prog="Pivocut-parts"))
