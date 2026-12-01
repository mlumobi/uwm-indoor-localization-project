# URLive stationary TDoA hardware experiment

## Set up the test

1. Configure one main anchor, two side anchors, and one TDoA tag. Survey the three antenna phase-center coordinates in a common XYZ frame. Keep the anchors fixed and enter their node IDs, coordinates, map bounds, and surveyed tag antenna height in a dedicated dashboard layout. Use the [live dashboard instructions](../../../computer/TDOA.md#connect-a-main-anchor).
2. Mark five locations inside the anchor triangle. Use one near the center, one toward each of the three vertices, and one toward an edge. Measure each tag antenna XY position from the same origin. Keep the tag height and orientation fixed across runs. If calibrating timing offsets, use a separate measured position before these five trials and keep the offsets fixed.
3. Start the dashboard in live mode. Confirm incoming sync, all three anchors in the tag fix, and the expected tag ID. Copy `hardware-manifest.example.json` to a working manifest and fill in that ID.

## Record each location

Before testing, record the stationary tag at a separate surveyed calibration point. Run the calibration command below with that recording directory, tag ID, and measured XY in meters. The script uses the recorded tag height unless you supply `--z`. Omit `--write-layout` to display the offsets for manual entry.

```powershell
python -B computer/tdoa_calibrate.py "path/to/calibration-session" --tag-id 1001 --x 1.25 --y 0.80 --write-layout "path/to/calibrated-layout.json"
```

Use the new file with the dashboard's `--layout` option. Check the offsets at another surveyed point before recording the five trials.

1. Put the tag on its mark and wait until the dashboard has a stable stream of fixes. In **Settings**, start session recording and leave the tag in place for about 65 seconds before stopping. Save the session directory shown in the dashboard, along with the measured tag XY, in the manifest.
2. Repeat at each mark with a new recording. Keep the same layout and calibration.
3. If an independent transmitter log or counter is available, enter the number of blinks transmitted during the measurement window for each site. Leave `attempted_blinks` as `null` if the count is unavailable.

## Compute the poster metrics

From the repository root, pass the completed manifest to the analyzer. Session paths can be absolute or relative to the manifest.

```powershell
python Sprint/experiments/stationary-tdoa/analyze_hardware.py path/to/hardware-manifest.json | Set-Content path/to/results.csv
```

The analyzer uses the half-open window from 2 to 62 seconds after recording starts. Arrival time in `events.jsonl` selects the blinks. Tag ID, tag boot ID, and sequence match those blinks to the paired raw and filtered coordinates in `positions.csv`. Capture time after the window allows pending fixes to finish. The dashboard exports both coordinate pairs together for emitted fixes.

The CSV includes one row per site and stream, plus pooled rows. Precision is radial RMS scatter around each site mean. Pooled bias is RMS site bias weighted by valid sample count. RMSE and nearest-rank P95 use radial error from surveyed truth. Update rate is valid fixes divided by recording-window seconds. Success rate is valid fixes divided by tag transmissions and stays blank if the transmitter count is unavailable. Received gateway blink counts are reported separately.

Use the pooled precision, RMSE, and update rate on the poster. The existing `illustrative-*.csv` files describe the earlier simulation.
