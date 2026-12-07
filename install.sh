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
download_file() {
    if command -v curl >/dev/null 2>&1; then
        curl -fL --retry 2 --progress-bar -o "$2" "$1"
    elif command -v wget >/dev/null 2>&1; then
        wget -q --show-progress -O "$2" "$1"
    else
        return 127
    fi
}

if [ "${PWNKIT_SKIP_GLIBCS:-}" = "1" ]; then
    echo '已跳过 glibcs 下载（PWNKIT_SKIP_GLIBCS=1）'
elif [ -d "$glibcs_dir" ] && [ -n "$(ls -A "$glibcs_dir")" ]; then
    echo "glibcs 已存在，跳过下载：$glibcs_dir"
else
    url="${PWNKIT_GLIBCS_URL:-}"
    if [ -z "$url" ]; then
        repo="${PWNKIT_REPO:-}"
        if [ -z "$repo" ] && command -v git >/dev/null 2>&1; then
            repo="$(git -C "$project_dir" remote get-url origin 2>/dev/null || true)"
            case "$repo" in
                *github.com*) ;;
                *) repo="" ;;
            esac
            repo="${repo#*github.com}"
            repo="${repo#:443}"
            repo="${repo#:22}"
            repo="${repo#[:/]}"
            repo="${repo%.git}"
        fi
        case "$repo" in
            ""|*:*|*" "*) repo="" ;;
        esac
        tag="${PWNKIT_GLIBCS_TAG:-glibcs}"
        if [ -n "$repo" ] && [ "$tag" = "latest" ]; then
            url="https://github.com/$repo/releases/latest/download/glibcs.zip"
        elif [ -n "$repo" ]; then
            url="https://github.com/$repo/releases/download/$tag/glibcs.zip"
        fi
    fi

    if [ -z "$url" ]; then
        echo '警告：无法确定 glibcs 下载地址，跳过（可设置 PWNKIT_REPO=owner/repo 或 PWNKIT_GLIBCS_URL）' >&2
    elif ! command -v curl >/dev/null 2>&1 && ! command -v wget >/dev/null 2>&1; then
        echo '警告：需要 curl 或 wget 下载 glibcs，跳过' >&2
    else
        workspace_tmp="$(mktemp -d)"
        archive="$workspace_tmp/glibcs.zip"
        base_url="${url%/*}"
        manifest="$workspace_tmp/glibcs.zip.parts"
        downloaded=1
        if download_file "$url.parts" "$manifest" 2>/dev/null && [ -s "$manifest" ]; then
            echo '检测到分片清单，逐片下载并合并...'
            : > "$archive"
            while IFS= read -r part; do
                part="${part%$'\r'}"
                part="$(basename -- "$part")"
                [ -n "$part" ] || continue
                if download_file "$base_url/$part" "$workspace_tmp/$part"; then
                    cat "$workspace_tmp/$part" >> "$archive"
                    rm -f "$workspace_tmp/$part"
                else
                    echo "警告：分片下载失败，跳过：$part" >&2
                    downloaded=0
                    break
                fi
            done < "$manifest"
        elif download_file "$url" "$archive"; then
            downloaded=1
        else
            downloaded=0
        fi
        if [ "$downloaded" = "1" ]; then
            if extract_archive "$archive" "$workspace_tmp/extract"; then
                source_dir="$workspace_tmp/extract"
                if [ -d "$source_dir/glibcs" ]; then
                    source_dir="$source_dir/glibcs"
                fi
                rm -rf "$glibcs_dir"
                mv "$source_dir" "$glibcs_dir"
                echo "已安装 glibcs：$glibcs_dir"
            else
                echo '警告：glibcs 解压失败，需要 unzip 或 python3' >&2
            fi
        else
            echo "警告：glibcs 下载失败，跳过：$url" >&2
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
