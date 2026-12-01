"""BerryIMUv3 I2C driver: LSM6DSL (accel/gyro), LIS3MDL (mag), BMP388 (pressure)."""
import struct
import time

try:
    from smbus2 import SMBus
except ImportError:
    from smbus import SMBus

LSM6DSL = 0x6A
LIS3MDL = 0x1C
BMP388 = 0x77

ACC_SENS = 0.122e-3   # g/LSB   (+/-4 g)
GYR_SENS = 17.50e-3   # dps/LSB (500 dps)
MAG_SENS = 1.0 / 6842.0


def _s16(lo, hi):
    v = (hi << 8) | lo
    return v - 65536 if v > 32767 else v


class BerryIMU:
    def __init__(self, bus=1, use_baro=True):
        self.b = SMBus(bus)
        self._init_lsm6dsl()
        self.has_baro = False
        if use_baro:
            try:
                self._init_bmp388()
                self.has_baro = True
            except Exception as e:
                print(f"BMP388 not used: {e}")

    # ---------- accel + gyro ----------
    def _init_lsm6dsl(self):
        if self.b.read_byte_data(LSM6DSL, 0x0F) != 0x6A:
            raise RuntimeError("LSM6DSL not found at 0x6A")
        self.b.write_byte_data(LSM6DSL, 0x12, 0x44)  # BDU, auto-increment
        self.b.write_byte_data(LSM6DSL, 0x10, 0x58)  # accel 208 Hz, +/-4 g
        self.b.write_byte_data(LSM6DSL, 0x11, 0x54)  # gyro 208 Hz, 500 dps
        time.sleep(0.05)

    def read_ag(self):
        """Returns (accel [g] xyz, gyro [dps] xyz) in the IMU's own axes."""
        d = self.b.read_i2c_block_data(LSM6DSL, 0x22, 12)
        g = [_s16(d[i], d[i + 1]) * GYR_SENS for i in (0, 2, 4)]
        a = [_s16(d[i], d[i + 1]) * ACC_SENS for i in (6, 8, 10)]
        return a, g

    # ---------- pressure ----------
    def _init_bmp388(self):
        if self.b.read_byte_data(BMP388, 0x00) != 0x50:
            raise RuntimeError("BMP388 not found at 0x77")
        self.b.write_byte_data(BMP388, 0x7E, 0xB6)
        time.sleep(0.01)
        c = bytes(self.b.read_i2c_block_data(BMP388, 0x31, 21))
        T1, T2, T3, P1, P2, P3, P4, P5, P6, P7, P8, P9, P10, P11 = struct.unpack(
            "<HHbhhbbHHbbhbb", c)
        self.k = {
            "t1": T1 * 2.0**8, "t2": T2 / 2.0**30, "t3": T3 / 2.0**48,
            "p1": (P1 - 2**14) / 2.0**20, "p2": (P2 - 2**14) / 2.0**29,
            "p3": P3 / 2.0**32, "p4": P4 / 2.0**37, "p5": P5 * 2.0**3,
            "p6": P6 / 2.0**6, "p7": P7 / 2.0**8, "p8": P8 / 2.0**15,
            "p9": P9 / 2.0**48, "p10": P10 / 2.0**48, "p11": P11 / 2.0**65,
        }
        self.b.write_byte_data(BMP388, 0x1C, 0x03)  # press x8, temp x1
        self.b.write_byte_data(BMP388, 0x1D, 0x04)  # 12.5 Hz
        self.b.write_byte_data(BMP388, 0x1F, 0x04)  # IIR coeff 3
        self.b.write_byte_data(BMP388, 0x1B, 0x33)  # normal mode
        time.sleep(0.1)

    def read_pressure(self):
        """Returns pressure in Pa."""
        k = self.k
        d = self.b.read_i2c_block_data(BMP388, 0x04, 6)
        rp = d[0] | (d[1] << 8) | (d[2] << 16)
        rt = d[3] | (d[4] << 8) | (d[5] << 16)
        pd1 = rt - k["t1"]
        t = pd1 * k["t2"] + pd1 * pd1 * k["t3"]
        o1 = k["p5"] + k["p6"] * t + k["p7"] * t**2 + k["p8"] * t**3
        o2 = rp * (k["p1"] + k["p2"] * t + k["p3"] * t**2 + k["p4"] * t**3)
        o3 = rp**2 * (k["p9"] + k["p10"] * t) + rp**3 * k["p11"]
        return o1 + o2 + o3

    def close(self):
        self.b.close()


def pressure_to_alt(p, p0=101325.0):
    return 44330.0 * (1.0 - (p / p0) ** (1.0 / 5.255))
