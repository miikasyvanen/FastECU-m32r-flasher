#!/usr/bin/env python3
"""Read the flash of the M32170 (ECU 4B44307106) through N002 and a CH347 adapter. READ ONLY.

    python m32r_jtag.py id                 IDCODE, connection quality
    python m32r_jtag.py read out.bin [--compare known.bin ...]    read 512 KB, every block twice

The debug registers are not in the public manual. Their numbers come from FastECU (kernelcomms.h, GPL-3.0). How to use
them was found on the real ECU:
    MDM_SETUP   = 2          switches the debug module on
    MDM_CONTROL = 0xC0020    bit 19 resets the CPU, bit 18 stops it in the debugger; bit 6 reads 1 when it is stopped
    DMA_RADDR   = address, DMA_RTYPE = 4 (read, 32 bits; 0 = byte, 2 = halfword), DMA_ACCESS = 4 (start), then DMA_RDATA
"""
import argparse, ctypes, os, sys, time

IDCODE, SIZE, BLOCK = 0x03220039, 0x80000, 256          # BLOCK in words
RADDR, RDATA, RTYPE, ACCESS = 0x18, 0x19, 0x1A, 0x1B
MDM_CONTROL, MDM_SETUP, HALT = 0x09, 0x0A, 0xC0020    # HALT: bit 19 = reset, bit 18 = stop in the debugger

class Fail(Exception):
    pass


class UsbFail(Fail):
    """The adapter lost a reply. The CPU is not affected, the block just has to be read again."""


class Jtag:
    """Clocks the JTAG lines through the vendor DLL (command 0xD2 returns TDO for every clock)."""

    def __init__(self):
        try:
            self.d = ctypes.WinDLL("CH347DLLA64.DLL")
        except AttributeError:
            raise Fail("this program needs Windows, because it uses the CH347 DLL")
        except OSError:
            raise Fail("the CH347 driver is not installed")
        self.d.CH347OpenDevice.restype = ctypes.c_void_p
        h = self.d.CH347OpenDevice(0)
        if h in (None, 0, ctypes.c_void_p(-1).value) or not self.d.CH347Jtag_INIT(0, 0) & 1:
            raise Fail("the adapter does not answer: check USB and the DIP switches (M3)")
        self.d.CH347SetTimeout(0, 300, 300)
        self.q, self.marks, self.lines = [], [], 2
        self.reset()
        self.run()

    def reset(self):
        self.q += [(1, 1)] * 6 + [(0, 1)]

    def ir(self, v):
        self.q += [(1, 1), (1, 1), (0, 1), (0, 1)] + [(int(i == 5), v >> i & 1) for i in range(6)] + [(1, 1), (0, 1)]

    def dr(self, n, v=0):
        self.q += [(1, 1), (0, 1), (0, 1)]
        self.marks.append((len(self.q), n))
        self.q += [(int(i == n - 1), v >> i & 1) for i in range(n)] + [(1, 1), (0, 1)]

    def idle(self, n):
        self.q += [(0, 1)] * n

    def run(self):
        """Sends everything that is queued and returns the values of all data register scans.

        Edges on TDI and TMS couple into TCK and can make a false clock edge, which shifts the data by one bit. So lines rise
        only while TCK is high and fall only while it is low: the disturbance then pushes TCK to where it already is.
        The adapter returns one TDO sample for every byte with TCK high."""
        packets, size = [], 100
        bits = [tms << 1 | tdi << 4 for tms, tdi in self.q]
        for i in range(0, len(bits), size):
            part = bits[i:i + size]
            b = bytearray((0x21 | self.lines, 0x21 | self.lines | part[0]))
            cur = self.lines | part[0]
            for k, v in enumerate(part, i):
                n = v | (bits[k + 1] if k + 1 < len(bits) else 0)
                b += bytes((0x20 | cur, 0x20 | v | cur & 0x10, 0x20 | v, 0x21 | v, 0x21 | n))      # 0x20 = TRST high, 1 = TCK
                cur = n
            self.lines = cur
            packets.append((bytes((0xD2, len(b) & 255, len(b) >> 8)) + bytes(b), 5 + 2 * len(part)))
        out = []
        for i in range(0, len(packets), 4):             # four packets under way at once: most of the time is USB latency
            group, got, want = packets[i:i + 4], b"", sum(n for _, n in packets[i:i + 4])
            ok = True
            for pk, _ in group:
                n = ctypes.c_ulong(len(pk))
                ok = ok and self.d.CH347WriteData(0, pk, ctypes.byref(n)) & 1 and n.value == len(pk)
            while ok and len(got) < want:
                buf, m = ctypes.create_string_buffer(1024), ctypes.c_ulong(512)
                ok = self.d.CH347ReadData(0, buf, ctypes.byref(m)) & 1 and m.value
                got += buf.raw[:m.value]
            at = 0
            for pk, n in group:                         # the header holds half the number of bytes sent
                ok = ok and got[at] == 0xD2 and got[at + 1] | got[at + 2] << 8 == (len(pk) - 3) // 2
                out += [x & 1 for x in got[at + 5:at + n:2]]
                at += n
            if not ok or len(got) != want:
                self.q, self.marks, self.lines = [], [], 2
                self.drain()
                raise UsbFail("adapter communication error (%d of %d bytes)" % (len(got), want))
        res = [sum(out[a + i] << i for i in range(n)) for a, n in self.marks]
        self.q, self.marks = [], []
        return res

    def drain(self):
        """Throws away late replies, so that the next one is not mixed up with them."""
        self.d.CH347SetTimeout(0, 50, 50)
        for _ in range(20):
            m = ctypes.c_ulong(512)
            if not self.d.CH347ReadData(0, ctypes.create_string_buffer(1024), ctypes.byref(m)) & 1 or not m.value:
                break
        self.d.CH347SetTimeout(0, 300, 300)
        self.reset()

    def write(self, ir, n, v):
        self.ir(ir)
        self.dr(n, v)
        return self.run()[0]

    def idcode(self):
        self.reset()
        return self.write(2, 32, 0)

    def halt(self):
        """Resets the CPU and stops it in the debugger before it runs any code from the flash."""
        self.reset()
        self.write(MDM_SETUP, 2, 2)
        self.write(MDM_CONTROL, 20, 0x20)          # the request must go away first, or a stopped CPU is not reset again
        self.write(MDM_CONTROL, 20, HALT)
        time.sleep(0.01)
        if not self.halted():
            raise Fail("the CPU cannot be halted (MDM_CONTROL = %05X)" % self.write(MDM_CONTROL, 20, HALT))

    def halted(self):
        return bool(self.write(MDM_CONTROL, 20, HALT) & 0x40)

    def block(self, addr, n):
        """n words of 32 bits. Debug DMA: address, type (4 = read a word), start."""
        if not self.halted():
            self.halt()
        self.ir(RTYPE)
        self.dr(3, 4)
        out = []
        for i in range(n):
            self.ir(RADDR)
            self.dr(32, addr + 4 * i)
            self.ir(ACCESS)
            self.dr(3, 4)
            self.idle(8)
            self.ir(RDATA)
            self.dr(32)
            if i % 32 == 31 or i == n - 1:
                r = self.run()
                out += r[-(3 * (i % 32 + 1)):][2::3]
        return out

    def close(self):
        self.d.CH347CloseDevice(0)


def check_id(j, times=20):
    ids = [j.idcode() for _ in range(times)]
    good = ids.count(IDCODE)
    print("IDCODE: %s, correct %d of %d" % (" ".join("%08X" % i for i in sorted(set(ids))), good, times))
    if good != times:
        if set(ids) <= {0, 0xFFFFFFFF}:
            raise Fail("the CPU does not answer: check bridges A-E, ground, supply and TRST (N002.7 above about 4 V)")
        raise Fail("the connection is not reliable: shorten the wires or improve the ground")


def read_all(j, name, size):
    part = name + ".part"
    data = bytearray(open(part, "rb").read()) if os.path.exists(part) else bytearray()
    data = data[:len(data) // (BLOCK * 4) * (BLOCK * 4)]
    if data:
        print("resuming at %05X" % len(data))
    t0, first, retries, usb = time.time(), len(data), 0, 0
    with open(part, "ab") as f:
        f.truncate(len(data))
        while len(data) < size:
            a = len(data)
            why = ""
            for _ in range(12):
                try:
                    x, y = j.block(a, BLOCK), j.block(a, BLOCK)
                    if x == y and j.idcode() == IDCODE:
                        break
                    why = "reads differently every time"
                except UsbFail as e:
                    usb, why = usb + 1, str(e)
                retries += 1
            else:
                raise Fail("block %05X: %s. Data so far is in %s, the same command resumes" % (a, why, part))
            b = b"".join(v.to_bytes(4, "big") for v in x)
            f.write(b)
            f.flush()
            data += b
            if a % 0x4000 == 0 or len(data) >= size:
                dt = time.time() - t0
                left = dt / (len(data) - first) * (size - len(data))
                print("  %05X  %3d%%  retries %d (USB %d), about %d s left" % (a, 100 * len(data) // size, retries, usb, left), flush=True)
    os.replace(part, name)
    return bytes(data)


def compare(data, files):
    for f in files:
        k = open(f, "rb").read()[:len(data)]
        d = [i for i in range(0, len(data), 4) if data[i:i + 4] != k[i:i + 4]]
        print("%-28s %s" % (os.path.basename(f), "identical" if not d else "different words: %d (from %05X to %05X)" % (len(d), d[0], d[-1])))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=["id", "read"])
    p.add_argument("file", nargs="?")
    p.add_argument("--compare", nargs="*", default=[], help="known ROMs to compare with")
    p.add_argument("--size", type=lambda v: int(v, 0), default=SIZE, help="number of bytes to read")
    a = p.parse_args()
    if a.action == "read":
        if not a.file:
            p.error("give the output file name")
        if os.path.exists(a.file):
            p.error("%s already exists, choose another name" % a.file)
    j = None
    try:
        j = Jtag()
        check_id(j)
        if a.action == "read":
            compare(read_all(j, a.file, a.size), a.compare)
        print("OK")
        return 0
    except (Fail, OSError) as e:
        print("ERROR:", e)
        return 2
    finally:
        if j:
            j.close()


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf8", errors="replace")
    sys.exit(main())
