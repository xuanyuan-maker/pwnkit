#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

if ! command -v uv >/dev/null 2>&1; then
    echo '缺少 uv，请先安装：https://docs.astral.sh/uv/getting-started/installation/' >&2
    exit 1
fi

printf '依赖命令检查：\n'
check_command() {
    local name="$1" purpose="$2"
    if command -v "$name" >/dev/null 2>&1; then
        printf '  [ok]   %s\n' "$name"
    else
        printf '  [缺失] %s（%s）\n' "$name" "$purpose"
    fi
}
check_command patchelf 'chlibc 替换 libc/加载器需要'
check_command pwn 'init 显示 checksec 需要，由 pwntools 提供'
check_command seccomp-tools 'init 检测 seccomp 沙箱需要'
echo

uv tool install --python 3.13 --force "$project_dir/packages/pwnkit"
bin_dir="$(uv tool dir --bin)"

printf '\n提示：pwnkit 不附带 glibc 库集合，请自行准备并在配置文件中指定路径。\n'
printf '推荐使用 glibc-all-in-one 下载 glibc：https://github.com/matrix1001/glibc-all-in-one\n'
printf '其目录下的 libs/ 可直接作为库集合根目录。\n\n'
printf '配置示例：\n'
printf '  mkdir -p ~/.config/pwnkit\n'
printf '  cp %s/configs/pwnkit.example.toml ~/.config/pwnkit/config.toml\n' "$project_dir"
printf '  # 编辑该文件，把 [glibc] 下的 root 指向库集合根目录\n'
printf '也支持当前目录的 configs/pwnkit.toml，或用 PWNKIT_GLIBC_ROOT、PWNKIT_CONFIG 覆盖。\n'

"$bin_dir/pwnkit" --help
printf '\n安装完成。若找不到 pwnkit 命令，请将 %s 加入 PATH。\n' "$bin_dir"
