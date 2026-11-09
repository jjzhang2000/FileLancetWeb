# FileLancetWeb 上线部署方案（备案期：IP + 非标端口）

> 范围：本方案只做技术调研与部署设计，不包含任何远程执行。所有命令需在后续拿到服务器凭据后手动执行。
> 占位符约定：`<SERVER_PUBLIC_IP>`、`<SSH_USER>`、`<SSH_PORT>`、`<DOMAIN>` 均由你填写，本文不编造真实值。

---

## 一、技术栈与构建事实（核对结果）

| 项 | 结论 | 依据 |
|---|---|---|
| 前端框架 | React 19 + TypeScript + Vite 8 + Tailwind CSS 4 | `frontend/package.json` |
| 渲染方式 | 纯 SPA（CSR），**无 SSR**，无路由库，单页 | `frontend/src/main.tsx`、`App.tsx` |
| 前端构建 | `npm ci && npm run build`，产物目录 `frontend/dist` | `package.json` scripts: `tsc -b && vite build` |
| Node 版本要求 | `^20.19.0 \|\| >=22.12.0`（无 `.nvmrc`、无 `engines`，以 Vite 8.2.0 的 engines 为准） | `node_modules/vite/package.json:178` |
| 包管理器 | **npm**（存在 `package-lock.json`） | 目录 |
| 后端 | Python FastAPI + uvicorn，入口 `app.main:app`，监听 8000 | `backend/app/main.py` |
| Python 版本 | `>=3.10`（Ubuntu 22.04 的 3.10 / 24.04 的 3.12 均满足） | `backend/pyproject.toml` |
| 后端依赖管理 | `requirements.txt`（**无版本锁定**）；`pyproject.toml` 不用于部署 | `backend/requirements.txt` |
| 数据库 | **无** | 全项目无 DB 驱动/SQL |
| 文件存储 | 本地临时目录 `tempfile.gettempdir()/filelancetweb`，即 `/tmp/filelancetweb` | `backend/app/config.py:7` |
| 文件索引 | **进程内存字典** `_file_registry`，不落盘 | `backend/app/services/file_service.py:12` |
| 外部依赖 | 仅「URL 导入」会主动出站请求；无 CDN、无第三方 API、无对象存储、无 Redis | `file_service.download_from_url()` |
| API 前缀 | `/api`；前端 `BASE_URL = "/api"`，全相对路径，**未写死域名/绝对地址** | `frontend/src/services/api.ts:1` |
| 健康检查 | `GET /api/health` | `backend/app/main.py:34` |
| CORS | 仅允许 `http://localhost:5173` | `backend/app/main.py:25` |

### 与部署直接相关的项目约束

1. **后端只能单进程运行。** 文件 ID 存在进程内存里，`--workers 2+` 会导致请求落到别的 worker 时随机 404。必须 `--workers 1`，也不要做多实例负载均衡。
2. **重启即失效。** 进程重启后内存索引清空，已上传文件的 ID 全部 404；`/tmp` 里的文件也因重启/清理消失。属预期行为，但前端只能提示重新上传。
3. **无上传大小限制，且全量读入内存。** `upload_file.file.read()`（`file_service.py:25`）和 URL 下载的 `resp.read()`（`file_service.py:62`）都是一次性读全文件，大文件会直接吃内存。
4. **无 TTL 清理。** 设计文档里提到 `cleanup()`，但代码未实现；文件只会被系统临时目录策略清理，长期运行会占盘。
5. **URL 导入是 SSRF 面。** 服务端会请求任意 URL，公网暴露后可被用来访问 `127.0.0.1:8000`、内网、以及阿里云元数据地址 `100.100.100.200`。

---

## 二、推荐部署形态

```
浏览器
  │  http://<SERVER_PUBLIC_IP>:8080
  ▼
Nginx（唯一公网入口，监听 8080）
  ├── /            → /var/www/filelancet/dist   （静态 SPA，try_files 回退 index.html）
  └── /api/        → http://127.0.0.1:8000      （反向代理）
                        │
                        ▼
                  uvicorn / systemd（只监听 127.0.0.1:8000，单 worker）
                        └── /tmp/filelancetweb（上传文件，进程级临时）
```

### 为什么选「Nginx 静态托管 + systemd 常驻后端 + 反向代理」

- 前端是纯静态产物，交给 Nginx 最省资源，可直接用它的 gzip、缓存头、大文件上传限制、限流能力。
- 后端是长驻 Python 进程，`systemd` 负责拉起、开机自启、日志进 journald，比手写 nohup 可靠。
- 后端绑定 `127.0.0.1`，公网只开 8080 一个端口，避免绕过 Nginx 直连 8000。
- **不用 Docker**：单机、单服务、无数据库、无多环境，容器只会多一层构建与端口映射；等将来要蓝绿/多实例再考虑。
- **不用 pm2**：pm2 是 Node 进程管理器，本项目后端是 Python，systemd 是原生方案。

> 不建议让 FastAPI 直接托管 `dist/`，会丢掉 Nginx 的静态缓存与上传限制能力，也与现有前后端分离结构不符。

---

## 三、部署清单（Ubuntu 24.04 LTS 优先，22.04 同样适用）

### 3.1 系统软件包

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y nginx python3-venv python3-pip git curl ca-certificates
```

说明：

- Ubuntu 24.04 的 Python 受 PEP 668 保护，**必须用 venv**，直接 `pip install` 会被拒绝。
- 内存小于 2GB 时建议加 2GB swap（Pillow/EXIF 与 200MB 上传会吃内存）：

```bash
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile
sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

仅在「选择在服务器上构建前端」时才需要 Node（本地构建可跳过）：

```bash
curl -fsSL https://deb.nodesource.com/setup_22.x | sudo -E bash -
sudo apt install -y nodejs
node -v   # 期望 v22.x（Vite 8 要求 ^20.19.0 || >=22.12.0）
```

### 3.2 目录规划

```
/srv/filelancet/
├── app/backend/                     # 后端源码（app/、requirements.txt）
└── venv/                            # Python 虚拟环境
/var/www/filelancet/dist/            # 前端静态产物（Nginx root）
/etc/filelancet/backend.env          # 环境变量（可选，当前代码未读取）
/etc/systemd/system/filelancet-backend.service
/etc/nginx/sites-available/filelancet.conf
/tmp/filelancetweb/                  # 运行时上传目录（代码自动创建）
```

```bash
sudo mkdir -p /srv/filelancet/app /var/www/filelancet/dist /etc/filelancet
sudo chown -R www-data:www-data /srv/filelancet /var/www/filelancet
```

### 3.3 后端：虚拟环境与依赖

先把 `backend/` 上传到 `/srv/filelancet/app/backend/`，然后：

```bash
sudo -u www-data python3 -m venv /srv/filelancet/venv
sudo -u www-data /srv/filelancet/venv/bin/pip install --upgrade pip
sudo -u www-data /srv/filelancet/venv/bin/pip install -r /srv/filelancet/app/backend/requirements.txt
```

- **不要用 `pip install .`**：`pyproject.toml` 的 `build-backend = "setuptools.backends._legacy:_Backend"` 不是标准写法，部署一律走 `requirements.txt`。
- 建议把实际安装结果锁一份，便于回滚：

```bash
sudo -u www-data /srv/filelancet/venv/bin/pip freeze > /srv/filelancet/requirements.lock.txt
```

启动前冒烟测试（前台运行，确认能起来再交给 systemd）：

```bash
cd /srv/filelancet/app/backend
sudo -u www-data /srv/filelancet/venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
# 另一终端：curl http://127.0.0.1:8000/api/health
```

### 3.4 前端：构建与发布

#### 方案 A（推荐）：本地构建，只上传产物

本机 Windows：

```powershell
cd d:\Projects\FileLancetWeb
git add -A
git commit -m "chore: 部署前提交当前功能"

cd frontend
npm ci
npm run build       # 产物在 frontend\dist
```

上传静态产物（PowerShell 5.1 自带 tar.exe；`--delete` 语义用远端先清空实现）：

```powershell
tar -czf - -C frontend/dist . | ssh -p <SSH_PORT> <SSH_USER>@<SERVER_PUBLIC_IP> "sudo rm -rf /var/www/filelancet/dist/* && sudo tar -xzf - -C /var/www/filelancet/dist && sudo chown -R www-data:www-data /var/www/filelancet/dist"
```

上传后端源码：

```powershell
tar -czf - --exclude=__pycache__ -C backend . | ssh -p <SSH_PORT> <SSH_USER>@<SERVER_PUBLIC_IP> "sudo rm -rf /srv/filelancet/app/backend/* && sudo tar -xzf - -C /srv/filelancet/app/backend && sudo chown -R www-data:www-data /srv/filelancet/app/backend"
```

#### 方案 B：服务器上从 Git 构建（需要 Node 与可用仓库地址）

```bash
sudo -u www-data git clone <REPO_URL> /srv/filelancet/app
cd /srv/filelancet/app/frontend
sudo -u www-data npm ci && sudo -u www-data npm run build
sudo rsync -a --delete /srv/filelancet/app/frontend/dist/ /var/www/filelancet/dist/
```

> 两个方案产物一致；A 更快且服务器不用装 Node，B 更适合以后接 CI。

### 3.5 Nginx 站点配置（备案期：IP + 8080）

`/etc/nginx/sites-available/filelancet.conf`：

```nginx
# ---------- 备案期：IP + 非标准端口 ----------
server {
    listen 8080 default_server;
    listen [::]:8080 default_server;
    server_name _;                       # 备案期用 IP 访问，不匹配具体域名

    root  /var/www/filelancet/dist;
    index index.html;

    # 上传大小闸门：默认 1m 会让稍大的文件直接 413，必须显式放大
    client_max_body_size 200m;
    client_body_timeout  300s;

    access_log /var/log/nginx/filelancet.access.log;
    error_log  /var/log/nginx/filelancet.error.log;

    gzip on;
    gzip_min_length 1024;
    gzip_comp_level 5;
    gzip_types text/plain text/css application/json application/javascript
               application/xml image/svg+xml;

    # 后端 API 反向代理（注意 proxy_pass 结尾无斜杠，保留 /api 前缀）
    location /api/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;

        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Port  $server_port;

        # 大文件上传/下载与哈希、EXIF、JPEG 结构解析都可能超过默认 60s
        proxy_connect_timeout 10s;
        proxy_read_timeout    300s;
        proxy_send_timeout    300s;
        proxy_request_buffering off;     # 上传直接流式转给后端，避免落盘两次
    }

    # Vite 产物带内容哈希，可长缓存
    location /assets/ {
        expires 1y;
        add_header Cache-Control "public, immutable";
        try_files $uri =404;
    }

    # 入口文件不缓存，保证发版后立刻生效
    location = /index.html {
        add_header Cache-Control "no-cache";
    }

    # SPA 回退
    location / {
        try_files $uri /index.html;
    }
}
```

启用：

```bash
sudo ln -sf /etc/nginx/sites-available/filelancet.conf /etc/nginx/sites-enabled/filelancet.conf
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
```

### 3.6 systemd 单元

`/etc/systemd/system/filelancet-backend.service`：

```ini
[Unit]
Description=FileLancetWeb backend (FastAPI + uvicorn)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=www-data
Group=www-data
WorkingDirectory=/srv/filelancet/app/backend
EnvironmentFile=-/etc/filelancet/backend.env

# 必须单 worker：文件索引在进程内存中，多 worker 会随机 404
ExecStart=/srv/filelancet/venv/bin/uvicorn app.main:app \
    --host 127.0.0.1 --port 8000 --workers 1 \
    --proxy-headers --forwarded-allow-ips 127.0.0.1

Restart=on-failure
RestartSec=3
TimeoutStopSec=20

NoNewPrivileges=true
ProtectSystem=full
ProtectHome=true
PrivateDevices=true
# 不要启用 PrivateTmp：/tmp/filelancetweb 需要宿主侧清理策略可见

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now filelancet-backend
sudo systemctl status filelancet-backend --no-pager
```

### 3.7 临时文件清理（当前代码没有 TTL）

`/etc/tmpfiles.d/filelancet.conf`：

```
d /tmp/filelancetweb 0750 www-data www-data 1d
```

```bash
sudo systemd-tmpfiles --create /etc/tmpfiles.d/filelancet.conf
# 系统自带的 systemd-tmpfiles-clean.timer 会按天清理超过 1 天的文件
systemctl status systemd-tmpfiles-clean.timer --no-pager
```

### 3.8 防火墙与阿里云安全组

```bash
sudo ufw status
sudo ufw allow <SSH_PORT>/tcp     # 先放行 SSH，避免把自己锁在外面
sudo ufw allow 8080/tcp
sudo ufw enable
```

阿里云控制台 → ECS → 安全组 → 入方向，新增：

| 协议 | 端口 | 授权对象 | 说明 |
|---|---|---|---|
| TCP | 8080/8080 | 0.0.0.0/0 | 备案期对外访问 |
| TCP | <SSH_PORT> | 你的固定 IP/32（推荐） | SSH |

> 只开 8080，不要开 8000；后端已绑定 127.0.0.1。

### 3.9 部署后验证

```bash
# 后端直连
curl -i http://127.0.0.1:8000/api/health          # 200 {"status":"ok"}

# 经 Nginx
curl -i http://127.0.0.1:8080/api/health          # 200
curl -I http://127.0.0.1:8080/                    # 200 text/html
curl -I http://127.0.0.1:8080/about.md            # 200（SiteIntro 会 fetch 它）

# 端口与进程
ss -lntp | grep -E '8000|8080'

# 服务日志
journalctl -u filelancet-backend -n 100 --no-pager
tail -n 50 /var/log/nginx/filelancet.error.log
```

浏览器访问 `http://<SERVER_PUBLIC_IP>:8080`，依次验证：上传 TXT → 编码检测/统计/搜索；上传 JPG → EXIF/JPEG 结构；上传大文件（>1MB）确认不 413。

---

## 四、环境变量模板

当前代码**没有读取任何环境变量**（`app/config.py` 全是硬编码常量）。所以：

- 备案期上线**不需要填写任何密钥**；
- 下面的模板是「建议新增的配置项」，只有先在 `app/config.py` 接入后才生效，属于后续代码改造。

`/etc/filelancet/backend.env`：

```dotenv
# ===== 当前版本未读取，接入 app/config.py 后生效 =====
# 上传文件临时目录（默认 /tmp/filelancetweb）
#FLL_TEMP_DIR=/tmp/filelancetweb

# 单文件上传上限（字节），建议与 Nginx client_max_body_size 对齐或略小
#FLL_MAX_UPLOAD_BYTES=209715200

# 允许的跨域来源，逗号分隔；同源反向代理部署时通常留空即可
#FLL_CORS_ORIGINS=

# 是否允许「URL 导入」；公网部署建议先关，避免 SSRF/被当开放代理
#FLL_ENABLE_URL_IMPORT=false

# URL 下载超时（秒）
#FLL_URL_FETCH_TIMEOUT=60

# 是否允许 URL 指向私网/环回/云元数据地址（务必 false）
#FLL_URL_ALLOW_PRIVATE=false
```

---

## 五、备案完成后切换域名

1. **DNS**：域名 A 记录指向 `<SERVER_PUBLIC_IP>`（可提前配置，但 80/443 在备案通过前会被拦截）。
2. **安全组/防火墙**：放行 80 与 443。
3. **Nginx**：把监听改成 80，并补真实域名。

```nginx
# 切换前（备案期）
listen 8080 default_server;
listen [::]:8080 default_server;
server_name _;

# 切换后（备案通过）
listen 80 default_server;
listen [::]:80 default_server;
server_name <DOMAIN> www.<DOMAIN>;
```

> 可以两个 `server` 块并存：8080 保留一段时间做回退入口，确认域名正常后再删掉并关闭安全组的 8080。

4. **签发证书并自动改 443 配置**：

```bash
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d <DOMAIN> -d www.<DOMAIN>
sudo systemctl list-timers | grep certbot     # 确认自动续期
```

5. **验证**：

```bash
curl -I http://<DOMAIN>          # 301 → https
curl -I https://<DOMAIN>         # 200
curl -s https://<DOMAIN>/api/health
```

6. **前端无需重新构建**：所有请求都是相对路径（`/api`、`/about.md`、`/favicon.svg`），换域名不会产生跨域或硬编码失效。
7. 备案通过后建议顺手关闭 8080 的外网入方向。

---

## 六、备案期用 IP + 端口访问的坑（逐条核对）

| 坑 | 本项目情况 | 处理 |
|---|---|---|
| 阿里云安全组未放行 8080 | 默认只放 22/3389 | 3.8 节手动加规则 |
| Nginx 默认 `client_max_body_size 1m` | 上传大文件直接 413 | 已设 `200m`，与业务预期对齐 |
| Nginx 默认 `proxy_read_timeout 60s` | 大文件哈希/EXIF/JPEG 解析可能超时 | 已设 `300s` |
| CORS 只允许 `localhost:5173` | 走 Nginx 同源 `/api` 代理，**不触发 CORS** | 无需改；若以后前端分域部署，必须改成可配置白名单 |
| 应用内写死域名/绝对 URL | **未发现**：只有 `/api`、`/about.md`、`/favicon.svg` 相对路径 | 无需处理 |
| 静态资源依赖外部 CDN | **无**，全部本地打包（`node_modules` 里无外链字体/图标 CDN） | 无需处理 |
| 非标端口被网络策略拦截 | 部分公司/校园网只放行 80/443 | 作为已知限制告知；必要时换 8080/8443 再试 |
| 浏览器混合内容 | 备案期全程 HTTP，不涉及 | 上 HTTPS 后因为全是相对路径，也不会有 mixed content |
| 后端绑 `0.0.0.0:8000` | 会绕过 Nginx 直连公网 | systemd 里固定 `127.0.0.1` |
| 多 worker | 内存文件索引不一致 → 随机 404 | 固定 `--workers 1` |
| 服务重启后旧文件 ID 失效 | 内存索引 + `/tmp` 都丢 | 属预期；前端提示重新上传即可 |
| 上传文件堆积占盘 | 无 TTL 清理 | 3.7 的 tmpfiles 每天清 1 天前文件 |
| URL 导入可访问内网/云元数据 | 存在 SSRF | 上线前关闭该功能或加私网黑名单（见第七节） |
| 域名提前解析导致 80 被拦 | 阿里云未备案域名 80/443 直接阻断 | 备案期只用 8080，不对外宣传域名 |
| IPv6 访问 | 只监听 v4 时部分网络异常 | Nginx 已加 `listen [::]:8080` |
| 目录权限 | `www-data` 需可读 dist、可写 `/tmp` | 3.2 已 chown |

---

## 七、上线前建议的代码级加固（本次不实施，按优先级）

**P0（公网暴露前强烈建议）**

1. **关闭或限制 URL 导入**：`/api/file/url` 当前可请求任意地址，包括 `127.0.0.1`、内网与 `100.100.100.200`（阿里云元数据）。最小改动：在 `download_from_url()` 前解析目标 IP，拒绝私网/环回/链路本地网段，并用环境变量控制开关。
2. **服务端上传大小上限 + 分块落盘**：`save_upload()` 现在 `read()` 全量进内存，建议改为按块写入并超过阈值即中断。

**P1**

3. 把 `_file_registry` 换成磁盘索引（例如按 file_id 存 sidecar JSON），顺带解决多 worker 与重启失效问题。
4. 临时文件 TTL 清理放到应用内，不完全依赖系统策略。
5. CORS 白名单改为环境变量。

**P2**

6. Nginx `limit_req` 限制上传/URL 导入频率，避免被当免费文件分析服务刷。
7. 哈希结果缓存，避免同一文件反复 `/meta` 重复计算。

---

## 八、必须由你确认或提供的信息

| # | 信息 | 用途 | 备注 |
|---|---|---|---|
| 1 | 服务器公网 IP | 全部配置与验证 | 必填 |
| 2 | SSH 用户名 | 部署登录 | 必填（阿里云常为 `root` 或自定义用户） |
| 3 | SSH 端口 | 防火墙放行 | 必填，默认 22 也需确认 |
| 4 | 系统是否已重置为 Ubuntu，版本 | 决定 22.04/24.04 与 Python 版本 | 未重置需先重置（会清盘） |
| 5 | ECS 计费方式与剩余时长 | 备案服务号申请条件（通常要求包年包月且剩余 ≥3 个月） | 影响备案可行性 |
| 6 | 域名 | 后续切域名与证书 | 备案通过后填 |
| 7 | 是否需要保留「URL 导入」 | 决定是否做 SSRF 防护或直接关闭 | 建议公网先关 |
| 8 | 允许的单文件最大体积 | 对齐 Nginx 与后端限制 | 建议先定 100–200MB |
| 9 | 是否需要长期保存上传文件 | 当前设计是会话级临时文件 | 若要持久化需加对象存储/磁盘方案 |
| 10 | 预计访问量（日 PV / 并发） | 判断单 worker 是否够用 | 个人项目单 worker 通常够 |
| 11 | Git 远程仓库地址 | 选择方案 B 时使用 | 方案 A 不需要 |
| 12 | 是否需要 HTTPS（备案前） | 备案前 IP 无法签发受信证书 | 一般先 HTTP，备案后再上 |

---

## 九、执行顺序速查

1. 本地：`git add -A && git commit`（把 JPEG 结构等改动纳入版本）。
2. 重置/确认 Ubuntu，装 `nginx python3-venv`，必要时加 swap。
3. 建目录、传代码、建 venv、装依赖。
4. 本地 `npm ci && npm run build`，上传 `dist`（或服务器构建）。
5. 配 systemd → `enable --now` → `curl 127.0.0.1:8000/api/health`。
6. 配 Nginx 8080 → `nginx -t` → reload。
7. ufw + 阿里云安全组放行 8080。
8. 配 tmpfiles 清理。
9. 浏览器 `http://<IP>:8080` 全功能回归。
10. 备案通过后：加 80/443、改 `server_name`、`certbot --nginx`、关闭 8080。
