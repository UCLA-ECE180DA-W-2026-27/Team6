 #include <stdio.h>
#include <math.h>
#include "pico/stdlib.h"
#include "hardware/spi.h"

// --- DISPLAY PINS (SPI0) ---
#define PIN_CS    17
#define PIN_SCK   18
#define PIN_MOSI  19
#define PIN_DC    20
#define PIN_RST   16
#define SPI_PORT  spi0

// --- DISPLAY DIMENSIONS ---
#define SCREEN_WIDTH  320
#define SCREEN_HEIGHT 480

// --- RGB565 COLOR DEFINITIONS ---
#define COLOR_BG        0x0000  // Black
#define COLOR_EYE_MAIN  0xF51E  // lilac
#define COLOR_PUPIL     0x8816  // Dark purple
#define COLOR_WHITE     0xFFFF  // Pure White

void lcd_send_cmd(uint8_t cmd) {
    gpio_put(PIN_DC, 0);
    gpio_put(PIN_CS, 0);
    spi_write_blocking(SPI_PORT, &cmd, 1);
    gpio_put(PIN_CS, 1);
}

void lcd_send_data(uint8_t data) {
    gpio_put(PIN_DC, 1);
    gpio_put(PIN_CS, 0);
    spi_write_blocking(SPI_PORT, &data, 1);
    gpio_put(PIN_CS, 1);
}

void lcd_set_window(uint16_t x0, uint16_t y0, uint16_t x1, uint16_t y1) {
    lcd_send_cmd(0x2A);
    lcd_send_data(x0 >> 8); lcd_send_data(x0 & 0xFF);
    lcd_send_data(x1 >> 8); lcd_send_data(x1 & 0xFF);

    lcd_send_cmd(0x2B);
    lcd_send_data(y0 >> 8); lcd_send_data(y0 & 0xFF);
    lcd_send_data(y1 >> 8); lcd_send_data(y1 & 0xFF);

    lcd_send_cmd(0x2C);
}

void lcd_fill_rect(int16_t x, int16_t y, int16_t w, int16_t h, uint16_t color) {
    if (x >= SCREEN_WIDTH || y >= SCREEN_HEIGHT || w <= 0 || h <= 0) return;
    if (x + w > SCREEN_WIDTH)  w = SCREEN_WIDTH - x;
    if (y + h > SCREEN_HEIGHT) h = SCREEN_HEIGHT - y;

    lcd_set_window(x, y, x + w - 1, y + h - 1);

    uint8_t high_byte = color >> 8;
    uint8_t low_byte  = color & 0xFF;

    gpio_put(PIN_DC, 1);
    gpio_put(PIN_CS, 0);

    uint32_t total_pixels = (uint32_t)w * h;
    for (uint32_t i = 0; i < total_pixels; i++) {
        spi_write_blocking(SPI_PORT, &high_byte, 1);
        spi_write_blocking(SPI_PORT, &low_byte, 1);
    }

    gpio_put(PIN_CS, 1);
}

void lcd_fill_screen(uint16_t color) {
    lcd_fill_rect(0, 0, SCREEN_WIDTH, SCREEN_HEIGHT, color);
}

void lcd_fill_circle(int16_t cx, int16_t cy, int16_t r, uint16_t color) {
    for (int16_t y = -r; y <= r; y++) {
        int16_t dx = (int16_t)sqrt(r * r - y * y);
        lcd_fill_rect(cx - dx, cy + y, 2 * dx + 1, 1, color);
    }
}

void lcd_fill_round_rect(int16_t x, int16_t y, int16_t w, int16_t h, int16_t r, uint16_t color) {
    if (r <= 0) {
        lcd_fill_rect(x, y, w, h, color);
        return;
    }
    if (r > w / 2) r = w / 2;
    if (r > h / 2) r = h / 2;

    lcd_fill_rect(x + r, y, w - 2 * r, h, color);
    lcd_fill_rect(x, y + r, r, h - 2 * r, color);
    lcd_fill_rect(x + w - r, y + r, r, h - 2 * r, color);

    for (int16_t dy = 0; dy < r; dy++) {
        int16_t dx = (int16_t)sqrt(r * r - (r - dy) * (r - dy));
        lcd_fill_rect(x + r - dx, y + dy, dx, 1, color);
        lcd_fill_rect(x + w - r, y + dy, dx, 1, color);
        lcd_fill_rect(x + r - dx, y + h - 1 - dy, dx, 1, color);
        lcd_fill_rect(x + w - r, y + h - 1 - dy, dx, 1, color);
    }
}

// --- ROTATED CHIBI EYE DRAWING FUNCTIONS (Rotated 90°) ---

void draw_left_eye_open(int x, int y, int w, int h) {
    // Outer eye / Iris (Rotated aspect ratio: wide box)
    lcd_fill_round_rect(x, y, w, h, 80, COLOR_EYE_MAIN);
    // Inner Pupil (Rotated internal offsets)
    lcd_fill_circle(x+150, y+50, 30, COLOR_PUPIL);
    // Large light reflection (rotated position)
    lcd_fill_circle(x+60, y+90, 40, COLOR_WHITE);
}

void draw_right_eye_open(int x, int y, int w, int h) {
    // Outer eye / Iris (Rotated aspect ratio: wide box)
    lcd_fill_round_rect(x, y, w, h, 80, COLOR_EYE_MAIN);
    // Inner Pupil (Rotated internal offsets)
    lcd_fill_circle(x+150, y+90, 30, COLOR_PUPIL);
    // Large light reflection (rotated position)
    lcd_fill_circle(x+60, y+60, 40, COLOR_WHITE);
}

void draw_eye_closed(int x, int y, int w, int h) {
    // Erase eye region
    lcd_fill_rect(x, y, w, h, COLOR_BG);
    // Eyelid line drawn vertically along the center of the rotated eye box
    int bar_w = 10;
    int bar_x = x + (w / 2) - (bar_w / 2);
    lcd_fill_round_rect(bar_x, y, bar_w, h, 5, COLOR_EYE_MAIN);
}

void lcd_init() {
    spi_init(SPI_PORT, 10 * 1000 * 1000);
    gpio_set_function(PIN_SCK, GPIO_FUNC_SPI);
    gpio_set_function(PIN_MOSI, GPIO_FUNC_SPI);

    gpio_init(PIN_CS);
    gpio_set_dir(PIN_CS, GPIO_OUT);
    gpio_put(PIN_CS, 1);

    gpio_init(PIN_DC);
    gpio_set_dir(PIN_DC, GPIO_OUT);

    gpio_init(PIN_RST);
    gpio_set_dir(PIN_RST, GPIO_OUT);

    gpio_put(PIN_RST, 1); sleep_ms(10);
    gpio_put(PIN_RST, 0); sleep_ms(20);
    gpio_put(PIN_RST, 1); sleep_ms(120);

    lcd_send_cmd(0x01); sleep_ms(150); // Software Reset
    lcd_send_cmd(0x11); sleep_ms(120); // Exit Sleep

    // Hardware orientation (MADCTL)
    lcd_send_cmd(0x36);
    lcd_send_data(0x00);

    lcd_send_cmd(0x3A); lcd_send_data(0x55); // 16-bit RGB565
    lcd_send_cmd(0x29); sleep_ms(10);        // Display ON
}

int main() {
    stdio_init_all();
    lcd_init();

    lcd_fill_screen(COLOR_BG);

    // Swapped eye dimensions (130 wide x 80 tall) to rotate graphic 90°
    int eye_w = 200;
    int eye_h = 150;

    // Centered along X (320px) and spaced along Y (480px)
    int eye_x = (SCREEN_WIDTH / 2) - (eye_w / 2); // X = 95
    int eye1_y = 120 - (eye_h / 2);                // Y = 80
    int eye2_y = 360 - (eye_h / 2);                // Y = 320

    draw_left_eye_open(eye_x, eye1_y, eye_w, eye_h);
    draw_right_eye_open(eye_x, eye2_y, eye_w, eye_h);

    while (true) {
        sleep_ms(4850);

        // Blink phase
        draw_eye_closed(eye_x, eye1_y, eye_w, eye_h);
        draw_eye_closed(eye_x, eye2_y, eye_w, eye_h);
        sleep_ms(150);

        // Re-open phase
        draw_left_eye_open(eye_x, eye1_y, eye_w, eye_h);
        draw_right_eye_open(eye_x, eye2_y, eye_w, eye_h);
    }
}