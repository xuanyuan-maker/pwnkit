import logging
import os
import re
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path

from elftools.common.exceptions import ELFError

from pwnkit.elf.metadata import ElfMetadata, inspect_elf
from pwnkit.elf.versions import get_glibc_version, get_library_version, is_system_library


LIBC = "libc.so.6"
logger = logging.getLogger("pwnkit")


@dataclass(frozen=True)
class GlibcCandidate:
    directory: Path
    version: str
    libc: Path | None
    loader: Path | None


@dataclass(frozen=True)
class DependencyScan:
    metadata: ElfMetadata
    local: dict[str, Path]
    missing: tuple[str, ...]


def loader_name(bits: int) -> str:
    return "ld-linux-x86-64.so.2" if bits == 64 else "ld-linux.so.2"


def _local_library(directory: Path, name: str) -> Path | None:
    path = directory / name
    return path if path.is_file() else None


def scan_dependencies(
    path: Path,
    search_root: Path | None = None,
    *,
    selected: dict[str, Path] | None = None,
) -> DependencyScan:
    metadata = inspect_elf(path)
    root = path.parent
    libc = (selected or {}).get(LIBC) or _local_library(root, LIBC)
    if libc is None:
        libc = next(
            (Path(name) for name in metadata.needed if Path(name).is_absolute() and Path(name).name == LIBC),
            None,
        )
    glibc_version = get_glibc_version(libc) if libc is not None else None
    queue = [path]
    visited: set[Path] = set()
    local: dict[str, Path] = {}
    missing: set[str] = set()

    while queue:
        current = queue.pop()
        current = current.resolve()
        if current in visited:
            continue
        visited.add(current)
        current_info = inspect_elf(current)
        names = list(current_info.needed)
        if current_info.interpreter:
            names.append(current_info.interpreter)
        for reference in names:
            reference_path = Path(reference)
            name = reference_path.name
            dependency = (selected or {}).get(name)
            if (
                dependency is None
                and reference_path.is_absolute()
                and reference_path.is_file()
                and not is_system_library(reference_path)
            ):
                dependency = reference_path
            if dependency is None:
                dependency = local.get(name) or _local_library(root, name)
            if (
                dependency is None
                and search_root is not None
                and name not in {LIBC, loader_name(metadata.bits)}
            ):
                candidates = []
                for candidate in search_root.rglob(name):
                    directory_version = next(
                        (
                            match.group(1)
                            for part in candidate.relative_to(search_root).parts[:-1]
                            if (match := re.fullmatch(r"(?:glibc)?(\d+\.\d+)(?:[-_].*)?", part))
                        ),
                        None,
                    )
                    if directory_version is not None and directory_version != glibc_version:
                        continue
                    candidates.append((directory_version is None, str(candidate), candidate))
                for _, _, candidate in sorted(candidates):
                    if ".debug" in candidate.parts or not candidate.is_file():
                        continue
                    try:
                        info = inspect_elf(candidate)
                    except (OSError, ELFError):
                        continue
                    if (
                        glibc_version is not None
                        and info.min_glibc is not None
                        and _version_key(info.min_glibc) > _version_key(glibc_version)
                    ):
                        continue
                    if (info.bits, info.machine) == (metadata.bits, metadata.machine):
                        dependency = candidate.resolve()
                        logger.debug("dependency found in search directory: %s", dependency)
                        break
            if dependency is None:
                missing.add(name)
                continue
            local[name] = dependency
            missing.discard(name)
            queue.append(dependency)

    return DependencyScan(metadata=metadata, local=local, missing=tuple(sorted(missing)))


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def _find_file(directory: Path, name: str) -> Path | None:
    for path in directory.rglob(name):
        if ".debug" not in path.parts and path.is_file():
            return path
    return None


def find_candidates(root: Path, bits: int, minimum: str | None) -> list[GlibcCandidate]:
    if (root / "libs").is_dir():
        root = root / "libs"
    suffix = "_amd64" if bits == 64 else "_i386"
    loader = loader_name(bits)
    candidates: list[GlibcCandidate] = []
    for directory in root.iterdir():
        if not directory.is_dir() or not directory.name.endswith(suffix):
            continue
        version = directory.name.removesuffix(suffix).split("-", 1)[0]
        if not version or not all(part.isdigit() for part in version.split(".")):
            continue
        if minimum is not None and _version_key(version) < _version_key(minimum):
            continue
        candidates.append(
            GlibcCandidate(
                directory=directory,
                version=version,
                libc=_find_file(directory, LIBC),
                loader=_find_file(directory, loader),
            )
        )
    candidates = sorted(candidates, key=lambda item: (item.version, item.directory.name))
    if minimum is not None:
        exact = [candidate for candidate in candidates if candidate.version == minimum]
        if exact:
            return exact
    return candidates


def _config_root(config: Path) -> Path:
    root = os.environ.get("PWNKIT_GLIBC_ROOT")
    if root:
        return Path(root).expanduser()
    explicit_config = os.environ.get("PWNKIT_CONFIG")
    if explicit_config:
        config = Path(explicit_config).expanduser()
    elif not config.is_file():
        config_home = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))).expanduser()
        config = config_home / "pwnkit" / "config.toml"
    logger.debug("configuration file: %s", config)
    with config.open("rb") as stream:
        return Path(tomllib.load(stream)["glibc"]["root"]).expanduser()


def _choose(title: str, candidates: list[GlibcCandidate], field: str) -> GlibcCandidate | None:
    available = [candidate for candidate in candidates if getattr(candidate, field) is not None]
    print(f"{title}:")
    print("0) 不修改")
    for index, candidate in enumerate(available, 1):
        print(f"{index}) {candidate.directory}")
    while True:
        try:
            value = input("请选择索引 [0]: ").strip() or "0"
        except EOFError:
            print("未修改")
            return None
        try:
            index = int(value)
        except ValueError:
            print("失败：索引必须是数字")
            continue
        if index == 0:
            return None
        if 1 <= index <= len(available):
            return available[index - 1]
        print("失败：索引超出范围")


def _patch(path: Path, replacements: dict[str, Path], interpreter: Path, rpath: str) -> None:
    command = ["patchelf", "--force-rpath", "--set-rpath", str(rpath)]
    command.extend(
        argument
        for name, replacement in replacements.items()
        for argument in ("--replace-needed", name, str(replacement))
    )
    command.extend(("--set-interpreter", str(interpreter), str(path)))
    subprocess.run(command, check=True, capture_output=True, text=True)


def _show_library_versions(title: str, scan: DependencyScan) -> None:
    print(f"{title}：")
    if not scan.local and not scan.missing:
        print("  无共享库依赖")
    for name in sorted(scan.local):
        library = scan.local[name]
        print(f"  {name}: {get_library_version(library)}")
        print(f"    路径：{library.absolute()}")
    for name in scan.missing:
        print(f"  {name}: 未找到，保留 NEEDED/解释器引用")


def switch_elf(
    path: Path,
    config: Path = Path("configs/pwnkit.toml"),
    *,
    show_library_versions: bool = False,
) -> bool:
    scan = scan_dependencies(path)
    original_scan = scan
    if show_library_versions:
        _show_library_versions("切换前的库", scan)
    bits = scan.metadata.bits
    loader = loader_name(bits)
    glibc_root = None
    if any(name not in {LIBC, loader} for name in scan.missing):
        try:
            glibc_root = _config_root(config)
        except (KeyError, OSError, tomllib.TOMLDecodeError) as exc:
            logger.debug("cannot search configured library directory: %s", exc)
    logger.debug("file: %s", path)
    logger.debug("architecture: %s-bit %s", bits, scan.metadata.machine)
    logger.debug("interpreter: %s", scan.metadata.interpreter)
    logger.debug("needed: %s", scan.metadata.needed)
    logger.debug("all local dependencies: %s", scan.local)
    logger.debug("missing dependencies: %s", scan.missing)
    logger.debug("minimum libc version: %s", scan.metadata.min_glibc)
    if scan.metadata.machine not in {"x64", "x86"}:
        print(f"失败：暂不支持 {scan.metadata.machine} 架构")
        return False
    libc = scan.local.get(LIBC)
    interpreter = scan.local.get(loader)
    if libc is None or interpreter is None:
        try:
            if glibc_root is None:
                glibc_root = _config_root(config)
        except (KeyError, OSError, tomllib.TOMLDecodeError) as exc:
            print(f"失败：未配置 glibc 库目录：{exc}")
            return False
        candidates = find_candidates(glibc_root, bits, scan.metadata.min_glibc)
        logger.debug("glibc candidates: %s", candidates)
        if not candidates:
            print("失败：没有找到满足架构和 libc 版本要求的候选库")
            return False
        if libc is None:
            candidate = _choose("选择 libc.so.6", candidates, "libc")
            if candidate is None:
                print("未修改")
                if show_library_versions:
                    _show_library_versions("切换后的库（未修改）", original_scan)
                return True
            libc = candidate.libc
            if interpreter is None:
                interpreter = candidate.loader
        if interpreter is None:
            candidate = _choose("选择 ld-linux", candidates, "loader")
            if candidate is None:
                print("未修改")
                if show_library_versions:
                    _show_library_versions("切换后的库（未修改）", original_scan)
                return True
            interpreter = candidate.loader

    if glibc_root is not None and glibc_root.is_dir():
        selected = {**scan.local, LIBC: libc, loader: interpreter}
        scan = scan_dependencies(path, glibc_root, selected=selected)
        logger.debug("resolved dependencies: %s", scan.local)
        logger.debug("remaining missing dependencies: %s", scan.missing)
    unsupported = [name for name in scan.missing if name not in {LIBC, loader}]
    if unsupported:
        print(f"未找到非 glibc 依赖：{', '.join(unsupported)}")
        print("继续将保留这些库的原始 NEEDED 名称，由动态加载器查找；程序仍可能无法运行。")
        while True:
            try:
                answer = input("是否继续替换 libc/加载器？[y/N]: ").strip().lower()
            except EOFError:
                answer = ""
            if answer in {"", "n", "no"}:
                print("未修改")
                if show_library_versions:
                    _show_library_versions("切换后的库（未修改）", original_scan)
                return True
            if answer in {"y", "yes"}:
                break
            print("请输入 y 或 n")

    replacements = {
        name: scan.local[Path(name).name]
        for name in scan.metadata.needed
        if Path(name).name in scan.local
    }
    replacements[LIBC] = libc
    try:
        directories = [path.parent, *(library.parent for library in scan.local.values())]
        rpath = os.pathsep.join(dict.fromkeys(str(directory) for directory in directories))
        _patch(path, replacements, interpreter, rpath)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"失败：patchelf 修改 ELF 失败：{exc}")
        return False
    print(f"成功：已修改 {path}")
    if show_library_versions:
        selected = {**scan.local, LIBC: libc, loader: interpreter}
        try:
            final_scan = scan_dependencies(path, selected=selected)
            _show_library_versions("切换后的库", final_scan)
        except (OSError, ELFError) as exc:
            logger.debug("cannot inspect selected libraries: %s", exc)
            print("警告：无法完整读取切换后的库信息")
    return True
