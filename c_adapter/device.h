#ifndef WIRECONTRACT_DEVICE_H
#define WIRECONTRACT_DEVICE_H

#include "protocol.h"

#define WC_CACHE_ENTRIES 16U

typedef struct {
    int valid;
    uint16_t sequence;
    uint8_t opcode;
    uint16_t payload_len;
    uint8_t payload[WC_MAX_PAYLOAD];
    uint8_t ack_code;
} wc_cache_entry_t;

typedef struct {
    wc_parser_t parser;
    uint8_t mode;
    uint8_t level;
    uint16_t apply_count;
    wc_cache_entry_t cache[WC_CACHE_ENTRIES];
    size_t cache_write_idx;
} wc_device_t;

void wc_device_init(wc_device_t *device);

int wc_device_step(
    wc_device_t *device,
    uint32_t now_ms,
    const uint8_t *input,
    size_t input_len,
    uint8_t *output,
    size_t output_capacity,
    size_t *output_len,
    uint32_t *next_wake_ms
);

#endif
