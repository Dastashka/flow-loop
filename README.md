# Flow Loop

Blender extension: insert edge loops that follow the surface curvature, instead of sitting flat
between their neighbours. Blender 4.2+ (tested on 5.2).

## Install

Download `flow_loop-x.y.z.zip` from [Releases](https://github.com/Dastashka/flow-loop/releases),
then in Blender: Edit > Preferences > Get Extensions > ⌄ > Install from Disk.

## Use

Edit Mode, select one or more edges, then:

- **Insert Flow Loop** (`Shift+Alt+E`): cuts loops across the selected edges and curves them to the surface.
- **Remove Loop** (`Ctrl+Shift+Alt+E`): select any edge of a loop and the whole loop is dissolved.
- **Set Flow**: curves edge loops you already have.
- **Space Evenly**: spaces the verts of a loop evenly along its curve. Open loops keep their ends.
- **Straighten**: puts an open loop on the line between its end verts, optionally evenly spaced.

All are in Mesh > Edge and in the right-click menu. Tweak them in the Adjust Last Operation
panel (`F9`); the last settings are remembered. The hotkeys can be changed in Preferences > Keymap.

Flow settings:

- **Tension**: how strongly the loop bends with the surface. 180 follows it; 0 is nearly flat; negative bends inward.
- **Iterations**: repeats the flow. Matters with several cuts side by side; one loop needs one.
- **Min Angle**: neighbours that turn sharper than this are ignored, so a loop next to a hard corner
  stays flat instead of bulging. 0 = off.
- **Stop at Sharp**: edges marked Sharp stop the curvature (on by default).
- **Blend Start / End**: fade the curvature in and out over this many verts at the ends of an open loop.
- **Mix**: blend between the old and the new position.

Works in multi-object Edit Mode. The result does not depend on vertex order, so symmetric meshes
stay symmetric.

## Credits

- The flow math is a port of *Set Edge Flow* from [EdgeFlow](https://github.com/BenjaminSauder/EdgeFlow)
  by Benjamin Sauder (GPL-3.0). For one loop the result matches EdgeFlow to 1e-7.
- The idea of inserting and curving in one step comes from
  [Neltulz Edge Curve Plus](https://github.com/Neltulz/Neltulz_Edge_Curve_Plus).

## Tests

```
blender -b --factory-startup --python-exit-code 1 -P tests/test_flow.py -- --edgeflow <path to EdgeFlow source>
```

`--edgeflow` is optional; with it the results are compared against EdgeFlow.

Build: `blender --command extension build --source-dir flow_loop --output-dir dist`

## License

GPL-3.0-or-later
