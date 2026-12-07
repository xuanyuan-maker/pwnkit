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

workspace_tmp=""
cleanup() {
    if [ -n "$workspace_tmp" ]; then
        rm -rf "$workspace_tmp"
    fi
}
trap cleanup EXIT

glibcs_dir="$project_dir/glibcs"
extract_archive() {
    if command -v unzip >/dev/null 2>&1; then
        unzip -q "$1" -d "$2"
    elif command -v python3 >/dev/null 2>&1; then
        python3 -m zipfile -e "$1" "$2"
    else
        return 1
    fi
}
if [ -d "$glibcs_dir" ] && [ -n "$(ls -A "$glibcs_dir")" ]; then
    echo "glibcs 已存在：$glibcs_dir"
else
    local_zip="${PWNKIT_GLIBCS_ZIP:-$project_dir/glibcs.zip}"
    if [ ! -f "$local_zip" ]; then
        echo "警告：未找到 $glibcs_dir 或 $local_zip，跳过 glibcs 准备（可用 PWNKIT_GLIBCS_ZIP 指定 zip 路径）" >&2
    else
        workspace_tmp="$(mktemp -d)"
        if extract_archive "$local_zip" "$workspace_tmp/extract"; then
            source_dir="$workspace_tmp/extract"
            if [ -d "$source_dir/glibcs" ]; then
                source_dir="$source_dir/glibcs"
            fi
            rm -rf "$glibcs_dir"
            mv "$source_dir" "$glibcs_dir"
            echo "已解压 glibcs：$local_zip -> $glibcs_dir"
        else
            echo '警告：glibcs 解压失败，需要 unzip 或 python3' >&2
        fi
    fi
fi

if [ -d "$glibcs_dir" ]; then
    config_home="${XDG_CONFIG_HOME:-$HOME/.config}"
    config_file="$config_home/pwnkit/config.toml"
    if [ ! -f "$config_file" ] && [ ! -f "$project_dir/configs/pwnkit.toml" ] && [ -z "${PWNKIT_CONFIG:-}" ]; then
        mkdir -p "$(dirname -- "$config_file")"
        printf '[glibc]\nroot = "%s"\n' "$glibcs_dir" > "$config_file"
        echo "已写入 glibc 配置：$config_file"
    else
        echo "未修改已有 glibc 配置；请确认 root 指向 $glibcs_dir"
    fi
fi

"$bin_dir/pwnkit" --help
printf '\n安装完成。若找不到 pwnkit 命令，请将 %s 加入 PATH。\n' "$bin_dir"
