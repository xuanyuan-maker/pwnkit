import logging
import re
from pathlib import Path


logger = logging.getLogger("pwnkit")
GLIBC_BANNER = re.compile(
    rb"(?:GNU C Library|ld\.so) \(([A-Za-z0-9 ._+~-]{1,256})\)"
    rb"[^\x00\r\n]{0,128}?release version (\d+\.\d+(?:\.\d+)*)(?!\d)"
)


def is_system_library(path: Path) -> bool:
    real_path = path.resolve()
    directories = ("/lib", "/lib32", "/lib64", "/usr/lib", "/usr/lib32", "/usr/lib64")
    return any(real_path.is_relative_to(Path(directory).resolve()) for directory in directories)


def get_glibc_version(path: Path) -> str | None:
    """Return glibc's release number, not its required symbol versions."""
    try:
        if is_system_library(path):
            return None
        banner = GLIBC_BANNER.search(path.read_bytes())
    except OSError as exc:
        logger.debug("cannot read glibc release for %s: %s", path, exc)
        return None
    return banner.group(2).decode("ascii") if banner else None


def get_library_version(path: Path) -> str:
    """Read an explicit glibc release banner without executing the library."""
    try:
        real_path = path.resolve()
        if is_system_library(real_path):
            return "本机系统库（不读取版本）"
        data = path.read_bytes()
    except OSError as exc:
        logger.debug("cannot read library version for %s: %s", path, exc)
        return "版本未知（无法读取）"

    banner = GLIBC_BANNER.search(data)
    if banner:
        distribution = banner.group(1).decode("ascii")
        version = banner.group(2).decode("ascii")
        return distribution if version in distribution else f"{distribution}; glibc {version}"
    filename_version = re.search(r"\.so\.(\d+(?:\.\d+)+)$", real_path.name)
    if filename_version:
        return f"版本未知；文件版本 {filename_version.group(1)}"
    return "版本未知"
