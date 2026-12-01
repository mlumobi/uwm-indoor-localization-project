#include <math.h>

#include "twr_kalman.h"

// Bench replay tuning for the roughly 1 Hz TWR link.
static const double raw_variance_m2 = 0.0025;
static const double fast_process_m2_per_s = 0.0009;
// The first stage attenuates the incoming noise. Its output samples are correlated.
static const double fast_output_variance_m2 = 0.0007;
static const double smooth_process_m2_per_s = 0.0000012;
static const double motion_threshold_m = 0.08;
static const double settle_threshold_m = 0.06;
static const int64_t reset_gap_us = 3000000;

static void update_stage(twr_kalman_stage_t *stage, double measured_m,
                         double process_variance_m2, double measurement_variance_m2)
{
    // Random-walk model: carry the distance forward and grow uncertainty with time.
    double predicted_variance = stage->variance_m2 + process_variance_m2;
    double gain = predicted_variance / (predicted_variance + measurement_variance_m2);
    stage->distance_m += gain * (measured_m - stage->distance_m);
    stage->variance_m2 = (1.0 - gain) * predicted_variance;
}

double twr_kalman_update(twr_kalman_t *filter, uint16_t anchor_id,
                         int64_t completed_at_us, double measured_m)
{
    int64_t elapsed_us = completed_at_us - filter->updated_at_us;
    if (filter->anchor_id != anchor_id || elapsed_us >= reset_gap_us) {
        *filter = (twr_kalman_t){
            .anchor_id = anchor_id,
            .updated_at_us = completed_at_us,
            .fast = {measured_m, raw_variance_m2},
            .smooth = {measured_m, fast_output_variance_m2},
        };
        return measured_m;
    }

    filter->updated_at_us = completed_at_us;
    double elapsed_s = elapsed_us / 1000000.0;
    if (!filter->tracking_motion) {
        double innovation = measured_m - filter->smooth.distance_m;
        int8_t direction = (innovation >= motion_threshold_m) - (innovation <= -motion_threshold_m);
        bool confirmed = direction != 0 && direction == filter->pending_direction;
        filter->pending_direction = direction;
        if (direction != 0 && !confirmed) {
            // Wait for a second same-direction reading before acting on a large jump.
            filter->fast.variance_m2 += fast_process_m2_per_s * elapsed_s;
            filter->smooth.variance_m2 += smooth_process_m2_per_s * elapsed_s;
            return filter->smooth.distance_m;
        }
        filter->tracking_motion = confirmed;
    }

    update_stage(&filter->fast, measured_m, fast_process_m2_per_s * elapsed_s, raw_variance_m2);
    if (filter->tracking_motion) {
        // Follow the first stage during motion and seed the second stage for resumption.
        filter->smooth = (twr_kalman_stage_t){filter->fast.distance_m, fast_output_variance_m2};
        filter->tracking_motion = fabs(measured_m - filter->fast.distance_m) >= settle_threshold_m;
        filter->pending_direction = 0;
    } else {
        update_stage(&filter->smooth, filter->fast.distance_m, smooth_process_m2_per_s * elapsed_s,
                     fast_output_variance_m2);
    }
    return filter->smooth.distance_m;
}
