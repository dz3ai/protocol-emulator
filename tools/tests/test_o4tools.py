#!/usr/bin/env python3
"""Tests for tools/o4asm.py and tools/o4sched.py.

    python3 tools/tests/test_o4tools.py        (or: pytest tools/tests)
"""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import o4asm   # noqa: E402
import o4sched  # noqa: E402


def raises(exc, fn):
    try:
        fn()
    except exc:
        return True
    return False


# --- assembler --------------------------------------------------------------
def test_reference_encodings():
    """Independent reference words (RISC-V unprivileged spec, RV32I)."""
    known = {
        "addi x1, x0, 5": 0x00500093,
        "add x1, x2, x3": 0x003100B3,
        "sub x1, x2, x3": 0x403100B3,
        "lw x5, 4(x6)": 0x00432283,
        "sw x5, 8(x6)": 0x00532423,
        "beq x1, x2, .+16": 0x00208863,
        "jal x1, .+8": 0x008000EF,
        "lui a0, 0x12345": 0x12345537,
        "slli t0, t0, 3": 0x00329293,
        # srai = slli with funct7 0100000 in imm[11:5] and funct3 101
        "srai t0, t0, 3": (0b0100000 << 25) | (3 << 20) | (5 << 15) | (0b101 << 12) | (5 << 7) | 0x13,
        "sltiu t0, t1, -1": 0xFFF33293,
        "auipc x2, 0x1": 0x00001117,
    }
    for text, word in known.items():
        got = o4asm.assemble(text).words
        assert got == [word], f"{text}: got {got[0]:#010x}, want {word:#010x}"
        assert o4asm.assemble(o4asm.decode(word)).words == [word], text


def test_round_trip_boundaries():
    """Every instruction survives encode -> decode -> encode at both immediate
    limits; one step beyond the limit is refused."""
    rng = random.Random(1)

    def r():
        return f"x{rng.randrange(32)}"

    ok, bad = [], []
    for m in o4asm.I_OPS:
        ok += [f"{m} {r()}, {r()}, {i}" for i in (-2048, 2047)]
        bad += [f"{m} x1, x2, {i}" for i in (-2049, 2048)]
    for m in o4asm.R_OPS:
        ok.append(f"{m} x31, x1, x2")
    for m in o4asm.SHIFT_OPS:
        ok += [f"{m} x1, x2, {sh}" for sh in (0, 31)]
        bad += [f"{m} x1, x2, {sh}" for sh in (-1, 32)]
    for m in list(o4asm.LOAD_OPS) + list(o4asm.STORE_OPS):
        align = 4 if m in ("lw", "sw") else 2 if m in ("lh", "lhu", "sh") else 1
        ok += [f"{m} x1, {i}(x2)" for i in (-2048, 2048 - align)]
        bad += [f"{m} x1, {i}(x2)" for i in (-2049, 2048)]
    for m in o4asm.BRANCH_OPS:
        ok += [f"{m} x1, x2, {o}" for o in (".-4096", ".+4094")]
        bad += [f"{m} x1, x2, {o}" for o in (".-4098", ".+4096", ".+3")]
    ok += ["jal x3, .-1048576", "jal x3, .+1048574", "jalr x1, -2048(x5)", "jalr x1, 2047(x5)",
           "lui x1, 0", "lui x1, 0xfffff", "auipc x1, 0xfffff"]
    bad += ["jal x3, .-1048578", "jal x3, .+1048576", "jal x3, .+1", "jalr x1, 2048(x5)", "lui x1, 0x100000"]
    for text in ok:
        w = o4asm.assemble(text).words[0]
        assert o4asm.assemble(o4asm.decode(w)).words[0] == w, f"{text}: {w:#010x} -> {o4asm.decode(w)!r}"
    for text in bad:
        assert raises(o4asm.AsmError, lambda t=text: o4asm.assemble(t)), f"{text} should not assemble"


def test_program_and_symbols():
    prog = o4asm.assemble("""
        .equ COUNT, 3
        start:  li   t1, 3
                lui  t0, 0x80000
                sw   t1, 0(t0)
                li   t1, 1
                sw   t1, 4(t0)
        loop:   j    loop
        .word 0xDEADBEEF, 'A'
    """)
    assert prog.words[:6] == [0x00300313, 0x800002B7, 0x0062A023, 0x00100313, 0x0062A223, 0x0000006F]
    assert prog.words[6:] == [0xDEADBEEF, 0x41]
    assert prog.labels["loop"] == 0x14 and prog.labels["start"] == 0
    assert raises(o4asm.AsmError, lambda: o4asm.assemble("beqz t0, nowhere"))
    assert raises(o4asm.AsmError, lambda: o4asm.assemble("lw t0, 2(t1)"))          # misaligned
    assert raises(o4asm.AsmError, lambda: o4asm.assemble("addi t0, t1, 3000"))     # imm too large
    assert raises(o4asm.AsmError, lambda: o4asm.assemble("addi t0, q1, 1"))        # bad register
    assert o4asm.assemble("li a0, 0x80001234").words == [0x80001537, 0x23450513]   # lui + addi, no borrow
    # lo sign-extends: 0x7FFFF800 = lui 0x80000 then addi -2048 (imm field 0x800)
    assert o4asm.assemble("li a0, 0x7FFFF800").words == [0x80000537, 0x80050513]
    assert o4asm.assemble(".equ N, 3\nli a0, N").words == [0x00000537, 0x00350513]  # a symbol is always lui+addi
    assert raises(o4asm.AsmError, lambda: o4asm.assemble(".word 0x100000000"))    # does not fit


def test_branch_forward_backward():
    """Labels resolve to PC-relative offsets: both targets are 8 bytes ahead."""
    prog = o4asm.assemble("""
        beq x1, x2, fwd
        bne x1, x2, back
        fwd:   nop
        back:  nop
    """)
    assert [o4asm.decode(w) for w in prog.words[:2]] == ["beq x1, x2, .+8", "bne x1, x2, .+8"]
    back = o4asm.assemble("t: nop\nbne x1, x2, t")
    assert o4asm.decode(back.words[1]) == "bne x1, x2, .-4"


# --- schedule compiler ------------------------------------------------------
def test_schedule_matches_w2_encoder():
    """The W2 end-to-end test's hand-built table, rebuilt through the compiler."""
    s = o4sched.Schedule()
    for t, o, oe in [(5, 0x00A5, 0x0F), (9, 0x1234, 0xF0), (15, 0xBEEF, 0x3C)]:
        s.at(t, o, oe)
    assert s.words() == [5, 0x0F00A5, 9, 0xF01234, 15, 0x3CBEEF]
    assert s.to_bytes() == b"".join(w.to_bytes(4, "little") for w in s.words())


def test_schedule_rules():
    s = o4sched.Schedule()
    s.at(4, 0).at(8, 1)                          # legal edges
    assert s.count() == 2 and s.end == 12
    assert raises(o4sched.SchedError, lambda: o4sched.Schedule().entries())
    assert raises(o4sched.SchedError, lambda: o4sched.Schedule().at(3, 0).entries())        # before T >= 4
    assert raises(o4sched.SchedError, lambda: o4sched.Schedule().at(4, 0).at(7, 1).entries())  # gap < 4
    assert raises(o4sched.SchedError, lambda: o4sched.Schedule().hold(0, 0, cycles=3))
    assert raises(o4sched.SchedError, lambda: o4sched.Schedule().at(4, 1 << 16).entries())  # out too wide
    assert raises(o4sched.SchedError, lambda: o4sched.Schedule().at(4, 0, oe=1 << 8).entries())
    big = o4sched.Schedule()
    for i in range(513):
        big.hold(0, 0)
    assert raises(o4sched.SchedError, big.entries)                                     # SRAM size


def test_hold_cursor_and_protocols():
    s = o4sched.Schedule()
    s.hold(1, 0xFF, 10).hold(2, 0xFF, 4)
    assert [(e.T, e.out) for e in s.entries()] == [(4, 1), (14, 2)] and s.end == 18
    u = o4sched.Schedule()
    o4sched.uart_tx(u, b"\x55", baud_div=4, idle_bits=1)
    pins = [e.out & 1 for e in u.entries()]
    assert pins == [1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1]          # idle, start, d0..d7, stop
    sp = o4sched.Schedule()
    o4sched.spi_xfer(sp, [0x80], bits=8, sclk=0, mosi=1, cs=2, half_period=4)
    assert sp.count() == 18 and all((e.out >> 2) & 1 == 0 for e in sp.entries()[:-1])
    assert (sp.entries()[-1].out >> 2) & 1 == 1               # cs released


if __name__ == "__main__":
    n = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            n += 1
    print(f"{n} tests passed")
