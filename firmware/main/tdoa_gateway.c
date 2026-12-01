#include "tdoa_gateway.h"

#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

#include "driver/usb_serial_jtag.h"
#include "esp_log.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "tdoa_radio.h"

enum {
    SYNC_INTERVAL_US = 200000, COLLECT_US = 275000, RETAIN_US = 1500000,
    SLOT_FIRST_MS = 16, SLOT_STEP_MS = 12, ARM_MS = 6, POLL_US = 2000, BLINK_MAX_AGE_MS = 240,
    OBSERVATIONS = 1 + TDOA_REPORT_SLOTS, PENDING = 32, RETAINED = 64, PAGE = 8,
    JSON_BYTES = 1024, DIAGNOSTIC_INTERVAL_US = 2000000,
};

typedef struct {
    uint64_t ticks;
    uint32_t boot;
    uint32_t sequence;
    uint16_t source;
    uint8_t kind;
} frame_key_t;

typedef struct {
    frame_key_t frame;
    uint16_t anchor;
    uint32_t anchor_boot;
} report_t;

typedef struct {
    uint64_t ticks;
    uint32_t boot;
    uint16_t anchor;
} observation_t;

typedef struct {
    frame_key_t frame; // SYNC ticks come only from the main anchor's actual TX.
    int64_t opened_us;
    bool has_sync_tx;
    uint8_t rx_count;
    observation_t rx[OBSERVATIONS];
} event_t;

static const char *const TAG = "tdoa";
static QueueHandle_t reports;
static node_tdoa_config_t mode;
static uint32_t boot_id;
static portMUX_TYPE event_lock = portMUX_INITIALIZER_UNLOCKED;
static event_t pending[PENDING];
static size_t pending_head, pending_count;
static event_t history[RETAINED];
static uint32_t cursor;
static uint32_t gateway_boot;
static bool gateway_ready;

static bool same_frame(const frame_key_t *a, const frame_key_t *b)
{
    return a->kind == b->kind && a->source == b->source && a->boot == b->boot && a->sequence == b->sequence;
}

static void format_event(char json[JSON_BYTES], const event_t *event, uint32_t gateway)
{
    int pos = snprintf(json, JSON_BYTES, "{\"v\":1,\"type\":\"%s\",\"gateway_boot\":%" PRIu32 ",\"seq\":%" PRIu32,
                       event->frame.kind == TDOA_SYNC ? "sync" : "blink", gateway, event->frame.sequence);
    if (event->frame.kind == TDOA_SYNC) {
        pos += snprintf(json + pos, JSON_BYTES - pos, ",\"tx_ticks\":%" PRIu64, event->frame.ticks);
    } else {
        pos += snprintf(json + pos, JSON_BYTES - pos, ",\"tag\":%u,\"tag_boot\":%" PRIu32,
                        event->frame.source, event->frame.boot);
    }
    pos += snprintf(json + pos, JSON_BYTES - pos, ",\"rx\":[");
    for (size_t i = 0; i < event->rx_count; ++i) {
        const observation_t *rx = &event->rx[i];
        pos += snprintf(json + pos, JSON_BYTES - pos, "%s{\"anchor\":%u,\"boot\":%" PRIu32 ",\"ticks\":%" PRIu64 "}",
                        i ? "," : "", rx->anchor, rx->boot, rx->ticks);
    }
    snprintf(json + pos, JSON_BYTES - pos, "]}");
}

static void publish_oldest(void)
{
    const event_t *event = &pending[pending_head];
    pending_head = (pending_head + 1) % PENDING;
    --pending_count;
    if (event->frame.kind == TDOA_SYNC && !event->has_sync_tx) {
        return;
    }
    portENTER_CRITICAL(&event_lock);
    history[cursor++ % RETAINED] = *event;
    portEXIT_CRITICAL(&event_lock);
#if CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
    if (usb_serial_jtag_is_connected()) {
        char json[JSON_BYTES];
        format_event(json, event, boot_id);
        printf("TDOA %s\n", json);
    }
#endif
}

static void merge_report(const report_t *report)
{
    const frame_key_t *frame = &report->frame;
    if ((frame->kind == TDOA_SYNC && (frame->source != mode.id || frame->boot != boot_id)) ||
        (frame->kind == TDOA_BLINK && frame->source == mode.id)) {
        return;
    }
    event_t *event = NULL;
    for (size_t i = 0; i < pending_count; ++i) {
        event_t *candidate = &pending[(pending_head + i) % PENDING];
        if (same_frame(frame, &candidate->frame)) {
            event = candidate;
            break;
        }
    }
    if (event == NULL) {
        for (uint32_t i = 0; i < RETAINED && i < cursor; ++i) {
            if (same_frame(frame, &history[(cursor - 1 - i) % RETAINED].frame)) {
                return;
            }
        }
        if (pending_count == PENDING) {
            publish_oldest();
        }
        event = &pending[(pending_head + pending_count++) % PENDING];
        *event = (event_t){.frame = *frame, .opened_us = esp_timer_get_time()};
    }
    if (frame->kind == TDOA_SYNC && report->anchor == mode.id) {
        event->has_sync_tx = true;
        event->frame.ticks = frame->ticks;
        return;
    }
    for (size_t i = 0; i < event->rx_count; ++i) {
        if (event->rx[i].anchor == report->anchor) {
            return;
        }
    }
    if (event->rx_count < OBSERVATIONS) {
        event->rx[event->rx_count++] = (observation_t){.ticks = frame->ticks, .boot = report->anchor_boot,
                                                        .anchor = report->anchor};
    }
}

static void transport_task(void *arg)
{
    (void)arg;
    portENTER_CRITICAL(&event_lock);
    gateway_boot = boot_id;
    gateway_ready = true;
    portEXIT_CRITICAL(&event_lock);
    while (true) {
        report_t report;
        if (xQueueReceive(reports, &report, 1) == pdTRUE) {
            merge_report(&report);
        }
        int64_t now = esp_timer_get_time();
        while (pending_count && now - pending[pending_head].opened_us >= COLLECT_US) {
            publish_oldest();
        }
    }
}

static void queue_local(const tdoa_frame_t *frame)
{
    const report_t report = {.anchor = mode.id, .anchor_boot = boot_id,
        .frame = {.kind = frame->kind, .source = frame->source, .boot = frame->boot,
                  .sequence = frame->sequence, .ticks = frame->ticks}};
    xQueueSend(reports, &report, 0);
}

static void queue_remote(const tdoa_frame_t *frame)
{
    report_t report = {.anchor = frame->source, .anchor_boot = frame->boot,
        .frame = {.kind = TDOA_SYNC, .source = frame->main_id, .boot = frame->main_boot,
                  .sequence = frame->sequence, .ticks = frame->sync_rx_ticks}};
    xQueueSend(reports, &report, 0);
    for (size_t i = 0; i < frame->blink_count; ++i) {
        const tdoa_blink_t *blink = &frame->blinks[i];
        if (blink->tag != 0 && blink->tag != UINT16_MAX && blink->tag != frame->source) {
            report.frame = (frame_key_t){.kind = TDOA_BLINK, .source = blink->tag, .boot = blink->boot,
                                         .sequence = blink->sequence, .ticks = blink->ticks};
            xQueueSend(reports, &report, 0);
        }
    }
}

static void wake_radio(void *task)
{
    xTaskNotifyGive(task);
}

static void run_secondary(node_tdoa_config_t config)
{
    if (config.report_slot == 0) {
        ESP_LOGW(TAG, "Assign this anchor a UWB report slot on its setup page");
        return;
    }
    // Each side anchor transmits once per beacon, from its own DW3000 receive time.
    const int slot_delay_ms = SLOT_FIRST_MS + (config.report_slot - 1) * SLOT_STEP_MS;
    const uint64_t slot_delay = slot_delay_ms * TDOA_TICKS_PER_MS;
    tdoa_frame_t report = {.kind = TDOA_REPORT, .source = config.id, .boot = boot_id, .main_id = config.main_id};
    bool listening = false, scheduled = false;
    uint64_t slot_time = 0;
    int64_t slot_deadline_us = 0;
    unsigned sync_rx = 0, other_sync = 0, blink_rx = 0, report_tx = 0, report_fail = 0, missed_slot = 0;
    uint16_t other_main = 0;
    int64_t next_diagnostic = esp_timer_get_time() + DIAGNOSTIC_INTERVAL_US;
    while (true) {
        tdoa_frame_t frame;
        if (tdoa_radio_receive(&frame, &listening) && frame.source != config.id) {
            if (frame.kind == TDOA_SYNC && frame.source == config.main_id) {
                ++sync_rx;
                if (report.main_boot != frame.boot) {
                    report.blink_count = 0;
                }
                report.main_boot = frame.boot;
                report.sequence = frame.sequence;
                report.sync_tx_ticks = frame.sync_tx_ticks;
                report.sync_rx_ticks = frame.ticks;
                slot_time = (frame.ticks + slot_delay) & TDOA_TICK_MASK;
                // The MCU only decides when to arm. DW3000 DX_TIME determines the actual slot.
                slot_deadline_us = esp_timer_get_time() + slot_delay_ms * 1000;
                scheduled = true;
            } else if (frame.kind == TDOA_SYNC) {
                ++other_sync;
                other_main = frame.source;
            } else if (frame.kind == TDOA_BLINK) {
                ++blink_rx;
                if (report.blink_count == TDOA_REPORT_CAPACITY) {
                    for (size_t i = 1; i < TDOA_REPORT_CAPACITY; ++i) {
                        report.blinks[i - 1] = report.blinks[i];
                    }
                    --report.blink_count;
                }
                report.blinks[report.blink_count++] = (tdoa_blink_t){.tag = frame.source, .boot = frame.boot,
                                                                    .sequence = frame.sequence, .ticks = frame.ticks};
            }
        }
        const int64_t now = esp_timer_get_time();
        if (scheduled) {
            const int64_t remaining_us = slot_deadline_us - now;
            if (remaining_us <= 0) {
                scheduled = false;
                ++missed_slot;
            } else if (remaining_us <= ARM_MS * 1000) {
                scheduled = false;
                size_t fresh = 0;
                for (size_t i = 0; i < report.blink_count; ++i) {
                    if (((slot_time - report.blinks[i].ticks) & TDOA_TICK_MASK) <= BLINK_MAX_AGE_MS * TDOA_TICKS_PER_MS) {
                        report.blinks[fresh++] = report.blinks[i];
                    }
                }
                report.blink_count = fresh;
                listening = tdoa_radio_transmit(&report, slot_time, true, true);
                if (listening) {
                    ++report_tx;
                    report.blink_count = 0;
                } else {
                    ++report_fail;
                }
            }
        }
        if (!scheduled && now >= next_diagnostic) {
            ESP_LOGI(TAG, "TDoA diag side %u main=%u slot=%u sync_rx=%u other_sync=%u other_main=%u "
                     "blink_rx=%u report_tx=%u report_fail=%u missed_slot=%u",
                     config.id, config.main_id, config.report_slot, sync_rx, other_sync, other_main,
                     blink_rx, report_tx, report_fail, missed_slot);
            next_diagnostic = now + DIAGNOSTIC_INTERVAL_US;
        }
        ulTaskNotifyTake(pdTRUE, 1);
    }
}

void tdoa_run(node_tdoa_config_t config)
{
    mode = config;
    boot_id = esp_random();
    bool tag = config.role == TDOA_TAG;
    bool main = config.role == TDOA_MAIN;
    esp_timer_handle_t poll_timer = NULL;
    if (!tag) {
        const esp_timer_create_args_t poll = {.callback = wake_radio, .arg = xTaskGetCurrentTaskHandle(),
                                              .name = "tdoa_radio", .skip_unhandled_events = true};
        if (esp_timer_create(&poll, &poll_timer) != ESP_OK ||
            esp_timer_start_periodic(poll_timer, POLL_US) != ESP_OK) {
            ESP_LOGE(TAG, "Could not start UWB poll timer");
            if (poll_timer != NULL) {
                esp_timer_delete(poll_timer);
            }
            return;
        }
    }
    if (main) {
        reports = xQueueCreate(64, sizeof(report_t));
        if (reports == NULL || xTaskCreate(transport_task, "tdoa_transport", 4608, NULL, 4, NULL) != pdPASS) {
            ESP_LOGE(TAG, "Could not start TDoA transport task");
            if (reports != NULL) {
                vQueueDelete(reports);
            }
            esp_timer_stop(poll_timer);
            esp_timer_delete(poll_timer);
            return;
        }
    }
    ESP_LOGI(TAG, "TDoA %s node %u", tag ? "tag" : main ? "main anchor" : "secondary anchor", config.id);
    if (!tag && !main) {
        run_secondary(config);
        esp_timer_stop(poll_timer);
        esp_timer_delete(poll_timer);
        return;
    }
    uint32_t sequence = 0;
    uint32_t active_sync = 0;
    uint64_t active_sync_ticks = 0;
    uint64_t last_mismatch_expected = 0, last_mismatch_actual = 0;
    unsigned tx_ok = 0, tx_fail = 0, stamp_mismatch = 0, blink_rx = 0, report_rx = 0, report_reject = 0;
    bool sync_sent = false;
    int64_t next = 0;
    int64_t next_diagnostic = esp_timer_get_time() + DIAGNOSTIC_INTERVAL_US;
    bool listening = false;
    while (true) {
        tdoa_frame_t frame;
        if (main && tdoa_radio_receive(&frame, &listening) && frame.source != config.id) {
            if (frame.kind == TDOA_BLINK) {
                ++blink_rx;
                queue_local(&frame);
            } else if (frame.kind == TDOA_REPORT) {
                if (sync_sent && frame.main_id == config.id && frame.main_boot == boot_id &&
                    frame.sequence == active_sync && frame.sync_tx_ticks == active_sync_ticks) {
                    ++report_rx;
                    queue_remote(&frame);
                } else {
                    ++report_reject;
                }
            }
        }
        const int64_t now = esp_timer_get_time();
        if (now >= next) {
            frame = (tdoa_frame_t){.source = config.id, .kind = tag ? TDOA_BLINK : TDOA_SYNC,
                                   .boot = boot_id, .sequence = sequence++};
            const uint64_t start = main ? TDOA_SYNC_DELAY : TDOA_IMMEDIATE;
            bool sent = tdoa_radio_transmit(&frame, start, main, main);
            if (sent) {
                ++tx_ok;
            } else {
                ++tx_fail;
                if (main && frame.ticks != 0) {
                    ++stamp_mismatch;
                    last_mismatch_expected = frame.sync_tx_ticks;
                    last_mismatch_actual = frame.ticks;
                }
            }
            next = now + (tag ? 80000 + esp_random() % 40001 : SYNC_INTERVAL_US);
            listening = main && sent;
            if (listening) {
                active_sync = frame.sequence;
                active_sync_ticks = frame.ticks;
                sync_sent = true;
                queue_local(&frame);
            }
        }
        if (now >= next_diagnostic) {
            if (main) {
                ESP_LOGI(TAG, "TDoA diag main %u sync_tx=%u sync_fail=%u stamp_mismatch=%u expected=%" PRIu64
                         " actual=%" PRIu64 " blink_rx=%u report_rx=%u report_reject=%u",
                         config.id, tx_ok, tx_fail, stamp_mismatch, last_mismatch_expected, last_mismatch_actual,
                         blink_rx, report_rx, report_reject);
            } else {
                ESP_LOGI(TAG, "TDoA diag tag %u blink_tx=%u blink_fail=%u", config.id, tx_ok, tx_fail);
            }
            next_diagnostic = now + DIAGNOSTIC_INTERVAL_US;
        }
        if (main) {
            ulTaskNotifyTake(pdTRUE, 1);
        } else {
            vTaskDelay(1);
        }
    }
}

static bool query_value(const char *query, const char *key, uint32_t *value)
{
    char text[12];
    esp_err_t status = httpd_query_key_value(query, key, text, sizeof(text));
    if (status == ESP_ERR_NOT_FOUND) {
        return true;
    }
    if (status != ESP_OK || text[0] == '\0') {
        return false;
    }
    uint64_t number = 0;
    for (const char *c = text; *c; ++c) {
        if (*c < '0' || *c > '9') {
            return false;
        }
        number = number * 10 + (*c - '0');
    }
    if (number > UINT32_MAX) {
        return false;
    }
    *value = number;
    return true;
}

esp_err_t tdoa_serve_events(httpd_req_t *request)
{
    if (node_dashboard_get_tdoa_config().role != TDOA_MAIN) {
        httpd_resp_set_status(request, "409 Conflict");
        return httpd_resp_sendstr(request, "Select TDoA Main anchor on this board.");
    }
    char query[80];
    uint32_t after = 0, requested_boot = 0;
    if (httpd_req_get_url_query_len(request) &&
        (httpd_req_get_url_query_str(request, query, sizeof(query)) != ESP_OK ||
         !query_value(query, "after", &after) || !query_value(query, "boot", &requested_boot))) {
        return httpd_resp_send_err(request, HTTPD_400_BAD_REQUEST, "Invalid TDoA cursor.");
    }
    event_t page[PAGE];
    size_t size = 0;
    int64_t now = esp_timer_get_time();
    portENTER_CRITICAL(&event_lock);
    bool ready = gateway_ready;
    uint32_t boot = gateway_boot;
    uint32_t newest = cursor;
    uint32_t last = requested_boot == boot && after <= newest ? after : 0;
    uint32_t oldest = newest > RETAINED ? newest - RETAINED : 0;
    if (last < oldest) {
        last = oldest;
    }
    while (last < newest && size < PAGE) {
        const event_t *event = &history[last++ % RETAINED];
        if (now - event->opened_us <= RETAIN_US) {
            page[size++] = *event;
        }
    }
    portEXIT_CRITICAL(&event_lock);
    if (!ready) {
        httpd_resp_set_status(request, "503 Service Unavailable");
        return httpd_resp_sendstr(request, "TDoA gateway is starting.");
    }
    if (requested_boot == boot && after > newest) {
        return httpd_resp_send_err(request, HTTPD_400_BAD_REQUEST, "Cursor is ahead of the TDoA stream.");
    }
    char json[JSON_BYTES];
    snprintf(json, sizeof(json), "{\"v\":1,\"gateway_boot\":%" PRIu32 ",\"main_anchor_id\":%u,\"cursor\":%" PRIu32 ",\"events\":[",
             boot, node_dashboard_get_tdoa_config().id, last);
    httpd_resp_set_type(request, "application/json");
    httpd_resp_set_hdr(request, "Cache-Control", "no-store");
    esp_err_t status = httpd_resp_sendstr_chunk(request, json);
    for (size_t i = 0; i < size && status == ESP_OK; ++i) {
        if (i && httpd_resp_sendstr_chunk(request, ",") != ESP_OK) {
            return ESP_FAIL;
        }
        format_event(json, &page[i], boot);
        status = httpd_resp_sendstr_chunk(request, json);
    }
    if (status == ESP_OK) {
        status = httpd_resp_sendstr_chunk(request, "]}");
    }
    return status == ESP_OK ? httpd_resp_sendstr_chunk(request, NULL) : status;
}
