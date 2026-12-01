#!/usr/bin/env python3
"""
BerryIMUv3 over SPI (LSM6DSL accel + gyro) on Raspberry Pi SPI0, CE0
Requires JP7 closed. Run:  python3 berryimu_v3_spi.py
"""
import math
import time
import spidev

RD = 0x80                # read flag (bit 7 = 1)
ACC_SENS = 0.122e-3      # g/LSB at +/-4 g
GYR_SENS = 17.50e-3      # dps/LSB at 500 dps

spi = spidev.SpiDev()
spi.open(0, 0)           # bus 0, CE0 (pin 24)
spi.mode = 3             # LSM6DSL: CPOL=1, CPHA=1
spi.max_speed_hz = 5_000_000

def wr(reg, val):
    spi.xfer2([reg & 0x7F, val])

def rd(reg, n=1):
    return spi.xfer2([reg | RD] + [0] * n)[1:]

def s16(lo, hi):
    v = (hi << 8) | lo
    return v - 65536 if v > 32767 else v

def init():
    who = rd(0x0F)[0]
    if who != 0x6A:
        raise RuntimeError(f"LSM6DSL not found over SPI (WHO_AM_I = 0x{who:02X}, expected 0x6A)")
    wr(0x12, 0x44)  # CTRL3_C: BDU=1, IF_INC=1 (auto-increment)
    wr(0x13, 0x04)  # CTRL4_C: I2C_disable=1 (SPI only)
    wr(0x10, 0x48)  # CTRL1_XL: 104 Hz, +/-4 g
    wr(0x11, 0x44)  # CTRL2_G: 104 Hz, 500 dps

def read():
    d = rd(0x20, 14)  # TEMP(2) GYRO xyz(6) ACC xyz(6)
    t = 25.0 + s16(d[0], d[1]) / 256.0
    g = [s16(d[i], d[i + 1]) * GYR_SENS for i in (2, 4, 6)]
    a = [s16(d[i], d[i + 1]) * ACC_SENS for i in (8, 10, 12)]
    return a, g, t

def main():
    init()
    print("LSM6DSL over SPI OK - Ctrl+C to stop\n")
    while True:
        a, g, t = read()
        roll = math.degrees(math.atan2(a[1], a[2]))
        pitch = math.degrees(math.atan2(-a[0], math.hypot(a[1], a[2])))
        print("\033[H\033[J", end="")
        print(f"ACC  [g]   X {a[0]:+7.3f}  Y {a[1]:+7.3f}  Z {a[2]:+7.3f}")
        print(f"GYRO [dps] X {g[0]:+8.2f} Y {g[1]:+8.2f} Z {g[2]:+8.2f}")
        print(f"Roll {roll:+7.1f} deg   Pitch {pitch:+7.1f} deg   Temp {t:6.2f} C")
        time.sleep(0.05)

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        spi.close()
