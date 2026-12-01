# Computer uplink TDoA dashboard

The main anchor broadcasts its clock over UWB and timestamps tag blinks. Side anchors timestamp those beacons and blinks, then forward both sets of observations to the main anchor over UWB. The computer receives the combined timestamp stream over Wi-Fi or USB, aligns the observations to the main anchor's clock, and estimates tag positions at a fixed height.

## Run the simulation

Select **Simulate tag** in the dashboard's **Tags** panel to show a moving demo tag alongside live tags. Drag its diamond marker or focus it and use the arrow keys to position it manually. It stays where you release it. Entering a danger zone creates a **Simulation** notification and an entry in the **Alarms** panel. Simulation alerts stay in the current browser tab. Select **Stop simulation** to remove the tag.

To simulate the full UWB processing pipeline without hardware, use the command below.

Use Python 3.10 or later from the repository root.

```sh
python computer/tdoa_dashboard.py --simulate
```

Open [the TDoA dashboard](http://127.0.0.1:8767/). It labels the input as **Simulation** and generates DW3000-style timestamps for two moving tags with independent anchor clock drift and 40-bit wraparound. **Load floor plan** overlays a local image fitted to the configured rectangle. Orient the image with +X right and +Y up. Its edges should match the surveyed map bounds. The browser keeps the image for the current page session.

Open **Settings** to start or end session recording. The session folder under `computer/logs/` contains `events.jsonl`, `positions.csv`, `timing.csv`, `zone-entries.csv`, and `layout.json`. The timing CSV records corrected arrival-time differences in nanoseconds, including two-anchor observations before 2D positioning is possible. The event log includes recent sync events to give replay clock context. `--log-dir` sets a different folder. To replay a session at its recorded pace, run:

```sh
python computer/tdoa_dashboard.py --replay path/to/events.jsonl
```

## Draw danger zones

Select **Draw danger zone**, enter a name, and click each turning point in order on the map. **Undo point** removes the last point. **Finish zone** closes and saves the polygon. Use **Save name** in the sidebar to rename a zone. The app saves zones locally by layout and mode, so simulation, replay, and live zones have their own files.

The first fresh position inside a zone triggers an alert, including when a tag is first seen there. Once a fresh position places the tag outside, a later entry can trigger another alert. Stale positions cannot trigger or reset an alert. The **Alarms** widget displays the latest 100 entries with the tag, zone, and local time. The app saves all entries to `tdoa-alarms-live.sqlite3` in the log directory even when session recording is off. Simulation and replay use their own alarm databases.

## Connect a main anchor

Set the [TDoA roles and UWB report slots](../firmware/README.md#uplink-tdoa). Join the main anchor's setup Wi-Fi from the computer and start the dashboard.

```sh
python computer/tdoa_dashboard.py
```

Open [the dashboard](http://127.0.0.1:8767/) and select **Settings**. The default gateway is `http://192.168.4.1`. Enter the main anchor's Node ID, map bounds, and tag height above the map datum in meters. Add the side anchors by Node ID. Enter surveyed antenna positions in map coordinates or select **Enter side anchors relative to main** to enter signed offsets from the main anchor's antenna in the same X, Y, and Z axes. Save the settings before placing tags on the map. The PC needs at least three synchronized observations per blink for a 2D fix. A fourth provides redundant observations.

The dashboard saves edits under `computer/logs/` by default. Use `--layout path/to/surveyed-layout.json` to load and edit a specific layout file. Saved danger zones belong to the selected layout.

For timing calibration, record the tag at a measured position and compare each side anchor's median `delta_ns` in `timing.csv` to the expected side-minus-main propagation time. Enter the difference in **Timing offset to subtract (ns)** for that side anchor. Check the same offsets at a separate measured position. The recorded `timing.csv` contains the time differences before this offset correction, so it can be reused for calibration. The dashboard applies a constant-velocity Kalman filter to accepted XY fixes. In new recordings, `x_m` and `y_m` contain filtered positions and `raw_x_m` and `raw_y_m` contain the position fixes before smoothing. Danger-zone checks use the unsmoothed accepted fix.

For USB, install `computer/requirements.txt` and choose the main anchor's serial device. Close other apps reading that port, including any TWR collector using it.

```sh
python computer/tdoa_dashboard.py --port COM4 --layout path/to/surveyed-layout.json
```

On macOS, pass the anchor's `/dev/cu.*` path. To override the Wi-Fi URL on launch, pass its base URL.

```sh
python computer/tdoa_dashboard.py --anchor-url http://192.168.4.1 --layout path/to/surveyed-layout.json
```

In live mode, watch for incoming sync events before placing the tag. The dashboard displays the last valid position and marks it stale at one second. The fit residual measures consistency with the geometry. Surveyed tag positions are needed to measure true accuracy.

## Firmware interface, version 1

The gateway groups receptions of each UWB transmission by beacon sequence or by `(tag, tag_boot, seq)` for a blink. It emits one finalized group per transmission after a bounded collection window, with the observations it received. Keep completed sync and blink groups in transmission order within a gateway boot. A batch may omit an anchor that missed the frame. Duplicate events are ignored by the PC.

USB sends one newline-terminated UTF-8 record per event at 115200 baud. Prefix event JSON with `TDOA ` and keep the record under 4,096 bytes. Other serial lines can carry diagnostics. Examples:

```text
TDOA {"v":1,"type":"sync","gateway_boot":43,"seq":10,"tx_ticks":128000000000,"rx":[{"anchor":1002,"boot":44,"ticks":129000002800},{"anchor":1004,"boot":45,"ticks":130000002950}]}
TDOA {"v":1,"type":"blink","gateway_boot":43,"tag":2001,"tag_boot":91,"seq":72,"rx":[{"anchor":1003,"boot":43,"ticks":131200001100},{"anchor":1002,"boot":44,"ticks":132200002100},{"anchor":1004,"boot":45,"ticks":133200002400}]}
```

- `tx_ticks` is the main anchor's actual adjusted beacon transmit timestamp. Each `ticks` is the receiving DW3000's adjusted RX timestamp. Use unsigned integer ticks from the full 40-bit counter, before any ESP32 or host-time conversion. Configure or calibrate antenna delays consistently across the radios.
- Tag and anchor IDs are integers from 1 to 65534. Boot IDs and packet sequences are unsigned 32-bit integers. Change a boot ID whenever its radio timebase or sequence counter restarts. The main anchor's blink observation uses `boot` equal to `gateway_boot`.
- Start with beacons every 200 ms. Keep each beacon-to-beacon interval below one second even when reports are missed. The PC uses two bracketing beacons for each remote anchor in the same boot, estimates its drift with the interval ratio, and adds the surveyed beacon propagation delay. It waits up to 1.1 seconds for synchronized observations, rejects poor fits, and leaves the tag's last accepted position available with its age.
- The Wi-Fi gateway serves `GET /api/tdoa/events?after=CURSOR&boot=BOOT`. For the first poll the PC sends `after=0` and omits `boot`. The response includes the main anchor ID and a cursor scoped to the gateway boot, for example `{"v":1,"gateway_boot":43,"main_anchor_id":1003,"cursor":125,"events":[...]}`. A gateway reboot resets the cursor. Expired records may be skipped to keep intake near live.

## Hardware checks after firmware integration

Start with one tag and two anchors to compare corrected arrival-time differences with surveyed distances. The Sprint 1 timing gate requires at least 95% matched reception and a 95th-percentile absolute timing residual of at most 1 ns at each test position. Add a third anchor to test map positions. The simulation and replay exercise the software pipeline before those hardware measurements are available.

Run `python -m unittest discover -s computer -p test_tdoa_solver.py` to check timestamp rollover, restart handling, and input validation.

## Three-board timing bench

From the firmware directory in an activated ESP-IDF terminal, build the temporary bench application in a separate folder:

```sh
idf.py -B build/tdoa-bench -DUWM_TDOA_BENCH=ON -DUWM_TDOA_MAIN_ID=1003 -DUWM_TDOA_TAG_ID=1001 build
```

Flash that application to the three boards. The saved Node IDs select the bench roles. The main anchor sends sync beacons and receives blinks, the secondary anchor receives both, and the tag broadcasts blinks. The bench reads each board's native USB console to count transmitted frames and independently verify which frames reached each anchor. It keeps the existing TWR configuration in flash. Reflash the normal TWR application after the test.

With the TWR collector stopped, run from the repository root in a Python environment with pySerial:

```sh
python computer/tdoa_bench.py --main COM4 --anchor COM3 --tag COM5 --seconds 60
```

Add `--baseline-m`, `--tag-main-m`, and `--tag-anchor-m` with measured antenna separations to evaluate absolute timing residuals. Without a survey, the capture measures shared reception and timing spread around the run's median. Each run saves three serial logs, the JSON summary, merged replay events, and corrected timing in `computer/logs/tdoa-bench-*/`. The bench image uses all three serial ports to count transmissions and measure reception independently. The selectable device mode uses the main anchor's aggregated gateway stream.

### November 18, 2026 bench results

Main anchor `1003` (`COM4`) and secondary anchor `1002` (`COM3`) were 0.66 m apart. Tag `1001` (`COM5`) was 0.66 m from the main and 0.30 m from the secondary. The expected secondary-minus-main arrival-time difference was **−1.201 ns**. The radios used nominal antenna delays.

| 65-second run | Matched blinks | Clock-corrected pairs | Median difference | 95th-percentile absolute timing error |
| --- | ---: | ---: | ---: | ---: |
| Polling both anchors | 585/603 (97.01%) | 585 | −3.226 ns | 2.778 ns |
| Interrupt wake-up on both anchors | 545/602 (90.53%) | 545 | −3.524 ns | 3.051 ns |
| Interrupt wake-up on the secondary anchor | 540/598 (90.30%) | 540 | −3.636 ns | 3.300 ns |

The bench verified real blink reception, beacon-based clock correction, and timestamp rollover. Polling crossed the 95% reception threshold in the surveyed run. None of the surveyed runs met the 1 ns timing threshold. Polling is the retained bench implementation. Two anchors provide one arrival-time difference, so the test stops at timing validation.
