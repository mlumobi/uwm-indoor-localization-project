"""Plot the paired raw and Kalman XY tracks from a URLive recording."""
import argparse
import json
from pathlib import Path

from plot_stationary import KALMAN, RAW, load_positions, plt

OVERLAY_MARKERS = ("s", "D", "P", "v", "h")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--tag-id", type=int, required=True)
    parser.add_argument("--start-xy", type=float, nargs=2, metavar=("X", "Y"), required=True)
    parser.add_argument("--start-label", default="Original start", help="Label for the surveyed start.")
    parser.add_argument("--start-time", type=float, default=0,
                        help="First second to plot from the original recording.")
    parser.add_argument("--hide-original", action="store_true",
                        help="Use the original layout without plotting its fixes.")
    parser.add_argument("--truth-point", nargs=3, metavar=("LABEL", "X", "Y"),
                        action="append", default=[], help="Mark an additional surveyed point.")
    parser.add_argument("--rectangle-outline", action="store_true",
                        help="Draw the XY bounding rectangle of the surveyed anchors.")
    parser.add_argument("--overlay-session", type=Path, action="append", default=[],
                        help="Overlay fixes from another recording. Repeat for multiple recordings.")
    parser.add_argument("--overlay-label", action="append", default=[],
                        help="Label for each overlay recording, in the same order.")
    parser.add_argument("--overlay-window", nargs=2, type=float, metavar=("START", "END"),
                        action="append", default=[], help="Time window for each overlay, in seconds.")
    parser.add_argument("--points-per-test", type=int,
                        help="Plot the first N paired fixes from each overlay.")
    parser.add_argument("--combined", action="store_true", help="Show both streams on one plot.")
    args = parser.parse_args()

    points = [] if args.hide_original else load_positions(
        args.session, args.tag_id, args.start_time, float("inf")
    )
    if not points and not args.hide_original:
        parser.error("No paired fixes for this tag.")
    references = [(args.start_label, *args.start_xy)]
    for label, x, y in args.truth_point:
        try:
            references.append((label, float(x), float(y)))
        except ValueError:
            parser.error(f"{label}: surveyed X and Y must be numbers.")
    layout = json.loads((args.session / "layout.json").read_text(encoding="utf-8-sig"))
    anchors = {key: value[:2] for key, value in layout["anchors"].items()}
    if len(args.overlay_session) > len(OVERLAY_MARKERS):
        parser.error(f"At most {len(OVERLAY_MARKERS)} overlay recordings are supported.")
    if args.overlay_label and len(args.overlay_label) != len(args.overlay_session):
        parser.error("Supply one label per overlay recording.")
    if args.overlay_window and len(args.overlay_window) != len(args.overlay_session):
        parser.error("Supply one time window per overlay recording.")
    if args.points_per_test is not None and args.points_per_test < 1:
        parser.error("--points-per-test must be positive.")
    labels = args.overlay_label or [
        f"Test {index}" for index in range(1, len(args.overlay_session) + 1)
    ]
    windows = args.overlay_window or [(0, float("inf"))] * len(args.overlay_session)
    overlays = []
    for session, label, marker, (start, end) in zip(
        args.overlay_session, labels, OVERLAY_MARKERS, windows
    ):
        other_layout = json.loads(
            (session / "layout.json").read_text(encoding="utf-8-sig")
        )
        if other_layout["anchors"] != layout["anchors"]:
            parser.error(f"{session}: anchor coordinates differ from the original recording.")
        overlay = load_positions(session, args.tag_id, start, end)
        if not overlay:
            parser.error(f"{session}: no paired fixes for this tag.")
        if args.points_per_test is not None:
            if len(overlay) < args.points_per_test:
                parser.error(f"{session}: only {len(overlay)} paired fixes in the selected window.")
            overlay = overlay[:args.points_per_test]
        overlays.append((overlay, label, marker))
    if not points and not overlays:
        parser.error("Supply an overlay recording when hiding the original.")
    anchor_x, anchor_y = zip(*anchors.values())
    times = [row[0] for row in points]
    if args.combined:
        fig, ax = plt.subplots(figsize=(8, 7.2), layout="constrained")
        axes = [ax]
        panels = [ax, ax]
    else:
        fig, axes = plt.subplots(1, 2, figsize=(10.2, 5), sharex=True, sharey=True,
                                 layout="constrained")
        panels = axes
    for ax, offset, title, color in zip(panels, (1, 3), ("Raw", "Kalman"), (RAW, KALMAN)):
        if not args.combined:
            ax.set_title(title)
        if points:
            xs = [row[offset] for row in points]
            ys = [row[offset + 1] for row in points]
            # Leave a break where the recording has a gap in valid positions.
            line_x, line_y = [xs[0]], [ys[0]]
            for index in range(1, len(points)):
                if times[index] - times[index - 1] > 1:
                    line_x.append(float("nan"))
                    line_y.append(float("nan"))
                line_x.append(xs[index])
                line_y.append(ys[index])
            ax.plot(line_x, line_y, lw=0.7, color=color if args.combined else "#637586",
                    alpha=0.32, zorder=2)
            if args.combined:
                ax.scatter(xs, ys, s=11, alpha=0.45, linewidths=0, color=color,
                           zorder=3, label=f"{title} · original")
            else:
                scatter = ax.scatter(xs, ys, c=times, cmap="viridis", s=11, alpha=0.9,
                                     linewidths=0, zorder=3)
            ax.scatter(xs[-1], ys[-1], marker="X", s=82,
                       color=color if args.combined else "#a32c42", edgecolors="white",
                       linewidths=0.75, zorder=5)
        for overlay, label, marker in overlays:
            ax.scatter([row[offset] for row in overlay], [row[offset + 1] for row in overlay],
                       marker=marker, s=17, alpha=0.48, linewidths=0,
                       color=color if args.combined else "#ba4769",
                       zorder=4, label=f"{title} · {label}" if args.combined else label)

    for ax in axes:
        if args.rectangle_outline:
            left, right = min(anchor_x), max(anchor_x)
            bottom, top = min(anchor_y), max(anchor_y)
            ax.plot([left, left, right, right, left], [bottom, top, top, bottom, bottom],
                    linestyle="--", linewidth=0.9, color="#85919d", zorder=1)
        ax.plot([*anchor_x, anchor_x[0]], [*anchor_y, anchor_y[0]], linestyle="--",
                linewidth=0.9, color="#85919d", zorder=1)
        ax.scatter(anchor_x, anchor_y, marker="^", s=55, color="#273442", zorder=4,
                   label="Anchor")
        for anchor, (x, y) in anchors.items():
            ax.annotate(anchor, (x, y), xytext=(7, 6), textcoords="offset points",
                        fontsize=9, color="#273442")
        reference_x, reference_y = zip(*[(x, y) for _, x, y in references])
        ax.scatter(reference_x, reference_y, marker="*", s=160, color="#f6ab28",
                   edgecolors="#202e3d", linewidths=0.65, zorder=6, label="Surveyed ground truth")
        if args.truth_point:
            for label, x, y in references:
                ax.annotate(f"{label}\n({x:.3f}, {y:.3f}) m", (x, y),
                            xytext=(-10, -10), textcoords="offset points",
                            ha="right", va="top", fontsize=8, color="#273442", zorder=7,
                            bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.9, "pad": 2})
        if points:
            ax.scatter([], [], marker="X", s=65, color="#526373", label="Last original fix")
        ax.set_xlabel("X (m)")
        ax.set_aspect("equal", adjustable="box")
        ax.set_axisbelow(True)
        ax.grid(color="#e0e6ed")
        ax.margins(x=0.13, y=0.12)
    axes[0].set_ylabel("Y (m)")
    if args.combined:
        axes[-1].legend(loc="upper center", bbox_to_anchor=(0.5, -0.11),
                        frameon=False, fontsize=9, ncol=3)
    else:
        axes[-1].legend(loc="upper left", framealpha=0.95, fontsize=9)
        if points:
            time_label = "Seconds in original recording" if overlays else "Seconds since recording started"
            fig.colorbar(scatter, ax=axes, label=time_label)
    count = len(points) + sum(len(overlay) for overlay, _, _ in overlays)
    recordings = bool(points) + len(overlays)
    subtitle = f"{count:,} paired fixes"
    if recordings > 1:
        subtitle += f" across {recordings} recordings"
    heading = "URLive TDoA movement track" if points else "URLive stationary TDoA measurements"
    fig.suptitle(f"{heading}\nTag {args.tag_id}  |  {subtitle}",
                 fontsize=15, fontweight="semibold")
    fig.savefig(args.output, facecolor="white", dpi=240, bbox_inches="tight", pad_inches=0.15)
    print(f"Plotted {subtitle}.")


if __name__ == "__main__":
    main()
