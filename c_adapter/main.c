#include "device.h"

#include <stdio.h>
#include <stdlib.h>

#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

#define WC_BRIDGE_HDR_SIZE 6U
#define WC_BRIDGE_MAX_CHUNK 4096U
#define WC_BRIDGE_OUT_CAP 4096U

static int read_exact(uint8_t *buf, size_t n) {
    size_t got = 0U;
    while (got < n) {
        size_t chunk = fread(buf + got, 1U, n - got, stdin);
        if (chunk == 0U) {
            return (got == 0U && feof(stdin)) ? 0 : -1;
        }
        got += chunk;
    }
    return 1;
}

static int write_exact(const uint8_t *buf, size_t n) {
    size_t sent = 0U;
    while (sent < n) {
        size_t chunk = fwrite(buf + sent, 1U, n - sent, stdout);
        if (chunk == 0U) {
            return -1;
        }
        sent += chunk;
    }
    return fflush(stdout) == 0 ? 0 : -1;
}

int main(void) {
    wc_device_t device;
    uint8_t hdr[WC_BRIDGE_HDR_SIZE];
    uint8_t in_buf[WC_BRIDGE_MAX_CHUNK];
    uint8_t out_buf[WC_BRIDGE_OUT_CAP];

#ifdef _WIN32
    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);
#endif

    wc_device_init(&device);

    for (;;) {
        int rc = read_exact(hdr, WC_BRIDGE_HDR_SIZE);
        uint32_t now_ms;
        uint16_t chunk_len;
        size_t out_len = 0U;
        uint32_t next_wake_ms = WC_NO_WAKE;
        uint8_t resp_hdr[WC_BRIDGE_HDR_SIZE];

        if (rc == 0) {
            return 0;
        }
        if (rc < 0) {
            fprintf(stderr, "wc_device: failed to read bridge header\n");
            return 1;
        }

        now_ms = wc_read_u32_le(hdr);
        chunk_len = wc_read_u16_le(hdr + 4U);
        if (chunk_len > WC_BRIDGE_MAX_CHUNK) {
            fprintf(stderr, "wc_device: chunk length %u exceeds limit\n", (unsigned)chunk_len);
            return 1;
        }
        if (chunk_len > 0U && read_exact(in_buf, chunk_len) != 1) {
            fprintf(stderr, "wc_device: truncated bridge payload\n");
            return 1;
        }

        if (wc_device_step(
                &device,
                now_ms,
                in_buf,
                chunk_len,
                out_buf,
                WC_BRIDGE_OUT_CAP,
                &out_len,
                &next_wake_ms
            ) != 0) {
            fprintf(stderr, "wc_device: device step error\n");
            return 1;
        }

        wc_write_u32_le(resp_hdr, next_wake_ms);
        wc_write_u16_le(resp_hdr + 4U, (uint16_t)out_len);
        if (write_exact(resp_hdr, WC_BRIDGE_HDR_SIZE) != 0) {
            fprintf(stderr, "wc_device: failed to write response header\n");
            return 1;
        }
        if (out_len > 0U && write_exact(out_buf, out_len) != 0) {
            fprintf(stderr, "wc_device: failed to write response payload\n");
            return 1;
        }
    }
}
