"""Abaqus/CAE startup script. Only open the prepared copy in our working directory."""

import os

import visualization  # type: ignore[import-not-found]  # noqa: F401
from abaqus import session  # type: ignore[import-not-found]
from abaqusConstants import (  # type: ignore[import-not-found]
    CONTOURS_ON_DEF,
    INVARIANT,
    NODAL,
)

output = session.openOdb(name=os.path.abspath("result.odb"), readOnly=True)
viewport = session.viewports[session.currentViewportName]
viewport.setValues(displayedObject=output)
steps = list(output.steps.keys())
viewport.odbDisplay.setFrame(
    step=len(steps) - 1, frame=len(output.steps[steps[-1]].frames) - 1
)
viewport.odbDisplay.setPrimaryVariable(
    variableLabel="U", outputPosition=NODAL, refinement=(INVARIANT, "Magnitude")
)
viewport.odbDisplay.display.setValues(plotState=(CONTOURS_ON_DEF,))
viewport.view.fitView()
