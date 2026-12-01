# TWR filter bench experiments

Both experiments used Tag 1008 and Anchor 8888. The onboard Tag CSV records raw, uncalibrated TWR ranges. Each file also contains earlier records, so the analysis selects the tag, anchor, boot, and time window listed below. Filtered results are Python replays of the two-stage firmware algorithm. In the tables and plots, “current” denotes the firmware baseline used when the logs were captured.

| Experiment | Ground truth | Tag uptime window | Samples |
| --- | --- | --- | ---: |
| 1, first near hold (boot 10522) | 0.60 m | 125 to <185 s | 59 |
| 1, far hold (boot 10522) | 1.20 m | 192 to <245 s | 51 |
| 1, return near hold (boot 10522) | 0.60 m | 285 to log end | 35 |
| 2, far repeat (boot 11140) | 1.20 m | Last 60 s of the boot's logged data | 59 |

The experiment protocol was a near hold, a far hold, and a slow return in Experiment 1, then a 60 s far hold in Experiment 2. The CSV contains no position markers. The first run's hold boundaries were inferred from the logged trace and the test sequence. The second run uses the final 60 s before the last logged measurement. Ground truth is plotted only in the selected holds. The median sample interval for the Experiment 1 link was 1.03 s.

## Measurements

| Window | Raw median | Raw SD | Current filter SD | Candidate filter SD |
| --- | ---: | ---: | ---: | ---: |
| 1, first 0.60 m | 0.467 m | 1.45 cm | 0.29 cm | 0.29 cm |
| 1, 1.20 m | 0.986 m | 29.66 cm | 13.42 cm | 13.04 cm |
| 1, return to 0.60 m | 0.463 m | 1.65 cm | 1.93 cm | 1.17 cm |
| 2, 1.20 m | 1.260 m | 16.27 cm | 10.57 cm | 10.00 cm |

SD is sample standard deviation. On the 1.20 m repeat, mean absolute error was 13.63 cm raw, 8.41 cm with the current filter, and 7.82 cm with the candidate. Errors greater than 20 cm occurred 9, 2, and 2 times, respectively, out of 59 samples. The raw ranges at 1.20 m were 0.891 to 2.002 m and 0.980 to 1.638 m in experiments 1 and 2, respectively.

## Filter tuning and calibration

The candidate reduces the motion threshold from 0.12 m to 0.08 m and the second-stage process variance rate from 0.000012 to 0.0000012 m²/s. The other filter parameters use the firmware baseline. The firmware now uses the replay candidate for a hardware trial on Tag 1008. The candidate crossed below 0.52 m about 2.1 s earlier on the return in Experiment 1. There was no independent time series of the return motion, so this compares the two filtered outputs rather than measuring absolute motion latency. These results support a one-tag trial before wider validation. The candidate was evaluated by replay. Hardware validation is pending.

The first and return near holds were biased low by 13.3 and 13.7 cm. At 1.20 m the raw median errors were −21.4 cm and +6.0 cm across the two runs. A single fixed correction would leave a substantial error at one or more holds. To fit a calibration, repeat stationary line-of-sight measurements at several tape-measured separations with the same antenna geometry. Verify any correction on a fresh run and check another board pair before generalizing it.

## Data and figures

- Experiment 1 [original CSV](data/twr-log.csv), [raw vs expected](figures/URLIVE_Experiment_1_Raw_vs_Expected.png), [filter comparison](figures/URLIVE_TWR_Experiment.png)
- Experiment 2 [original CSV](<data/twr-log 2.csv>), [raw vs expected](figures/URLIVE_1p20m_Raw_vs_Expected.png)

With NumPy, Matplotlib, and Pillow available, run from this directory:

```sh
python plot_experiment_1_raw.py
python plot_experiment_2_raw.py
python plot_filter_comparison.py
```

The last command also prints the replay statistics.
