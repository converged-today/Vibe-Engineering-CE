"""Executed by Abaqus Python in an isolated working directory."""

import json
import math
import sys
from pathlib import Path


def main() -> None:
    from odbAccess import openOdb  # type: ignore[import-not-found]

    if len(sys.argv) == 1:
        Path("odb.ready").write_bytes(b"ok")
        return
    db = openOdb(path=sys.argv[1], readOnly=True)
    try:
        step = db.steps[list(db.steps.keys())[-1]]
        frame = step.frames[-1]
        fields = frame.fieldOutputs
        u = fields["U"].values
        if not len(u):
            raise ValueError("No displacements")
        result = {
            "nodes": len(u),
            "max_u": max(math.sqrt(sum(float(x) ** 2 for x in v.data)) for v in u),
            "frame": frame.frameValue,
        }
        if "RF" in fields:
            values = fields["RF"].values
            if len(values):
                result["reaction"] = [
                    math.fsum(float(v.data[i]) for v in values)
                    for i in range(len(values[0].data))
                ]
        Path("metrics.json").write_text(
            json.dumps(result, allow_nan=False), encoding="ascii"
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
