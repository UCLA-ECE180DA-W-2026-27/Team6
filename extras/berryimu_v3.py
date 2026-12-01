#!/usr/bin/env python3
"""
BerryIMUv3 live reader for Raspberry Pi (I2C bus 1)
  LSM6DSL  @ 0x6A  accelerometer + gyroscope (+ die temp)
  LIS3MDL  @ 0x1C  magnetometer
  BMP388   @ 0x77  pressure + temperature
Run:  python3 berryimu_v3.py
"""
import math
import struct
import time

try:
    from smbus2 import SMBus
except ImportError:
    from smbus import SMBus

BUS = 1
LSM6DSL = 0x6A
LIS3MDL = 0x1C
BMP388 = 0x77

# ---------------- helpers ----------------
def s16(lo, hi):
    v = (hi << 8) | lo
    return v - 65536 if v > 32767 else v

# ---------------- LSM6DSL ----------------
ACC_SENS = 0.122e-3   # g/LSB at +/-4 g
GYR_SENS = 17.50e-3   # dps/LSB at 500 dps

def lsm6dsl_init(b):
    if b.read_byte_data(LSM6DSL, 0x0F) != 0x6A:
        raise RuntimeError("LSM6DSL not found (WHO_AM_I != 0x6A)")
    b.write_byte_data(LSM6DSL, 0x12, 0x44)  # CTRL3_C: BDU=1, IF_INC=1
    b.write_byte_data(LSM6DSL, 0x10, 0x48)  # CTRL1_XL: 104 Hz, +/-4 g
    b.write_byte_data(LSM6DSL, 0x11, 0x44)  # CTRL2_G: 104 Hz, 500 dps

def lsm6dsl_read(b):
    d = b.read_i2c_block_data(LSM6DSL, 0x20, 14)  # TEMP, GYRO xyz, ACC xyz
    t = 25.0 + s16(d[0], d[1]) / 256.0
    g = [s16(d[i], d[i + 1]) * GYR_SENS for i in (2, 4, 6)]
    a = [s16(d[i], d[i + 1]) * ACC_SENS for i in (8, 10, 12)]
    return a, g, t

# ---------------- LIS3MDL ----------------
MAG_SENS = 1.0 / 6842.0  # gauss/LSB at +/-4 gauss

def lis3mdl_init(b):
    if b.read_byte_data(LIS3MDL, 0x0F) != 0x3D:
        raise RuntimeError("LIS3MDL not found (WHO_AM_I != 0x3D)")
    b.write_byte_data(LIS3MDL, 0x20, 0xFC)  # CTRL_REG1: temp on, UHP XY, 80 Hz
    b.write_byte_data(LIS3MDL, 0x21, 0x00)  # CTRL_REG2: +/-4 gauss
    b.write_byte_data(LIS3MDL, 0x22, 0x00)  # CTRL_REG3: continuous
    b.write_byte_data(LIS3MDL, 0x23, 0x0C)  # CTRL_REG4: UHP Z
    b.write_byte_data(LIS3MDL, 0x24, 0x40)  # CTRL_REG5: BDU

def lis3mdl_read(b):
    d = b.read_i2c_block_data(LIS3MDL, 0x80 | 0x28, 6)  # MSB set = auto-increment
    return [s16(d[i], d[i + 1]) * MAG_SENS for i in (0, 2, 4)]

# ---------------- BMP388 ----------------
def bmp388_init(b):
    if b.read_byte_data(BMP388, 0x00) != 0x50:
        raise RuntimeError("BMP388 not found (CHIP_ID != 0x50)")
    b.write_byte_data(BMP388, 0x7E, 0xB6)   # soft reset
    time.sleep(0.01)
    c = bytes(b.read_i2c_block_data(BMP388, 0x31, 21))
    T1, T2, T3, P1, P2, P3, P4, P5, P6, P7, P8, P9, P10, P11 = struct.unpack(
        "<HHbhhbbHHbbhbb", c)
    k = {
        "t1": T1 * 2.0**8,  "t2": T2 / 2.0**30, "t3": T3 / 2.0**48,
        "p1": (P1 - 2**14) / 2.0**20, "p2": (P2 - 2**14) / 2.0**29,
        "p3": P3 / 2.0**32, "p4": P4 / 2.0**37, "p5": P5 * 2.0**3,
        "p6": P6 / 2.0**6,  "p7": P7 / 2.0**8,  "p8": P8 / 2.0**15,
        "p9": P9 / 2.0**48, "p10": P10 / 2.0**48, "p11": P11 / 2.0**65,
    }
    b.write_byte_data(BMP388, 0x1C, 0x03)  # OSR: press x8, temp x1
    b.write_byte_data(BMP388, 0x1D, 0x04)  # ODR: 12.5 Hz
    b.write_byte_data(BMP388, 0x1F, 0x04)  # IIR coeff 3
    b.write_byte_data(BMP388, 0x1B, 0x33)  # PWR_CTRL: press+temp on, normal mode
    time.sleep(0.1)
    return k

def bmp388_read(b, k):
    d = b.read_i2c_block_data(BMP388, 0x04, 6)
    rp = d[0] | (d[1] << 8) | (d[2] << 16)
    rt = d[3] | (d[4] << 8) | (d[5] << 16)
    # temperature compensation (datasheet sec. 9.2)
    pd1 = rt - k["t1"]
    t = pd1 * k["t2"] + pd1 * pd1 * k["t3"]
    # pressure compensation (datasheet sec. 9.3)
    o1 = k["p5"] + k["p6"] * t + k["p7"] * t**2 + k["p8"] * t**3
    o2 = rp * (k["p1"] + k["p2"] * t + k["p3"] * t**2 + k["p4"] * t**3)
    o3 = rp**2 * (k["p9"] + k["p10"] * t) + rp**3 * k["p11"]
    p = o1 + o2 + o3  # Pa
    return p, t

def altitude(p, p0=101325.0):
    return 44330.0 * (1.0 - (p / p0) ** (1.0 / 5.255))

# ---------------- main ----------------
def main():
    with SMBus(BUS) as b:
        lsm6dsl_init(b)
        lis3mdl_init(b)
        k = bmp388_init(b)
        print("BerryIMUv3 OK - Ctrl+C to stop\n")
        while True:
            a, g, tc = lsm6dsl_read(b)
            m = lis3mdl_read(b)
            p, tb = bmp388_read(b, k)

            roll = math.degrees(math.atan2(a[1], a[2]))
            pitch = math.degrees(math.atan2(-a[0], math.hypot(a[1], a[2])))
            hdg = (math.degrees(math.atan2(m[1], m[0])) + 360) % 360  # flat, uncalibrated

            print("\033[H\033[J", end="")  # clear terminal
            print(f"ACC  [g]   X {a[0]:+7.3f}  Y {a[1]:+7.3f}  Z {a[2]:+7.3f}")
            print(f"GYRO [dps] X {g[0]:+8.2f} Y {g[1]:+8.2f} Z {g[2]:+8.2f}")
            print(f"MAG  [G]   X {m[0]:+7.3f}  Y {m[1]:+7.3f}  Z {m[2]:+7.3f}")
            print(f"Roll {roll:+7.1f} deg   Pitch {pitch:+7.1f} deg   Heading {hdg:6.1f} deg")
            print(f"Pressure {p/100:8.2f} hPa   Alt {altitude(p):7.1f} m")
            print(f"Temp BMP388 {tb:6.2f} C   Temp LSM6DSL {tc:6.2f} C")
            time.sleep(0.1)

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
