// G4 for Node test runners (plan 9.3), the counterpart of g4_effects.py. Installed only in the
// validation image and preloaded through NODE_OPTIONS=--require, so it runs inside the very
// processes the package's test.sh starts.
//
// FACTORY_G4_ARGS: the first Node process (the runner's CLI) appends these words to its own
// argv (the random-order flags) and removes the variable, so worker processes never see it.
// FACTORY_G4_EFFECTS: the first process writes what the variant changed there, normalised to
// its effect: the Intl locale LANG gives, the time zone offsets, the terminal width.
"use strict";
const fs = require("node:fs");

const extra = (process.env.FACTORY_G4_ARGS || "").split(" ").filter(Boolean);
if (extra.length) {
  delete process.env.FACTORY_G4_ARGS;
  process.argv.push(...extra);
}

function effects() {
  const resolved = Intl.DateTimeFormat().resolvedOptions();
  return {
    LANG: resolved.locale,
    TZ: [
      new Date(2020, 0, 1).getTimezoneOffset(),
      new Date(2020, 6, 1).getTimezoneOffset(),
      resolved.timeZone,
    ],
    // What width-aware code gets: the terminal's, else COLUMNS (as Python's shutil reads it).
    COLUMNS: process.stdout.columns ?? (Number(process.env.COLUMNS) || null),
  };
}

const path = process.env.FACTORY_G4_EFFECTS;
if (path) {
  try {
    fs.writeFileSync(path, JSON.stringify(effects()), { flag: "wx" });
  } catch (err) {
    if (err.code !== "EEXIST") throw err;
  }
}

module.exports = { effects };
