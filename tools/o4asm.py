#!/usr/bin/env python3
"""RV32I assembler for the O4 protocol emulator's SERV program (SRAM m1).

Two disciplines from the RTL work are kept here:

* an immediate is only ever placed through a named, range-checked field
  encoder (``F.<field>.put``) - no hand-shifted immediates;
* every word the assembler emits is decoded again and the decoded text is
  re-assembled; the two words must be identical (``Program.verify``).

Supported: the RV32I base integer instructions (no F/CSR), the common
pseudo-instructions (``li``, ``mv``, ``nop``, ``j``, ``call``-free ``jal``,
``ret``, ...), labels, ``.equ`` constants and ``.word``.

    from o4asm import assemble, disasm
    prog = assemble("li t0, 0x80000000\\nsw zero, 4(t0)\\nj .")
    words = prog.words

Branch and jump targets may be a label, ``.``-relative (``.+8``, ``.-4``) or an
absolute byte address.
"""
import re

# ---------------------------------------------------------------------------
# Registers
# ---------------------------------------------------------------------------
REGS = {"zero": 0, "ra": 1, "sp": 2, "gp": 3, "tp": 4, "s0": 8, "fp": 8, "s1": 9}
REGS.update({f"t{i}": 5 + i for i in range(3)})
REGS.update({f"a{i}": 10 + i for i in range(8)})
REGS.update({f"s{i}": 16 + i for i in range(2, 12)})
REGS.update({f"t{i}": 25 + i for i in range(3, 7)})
REGS.update({f"x{i}": i for i in range(32)})


class AsmError(Exception):
    """Anything that stops the assembly: bad operand, field overflow, ..."""


def reg(name):
    try:
        r = REGS[name]
    except KeyError:
        raise AsmError(f"unknown register {name!r}") from None
    return r


# ---------------------------------------------------------------------------
# Instruction fields: [hi:lo] bit range inside the 32-bit word
# ---------------------------------------------------------------------------
class Field:
    def __init__(self, name, hi, lo):
        self.name, self.hi, self.lo = name, hi, lo
        self.width = hi - lo + 1
        self.mask = ((1 << self.width) - 1) << lo

    def put(self, word, value, signed=False):
        """Return word with value in this field; refuse values that do not fit."""
        if signed:
            lo, hi = -(1 << (self.width - 1)), (1 << (self.width - 1)) - 1
        else:
            lo, hi = 0, (1 << self.width) - 1
        if not lo <= value <= hi:
            raise AsmError(f"{value} does not fit in {self.name} [{hi}:{lo}]")
        return (word & ~self.mask) | ((value & ((1 << self.width) - 1)) << self.lo)


class Fields:
    OPCODE = Field("opcode", 6, 0)
    RD = Field("rd", 11, 7)
    FUNCT3 = Field("funct3", 14, 12)
    RS1 = Field("rs1", 19, 15)
    RS2 = Field("rs2", 24, 20)
    FUNCT7 = Field("funct7", 31, 25)
    I_IMM = Field("i_imm[11:0]", 31, 20)           # signed
    S_IMM_HI = Field("s_imm[11:5]", 31, 25)
    S_IMM_LO = Field("s_imm[4:0]", 11, 7)
    B_IMM_12 = Field("b_imm[12]", 31, 31)
    B_IMM_10_5 = Field("b_imm[10:5]", 30, 25)
    B_IMM_4_1 = Field("b_imm[4:1]", 11, 8)
    B_IMM_11 = Field("b_imm[11]", 7, 7)
    U_IMM = Field("u_imm[31:12]", 31, 12)
    J_IMM_20 = Field("j_imm[20]", 31, 31)
    J_IMM_10_1 = Field("j_imm[10:1]", 30, 21)
    J_IMM_11 = Field("j_imm[11]", 20, 20)
    J_IMM_19_12 = Field("j_imm[19:12]", 19, 12)
    # shift-by-immediate reuses the I-immediate: funct7 in [11:5], shamt in [4:0]
    SHAMT_FUNCT7 = Field("shift funct7", 31, 25)
    SHAMT = Field("shamt", 24, 20)


F = Fields()


# ---------------------------------------------------------------------------
# Encoders: one per instruction format
# ---------------------------------------------------------------------------
def enc_r(funct7, rs2, rs1, funct3, rd, opcode):
    w = F.OPCODE.put(0, opcode)
    w = F.RD.put(w, rd)
    w = F.FUNCT3.put(w, funct3)
    w = F.RS1.put(w, rs1)
    w = F.RS2.put(w, rs2)
    return F.FUNCT7.put(w, funct7)


def enc_i(imm, rs1, funct3, rd, opcode):
    w = F.OPCODE.put(0, opcode)
    w = F.RD.put(w, rd)
    w = F.FUNCT3.put(w, funct3)
    w = F.RS1.put(w, rs1)
    return F.I_IMM.put(w, imm, signed=True)


def enc_shift(funct7, shamt, rs1, funct3, rd):
    w = F.OPCODE.put(0, 0x13)
    w = F.RD.put(w, rd)
    w = F.FUNCT3.put(w, funct3)
    w = F.RS1.put(w, rs1)
    w = F.SHAMT.put(w, shamt)
    return F.SHAMT_FUNCT7.put(w, funct7)


def enc_s(imm, rs2, rs1, funct3):
    imm_signed(imm, 12)
    w = F.OPCODE.put(0, 0x23)
    w = F.FUNCT3.put(w, funct3)
    w = F.RS1.put(w, rs1)
    w = F.RS2.put(w, rs2)
    w = F.S_IMM_LO.put(w, imm & 0x1F)
    return F.S_IMM_HI.put(w, (imm >> 5) & 0x7F)


def enc_b(imm, rs2, rs1, funct3):
    imm_signed(imm, 13)
    w = F.OPCODE.put(0, 0x63)
    w = F.FUNCT3.put(w, funct3)
    w = F.RS1.put(w, rs1)
    w = F.RS2.put(w, rs2)
    w = F.B_IMM_11.put(w, (imm >> 11) & 1)
    w = F.B_IMM_4_1.put(w, (imm >> 1) & 0xF)
    w = F.B_IMM_10_5.put(w, (imm >> 5) & 0x3F)
    return F.B_IMM_12.put(w, (imm >> 12) & 1)


def enc_u(imm20, rd, opcode):
    w = F.OPCODE.put(0, opcode)
    w = F.RD.put(w, rd)
    return F.U_IMM.put(w, imm20)


def enc_j(imm, rd):
    imm_signed(imm, 21)
    w = F.OPCODE.put(0, 0x6F)
    w = F.RD.put(w, rd)
    w = F.J_IMM_19_12.put(w, (imm >> 12) & 0xFF)
    w = F.J_IMM_11.put(w, (imm >> 11) & 1)
    w = F.J_IMM_10_1.put(w, (imm >> 1) & 0x3FF)
    return F.J_IMM_20.put(w, (imm >> 20) & 1)


def imm_signed(imm, bits):
    if not -(1 << (bits - 1)) <= imm <= (1 << (bits - 1)) - 1:
        raise AsmError(f"immediate {imm} does not fit in {bits} signed bits")
    return imm


# ---------------------------------------------------------------------------
# Instruction table
# ---------------------------------------------------------------------------
OP_IMM, OP, OP_LOAD, OP_STORE, OP_BRANCH, OP_JALR, OP_LUI, OP_AUIPC, OP_JAL = (
    0x13, 0x33, 0x03, 0x23, 0x63, 0x67, 0x37, 0x17, 0x6F)

R_OPS = {"add": (0b0000000, 0b000), "sub": (0b0100000, 0b000), "sll": (0b0000000, 0b001),
         "slt": (0b0000000, 0b010), "sltu": (0b0000000, 0b011), "xor": (0b0000000, 0b100),
         "srl": (0b0000000, 0b101), "sra": (0b0100000, 0b101), "or": (0b0000000, 0b110),
         "and": (0b0000000, 0b111)}
I_OPS = {"addi": 0b000, "slti": 0b010, "sltiu": 0b011, "xori": 0b100, "ori": 0b110, "andi": 0b111}
SHIFT_OPS = {"slli": (0b0000000, 0b001), "srli": (0b0000000, 0b101), "srai": (0b0100000, 0b101)}
LOAD_OPS = {"lb": 0b000, "lh": 0b001, "lw": 0b010, "lbu": 0b100, "lhu": 0b101}
STORE_OPS = {"sb": 0b000, "sh": 0b001, "sw": 0b010}
BRANCH_OPS = {"beq": 0b000, "bne": 0b001, "blt": 0b100, "bge": 0b101, "bltu": 0b110, "bgeu": 0b111}


# ---------------------------------------------------------------------------
# Decoder: word -> canonical text (which the assembler must encode back
# to the same word)
# ---------------------------------------------------------------------------
def decode(word):
    opcode = word & 0x7F
    rd = (word >> 7) & 0x1F
    f3 = (word >> 12) & 0x7
    rs1 = (word >> 15) & 0x1F
    rs2 = (word >> 20) & 0x1F
    f7 = (word >> 25) & 0x7F
    i_imm = (word >> 20) & 0xFFF
    i_imm = i_imm - 0x1000 if i_imm & 0x800 else i_imm
    r = lambda n: f"x{n}"
    if opcode == OP_IMM:
        if f3 in (0b001, 0b101):                 # shifts: shamt is the low 5 bits
            name = {v: k for k, v in SHIFT_OPS.items()}.get((f7, f3))
            if name is None:
                raise AsmError(f"not an RV32I instruction: {word:#010x}")
            return f"{name} {r(rd)}, {r(rs1)}, {rs2}"
        name = {v: k for k, v in I_OPS.items()}.get(f3)
        if name is None:
            raise AsmError(f"not an RV32I instruction: {word:#010x}")
        return f"{name} {r(rd)}, {r(rs1)}, {i_imm}"
    if opcode == OP:
        name = {v: k for k, v in R_OPS.items()}.get((f7, f3))
        if name is None:
            raise AsmError(f"not an RV32I instruction: {word:#010x}")
        return f"{name} {r(rd)}, {r(rs1)}, {r(rs2)}"
    if opcode == OP_JALR:
        if f3 != 0:
            raise AsmError(f"not an RV32I instruction: {word:#010x}")
        return f"jalr {r(rd)}, {i_imm}({r(rs1)})"
    if opcode == OP_LOAD:
        name = {v: k for k, v in LOAD_OPS.items()}.get(f3)
        if name is None:
            raise AsmError(f"not an RV32I instruction: {word:#010x}")
        return f"{name} {r(rd)}, {i_imm}({r(rs1)})"
    if opcode == OP_STORE:
        name = {v: k for k, v in STORE_OPS.items()}.get(f3)
        if name is None:
            raise AsmError(f"not an RV32I instruction: {word:#010x}")
        imm = (((word >> 25) & 0x7F) << 5) | ((word >> 7) & 0x1F)
        imm = imm - 0x1000 if imm & 0x800 else imm
        return f"{name} {r(rs2)}, {imm}({r(rs1)})"
    if opcode == OP_BRANCH:
        name = {v: k for k, v in BRANCH_OPS.items()}.get(f3)
        if name is None:
            raise AsmError(f"not an RV32I instruction: {word:#010x}")
        imm = (((word >> 31) & 1) << 12) | (((word >> 7) & 1) << 11) \
            | (((word >> 8) & 0xF) << 1) | (((word >> 25) & 0x3F) << 5)
        imm = imm - 0x2000 if imm & 0x1000 else imm          # sign bit is imm[12]
        return f"{name} {r(rs1)}, {r(rs2)}, {rel(imm)}"
    if opcode in (OP_LUI, OP_AUIPC):
        return f"{'lui' if opcode == OP_LUI else 'auipc'} {r(rd)}, {word >> 12:#x}"
    if opcode == OP_JAL:
        imm = (((word >> 31) & 1) << 20) | (((word >> 12) & 0xFF) << 12) \
            | (((word >> 20) & 1) << 11) | (((word >> 21) & 0x3FF) << 1)
        imm = imm - 0x200000 if imm & 0x100000 else imm        # sign bit is imm[20]
        return f"jal {r(rd)}, {rel(imm)}"
    if word == 0x00000073:
        return "ecall"
    if word == 0x00100073:
        return "ebreak"
    if word == 0x0FF0000F:                         # fence iorw, iorw
        return "fence"
    if word == 0x0000100F:
        return "fence.i"
    raise AsmError(f"not an RV32I instruction: {word:#010x}")


def rel(off):
    """Branch/jump offset as the assembler's PC-relative syntax."""
    return f".+{off}" if off >= 0 else f".{off}"


# ---------------------------------------------------------------------------
# Assembler
# ---------------------------------------------------------------------------
_NUMBER = re.compile(r"^(?P<neg>-?)(?P<tok>(0x[0-9a-f]+)|(0b[01]+)|(\d+)|('(.)'))$", re.I)


def number(tok):
    m = _NUMBER.match(tok.strip())
    if not m:
        raise AsmError(f"not a number: {tok!r}")
    t = m.group("tok")
    v = ord(m.group(7)) if m.group(7) is not None else int(t, 0)   # group 7 = the quoted character
    return -v if m.group("neg") else v


def split_operands(s):
    """Split on commas that are not inside parentheses."""
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


class Program:
    def __init__(self, words, labels, listing, data=()):
        self.words = words
        self.labels = labels
        self.listing = listing
        self.data = frozenset(data)          # word indices holding data (.word), not instructions

    def __len__(self):
        return len(self.words)

    def to_bytes(self):
        """Little-endian bytes, the loader's frame payload for block m1."""
        return b"".join(w.to_bytes(4, "little") for w in self.words)

    def verify(self):
        """Decode every word and assemble the decoded text again."""
        for pc, w in enumerate(self.words):
            if pc in self.data:
                continue
            text = decode(w)
            again = _assemble(text, base=pc * 4)
            if again.words != [w]:
                raise AsmError(f"round trip failed at {pc * 4:#x}: {w:#010x} -> {text!r} -> {again.words[0]:#010x}")
        return True


def assemble(text, base=0):
    """Assemble source text into a Program located at byte address ``base``."""
    prog = _assemble(text, base)
    prog.verify()
    return prog


def _assemble(text, base, symbols=None):
    """symbols: an external symbol table (used to assemble an expanded
    pseudo-instruction in the context of its enclosing program)."""
    lines = text.splitlines()
    symbols = {} if symbols is None else symbols
    # constants first, so a .equ may be used before its line
    for raw in lines:
        src = raw.split("#", 1)[0].strip()
        if src.lower().startswith(".equ "):
            name, _, val = src[5:].partition(",")
            symbols[name.strip()] = number(val)
    # pass 1: sizes and label addresses
    pc = base
    parsed = []
    for lineno, raw in enumerate(lines, 1):
        src = raw.split("#", 1)[0].strip()
        if not src:
            continue
        try:
            while src.endswith(":") or ":" in src.split()[0]:
                label, _, rest = src.partition(":")
                label = label.strip()
                if not re.match(r"^[A-Za-z_.][\w.]*$", label):
                    raise AsmError(f"bad label {label!r}")
                if label in symbols:
                    raise AsmError(f"duplicate label {label!r}")
                symbols[label] = pc
                src = rest.strip()
                if not src:
                    break
            if not src:
                continue
            mnem, _, rest = src.partition(" ")
            mnem = mnem.lower()
            ops = split_operands(rest) if rest.strip() else []
            if mnem == ".equ":
                continue
            if mnem == ".word":
                size = 4 * len(ops)
            else:
                size = 4
                if mnem == "li":
                    # one or two instructions depending on the immediate
                    if _NUMBER.match(ops[1]):
                        size = 4 if -2048 <= value_of(ops[1], symbols, pc) <= 2047 else 8
                    else:
                        size = 8               # symbol: always two (see encode)
            parsed.append((lineno, pc, mnem, ops, src))
            pc += size
        except AsmError as e:
            raise AsmError(f"line {lineno}: {e}\n    {raw.strip()}") from None

    # pass 2: encode
    words, listing, data = [], [], []
    for lineno, pc, mnem, ops, src in parsed:
        try:
            enc = encode(mnem, ops, symbols, pc)
        except AsmError as e:
            raise AsmError(f"line {lineno}: {e}\n    {src}") from None
        if mnem == ".word":
            data += range(len(words), len(words) + len(enc))
        words += enc
        listing.append(f"{pc:04x}: " + " ".join(f"{w:08x}" for w in enc) + f"  {src}")
    return Program(words, symbols, "\n".join(listing), data)


def value_of(tok, symbols, pc):
    """A number, a symbol, ``sym+N``/``sym-N``, or ``.``-relative."""
    tok = tok.strip()
    if tok == ".":
        return pc
    m = re.match(r"^(?P<sym>[A-Za-z_.][\w.]*)(?P<op>[+-])(?P<off>\d+|0x[0-9a-f]+)$", tok)
    if m:
        base = pc if m.group("sym") == "." else lookup(m.group("sym"), symbols)
        off = int(m.group("off"), 0)
        return base + off if m.group("op") == "+" else base - off
    if re.match(r"^[A-Za-z_.][\w.]*$", tok):
        return lookup(tok, symbols)
    return number(tok)


def lookup(sym, symbols):
    if sym not in symbols:
        raise AsmError(f"undefined symbol {sym!r}")
    return symbols[sym]


def target_offset(tok, symbols, pc):
    """Byte offset for a branch/jump target (label, .-relative or absolute)."""
    return value_of(tok.strip(), symbols, pc) - pc


def encode(mnem, ops, symbols, pc):
    def R(i):
        return reg(ops[i])

    def I(i, bits=12):
        return imm_signed(value_of(ops[i], symbols, pc), bits)

    def mem(i):
        """imm(rs1) -> (imm, rs1)"""
        m = re.match(r"^(.*)\((\w+)\)$", ops[i])
        if not m:
            raise AsmError(f"expected imm(rs1), got {ops[i]!r}")
        return value_of(m.group(1), symbols, pc), reg(m.group(2))

    def S():
        imm, rs1 = mem(1)
        return imm_signed(imm, 12), rs1

    def B():
        off = target_offset(ops[2], symbols, pc)
        if off & 1:
            raise AsmError(f"branch offset {off} is not a multiple of 2")
        return imm_signed(off, 13)

    # pseudo-instructions -> canonical text, assembled again at the same pc
    pseudo = {
        "nop": lambda: ["addi x0, x0, 0"],
        "mv": lambda: [f"addi x{R(0)}, x{R(1)}, 0"],
        "not": lambda: [f"xori x{R(0)}, x{R(1)}, -1"],
        "neg": lambda: [f"sub x{R(0)}, x0, x{R(1)}"],
        "seqz": lambda: [f"sltiu x{R(0)}, x{R(1)}, 1"],
        "snez": lambda: [f"sltu x{R(0)}, x0, x{R(1)}"],
        "sltz": lambda: [f"slt x{R(0)}, x{R(1)}, x0"],
        "sgtz": lambda: [f"slt x{R(0)}, x0, x{R(1)}"],
        "ret": lambda: ["jalr x0, 0(x1)"],
        "jr": lambda: [f"jalr x0, 0(x{R(0)})"],
        "j": lambda: [f"jal x0, {ops[0]}"],
        "beqz": lambda: [f"beq x{R(0)}, x0, {ops[1]}"],
        "bnez": lambda: [f"bne x{R(0)}, x0, {ops[1]}"],
        "bgez": lambda: [f"bge x{R(0)}, x0, {ops[1]}"],
        "bltz": lambda: [f"blt x{R(0)}, x0, {ops[1]}"],
        "blez": lambda: [f"bge x0, x{R(0)}, {ops[1]}"],
        "bgtz": lambda: [f"blt x0, x{R(0)}, {ops[1]}"],
        "bgt": lambda: [f"blt x{R(1)}, x{R(0)}, {ops[2]}"],
        "ble": lambda: [f"bge x{R(1)}, x{R(0)}, {ops[2]}"],
        "bgtu": lambda: [f"bltu x{R(1)}, x{R(0)}, {ops[2]}"],
        "bleu": lambda: [f"bgeu x{R(1)}, x{R(0)}, {ops[2]}"],
    }
    if mnem in pseudo:
        return [w for text in pseudo[mnem]() for w in _assemble(text, base=pc, symbols=symbols).words]

    if mnem == "li":
        v = value_of(ops[1], symbols, pc)
        rd = R(0)
        # a plain number that fits is one instruction; a symbol is always two,
        # matching the size pass 1 reserved for it
        if _NUMBER.match(ops[1]) and -2048 <= v <= 2047:
            return [enc_i(v, 0, 0b000, rd, OP_IMM)]
        lo = v & 0xFFF
        hi = (v >> 12) & 0xFFFFF
        if lo & 0x800:                              # lo is sign-extended: borrow
            lo -= 0x1000
            hi = (hi + 1) & 0xFFFFF
        return [enc_u(hi, rd, OP_LUI), enc_i(lo, rd, 0b000, rd, OP_IMM)]

    if mnem in R_OPS:
        if len(ops) != 3:
            raise AsmError(f"{mnem} needs rd, rs1, rs2")
        f7, f3 = R_OPS[mnem]
        return [enc_r(f7, R(2), R(1), f3, R(0), OP)]
    if mnem in I_OPS:
        if len(ops) != 3:
            raise AsmError(f"{mnem} needs rd, rs1, imm")
        return [enc_i(I(2), R(1), I_OPS[mnem], R(0), OP_IMM)]
    if mnem in SHIFT_OPS:
        if len(ops) != 3:
            raise AsmError(f"{mnem} needs rd, rs1, shamt")
        f7, f3 = SHIFT_OPS[mnem]
        shamt = value_of(ops[2], symbols, pc)
        if not 0 <= shamt <= 31:
            raise AsmError(f"shamt {shamt} out of range 0..31")
        return [enc_shift(f7, shamt, R(1), f3, R(0))]
    if mnem in LOAD_OPS:
        if len(ops) != 2:
            raise AsmError(f"{mnem} needs rd, imm(rs1)")
        imm, rs1 = mem(1)
        if mnem in ("lw",) and imm % 4 or mnem in ("lh", "lhu") and imm % 2:
            raise AsmError(f"{mnem} address must be aligned")
        return [enc_i(imm_signed(imm, 12), rs1, LOAD_OPS[mnem], R(0), OP_LOAD)]
    if mnem in STORE_OPS:
        if len(ops) != 2:
            raise AsmError(f"{mnem} needs rs2, imm(rs1)")
        imm, rs1 = S()
        if mnem == "sw" and imm % 4 or mnem == "sh" and imm % 2:
            raise AsmError(f"{mnem} address must be aligned")
        return [enc_s(imm, R(0), rs1, STORE_OPS[mnem])]
    if mnem in BRANCH_OPS:
        if len(ops) != 3:
            raise AsmError(f"{mnem} needs rs1, rs2, label")
        return [enc_b(B(), R(1), R(0), BRANCH_OPS[mnem])]
    if mnem == "jalr":
        if len(ops) == 1:
            imm, rs1 = 0, R(0)
            rd = 1
        else:
            imm, rs1 = mem(1)
            rd = R(0)
        return [enc_i(imm_signed(imm, 12), rs1, 0b000, rd, OP_JALR)]
    if mnem in ("lui", "auipc"):
        if len(ops) != 2:
            raise AsmError(f"{mnem} needs rd, imm20")
        return [enc_u(value_of(ops[1], symbols, pc), R(0), OP_LUI if mnem == "lui" else OP_AUIPC)]
    if mnem == "jal":
        rd, where = (1, ops[0]) if len(ops) == 1 else (R(0), ops[1])   # 1 op: jal ra
        off = target_offset(where, symbols, pc)
        if off & 1:
            raise AsmError(f"jump offset {off} is not a multiple of 2")
        return [enc_j(imm_signed(off, 21), rd)]
    if mnem == ".word":
        vals = []
        for o in ops:
            v = value_of(o, symbols, pc)
            if not -(1 << 31) <= v < (1 << 32):
                raise AsmError(f"{v} does not fit in a 32-bit word")
            vals.append(v & 0xFFFFFFFF)
        return vals
    if mnem == "ecall":
        return [0x00000073]
    if mnem == "ebreak":
        return [0x00100073]
    if mnem == "fence":
        return [0x0FF0000F]
    if mnem == "fence.i":
        return [0x0000100F]
    raise AsmError(f"unknown instruction {mnem!r}")


def disasm(words, base=0):
    """Canonical disassembly listing, one instruction per line."""
    return "\n".join(f"{base + 4 * i:04x}: {decode(w)}" for i, w in enumerate(words))


if __name__ == "__main__":
    import sys
    for path in sys.argv[1:]:
        prog = assemble(open(path).read())
        print(prog.listing)
