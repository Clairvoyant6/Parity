"""Build the local, de-identified teaching CSV from a copy of ProPublica's source CSV."""

import csv
import sys
from pathlib import Path

source, destination = map(Path, sys.argv[1:])
with source.open(encoding="utf-8-sig", newline="") as handle:
    reader = csv.reader(handle)
    header = next(reader)
    pos = {name: header.index(name) for name in (
        "days_b_screening_arrest", "is_recid", "c_charge_degree", "score_text",
        "decile_score", "race", "sex", "two_year_recid",
    )}
    rows = []
    for row in reader:
        offset, recid, charge, category, score, race, sex, outcome = (row[index] for index in pos.values())
        if not offset or not -30 <= int(float(offset)) <= 30:
            continue
        if recid == "-1" or charge == "O" or category in ("", "N/A"):
            continue
        if score.isdecimal() and 1 <= int(score) <= 10 and race and sex and outcome in ("0", "1"):
            rows.append((race, sex, score, outcome))

with destination.open("w", encoding="utf-8", newline="") as handle:
    writer = csv.writer(handle, lineterminator="\n")
    writer.writerow(("race", "sex", "decile_score", "two_year_recid"))
    writer.writerows(rows)
print(f"Wrote {len(rows)} teaching rows.")
