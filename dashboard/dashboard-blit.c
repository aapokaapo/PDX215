// SPDX-License-Identifier: GPL-2.0-only
/* Cairo RGB24 to PDX215 XRGB8888. Keep the unscaled previous image so
 * unchanged tiles cost no scaling and no I/O. Never touch stride padding.
 * fbdev writes (in the caller) also notify the command-mode panel of damage.
 */
#include <stdint.h>
#include <stddef.h>

enum { WIDTH = 548, HEIGHT = 1280, TILE = 16 };

static int changed(const uint32_t *src, uint32_t *prev, int stride,
                   int width, int height, int force)
{
    if (!force) {
        int y;
        for (y = 0; y < height; y++)
            if (__builtin_memcmp(src+y*stride, prev+y*stride, width*4))
                break;
        if (y == height)
            return 0;
    }
    for (int y = 0; y < height; y++)
        __builtin_memcpy(prev+y*stride, src+y*stride, width*4);
    return 1;
}

/* Source and previous are packed 548x1280 or 1280x548. One dirty byte
 * per 32 physical rows. All buffer lengths and pitch are in bytes. */
int pdx_blit(const uint32_t *src, size_t src_size, uint32_t *prev, size_t prev_size,
             uint32_t *out, size_t out_size, int pitch, unsigned char *dirty,
             size_t bands, int angle, int force)
{
    if (!src || !prev || !out || !dirty || pitch < WIDTH*8 || pitch%4 ||
        out_size/(2*HEIGHT) < (size_t)pitch || bands != HEIGHT/TILE ||
        src_size != WIDTH*HEIGHT*4 || prev_size != src_size)
        return -1;
    int stride = pitch/4;
    int width, dx, dy, start;
    switch (angle) {
    case 0:
        width = WIDTH; dx = 1; dy = WIDTH; start = 0;
        break;
    case 90:
        width = HEIGHT; dx = -HEIGHT; dy = 1; start = (WIDTH-1)*HEIGHT;
        break;
    case 180:
        width = WIDTH; dx = -1; dy = -WIDTH; start = WIDTH*HEIGHT-1;
        break;
    case 270:
        width = HEIGHT; dx = HEIGHT; dy = -1; start = HEIGHT-1;
        break;
    default:
        return -1;
    }
    int pixels = 0;
    for (int y = 0; y < HEIGHT; y += TILE) {
        dirty[y/TILE] = 0;
        /* Portrait status updates usually change just a few strips.
         * Compare whole contiguous strips before looking at small tiles. */
        if (!force && width == WIDTH) {
            int row = angle == 0 ? y : HEIGHT-y-TILE;
            if (!__builtin_memcmp(src+row*WIDTH,prev+row*WIDTH,TILE*WIDTH*4))
                continue;
        }
        for (int x = 0; x < WIDTH; x += TILE) {
            int w = WIDTH-x < TILE ? WIDTH-x : TILE;
            int first = start + x*dx + y*dy;
            int low = first + (dx<0 ? (w-1)*dx : 0) + (dy<0 ? (TILE-1)*dy : 0);
            if (!changed(src+low,prev+low,width,width==WIDTH ? w : TILE,
                         width==WIDTH ? TILE : w,force))
                continue;
            dirty[y/TILE] = 1;
            pixels += w*TILE;
            for (int j = 0; j < TILE; j++) {
                const uint32_t *p = src + first + j*dy;
                uint32_t *row = out + (size_t)(y+j)*2*stride + x*2;
                for (int i = 0; i < w; i++) {
                    uint32_t v = p[i*dx];
                    row[2*i] = row[2*i+1] = v;
                    row[stride+2*i] = row[stride+2*i+1] = v;
                }
            }
        }
    }
    return pixels;
}
