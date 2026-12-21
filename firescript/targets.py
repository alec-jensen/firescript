"""Compilation target selection: platform (OS) x architecture.

The choices here mirror the support matrix in README.md's "Platforms"
table exactly, so every combination documented there is a valid
--platform/--arch pair on the CLI, even before the backend actually
implements it. `SUPPORTED_TARGETS` is the much smaller set of combinations
the backend can actually build today; anything else fails with a clear
compiler error naming what *is* supported, rather than argparse's generic
"invalid choice" (which would only reject values absent from the README
matrix, not merely-unimplemented ones).
"""

from __future__ import annotations

import os
import sys
from enum import Enum


class Platform(Enum):
    WINDOWS = "windows"
    LINUX = "linux"
    MACOS = "macos"
    BARE_METAL = "bare-metal"


class Arch(Enum):
    X86_64 = "x86_64"
    I686 = "i686"
    AARCH64 = "aarch64"
    ARMV7 = "armv7"
    RISCV64 = "riscv64"
    RISCV32 = "riscv32"


PLATFORM_CHOICES = [p.value for p in Platform]
ARCH_CHOICES = [a.value for a in Arch]


class Target:
    """An immutable (platform, arch) pair, hashable and comparable by value."""

    __slots__ = ("platform", "arch")

    def __init__(self, platform: Platform, arch: Arch):
        object.__setattr__(self, "platform", platform)
        object.__setattr__(self, "arch", arch)

    def __setattr__(self, name, value):
        raise AttributeError(f"cannot assign to field {name!r}")

    def __delattr__(self, name):
        raise AttributeError(f"cannot delete field {name!r}")

    def __eq__(self, other):
        if other.__class__ is self.__class__:
            return (self.platform, self.arch) == (other.platform, other.arch)
        return NotImplemented

    def __hash__(self):
        return hash((self.platform, self.arch))

    def __repr__(self) -> str:
        return f"Target(platform={self.platform!r}, arch={self.arch!r})"

    def __str__(self) -> str:
        return f"{self.platform.value}/{self.arch.value}"


# Keep in sync with the checkmarks in README.md's Platforms table.
SUPPORTED_TARGETS: frozenset[Target] = frozenset({
    Target(Platform.WINDOWS, Arch.X86_64),
})


class UnknownHostError(Exception):
    """Raised when a --platform/--arch flag is left unset and the host
    machine can't be mapped onto one of our Platform/Arch values."""


_HOST_PLATFORM_MAP = {
    "Windows": Platform.WINDOWS,
    "Linux": Platform.LINUX,
    "Darwin": Platform.MACOS,
}

# platform.machine() spellings vary by OS (e.g. Windows reports "AMD64",
# Linux/macOS report "x86_64"), so both are mapped.
_HOST_ARCH_MAP = {
    "AMD64": Arch.X86_64,
    "x86_64": Arch.X86_64,
    "x86": Arch.I686,
    "i686": Arch.I686,
    "i386": Arch.I686,
    "ARM64": Arch.AARCH64,
    "arm64": Arch.AARCH64,
    "aarch64": Arch.AARCH64,
    "armv7l": Arch.ARMV7,
    "riscv64": Arch.RISCV64,
    "riscv32": Arch.RISCV32,
}


# The host is identified without `platform.system()` / `platform.machine()`
# where possible: on Windows those run WMI queries and a hostname lookup
# that cost ~100 ms on every compiler start. The values produced here are
# the same strings the `platform` module reports.
_SYS_PLATFORM_SYSTEMS = {"win32": "Windows", "linux": "Linux", "darwin": "Darwin"}


class _HostPlatform:
    """Stands in for the `platform` module: the same system()/machine()."""

    @staticmethod
    def system() -> str:
        system = _SYS_PLATFORM_SYSTEMS.get(sys.platform)
        if system is None:
            import platform
            system = platform.system()
        return system

    @staticmethod
    def machine() -> str:
        machine = ""
        if sys.platform == "win32":
            machine = os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get("PROCESSOR_ARCHITECTURE", "")
        elif hasattr(os, "uname"):
            machine = os.uname().machine
        if machine not in _HOST_ARCH_MAP:
            import platform
            machine = platform.machine()
        return machine


_host_platform_module = _HostPlatform()


def host_platform() -> Platform:
    system = _host_platform_module.system()
    try:
        return _HOST_PLATFORM_MAP[system]
    except KeyError:
        raise UnknownHostError(f"Unrecognized host OS: {system!r}") from None


def host_arch() -> Arch:
    machine = _host_platform_module.machine()
    try:
        return _HOST_ARCH_MAP[machine]
    except KeyError:
        raise UnknownHostError(f"Unrecognized host architecture: {machine!r}") from None


def resolve_target(platform_str: str | None, arch_str: str | None) -> Target:
    """Resolve --platform/--arch CLI values to a Target.

    An unset flag defaults to the corresponding property of the host
    machine (cross-compilation only kicks in when the user asks for it
    explicitly).
    """
    target_platform = Platform(platform_str) if platform_str else host_platform()
    target_arch = Arch(arch_str) if arch_str else host_arch()
    return Target(target_platform, target_arch)


def is_supported(target: Target) -> bool:
    return target in SUPPORTED_TARGETS


def supported_targets_str() -> str:
    return ", ".join(str(t) for t in sorted(SUPPORTED_TARGETS, key=str))
