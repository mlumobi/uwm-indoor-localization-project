#include "tdoa_radio.h"

#include <string.h>

#include "deca_device_api.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

enum { HEADER_BYTES = 20, SYNC_BYTES = 25, REPORT_BYTES = 34, BLINK_BYTES = 15,
       MAX_BYTES = REPORT_BYTES + TDOA_REPORT_CAPACITY * BLINK_BYTES,
       FCS_BYTES = 2, TIMESTAMP_BYTES = 5, TX_WAIT_US = 40000 };
_Static_assert(MAX_BYTES + FCS_BYTES <= 127, "TDoA report exceeds standard frame length");

// Separate PAN and marker from TWR. The sequence in the payload is 32 bits.
static const uint8_t HEADER[] = {0x41, 0x88, 0, 0x56, 0x57, 0xff, 0xff};
static const uint32_t RX_FLAGS = SYS_STATUS_ALL_RX_GOOD | SYS_STATUS_ALL_RX_ERR | SYS_STATUS_ALL_RX_TO;
static const uint32_t RX_TERMINAL = DWT_INT_RXFCG_BIT_MASK | SYS_STATUS_ALL_RX_ERR | SYS_STATUS_ALL_RX_TO;

static void tdoa_write_le(uint8_t *bytes, uint64_t value, size_t count)
{
    for (size_t i = 0; i < count; ++i) {
        bytes[i] = value >> (8 * i);
    }
}

static uint64_t tdoa_read_le(const uint8_t *bytes, size_t count)
{
    uint64_t value = 0;
    for (size_t i = 0; i < count; ++i) {
        value |= (uint64_t)bytes[i] << (8 * i);
    }
    return value;
}

static bool start_receiving(void)
{
    dwt_forcetrxoff();
    dwt_writesysstatuslo(RX_FLAGS);
    dwt_setrxtimeout(0);
    return dwt_rxenable(DWT_START_RX_IMMEDIATE) == DWT_SUCCESS;
}

bool tdoa_radio_transmit(tdoa_frame_t *frame, uint64_t start, bool resume_rx, bool fast_poll)
{
    uint8_t packet[MAX_BYTES];
    size_t length = HEADER_BYTES;
    dwt_forcetrxoff();
    dwt_writesysstatuslo(RX_FLAGS | DWT_INT_TXFRS_BIT_MASK | DWT_INT_HPDWARN_BIT_MASK);
    dwt_setrxtimeout(0);
    if (start == TDOA_SYNC_DELAY) {
        // Sample SYS_TIME in idle, before programming the delayed sync transmission.
        const uint64_t now = (uint64_t)dwt_readsystimestamphi32() << 8;
        start = (now + 5 * TDOA_TICKS_PER_MS) & TDOA_TICK_MASK;
    }
    const bool delayed = start != TDOA_IMMEDIATE;
    const uint32_t delayed_time = (uint32_t)(start >> 8) & ~1U;
    memcpy(packet, HEADER, sizeof(HEADER));
    packet[2] = frame->sequence;
    tdoa_write_le(packet + 7, frame->source, 2);
    packet[9] = 'D';
    packet[10] = 2;
    packet[11] = frame->kind;
    tdoa_write_le(packet + 12, frame->boot, 4);
    tdoa_write_le(packet + 16, frame->sequence, 4);
    if (frame->kind == TDOA_SYNC) {
        if (!delayed) {
            return false;
        }
        // DX_TIME is aligned to 512 ticks. TX_STAMP includes the calibrated TX antenna delay.
        frame->sync_tx_ticks = (((uint64_t)delayed_time << 8) + dwt_gettxantennadelay()) & TDOA_TICK_MASK;
        tdoa_write_le(packet + 20, frame->sync_tx_ticks, TIMESTAMP_BYTES);
        length = SYNC_BYTES;
    } else if (frame->kind == TDOA_REPORT) {
        if (frame->blink_count > TDOA_REPORT_CAPACITY) {
            return false;
        }
        tdoa_write_le(packet + 5, frame->main_id, 2);
        tdoa_write_le(packet + 20, frame->main_boot, 4);
        tdoa_write_le(packet + 24, frame->sync_tx_ticks, TIMESTAMP_BYTES);
        tdoa_write_le(packet + 29, frame->sync_rx_ticks, TIMESTAMP_BYTES);
        length = REPORT_BYTES;
        for (size_t i = 0; i < frame->blink_count; ++i) {
            const tdoa_blink_t *blink = &frame->blinks[i];
            tdoa_write_le(packet + length, blink->tag, 2);
            tdoa_write_le(packet + length + 2, blink->boot, 4);
            tdoa_write_le(packet + length + 6, blink->sequence, 4);
            tdoa_write_le(packet + length + 10, blink->ticks, TIMESTAMP_BYTES);
            length += BLINK_BYTES;
        }
    }

    if (dwt_writetxdata(length, packet, 0) != DWT_SUCCESS) {
        return false;
    }
    dwt_writetxfctrl(length + FCS_BYTES, 0, 1);
    if (delayed) {
        dwt_setdelayedtrxtime(delayed_time);
    }
    if (resume_rx) {
        dwt_setrxaftertxdelay(0);
    }
    uint8_t tx_mode = delayed ? DWT_START_TX_DELAYED : DWT_START_TX_IMMEDIATE;
    if (dwt_starttx(tx_mode | (resume_rx ? DWT_RESPONSE_EXPECTED : 0)) != DWT_SUCCESS) {
        return false;
    }
    const int64_t deadline = esp_timer_get_time() + TX_WAIT_US;
    do {
        if (dwt_readsysstatuslo() & DWT_INT_TXFRS_BIT_MASK) {
            uint8_t bytes[TIMESTAMP_BYTES];
            dwt_readtxtimestamp(bytes);
            frame->ticks = tdoa_read_le(bytes, sizeof(bytes));
            return frame->kind != TDOA_SYNC || frame->ticks == frame->sync_tx_ticks;
        }
        if (fast_poll) {
            ulTaskNotifyTake(pdTRUE, 1);
        } else {
            vTaskDelay(1);
        }
    } while (esp_timer_get_time() <= deadline);
    return false;
}

bool tdoa_radio_receive(tdoa_frame_t *frame, bool *listening)
{
    if (!*listening) {
        *listening = start_receiving();
    }
    const uint32_t status = dwt_readsysstatuslo();
    if (!(status & RX_TERMINAL)) {
        return false;
    }
    uint8_t packet[MAX_BYTES];
    uint8_t timestamp[TIMESTAMP_BYTES];
    uint8_t ranging;
    const uint16_t length = status & DWT_INT_RXFCG_BIT_MASK ? dwt_getframelength(&ranging) : 0;
    bool good = (status & DWT_INT_RXFCG_BIT_MASK) && !(status & DWT_INT_CIAERR_BIT_MASK) &&
                length >= HEADER_BYTES + FCS_BYTES && length <= sizeof(packet) + FCS_BYTES;
    if (good) {
        dwt_readrxdata(packet, length - FCS_BYTES, 0);
        dwt_readrxtimestamp(timestamp, DWT_COMPAT_NONE);
    }
    *listening = start_receiving();
    if (!good || memcmp(packet, HEADER, 2) != 0 || memcmp(packet + 3, HEADER + 3, 2) != 0 ||
        packet[9] != 'D' || packet[10] != 2) {
        return false;
    }
    uint16_t source = tdoa_read_le(packet + 7, 2);
    if (source == 0 || source == UINT16_MAX) {
        return false;
    }
    const size_t payload = length - FCS_BYTES;
    const uint16_t destination = tdoa_read_le(packet + 5, 2);
    const bool broadcast = destination == UINT16_MAX;
    const bool report = packet[11] == TDOA_REPORT && !broadcast && destination != 0 &&
                        payload >= REPORT_BYTES && (payload - REPORT_BYTES) % BLINK_BYTES == 0;
    if (!(report || (broadcast && ((packet[11] == TDOA_SYNC && payload == SYNC_BYTES) ||
                                  (packet[11] == TDOA_BLINK && payload == HEADER_BYTES))))) {
        return false;
    }
    *frame = (tdoa_frame_t){.source = source, .kind = packet[11], .boot = tdoa_read_le(packet + 12, 4),
                            .sequence = tdoa_read_le(packet + 16, 4), .ticks = tdoa_read_le(timestamp, sizeof(timestamp))};
    if (frame->kind == TDOA_SYNC) {
        frame->sync_tx_ticks = tdoa_read_le(packet + 20, TIMESTAMP_BYTES);
    } else if (frame->kind == TDOA_REPORT) {
        frame->main_id = destination;
        frame->main_boot = tdoa_read_le(packet + 20, 4);
        frame->sync_tx_ticks = tdoa_read_le(packet + 24, TIMESTAMP_BYTES);
        frame->sync_rx_ticks = tdoa_read_le(packet + 29, TIMESTAMP_BYTES);
        frame->blink_count = (payload - REPORT_BYTES) / BLINK_BYTES;
        for (size_t i = 0; i < frame->blink_count; ++i) {
            const uint8_t *blink = packet + REPORT_BYTES + i * BLINK_BYTES;
            frame->blinks[i] = (tdoa_blink_t){.tag = tdoa_read_le(blink, 2), .boot = tdoa_read_le(blink + 2, 4),
                                            .sequence = tdoa_read_le(blink + 6, 4),
                                            .ticks = tdoa_read_le(blink + 10, TIMESTAMP_BYTES)};
        }
    }
    return true;
}
