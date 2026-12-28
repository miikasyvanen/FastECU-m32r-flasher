"""Flash routine that runs on the M32170 itself, from RAM. Built here from machine code, no assembler needed.

Debug DMA cannot give flash commands: while the flash is in programming mode it does not answer DMA cycles. The CPU can,
so this small server is loaded to RAM and started. It follows the factory loader in block 0 of the stock ROM (0x550 and
0xAF8): FENTRY 0-1, FPROT 0-1, FELEVEL 0, FRESET 1-0, both halves of a command at the same address.

Mailbox at MAIL: +0 command (written last, cleared when done), +4 address, +8 result, +C heartbeat, +10 FSTAT polls.
Commands: 1 erase the block whose last halfword is at the address, 2 program the 256-byte page from BUF,
3 read the status register only (address = any flash address), 4 read the lock bits word at the address.
Result: status register (0x80 = finished without error), 0xDEAD0000 on timeout.
"""
CODE, MAIL, BUF = 0x808000, 0x80A000, 0x80A100
NOP = 0xF000


def build():
    out, labels, fix = [], {}, []

    def w(v):
        out.append(v)

    def label(n):
        labels[n] = len(out)

    def branch(op, n):                              # op holds everything but the displacement
        fix.append((len(out), n))
        w(op)

    seth = lambda d, v: w(0xD0C00000 | d << 24 | v)
    or3 = lambda d, s, v: w(0x80E00000 | d << 24 | s << 16 | v)
    and3 = lambda d, s, v: w(0x80C00000 | d << 24 | s << 16 | v)
    ldi = lambda d, v: w((0x6000 | d << 8 | v & 0xFF) << 16 | NOP)
    addi = lambda d, v: w((0x4000 | d << 8 | v & 0xFF) << 16 | NOP)
    st = lambda s, o, b: w(0xA0400000 | s << 24 | b << 16 | o)
    sth = lambda s, o, b: w(0xA0200000 | s << 24 | b << 16 | o)
    stb = lambda s, o, b: w(0xA0000000 | s << 24 | b << 16 | o)
    ld = lambda d, o, b: w(0xA0C00000 | d << 24 | b << 16 | o)
    lduh = lambda d, o, b: w(0xA0B00000 | d << 24 | b << 16 | o)
    ldub = lambda d, o, b: w(0xA0900000 | d << 24 | b << 16 | o)
    beq = lambda a, b, n: branch(0xB0000000 | a << 24 | b << 16, n)
    bne = lambda a, b, n: branch(0xB0100000 | a << 24 | b << 16, n)
    bra = lambda n: branch(0xFF000000, n)

    def const(d, v):
        seth(d, v >> 16)
        or3(d, d, v & 0xFFFF)

    def delay(n, tag):
        const(3, n)
        label(tag)
        addi(3, -1)
        bne(3, 0, tag)

    # r0 = 0, r8 = mailbox, r9 = SFR base, r10 = heartbeat, r4 = address, r5 = command
    ldi(0, 0)
    const(8, MAIL)
    const(9, 0x800000)
    ldi(10, 0)
    label("idle")
    addi(10, 1)
    st(10, 0xC, 8)
    ld(5, 0, 8)
    beq(5, 0, "idle")
    ld(4, 4, 8)
    ldi(6, 1)
    # enter programming mode
    stb(0, 0x7E2, 9)
    ldi(1, 0x10)
    stb(1, 0x7E2, 9)
    delay(100, "d1")
    ldi(2, 1)
    beq(5, 2, "unlock")
    ldi(2, 2)
    bne(5, 2, "freset")
    label("unlock")
    stb(0, 0x7E3, 9)
    stb(6, 0x7E3, 9)
    label("freset")
    stb(0, 0x7E4, 9)
    stb(6, 0x7E5, 9)
    stb(0, 0x7E5, 9)
    delay(100, "d2")
    ldi(2, 1)
    beq(5, 2, "erase")
    ldi(2, 2)
    beq(5, 2, "page")
    ldi(2, 4)
    beq(5, 2, "lock")
    bra("status")
    label("erase")
    const(1, 0x2020)
    sth(1, 0, 4)
    const(1, 0xD0D0)
    sth(1, 0, 4)
    bra("wait")
    label("page")
    const(1, 0x4141)
    sth(1, 0, 4)
    const(2, BUF)
    ldi(3, 0)
    const(7, 256)
    ld(1, 4, 8)
    label("copy")
    lduh(11, 0, 2)
    sth(11, 0, 1)
    addi(1, 2)
    addi(2, 2)
    addi(3, 2)
    bne(3, 7, "copy")
    label("wait")
    delay(100, "d3")
    const(3, 40000000)
    ldi(7, 0)
    label("poll")
    ldub(1, 0x7E1, 9)
    and3(1, 1, 1)
    bne(1, 0, "status")
    addi(7, 1)
    bne(7, 3, "poll")
    st(7, 0x10, 8)
    stb(6, 0x7E5, 9)                                # stuck: abort with FRESET
    stb(0, 0x7E5, 9)
    const(1, 0xDEAD0000)
    bra("leave")
    label("status")
    st(7, 0x10, 8)
    const(1, 0x7070)
    sth(1, 0, 4)
    lduh(1, 0, 4)
    bra("leave")
    label("lock")
    const(1, 0x7171)
    sth(1, 0, 4)
    lduh(1, 0, 4)
    label("leave")
    const(2, 0xFFFF)
    sth(2, 0, 4)
    stb(0, 0x7E2, 9)
    st(1, 8, 8)
    st(0, 0, 8)
    bra("idle")
    for i, n in fix:
        d = labels[n] - i
        out[i] |= d & (0xFFFFFF if out[i] >> 24 == 0xFF else 0xFFFF)
    return out


if __name__ == "__main__":
    c = build()
    print("%d words" % len(c), " ".join("%08X" % x for x in c))
