#pragma once

#include <stdbool.h>
#include <stdint.h>

typedef struct {
    double distance_m;
    double variance_m2;
} twr_kalman_stage_t;

typedef struct {
    uint16_t anchor_id;
    int64_t updated_at_us;
    twr_kalman_stage_t fast;
    twr_kalman_stage_t smooth;
    int8_t pending_direction;
    bool tracking_motion;
} twr_kalman_t;

// Call once per valid range. Zero-initialize on startup or tag reconfiguration.
double twr_kalman_update(twr_kalman_t *filter, uint16_t anchor_id,
                         int64_t completed_at_us, double measured_m);
