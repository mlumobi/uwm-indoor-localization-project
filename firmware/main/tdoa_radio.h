#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum { TDOA_REPORT_CAPACITY = 6, TDOA_REPORT_SLOTS = 7 };
#define TDOA_TICK_MASK ((UINT64_C(1) << 40) - 1)
#define TDOA_TICKS_PER_MS UINT64_C(63897600)
#define TDOA_IMMEDIATE UINT64_MAX
#define TDOA_SYNC_DELAY (UINT64_MAX - 1)

typedef enum { TDOA_SYNC = 1, TDOA_BLINK = 2, TDOA_REPORT = 3 } tdoa_frame_kind_t;

typedef struct {
    uint16_t tag;
    uint32_t boot;
    uint32_t sequence;
    uint64_t ticks;
} tdoa_blink_t;

typedef struct {
    uint16_t source;
    uint8_t kind;
    uint32_t boot;
    uint32_t sequence;
    uint64_t ticks;
    uint64_t sync_tx_ticks;
    uint64_t sync_rx_ticks;
    uint32_t main_boot;
    uint16_t main_id;
    uint8_t blink_count;
    tdoa_blink_t blinks[TDOA_REPORT_CAPACITY];
} tdoa_frame_t;

bool tdoa_radio_transmit(tdoa_frame_t *frame, uint64_t start, bool resume_rx, bool fast_poll);
bool tdoa_radio_receive(tdoa_frame_t *frame, bool *listening);
