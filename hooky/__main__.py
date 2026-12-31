"""Keep ``python -m hooky`` available for existing installations."""
from pivocut.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
