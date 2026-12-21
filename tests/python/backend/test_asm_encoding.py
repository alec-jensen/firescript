"""Differential + unit tests for the pure-Python x86-64 assembler, migrated
from tests/asm_encoding_tests.py (spec sec.4.4 migration table).

For each instruction form the FLIR backend emits, assemble a single line
with our encoder and with the system `as` (COFF or ELF output), then compare
the `.text` bytes. `as` is only a bringup oracle, but it is required: when it
is absent from PATH (or rejects a line, or yields no bytes) the differential
tests fail loudly rather than silently degrading to a weaker check.
"""
from __future__ import annotations

import os
import shutil
import struct
import subprocess
import sys
import tempfile

from harness import pyunit as t
from harness.config import REPO_ROOT

sys.path.insert(0, os.path.join(REPO_ROOT, "firescript"))

from backend.x86_64.assembler import assemble  # noqa: E402

# Instruction forms covering the backend's closed grammar. Lines with a
# label/RIP operand would need their displacement field masked before
# comparison; none of the current cases use one. Label forms (jmp/jcc/call)
# are checked separately below because `as` relaxes branches to the short
# form while our assembler always emits rel32.
CASES = [
    "mov rax, rcx", "mov eax, ecx", "mov r10, r11", "mov rax, 5",
    "mov rax, -1", "mov rcx, 4503599627370496000",
    "mov qword ptr [rbp-8], rax", "mov dword ptr [rbp-4], eax",
    "mov byte ptr [rcx+0], al", "mov word ptr [rbp-2], ax",
    "mov qword ptr [rbp-16], 0", "mov dword ptr [rbp-4], 7",
    "mov rax, qword ptr [rbp-8]", "mov eax, dword ptr [rcx+16]",
    "mov rax, qword ptr [rsp+32]",
    "add rax, rcx", "sub rax, rcx", "and rax, rcx", "or rax, rcx",
    "xor rax, rcx", "cmp rax, rcx", "test rax, rax",
    "sub rsp, 32", "add rsp, 4096", "and rsp, -16", "sub rax, 200000",
    "imul rax, rcx", "imul rax, rcx, 8", "imul rax, rcx, 200",
    "neg rax", "not rax", "inc rcx", "dec r11", "idiv rcx", "div rcx",
    "cqo", "ret", "int3",
    "push rbp", "pop rbp", "push r12", "pop r13",
    "lea rax, [rbp-8]", "lea rcx, [rsp+32]",
    "movsx rax, al", "movsx rax, word ptr [rbp-2]", "movsxd rax, ecx",
    "movsxd rax, dword ptr [rbp-4]", "movzx eax, al",
    "movzx eax, byte ptr [rcx+0]", "movzx eax, word ptr [rbp-2]",
    "sete al", "setne al", "setl al", "setge al", "setb al", "seta al",
    "setbe al", "setae al", "setg al", "setle al", "setp cl", "setnp cl",
    "and eax, ecx", "or eax, ecx",
    "movsd xmm0, qword ptr [rbp-8]", "movsd qword ptr [rbp-8], xmm0",
    "movss xmm1, dword ptr [rbp-4]", "movss dword ptr [rbp-4], xmm1",
    "addsd xmm0, xmm1", "subsd xmm0, xmm1", "mulsd xmm0, xmm1",
    "divsd xmm0, xmm1", "addss xmm0, xmm1", "comisd xmm0, xmm1",
    "comiss xmm0, xmm1", "xorps xmm0, xmm1", "xorpd xmm0, xmm1",
    "cvtsi2sd xmm0, rax", "cvtsi2ss xmm0, rax", "cvttsd2si rax, xmm0",
    "cvttss2si rax, xmm0", "cvtss2sd xmm0, xmm0", "cvtsd2ss xmm0, xmm0",
    "movq rax, xmm0", "movq xmm0, rax", "movd xmm0, eax",
    "mov al, byte ptr [rdx + r8 - 1]", "mov byte ptr [rcx + r8 - 1], al",
    "mov al, byte ptr [rdx + r9]", "mov byte ptr [rcx + r9], al",
    # Extra forms added for coverage of otherwise-untested encoder branches
    # (spec sec.4.4 migration table did not previously exercise these).
    "sete spl", "neg ax", "mov r8d, 5", "mov word ptr [rbp-2], 5",
    "mov byte ptr [rcx], 200", "add ax, 5", "mov ax, cx", "movq xmm0, xmm1",
    "movq xmm8, xmm9",
    "not ax", "mov byte ptr [rbp-1], 5", "mul rcx",
    "sete bpl", "sete sil", "sete dil",
]


def _as_exe() -> str:
    as_exe = shutil.which("as")
    if not as_exe:
        raise AssertionError(
            "the differential encoding tests need GNU `as` (binutils) on PATH; it was not found"
        )
    return as_exe


def _as_bytes_single(line: str) -> bytes:
    """Assemble one line with the system `as` (MinGW COFF or Linux ELF) and
    return its .text bytes. Raises (failing the calling test) if `as` is not
    on PATH, rejects the line, or produces no bytes."""
    as_exe = _as_exe()
    src = ".intel_syntax noprefix\n.text\n" + line + "\n"
    with tempfile.TemporaryDirectory() as d:
        s = os.path.join(d, "t.s")
        obj = os.path.join(d, "t.o")
        with open(s, "w", newline="\n") as f:
            f.write(src)
        r = subprocess.run([as_exe, "-o", obj, s], capture_output=True, text=True)
        if r.returncode != 0:
            raise AssertionError(f"`as` rejected {line!r}: {r.stderr.strip()}")
        text = _coff_text(obj)
        if not text:
            raise AssertionError(f"could not extract any .text bytes from `as` output for {line!r}")
        return text


# Spawning `as` costs a process per call (about half a second on a machine with
# real-time antivirus), so the oracle bytes for every line the differential
# tests use are produced by ONE `as` run per worker process: each line goes in
# its own section (`.t<N>`), and the sections are read back by name. If that
# batch fails for any reason (a rejected line would fail the whole file), the
# cache stays empty and each line falls back to its own `as` run, so a
# rejection is still reported against the line that caused it.
_ORACLE_CACHE: dict = {}
_ORACLE_BATCH_TRIED = False


def _batch_lines() -> list:
    lines = list(CASES)
    lines += [f"{m} 1f\n1:\nnop" for m in sorted(_JCC_SHORT)]
    lines += ["jmp 1f\n1:\nnop", "call fs_rt_target\nfs_rt_target:\nnop"]
    return lines


def _load_oracle() -> None:
    global _ORACLE_BATCH_TRIED
    _ORACLE_BATCH_TRIED = True
    lines = _batch_lines()
    as_exe = _as_exe()
    parts = [".intel_syntax noprefix\n"]
    for i, line in enumerate(lines):
        parts.append(f'.section .t{i},"x"\n{line}\n')
    with tempfile.TemporaryDirectory() as d:
        s = os.path.join(d, "all.s")
        obj = os.path.join(d, "all.o")
        with open(s, "w", newline="\n") as f:
            f.write("".join(parts))
        r = subprocess.run([as_exe, "-o", obj, s], capture_output=True, text=True)
        if r.returncode != 0:
            return
        sections = _object_sections(obj)
    for i, line in enumerate(lines):
        data = sections.get(f".t{i}", b"").rstrip(b"\x90")
        if not data:
            _ORACLE_CACHE.clear()
            return
        _ORACLE_CACHE[line] = data


def _as_bytes(line: str) -> bytes:
    if not _ORACLE_BATCH_TRIED:
        _load_oracle()
    cached = _ORACLE_CACHE.get(line)
    if cached is not None:
        return cached
    return _as_bytes_single(line)


def _elf_sections(data: bytes) -> dict:
    """Every section's raw bytes from an ELF64 object (what a Linux `as`
    produces; the MinGW `as` produces COFF, handled below), by name."""
    shoff = struct.unpack_from("<Q", data, 0x28)[0]
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", data, 0x3A)
    str_hdr = shoff + shstrndx * shentsize
    str_off = struct.unpack_from("<Q", data, str_hdr + 0x18)[0]
    out = {}
    for i in range(shnum):
        hdr = shoff + i * shentsize
        name_off = struct.unpack_from("<I", data, hdr)[0]
        end = data.index(b"\x00", str_off + name_off)
        name = data[str_off + name_off:end].decode("ascii", "replace")
        off, size = struct.unpack_from("<QQ", data, hdr + 0x18)
        out[name] = data[off:off + size]
    return out


def _coff_sections(data: bytes) -> dict:
    num_sec = struct.unpack_from("<H", data, 2)[0]
    opt_size = struct.unpack_from("<H", data, 16)[0]
    sec_off = 20 + opt_size
    out = {}
    for i in range(num_sec):
        base = sec_off + i * 40
        name = data[base:base + 8].rstrip(b"\x00").decode("ascii", "replace")
        size = struct.unpack_from("<I", data, base + 16)[0]
        ptr = struct.unpack_from("<I", data, base + 20)[0]
        out[name] = data[ptr:ptr + size]
    return out


def _object_sections(path: str) -> dict:
    with open(path, "rb") as f:
        data = f.read()
    return _elf_sections(data) if data[:4] == b"\x7fELF" else _coff_sections(data)


def _coff_text(path: str) -> bytes:
    """The .text section's raw bytes from a COFF (or ELF64) object. `as` pads
    .text to a 16-byte boundary with 0x90 (nop); strip it."""
    return _object_sections(path).get(".text", b"").rstrip(b"\x90")


@t.params(CASES)
def test_encode(line: str):
    ours = bytes(assemble(".intel_syntax noprefix\n.text\n" + line + "\n").text)
    t.require(len(ours) > 0, "no bytes emitted")
    theirs = _as_bytes(line)
    t.require_eq(ours, theirs, f"encoding mismatch for {line!r}")


# Conditional jumps our assembler supports, with the opcode GNU `as` emits for
# the short (rel8) form. Our near (rel32) form is 0F <short opcode + 0x10>.
_JCC_SHORT = {"jb": 0x72, "jae": 0x73, "je": 0x74, "jne": 0x75, "jz": 0x74, "jnz": 0x75}


@t.params(sorted(_JCC_SHORT))
def test_conditional_jump_encoding(mnemonic: str):
    body = f"{mnemonic} 1f\n1:\nnop"
    ours = bytes(assemble(".intel_syntax noprefix\n.text\n" + body + "\n").text)
    theirs = _as_bytes(body)  # trailing nop padding is stripped: short jcc + rel8 0
    t.require_eq(theirs, bytes([_JCC_SHORT[mnemonic], 0x00]), f"`as` disagreed on {mnemonic}")
    t.require_eq(ours, bytes([0x0F, _JCC_SHORT[mnemonic] + 0x10, 0, 0, 0, 0, 0x90]))


def test_unconditional_jump_encoding():
    body = "jmp 1f\n1:\nnop"
    ours = bytes(assemble(".intel_syntax noprefix\n.text\n" + body + "\n").text)
    t.require_eq(_as_bytes(body), bytes([0xEB, 0x00]))  # `as` uses the short form
    t.require_eq(ours, bytes([0xE9, 0, 0, 0, 0, 0x90]))


def test_call_to_in_object_function_encoding():
    body = "call fs_rt_target\nfs_rt_target:\nnop"
    ours = bytes(assemble(".intel_syntax noprefix\n.text\n" + body + "\n").text)
    t.require_eq(ours[:-1], _as_bytes(body))  # call rel32 with displacement 0
    t.require_eq(ours, bytes([0xE8, 0, 0, 0, 0, 0x90]))


# ---------------------------------------------------------------------------
# Error-path and internal-branch coverage.
#
# These exercise AssemblerError branches and a couple of module-private
# helpers directly (`_parse_mem`, `_Assembler`) that are reachable either
# through crafted-but-legal `.s` snippets, or -- for a couple of branches
# that the public `assemble()` grammar can never produce -- by calling the
# private helper directly. Each such case says why below.
# ---------------------------------------------------------------------------

from backend.x86_64.assembler import (  # noqa: E402
    AssemblerError, _parse_mem,
)
import backend.x86_64.assembler as _asm_mod  # noqa: E402


def _assemble_text(body: str):
    return assemble(".intel_syntax noprefix\n" + body)


def _expect_error(body: str, msg_fragment: str = ""):
    try:
        _assemble_text(body)
        t.require(False, f"expected AssemblerError for: {body!r}")
    except AssemblerError as e:
        if msg_fragment:
            t.require(msg_fragment in str(e), f"unexpected message: {e}")


# -- _parse_mem direct-call cases (module-private, called through the
# public grammar too, but these malformed forms are easiest to construct
# by calling the parser directly) --

def test_parse_mem_ptr_without_brackets_returns_none():
    t.require(_parse_mem("dword ptr rax") is None)


def test_parse_mem_bad_base_plus_index():
    try:
        _parse_mem("[rax+xmm0]")
        t.require(False, "no error")
    except AssemblerError as e:
        t.require("bad base+index operand" in str(e), str(e))


def test_parse_mem_unsupported_operand():
    try:
        _parse_mem("[rax+rbx+rcx]")
        t.require(False, "no error")
    except AssemblerError as e:
        t.require("unsupported memory operand" in str(e), str(e))


def test_parse_mem_bad_base():
    try:
        _parse_mem("[notareg+4]")
        t.require(False, "no error")
    except AssemblerError as e:
        t.require("bad memory base" in str(e), str(e))


# -- directive handling --

def test_bss_section_rejects_data_emission():
    _expect_error(".bss\n.quad 5\n", "cannot emit bytes into section bss")


def test_unknown_section_directive_raises():
    _expect_error(".section .foo\n", "unknown section")


def test_data_directive_switches_to_rdata():
    obj = _assemble_text(".data\n.byte 1\n")
    t.require_eq(bytes(obj.rdata), b"\x01")


def test_bss_directive_accumulates_size():
    obj = _assemble_text(".bss\n.space 4\n")
    t.require_eq(obj.bss_size, 4)


def test_space_directive_in_text_emits_zeros():
    obj = _assemble_text(".text\n.space 3\n")
    t.require_eq(bytes(obj.text), b"\x00\x00\x00")


def test_long_directive_emits_four_bytes():
    obj = _assemble_text(".text\n.long 300\n")
    t.require_eq(bytes(obj.text), struct.pack("<I", 300))


def test_byte_directive_emits_one_byte():
    obj = _assemble_text(".text\n.byte 65\n")
    t.require_eq(bytes(obj.text), b"A")


def test_unsupported_directive_raises():
    _expect_error(".text\n.foo bar\n", "unsupported directive")


def test_bad_asciz_raises():
    _expect_error('.text\n.asciz missing_quotes\n', "bad .asciz")


# -- instruction-encoding error paths --

def test_nop_encodes_single_byte():
    # Not in CASES/differential table: `as` right-strips trailing 0x90
    # padding from .text before comparison (see _coff_text), so a lone
    # `nop` line would always differentially "match" an empty string --
    # asserted directly here instead.
    obj = _assemble_text(".text\nnop\n")
    t.require_eq(bytes(obj.text), b"\x90")


def test_unsupported_mnemonic_raises():
    _expect_error(".text\nfoobar rax\n", "unsupported mnemonic")


def test_generic_python_exception_is_wrapped():
    # push requires a 64-bit register operand; a 32-bit one fails the
    # internal assert (a plain AssertionError), which _instruction must
    # catch and rewrap as an AssemblerError rather than let it escape raw.
    _expect_error(".text\npush eax\n", "failed to encode")


def test_mov_mem_mem_forms_raises():
    _expect_error(".text\nmov [rax], [rbx]\n", "unsupported mov forms")


def test_mov_imm_to_8bit_reg_raises():
    _expect_error(".text\nmov al, 5\n", "unsupported mov imm size")


def test_alu_unsupported_forms_raises():
    _expect_error(".text\nadd [rax], rcx\n", "unsupported add forms")


def test_unresolved_numeric_label_raises():
    _expect_error(".text\njmp 5f\n", "unresolved numeric label")


def test_rip_reference_to_earlier_text_label():
    # A RIP-relative operand whose target is already a defined text-section
    # symbol resolves as a same-section (code) fixup rather than deferring
    # to a PE-writer relocation.
    obj = _assemble_text("mylabel:\nnop\nlea rax, [rip + mylabel]\n")
    t.require(len(obj.relocs) == 0, "expected no deferred relocs")


def test_jmp_target_defined_in_rdata_defers_to_reloc():
    obj = _assemble_text("jmp foo\n.section .rdata\nfoo:\n.quad 0\n")
    t.require(any(r.symbol == "foo" for r in obj.relocs))


def test_jmp_undefined_symbol_raises():
    _expect_error(".text\njmp nowhere\n", "unresolved symbol")


def test_asciz_unknown_escape_uses_char_code():
    obj = _assemble_text('.text\n.asciz "\\q"\n')
    t.require_eq(bytes(obj.text), b"q\x00")


def test_asciz_non_ascii_is_utf8_regardless_of_locale():
    # Regression: the assembler used to encode literal characters with the
    # locale codec (cp1252 on Windows), turning "\u00e9" into 0xE9 instead of
    # the UTF-8 bytes the source file holds (strings_unicode failed on
    # Windows CI). The locale must not matter, so no hook for it exists.
    t.require(not hasattr(_asm_mod, "_LOCALE_ENCODING"))
    t.require_eq(_asm_mod._decode_gas_string("\u00e9"), "\u00e9".encode("utf-8"))
    t.require_eq(_asm_mod._decode_gas_string("\U0001F525"), "\U0001F525".encode("utf-8"))
