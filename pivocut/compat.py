"""Read pre-rebrand settings without changing users' stored files."""
import os


def env(name: str, default=None):
    return os.environ.get(name, os.environ.get(name.replace("PIVOCUT_", "HOOKY_"), default))


def settings(values):
    result = dict(values)
    for key, value in values.items():
        if key.startswith("HOOKY_"):
            result.setdefault(key.replace("HOOKY_", "PIVOCUT_"), value)
    return result
