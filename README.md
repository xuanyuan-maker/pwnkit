# pwnkit

自己编写的 pwn 小工具集合，用于漏洞利用、ELF 与 libc 分析，以及 CTF 题目中的常用工作流。

## 开始使用

先安装 [uv](https://docs.astral.sh/uv/getting-started/installation/)，然后运行：

```bash
./install.sh
pwnkit --help
```

脚本会通过 `uv tool install` 安装用户级命令及 Python 依赖，无需 sudo；缺少 Python 3.13 时由 uv 下载。重复运行会更新安装。若提示命令不在 PATH，按脚本输出添加命令目录，或运行 `uv tool update-shell` 后重启终端。替换 ELF 还需系统提供 `patchelf`，`init` 的 checksec 显示需提供 pwntools 的 `pwn` 命令，沙箱检测需提供 `seccomp-tools`；安装脚本会检查这些命令但不会自动安装，下载 `glibcs.zip` 需 `curl` 或 `wget`，解压需 `unzip` 或 `python3`。全局库路径配置见下文。

开发时可直接运行：

```bash
uv sync
uv run pwnkit -v chlibc /path/to/elf
uv run pwnkit init /path/to/elf
```

`chlibc` 会检查 ELF 架构、递归解析 `DT_NEEDED` 依赖，并优先使用 ELF 所在目录的库。首次使用可让 `install.sh` 自动准备 `glibcs/`，或手动将 `configs/pwnkit.example.toml` 复制到 `~/.config/pwnkit/config.toml` 并设置库集合根目录，以后在任何题目目录直接运行 `pwnkit init chall` 即可。支持 `XDG_CONFIG_HOME`；当前目录的 `configs/pwnkit.toml` 优先于全局配置，也可用 `PWNKIT_GLIBC_ROOT` 或 `PWNKIT_CONFIG` 临时覆盖。个人配置不应提交。选择菜单中的 `0` 表示不修改。架构、依赖和候选信息仅在 `-v/--verbose` 下输出，选择、成功和失败信息正常输出。工具代码位于 `packages/pwnkit/src/pwnkit/`，独立的 Rust/C/C++ 工具放在 `tools/`。

集合根目录可包含 `libs/`（glibc 版本库）和 `libseccomp/glibc2.35/libseccomp.so.2` 等附加库。附加库优先匹配实际选用的 glibc 版本目录并校验架构和最低 glibc 要求，不会按字母顺序误选其他标注版本；没有匹配目录时仍可使用无版本标记的兼容库。

缺少非 glibc 依赖时，`chlibc` 会先在配置的库目录递归查找同架构库；仍未找到则询问是否继续替换 libc/加载器，默认不修改。确认继续后，缺失库保留原始 `NEEDED` 名称，由动态加载器查找；`init` 同样保留此交互，拒绝替换仍可继续生成 EXP。

`install.sh` 会从本仓库 GitHub Release 下载 glibcs 并解压到仓库根目录的 `glibcs/`；目录已存在时跳过。这里只把 Release 当作文件存放处，不占用软件版本号：默认读取固定标签 `glibcs` 下的资产，更新时替换该 Release 的同名文件即可；可用 `PWNKIT_GLIBCS_TAG=<tag>` 改用其他标签（`latest` 表示最新发布），或用 `PWNKIT_REPO=owner/repo`、`PWNKIT_GLIBCS_URL=<url>` 覆盖下载来源，`PWNKIT_SKIP_GLIBCS=1` 直接跳过。压缩包内可直接是库集合根目录，也可多一层 `glibcs/`。GitHub 单个资产上限 2 GiB：小于上限时上传单个 `glibcs.zip`；更大时用 `split -b 1900M -d -a 2 glibcs.zip glibcs.zip.part-` 切片，并把 `ls glibcs.zip.part-* > glibcs.zip.parts` 生成的清单一起上传，脚本会按清单逐片下载、拼接后再解压。首次安装且没有任何配置时会写入 `~/.config/pwnkit/config.toml`（遵循 `XDG_CONFIG_HOME`）并把 `root` 指向该目录，已有配置不会被覆盖。仓库尚未开源或未上传 Release 时，下载会失败并只给出警告，不影响工具安装。

## GDB glibc 调试符号

在 GDB 中加载 `gdb/glibc-debug.py`，脚本会读取本地 `configs/pwnkit.toml`，自动设置 glibc 调试符号和 `libthread_db` 搜索路径：

```gdb
source /path/to/pwnkit/gdb/glibc-debug.py
```

也可以用 `PWN_GLIBC_LIBS_DIR` 或 `PWNKIT_GLIBC_ROOT` 临时覆盖库目录，或用 `PWNKIT_CONFIG` 指定配置文件。加载后可执行 `pwn-glibc-debug-reload` 重新扫描。

`init` 会为 ELF 及其同目录依赖添加可执行权限，自动执行 `chlibc`，用 `seccomp-tools dump` 检测 seccomp 沙箱（10 秒超时，以空输入运行），并在题目目录生成 `exp.py`；使用 `uv run pwnkit init /path/to/elf heap` 生成堆题模板。

`init` 默认显示切换前后的依赖库版本和路径（含递归依赖及加载器）。glibc 会显示文件中的发行版本与修订号；无法识别的库标注“版本未知”，文件名版本另行标注，不把 ABI 符号版本当作发行版本。不会执行库文件，也不会用本机 Arch 的库版本填补题目库信息。

生成的 EXP 模板默认在 tmux 中水平分屏运行 GDB；调用 `debug(gdbscript='')` 并传入 `GDB` 参数时才挂载调试器。远程普通 TCP 题目运行 `python exp.py RE`；需要 TLS 的按实例域名容器运行 `python exp.py RE SSL`，模板会使用 `host` 作为 SNI。

## 许可证

[MIT](LICENSE)
