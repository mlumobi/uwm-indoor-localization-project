# Sprint 5 · TWR stabilization and uplink TDoA

## Implementation

- Each tag runs two scalar Kalman stages after computing a valid DS-TWR distance. The second stage smooths the first stage's output. The result travels over the existing UWB result frame to the anchor and reaches the computer over USB or Wi-Fi.
- The filter starts from the first valid reading. It starts fresh after a change of responding anchor, tag ID, role, or target anchor, or after a gap of at least three seconds between valid readings. A failed exchange produces no new estimate.
- The tag dashboard and serial console expose both values. The onboard tag CSV retains the raw distance and timing intervals for calibration. The computer CSV records the distance received from the anchor.

Both stages use a random-walk distance model. The first stage uses measurement variance of 0.0025 m² and process variance of 0.0009 m² per second. The slower second stage uses 0.0007 m² and 0.0000012 m² per second. Its measurement variance is a tuning parameter for the correlated first-stage output.

A raw reading at least 8 cm from the smoothed estimate holds the current output until the next reading. Two consecutive deviations in the same direction let the first stage drive the output. The second stage resumes once the first-stage estimate is within 6 cm of the latest raw reading. Slow movement can still lag while the second stage is active. Antenna delay and sustained obstructed-path bias require separate bench characterization.

Related work evaluates Kalman filtering for DS-TWR and trilateration under line of sight and non-line of sight. [Le Minh and Trinh Xuan, ISEE 2021](https://doi.org/10.1109/ISEE51682.2021.9418707)

## Pre-flash verification

Replaying a previously captured 121-sample bench log through the filter equations gave standard deviations of 15.2 mm raw, 9.7 mm with the original single stage, and 6.6 mm with the cascade. In synthetic checks, the cascade held the estimate through a single outlier and came within 0.10 m of a sustained ±1 m step on the fifth reading at 1 Hz. Replay checks also covered a responding anchor change and a three-second gap.

## Hardware acceptance

Flash the tags with the [standard ESP32-C3 firmware](../firmware/README.md#two-way-ranging). Existing URLive anchors that support TWR result frames can receive the filtered results. Confirm the serial port and board role before flashing.

1. Hold each tag at a measured line-of-sight distance for at least 60 seconds. Compare raw and filtered standard deviation and median error using the paired tag serial samples.
2. Move one tag between two measured separations. Record settling time in seconds and successful exchanges, then repeat with both tags active.
3. Power off the anchor for more than three seconds. Verify that both dashboards mark the measurement stale, then reconnect and check that the first filtered result equals the corresponding raw reading. Repeat after changing the target anchor.
4. Compare the tag's filtered value and the anchor dashboard's distance over USB and Wi-Fi for the same tag ID, anchor ID, and sequence.

## TWR bench results

See the [TWR filter experiments](experiments/twr-filter/README.md) for raw logs, plots, and replay results. Use Tag 1008 for the initial hardware trial of these settings before flashing additional tags.

## Uplink TDoA implementation

- The main anchor broadcasts its 40-bit DW3000 transmit timestamp over UWB every 200 ms. Each side anchor timestamps sync beacons and tag blinks and sends its observations back to the main anchor over UWB in a unique report slot.
- The main anchor aggregates the timestamps and serves them over Wi-Fi or USB. The computer aligns them to the main anchor's clock, accounts for beacon propagation delay using surveyed anchor positions, and solves a 2D tag position at a configured height when at least three synchronized anchors report the blink.
- The dashboard shows tag positions on a floor map and provides a toggleable **Settings** side panel for the gateway URL, map bounds, tag height, and surveyed anchor coordinates. Side anchor coordinates can be entered as map positions or as X, Y, and Z offsets from the main anchor. The **Alarms** widget shows danger-zone entries and reloads saved entries after restart, including entries recorded while session logging was off.

See the [board setup and UWB report slots](../firmware/README.md#uplink-tdoa) and the [computer dashboard setup](../computer/TDOA.md#connect-a-main-anchor).

### Verification and hardware acceptance

All five computer tests passed. A mocked gateway stream produced two position fixes within 2 cm of the synthetic ground truth. The settings panel's relative coordinate conversion and the reloading of saved settings and alarms were also verified. The 2 cm result measures the software test case.

On December 1, 2026, serial counters showed that the side anchors heard tag blinks but missed their UWB report slots. The main anchor also failed 18 of its first 20 sync attempts. The firmware now samples the DW3000 system time after leaving receive mode to schedule main-anchor sync. Side anchors use the ESP32 timer to decide when to arm and the DW3000 receive timestamp to schedule the actual UWB transmission.

The corrected firmware built in ESP-IDF and flashed successfully to main anchor `1111` (COM3), side anchor `3333` (COM7, slot 1), and side anchor `4444` (COM6, slot 2). One main-anchor sample showed 70 sync transmissions, zero sync failures, and 136 accepted UWB reports. After reconnecting the computer to the main anchor's Wi-Fi, the dashboard showed both side anchors receiving, 27 fixes, and a live three-anchor estimate for tag `8888`. The stationary localization results appear below. The 1 ns timing gate remains open.

1. Flash the same firmware on the main anchor, side anchors, and tags. Give each side anchor a unique UWB report slot and connect the computer to the main anchor's Wi-Fi.
2. With one tag and two surveyed anchors, measure blink reception and corrected timing at known positions. Apply the project timing gate of at least 95% matched reception and a 95th-percentile absolute timing residual of at most 1 ns at each test position.
3. Add the third surveyed anchor and a second tag. Check both map tracks at known positions, then move each tag into and out of a danger zone. Verify that each entry appears in **Alarms** and remains visible after a dashboard restart with session logging off.

## Stationary TDoA localization results

On December 1, 2026, tag `8888` was tested at five surveyed positions using anchors `1111`, `3333`, and `4444`. Each location contributed its first 271 valid paired fixes from the selected stationary interval, for 1,355 pairs in total. Precision is the 2D RMS scatter about each stream's mean at that location. Accuracy is the 2D RMSE from the surveyed tag position. Both metrics use valid fixes.

| Point | Surveyed XY (m) | Raw precision (cm) | Kalman precision (cm) | Raw RMSE (cm) | Kalman RMSE (cm) |
| --- | --- | ---: | ---: | ---: | ---: |
| 1 · Bottom midpoint | (3.335, 3.000) | 4.55 | **2.68** | 14.21 | 13.72 |
| 2 · Right midpoint | (4.000, 4.000) | 4.78 | 3.02 | 9.61 | 8.91 |
| 3 · Diagonal midpoint | (3.335, 4.000) | 17.70 | 9.17 | 19.52 | 12.18 |
| 4 · Upper-left corner | (2.670, 5.000) | 12.84 | 8.63 | 18.95 | 16.50 |
| 5 · Left midpoint | (2.670, 4.000) | 7.74 | 4.10 | 8.44 | **5.24** |
| **Pooled** | | **10.78** | **6.19** | **14.87** | **11.96** |

Kalman filtering reduced pooled position scatter by about 43% and pooled RMSE by about 20%. The bottom midpoint gave the best repeatability, and the left midpoint gave the best accuracy. These results characterize stationary fixes from one tag. Coverage during movement and performance with multiple tags remain to be evaluated.

![Poster XY plot showing anchors, surveyed test points, and raw and Kalman fixes](experiments/stationary-tdoa/tdoa-poster-conclusion.png)

[Paired measurement CSV](experiments/stationary-tdoa/tdoa-five-point-data.csv) · [XY test layout and fixes](experiments/stationary-tdoa/tdoa-movement-raw-kalman-overlay.png) · [Hardware protocol](experiments/stationary-tdoa/HARDWARE.md)
