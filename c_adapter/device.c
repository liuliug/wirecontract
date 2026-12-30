#include "device.h"

#include <string.h>

enum {
    WC_MODE_OFF = 0U,
    WC_MODE_ON = 1U
};

void wc_device_init(wc_device_t *device) {
    memset(device, 0, sizeof(*device));
    wc_parser_init(&device->parser);
}

#ifndef WC_DISABLE_DEDUP
static const wc_cache_entry_t *wc_cache_lookup(const wc_device_t *device, uint16_t seq) {
    size_t i;
    for (i = 0U; i < WC_CACHE_ENTRIES; ++i) {
        if (device->cache[i].valid && device->cache[i].sequence == seq) {
            return &device->cache[i];
        }
    }
    return NULL;
}

static void wc_cache_store(
    wc_device_t *device,
    const wc_frame_t *frame,
    uint8_t ack_code
) {
    wc_cache_entry_t *slot = &device->cache[device->cache_write_idx];
    slot->valid = 1;
    slot->sequence = frame->sequence;
    slot->opcode = frame->opcode;
    slot->payload_len = frame->payload_len;
    if (frame->payload_len > 0U) {
        memcpy(slot->payload, frame->payload, frame->payload_len);
    }
    slot->ack_code = ack_code;
    device->cache_write_idx = (device->cache_write_idx + 1U) % WC_CACHE_ENTRIES;
}
#endif

static int wc_handle_command(
    wc_device_t *device,
    const wc_frame_t *frame,
    uint8_t *output,
    size_t output_capacity,
    size_t *out_written
) {
    uint8_t ack_code = WC_ACK_OK;
    uint8_t ack_payload[1];
    size_t n;

    *out_written = 0U;

    if (frame->opcode == WC_OP_QUERY_STATE) {
        uint8_t status_payload[4];
        if (frame->payload_len != 0U) {
            return 0;
        }
        status_payload[0] = device->mode;
        status_payload[1] = device->level;
        wc_write_u16_le(status_payload + 2U, device->apply_count);
        n = wc_encode_frame(
            frame->sequence,
            WC_OP_STATUS,
            status_payload,
            4U,
            output,
            output_capacity
        );
        if (n == 0U) {
            return -1;
        }
        *out_written = n;
        return 0;
    }

    if (frame->opcode == WC_OP_ENABLE || frame->opcode == WC_OP_DISABLE) {
        if (frame->payload_len != 0U) {
            return 0;
        }
    } else if (frame->opcode == WC_OP_SET_LEVEL) {
        if (frame->payload_len != 1U || frame->payload[0] > 100U) {
            return 0;
        }
    } else {
        return 0;
    }

#ifndef WC_DISABLE_DEDUP
    {
        const wc_cache_entry_t *cached = wc_cache_lookup(device, frame->sequence);
        if (cached != NULL) {
            int same = (cached->opcode == frame->opcode)
                && (cached->payload_len == frame->payload_len)
                && (cached->payload_len == 0U
                    || memcmp(cached->payload, frame->payload, frame->payload_len) == 0);
            ack_payload[0] = same ? cached->ack_code : (uint8_t)WC_ACK_SEQ_CONFLICT;
            n = wc_encode_frame(
                frame->sequence,
                WC_OP_ACK,
                ack_payload,
                1U,
                output,
                output_capacity
            );
            if (n == 0U) {
                return -1;
            }
            *out_written = n;
            return 0;
        }
    }
#endif

    if (frame->opcode == WC_OP_ENABLE) {
        if (device->mode == WC_MODE_OFF) {
            device->mode = WC_MODE_ON;
            device->level = 0U;
            device->apply_count = (uint16_t)(device->apply_count + 1U);
            ack_code = WC_ACK_OK;
        } else {
            ack_code = WC_ACK_INVALID_STATE;
        }
    } else if (frame->opcode == WC_OP_DISABLE) {
        if (device->mode == WC_MODE_ON) {
            device->mode = WC_MODE_OFF;
            device->level = 0U;
            device->apply_count = (uint16_t)(device->apply_count + 1U);
            ack_code = WC_ACK_OK;
        } else {
            ack_code = WC_ACK_INVALID_STATE;
        }
    } else if (frame->opcode == WC_OP_SET_LEVEL) {
        if (device->mode == WC_MODE_ON) {
            device->level = frame->payload[0];
            device->apply_count = (uint16_t)(device->apply_count + 1U);
            ack_code = WC_ACK_OK;
        } else {
            ack_code = WC_ACK_INVALID_STATE;
        }
    }

#ifndef WC_DISABLE_DEDUP
    wc_cache_store(device, frame, ack_code);
#endif

    ack_payload[0] = ack_code;
    n = wc_encode_frame(frame->sequence, WC_OP_ACK, ack_payload, 1U, output, output_capacity);
    if (n == 0U) {
        return -1;
    }
    *out_written = n;
    return 0;
}

int wc_device_step(
    wc_device_t *device,
    uint32_t now_ms,
    const uint8_t *input,
    size_t input_len,
    uint8_t *output,
    size_t output_capacity,
    size_t *output_len,
    uint32_t *next_wake_ms
) {
    wc_frame_t frame;
    size_t total_out = 0U;

    if (device == NULL || output == NULL || output_len == NULL || next_wake_ms == NULL) {
        return -1;
    }
    *output_len = 0U;

    if (wc_parser_push(&device->parser, input, input_len, now_ms) != 0) {
        return -1;
    }
    while (wc_parser_pop_frame(&device->parser, now_ms, &frame)) {
        size_t written = 0U;
        if (wc_handle_command(
                device,
                &frame,
                output + total_out,
                output_capacity - total_out,
                &written
            ) != 0) {
            return -1;
        }
        total_out += written;
    }

    *output_len = total_out;
    *next_wake_ms = wc_parser_next_wake(&device->parser);
    return 0;
}
