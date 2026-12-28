#!/usr/bin/env python3
"""Program the flash of the M32170F4 (ECU 4B44307106) over JTAG, with the CPU stopped in the debugger.

    python m32r_flash.py status                                 FP pin, flash status, lock bits (changes nothing)
    python m32r_flash.py write new.bin --backup dump.bin     show which blocks would be written
    python m32r_flash.py write new.bin --backup dump.bin --go     erase, program and verify them

The erase and program commands are given by a small routine running on the CPU from RAM (m32r_kernel.py), because the flash
does not answer debug DMA cycles while it is in programming mode. The routine is loaded and controlled by debug DMA and
started by feeding a jump through MON_CODE (0x10) with MON_ACCESS (0x13) = 8.
--backup is a full read of this very ECU; only blocks that differ from it are touched. Block 0 (reset code and the factory
CAN loader) is never written.
"""
import argparse, sys, time
import m32r_kernel as K
from m32r_jtag import Jtag, Fail, UsbFail, RADDR, RDATA, RTYPE, ACCESS, SIZE, check_id

BLOCKS = [(0, 0x4000), (0x4000, 0x2000), (0x6000, 0x2000), (0x8000, 0x8000)] + [(a, 0x10000) for a in range(0x10000, SIZE, 0x10000)]
FMOD = 0x8007E0
MON_CODE, MON_ACCESS, MON_NOP = 0x10, 0x13, 0x7000F000
PAGE = 256


class Flash(Jtag):
    def load(self, ir, v):
        """Queues a 32-bit value twice in a row. The first copy comes back on TDO while the second one goes in, so a clock
        glitch anywhere shows up before the value is used."""
        self.ir(ir)
        self.dr(64, v << 32 | v)

    def cycle(self, addr, kind, data):
        """One write cycle. It is started only after address and data have been echoed back correctly."""
        for _ in range(20):
            self.ir(RTYPE)
            self.dr(6, kind << 3 | kind)
            self.load(RADDR, addr)
            self.load(RDATA, data)
            t, a, d = self.run()
            if t >> 3 == kind and a >> 32 == addr and d >> 32 == data:
                self.ir(ACCESS)
                self.dr(3, 4)
                self.idle(8)
                self.run()
                return
            self.glitches += 1
        raise Fail("noise: address %06X does not arrive correctly" % addr)

    glitches = 0

    def burst(self, addr, data):
        """32-bit writes to consecutive addresses, checked like cycle(). Each transfer starts the write that has just been
        verified and loads the next one."""
        self.ir(RTYPE)
        self.dr(6, 5 << 3 | 5)
        if self.run()[0] >> 3 != 5:
            raise Fail("noise while setting the write type")
        i, start, tries = 0, False, 0
        while i < len(data) or start:
            if start:
                self.ir(ACCESS)
                self.dr(3, 4)
                self.idle(8)
            if i < len(data):
                v = int.from_bytes(data[i:i + 4], "big")
                self.load(RADDR, addr + i)
                self.load(RDATA, v)
            res = self.run()
            start = i < len(data) and res[-2] >> 32 == addr + i and res[-1] >> 32 == v
            if start:
                i, tries = i + 4, 0
            elif i < len(data):
                self.glitches, tries = self.glitches + 1, tries + 1
                if tries > 20:
                    raise Fail("noise: address %06X does not arrive correctly" % (addr + i))

    def store(self, addr, data):
        """burst() with a read-back, repeated until RAM holds exactly the given data."""
        for _ in range(5):
            self.burst(addr, data)
            if read(self, addr, len(data)) == data:
                return
        raise Fail("RAM at %06X does not take the data" % addr)

    def feed(self, *words):
        """Lets the stopped CPU execute single 32-bit instruction words."""
        for w in words:
            for x in (w, MON_NOP):
                self.ir(MON_CODE)
                self.dr(32, x)
                self.ir(MON_ACCESS)
                self.dr(4, 8)
                self.run()

    def start(self):
        """Loads the flash routine and jumps to it."""
        self.halt()
        self.store(K.CODE, b"".join(x.to_bytes(4, "big") for x in K.build()))
        self.store(K.MAIL, bytes(32))
        self.jump(K.CODE)
        a = self.beat()
        time.sleep(0.02)
        if self.beat() == a:
            raise Fail("the RAM routine did not start")

    def jump(self, addr):
        """Makes the halted CPU run code at addr. Uses the word at MAIL+1C to prove that fed instructions work."""
        check = K.MAIL + 0x1C
        for _ in range(5):
            self.feed(MON_NOP, 0xD1C00000 | addr >> 16, 0x81E10000 | addr & 0xFFFF,              # r1 = addr
                      0xD2C00000 | check >> 16, 0x82E20000 | check & 0xFFFF, 0xA1420000)         # store r1 at check
            if self.get(check) == addr:
                break
            # A freshly powered CPU ignored fed instructions on one ECU until MON_ACCESS had been taken through its other values.
            for v in range(8):
                self.halt()
                self.write(MON_CODE, 32, MON_NOP)
                self.write(MON_ACCESS, 4, v)
            self.halt()
        else:
            raise Fail("the CPU does not execute the fed instructions")
        self.feed(0x1FC1F000)                                                                    # jmp r1

    def beat(self):
        self.ir(RTYPE)
        self.dr(3, 4)
        self.ir(RADDR)
        self.dr(32, K.MAIL + 0xC)
        self.ir(ACCESS)
        self.dr(3, 4)
        self.idle(8)
        self.ir(RDATA)
        self.dr(32)
        return self.run()[-1]

    def command(self, n, addr, limit=3):
        """Runs a command of the RAM routine. The address is read back before the command is given."""
        self.store(K.MAIL + 4, addr.to_bytes(4, "big") + b"\x12\x34\x56\x78")
        self.cycle(K.MAIL, 5, n)
        end = time.time() + limit
        while self.get(K.MAIL):
            if time.time() > end:
                raise Fail("the RAM routine does not answer command %d" % n)
        return self.get(K.MAIL + 8)

    def get(self, addr, kind=4):
        """Read cycle, repeated until two results agree. kind: 4 = 32 bits, 2 = 16 bits."""
        last = None
        for _ in range(10):
            self.ir(RTYPE)
            self.dr(3, kind)
            self.ir(RADDR)
            self.dr(32, addr)
            self.ir(ACCESS)
            self.dr(3, 4)
            self.idle(8)
            self.ir(RDATA)
            self.dr(32)
            v = self.run()[-1]
            if kind == 2:
                v = v >> (0 if addr & 2 else 16) & 0xFFFF
            if v == last:
                return v
            last = v
        raise Fail("read at %06X is unstable" % addr)

    def regs(self):
        v = self.get(FMOD)
        return {"FP": v >> 24 & 1, "ready": v >> 16 & 1, "FENTRY": v >> 12 & 1, "FPROT": v & 1}

    def locks(self):
        return [self.command(4, a + n - 2) & 0x4040 != 0x4040 for a, n in BLOCKS]

    def erase(self, block):
        if block == 0:
            raise Fail("block 0 is refused by this program")
        a, n = BLOCKS[block]
        self.finish(self.command(1, a + n - 2, 30), "erasing block %d" % block)

    def page(self, a, data):
        self.store(K.BUF, data)
        self.finish(self.command(2, a, 5), "page %05X" % a)

    def finish(self, s, what):
        if s & 0xFF80 != 0x8080 and s != 0x80 or s & 0x38:
            raise Fail("%s: flash error, status %08X" % (what, s))


def read(j, a, n):
    """Reads until two passes agree."""
    last = None
    for _ in range(12):
        try:
            v = b"".join(w.to_bytes(4, "big") for w in j.block(a, n // 4))
        except UsbFail:
            continue
        if v == last:
            return v
        last = v
    raise Fail("read at %05X is unstable" % a)


def program(j, new, block):
    a, n = BLOCKS[block]
    for attempt in range(4):
        t = time.time()
        try:
            if attempt:
                j.start()
            j.erase(block)
            todo = [p for p in range(a, a + n, PAGE) if new[p:p + PAGE] != b"\xFF" * PAGE]
            for k, p in enumerate(todo):
                j.page(p, new[p:p + PAGE])
                if k % 32 == 0:
                    print("  block %d: %3d%%  glitches caught: %d" % (block, 100 * k // len(todo), j.glitches), flush=True)
            if not j.halted():
                raise Fail("the CPU is no longer halted")
            bad = [p for p in range(a, a + n, 1024) if read(j, p, 1024) != new[p:p + 1024]]
        except Fail as e:
            print("  block %d: %s; erasing and writing it again" % (block, e), flush=True)
            j.reset()
            continue
        print("  block %d: written in %.0f s, %s" % (block, time.time() - t, "verified" if not bad else "differs in %d places, repeating" % len(bad)), flush=True)
        if not bad:
            return
    raise Fail("block %d cannot be written correctly" % block)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=["status", "write"])
    p.add_argument("file", nargs="?")
    p.add_argument("--backup")
    p.add_argument("--go", action="store_true")
    a = p.parse_args()
    j = None
    try:
        if a.action == "write":
            if not a.file or not a.backup:
                p.error("give the file to write and --backup with a dump of this ECU")
            new, old = (open(f, "rb").read() for f in (a.file, a.backup))
            if len(new) != SIZE or len(old) != SIZE:
                raise Fail("both files must be exactly 512 KB")
            todo = [i for i, (s, n) in enumerate(BLOCKS) if new[s:s + n] != old[s:s + n]]
            print("blocks to write:", ", ".join("%d (%05X-%05X)" % (i, BLOCKS[i][0], sum(BLOCKS[i]) - 1) for i in todo) or "none")
            if 0 in todo:
                raise Fail("the files differ in block 0, which this program never writes")
            if not a.go or not todo:
                print("nothing was written" + ("; add --go to write" if todo else ""))
                return 0
        j = Flash()
        check_id(j)
        j.halt()
        print("flash registers:", j.regs())
        if not j.regs()["FP"]:
            raise Fail("the FP pin is low, so the CPU does not allow flash writes")
        j.start()
        locks = j.locks()
        if j.command(3, 0) & 0xFF != 0x80:
            raise Fail("the flash does not report ready")
        print("write-protected blocks:", [i for i, x in enumerate(locks) if x] or "none")
        if a.action == "write" and any(locks[i] for i in todo):
            raise Fail("a block to write is locked and this program does not unlock it")
        if a.action == "write":
            for i in todo:
                program(j, new, i)
            print("OK, all blocks written and verified")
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
