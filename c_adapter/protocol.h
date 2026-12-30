#ifndef WIRECONTRACT_PROTOCOL_H
#define WIRECONTRACT_PROTOCOL_H

#include <stddef.h>
#include <stdint.h>

#define WC_MAGIC_0 0xA5U
#define WC_MAGIC_1 0x5AU
#define WC_HEADER_SIZE 7U
#define WC_TRAILER_SIZE 2U
#define WC_MAX_PAYLOAD 64U
#define WC_MAX_FRAME_SIZE (WC_HEADER_SIZE + WC_MAX_PAYLOAD + WC_TRAILER_SIZE)
#define WC_PARSER_BUF_CAP (WC_MAX_FRAME_SIZE * 2U)
#define WC_ASSEMBLY_TIMEOUT_MS 20U
#define WC_NO_WAKE UINT32_MAX

enum {
    WC_OP_ENABLE = 0x01U,
    WC_OP_DISABLE = 0x02U,
    WC_OP_SET_LEVEL = 0x03U,
    WC_OP_QUERY_STATE = 0x04U,
    WC_OP_ACK = 0x80U,
    WC_OP_STATUS = 0x81U
};

enum {
    WC_ACK_OK = 0U,
    WC_ACK_INVALID_STATE = 1U,
    WC_ACK_SEQ_CONFLICT = 2U
};

typedef struct {
    uint16_t sequence;
    uint8_t opcode;
    uint16_t payload_len;
    uint8_t payload[WC_MAX_PAYLOAD];
} wc_frame_t;

typedef struct {
    uint8_t buf[WC_PARSER_BUF_CAP];
    size_t len;
    int has_start_time;
    uint32_t frame_start_ms;
} wc_parser_t;

uint16_t wc_crc16_ccitt_false(const uint8_t *data, size_t len);

uint16_t wc_read_u16_le(const uint8_t *buf);
uint32_t wc_read_u32_le(const uint8_t *buf);
void wc_write_u16_le(uint8_t *buf, uint16_t value);
void wc_write_u32_le(uint8_t *buf, uint32_t value);

void wc_parser_init(wc_parser_t *parser);
void wc_parser_reset(wc_parser_t *parser);
uint32_t wc_parser_next_wake(const wc_parser_t *parser);

int wc_parser_push(
    wc_parser_t *parser,
    const uint8_t *data,
    size_t len,
    uint32_t now_ms
);

int wc_parser_pop_frame(
    wc_parser_t *parser,
    uint32_t now_ms,
    wc_frame_t *out_frame
);

size_t wc_encode_frame(
    uint16_t sequence,
    uint8_t opcode,
    const uint8_t *payload,
    uint16_t payload_len,
    uint8_t *out_buf,
    size_t out_cap
);

#endif
