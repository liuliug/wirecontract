#include "protocol.h"

#include <string.h>

uint16_t wc_crc16_ccitt_false(const uint8_t *data, size_t len) {
    uint16_t crc = 0xFFFFU;
    size_t i;
    int bit;
    for (i = 0; i < len; ++i) {
        crc ^= (uint16_t)((uint16_t)data[i] << 8U);
        for (bit = 0; bit < 8; ++bit) {
            if ((crc & 0x8000U) != 0U) {
                crc = (uint16_t)(((crc << 1U) ^ 0x1021U) & 0xFFFFU);
            } else {
                crc = (uint16_t)((crc << 1U) & 0xFFFFU);
            }
        }
    }
    return crc;
}

uint16_t wc_read_u16_le(const uint8_t *buf) {
    return (uint16_t)((uint16_t)buf[0] | ((uint16_t)buf[1] << 8U));
}

uint32_t wc_read_u32_le(const uint8_t *buf) {
    return (uint32_t)buf[0]
        | ((uint32_t)buf[1] << 8U)
        | ((uint32_t)buf[2] << 16U)
        | ((uint32_t)buf[3] << 24U);
}

void wc_write_u16_le(uint8_t *buf, uint16_t value) {
    buf[0] = (uint8_t)(value & 0xFFU);
    buf[1] = (uint8_t)((value >> 8U) & 0xFFU);
}

void wc_write_u32_le(uint8_t *buf, uint32_t value) {
    buf[0] = (uint8_t)(value & 0xFFU);
    buf[1] = (uint8_t)((value >> 8U) & 0xFFU);
    buf[2] = (uint8_t)((value >> 16U) & 0xFFU);
    buf[3] = (uint8_t)((value >> 24U) & 0xFFU);
}

static void wc_parser_drop_front(wc_parser_t *parser, size_t count) {
    if (count >= parser->len) {
        parser->len = 0U;
    } else if (count > 0U) {
        memmove(parser->buf, parser->buf + count, parser->len - count);
        parser->len -= count;
    }
}

void wc_parser_init(wc_parser_t *parser) {
    wc_parser_reset(parser);
}

void wc_parser_reset(wc_parser_t *parser) {
    parser->len = 0U;
    parser->has_start_time = 0;
    parser->frame_start_ms = 0U;
}

uint32_t wc_parser_next_wake(const wc_parser_t *parser) {
    if (!parser->has_start_time) {
        return WC_NO_WAKE;
    }
    return parser->frame_start_ms + WC_ASSEMBLY_TIMEOUT_MS;
}

static void wc_parser_check_expire(wc_parser_t *parser, uint32_t now_ms) {
    if (!parser->has_start_time) {
        return;
    }
    if ((uint32_t)(now_ms - parser->frame_start_ms) >= WC_ASSEMBLY_TIMEOUT_MS) {
        wc_parser_drop_front(parser, 1U);
        parser->has_start_time = 0;
    }
}

int wc_parser_push(
    wc_parser_t *parser,
    const uint8_t *data,
    size_t len,
    uint32_t now_ms
) {
    wc_parser_check_expire(parser, now_ms);
    if (len == 0U || data == NULL) {
        return 0;
    }
    if (len >= WC_PARSER_BUF_CAP) {
        memcpy(parser->buf, data + (len - WC_PARSER_BUF_CAP), WC_PARSER_BUF_CAP);
        parser->len = WC_PARSER_BUF_CAP;
        parser->has_start_time = 0;
        return 0;
    }
    if (parser->len + len > WC_PARSER_BUF_CAP) {
        size_t overflow = (parser->len + len) - WC_PARSER_BUF_CAP;
        wc_parser_drop_front(parser, overflow);
        parser->has_start_time = 0;
    }
    memcpy(parser->buf + parser->len, data, len);
    parser->len += len;
    return 0;
}

int wc_parser_pop_frame(
    wc_parser_t *parser,
    uint32_t now_ms,
    wc_frame_t *out_frame
) {
    wc_parser_check_expire(parser, now_ms);

    while (parser->len > 0U) {
        size_t i;
        size_t magic_idx = parser->len;
        for (i = 0U; i + 1U < parser->len; ++i) {
            if (parser->buf[i] == WC_MAGIC_0 && parser->buf[i + 1U] == WC_MAGIC_1) {
                magic_idx = i;
                break;
            }
        }
        if (magic_idx == parser->len) {
            if (parser->buf[parser->len - 1U] == WC_MAGIC_0) {
                wc_parser_drop_front(parser, parser->len - 1U);
            } else {
                parser->len = 0U;
            }
            parser->has_start_time = 0;
            return 0;
        }
        if (magic_idx > 0U) {
            wc_parser_drop_front(parser, magic_idx);
            parser->has_start_time = 0;
        }
        if (!parser->has_start_time) {
            parser->has_start_time = 1;
            parser->frame_start_ms = now_ms;
        }
        if (parser->len < WC_HEADER_SIZE) {
            return 0;
        }

        {
            uint16_t payload_len = wc_read_u16_le(parser->buf + 2U);
            uint16_t seq = wc_read_u16_le(parser->buf + 4U);
            uint8_t opcode = parser->buf[6U];
            size_t total_len;
            uint16_t expected_crc;
            uint16_t actual_crc;

            if (payload_len > WC_MAX_PAYLOAD) {
                wc_parser_drop_front(parser, 1U);
                parser->has_start_time = 0;
                continue;
            }
            total_len = (size_t)WC_HEADER_SIZE + (size_t)payload_len + (size_t)WC_TRAILER_SIZE;
            if (parser->len < total_len) {
                return 0;
            }
            actual_crc = wc_crc16_ccitt_false(parser->buf + 2U, 5U + (size_t)payload_len);
            expected_crc = wc_read_u16_le(parser->buf + WC_HEADER_SIZE + payload_len);
            if (actual_crc != expected_crc) {
                wc_parser_drop_front(parser, 1U);
                parser->has_start_time = 0;
                continue;
            }

            out_frame->sequence = seq;
            out_frame->opcode = opcode;
            out_frame->payload_len = payload_len;
            if (payload_len > 0U) {
                memcpy(out_frame->payload, parser->buf + WC_HEADER_SIZE, payload_len);
            }
            wc_parser_drop_front(parser, total_len);
            parser->has_start_time = 0;
            return 1;
        }
    }
    return 0;
}

size_t wc_encode_frame(
    uint16_t sequence,
    uint8_t opcode,
    const uint8_t *payload,
    uint16_t payload_len,
    uint8_t *out_buf,
    size_t out_cap
) {
    size_t total = (size_t)WC_HEADER_SIZE + (size_t)payload_len + (size_t)WC_TRAILER_SIZE;
    uint16_t crc;
    if (payload_len > WC_MAX_PAYLOAD || total > out_cap) {
        return 0U;
    }
    out_buf[0U] = WC_MAGIC_0;
    out_buf[1U] = WC_MAGIC_1;
    wc_write_u16_le(out_buf + 2U, payload_len);
    wc_write_u16_le(out_buf + 4U, sequence);
    out_buf[6U] = opcode;
    if (payload_len > 0U && payload != NULL) {
        memcpy(out_buf + WC_HEADER_SIZE, payload, payload_len);
    }
    crc = wc_crc16_ccitt_false(out_buf + 2U, 5U + (size_t)payload_len);
    wc_write_u16_le(out_buf + WC_HEADER_SIZE + payload_len, crc);
    return total;
}
