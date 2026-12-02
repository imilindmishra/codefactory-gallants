"""Pytest plugin for G4, installed only in the validation image (never shipped).

Loaded with `-p factory_g4_effects` through PYTEST_ADDOPTS, it runs inside the very pytest
process the package's test.sh starts, and writes what the variant's environment actually
changed there to $FACTORY_G4_EFFECTS. Values are normalised to their effect, so two settings
that behave the same compare equal (LANG=C and LANG=C.UTF-8 both mean UTF-8 text in Python 3.12).

Standard library only: this file is copied verbatim into the image.
"""

import codecs
import json
import locale
import os
import shutil
import sys
import time


def effects() -> dict:
    return {
        "LANG": [
            codecs.lookup(locale.getpreferredencoding(False)).name,
            codecs.lookup(sys.getfilesystemencoding()).name,
        ],
        "TZ": [time.timezone, time.altzone, list(time.tzname)],
        # The width code that wraps output gets (shutil is what CLI libraries ask).
        "COLUMNS": shutil.get_terminal_size().columns,
        "PYTHONHASHSEED": [sys.flags.hash_randomization, hash("g4")],
    }


def pytest_configure(config) -> None:
    path = os.environ.get("FACTORY_G4_EFFECTS")
    if path:
        with open(path, "w") as out:
            json.dump(effects(), out)


if __name__ == "__main__":
    print(json.dumps(effects()))
