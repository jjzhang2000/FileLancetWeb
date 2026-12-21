# FileLancetWeb 生产部署记录（artozi.com）

> 更新时间：2026-12-21
> 状态：已上线，HTTPS 正常，8080 已关闭
> 对外入口：`https://artozi.com/filelancet/`
> ICP 备案号：`沪ICP备2026063802号-1`
> 公安备案号：`沪公网安备31010702011005号`

---

## 一、现状速览

| 项 | 实际值 |
|---|---|
| 云产品 | 轻量应用服务器 SWAS（**不是 ECS**） |
| 实例 | `0974f4e307e54fd9aa23dd73390fdf03`，名称 `Ubuntu-Artozi` |
| 地域 | `cn-shanghai` |
| 公网 IP | `47.102.113.37` |
| 内网 IP | `172.24.30.47` |
| 系统 | Ubuntu 24.04.5 LTS，内核 6.8.0-63-generic |
| 规格 | 2 vCPU / 1.6 GiB 内存 / 40 GB 磁盘（约 33 GB 可用）/ 2 GB swap |
| 域名解析 | `artozi.com`、`www.artozi.com` → `47.102.113.37` |
| 对外端口 | 22、80、443；**8080 已关闭** |
| TLS 证书 | Let's Encrypt，ECDSA，SAN 含裸域与 www，有效期至 2027-03-01 |
| 自动续期 | `certbot.timer` + deploy hook 自动 reload nginx |
| 后端 | systemd `filelancet-backend`，`127.0.0.1:8000`，单 worker，用户 `www-data` |
| 前端 | `/var/www/filelancet/dist`，Vite `base=/filelancet/` |
| 登录方式 | Workbench CLI（推荐）；SSH 22 保留 |
| 服务器登录用户 | `admin`（uid 1000，具备免密 sudo；不是 root） |

---

## 二、请求链路

```
浏览器
  │  http(s)://artozi.com/
  ▼
Nginx 1.24.0
  ├── :80  → ACME 验证路径；其余 301 到 https://$host$request_uri
  └── :443 → /（artozi 首页）、/filelancet/、/filelancet/assets/、/filelancet/api/
        ├── /                    → /var/www/artozi（首页项目列表）
        ├── /filelancet/         → /var/www/filelancet/dist（SPA 回退）
        ├── /filelancet/assets/  → 长缓存
        └── /filelancet/api/     → http://127.0.0.1:8000/api/（去掉 /filelancet 前缀）
                                        │
                                        ▼
                              uvicorn / systemd（单 worker）
                                        └── /tmp/filelancetweb
```

---

## 三、目录与文件

```
/srv/filelancet/
├── app/backend/                     # 后端源码
└── venv/                            # Python 3.12.3 / uvicorn 0.54.0

/var/lib/filelancet/
└── stats.json                       # 站点累计计数（FLL_DATA_DIR 指向此处，www-data:www-data 0750）

/var/www/filelancet/
└── dist/                            # 当前前端产物（不保留 dist.old 备份）

/var/www/artozi/                     # 独立站点静态文件（index.html、assets、favicon）
/var/www/certbot/.well-known/acme-challenge/   # certbot webroot

/etc/nginx/sites-available/
├── artozi.com.conf                  # 当前启用（80/443）
├── artozi.com-bootstrap.conf        # 首次签发用，已停用
└── filelancet.conf                  # 原 8080 站点，已停用，保留回滚

/etc/nginx/sites-enabled/
└── artozi.com.conf -> ../sites-available/artozi.com.conf

/etc/systemd/system/filelancet-backend.service
/usr/local/sbin/filelancet-backup.sh
/etc/systemd/system/filelancet-backup.service
/etc/systemd/system/filelancet-backup.timer
/var/backups/filelancet/            # 每日全站备份，保留最近 3 份
/etc/filelancet/backend.env
/etc/tmpfiles.d/filelancet.conf
/etc/letsencrypt/live/artozi.com/              # 证书
/etc/letsencrypt/renewal/artozi.com.conf       # 续期配置
/etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh
/var/log/nginx/artozi.access.log
/var/log/nginx/artozi.error.log
```

---

## 四、Nginx 配置（当前生效）

文件：`/etc/nginx/sites-available/artozi.com.conf`

```nginx
# artozi.com 正式站点（ICP 备案通过后启用）
# 证书：Let's Encrypt，SAN 含 artozi.com 与 www.artozi.com

server {
    listen 80;
    listen [::]:80;
    server_name artozi.com www.artozi.com;

    location ^~ /.well-known/acme-challenge/ {
        root /var/www/certbot;
        default_type text/plain;
    }

    location / {
        return 301 https://$host$request_uri;
    }
}

server {
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name artozi.com www.artozi.com;

    ssl_certificate     /etc/letsencrypt/live/artozi.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/artozi.com/privkey.pem;

    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_prefer_server_ciphers off;
    ssl_session_cache shared:SSL:10m;
    ssl_session_timeout 1d;

    client_max_body_size 105m;
    client_body_timeout  300s;

    access_log /var/log/nginx/artozi.access.log;
    error_log  /var/log/nginx/artozi.error.log;

    gzip on;
    gzip_min_length 1024;
    gzip_comp_level 5;
    gzip_types text/plain text/css application/json application/javascript
               application/xml image/svg+xml;

    # 首页：项目列表
    location = / {
        root /var/www/artozi;
        try_files /index.html =404;
        add_header Cache-Control "no-cache";
    }

    location = /filelancet {
        return 301 /filelancet/;
    }

    location /filelancet/assets/ {
        rewrite ^/filelancet/(.*)$ /$1 break;
        root /var/www/filelancet/dist;
        expires 1y;
        add_header Cache-Control "public, immutable";
        try_files $uri =404;
    }

    location = /filelancet/index.html {
        rewrite ^ /index.html break;
        root /var/www/filelancet/dist;
        add_header Cache-Control "no-cache";
    }

    location = /filelancet/about.md {
        rewrite ^/filelancet/(.*)$ /$1 break;
        root /var/www/filelancet/dist;
        add_header Cache-Control "no-cache";
    }

    location /filelancet/ {
        rewrite ^/filelancet/(.*)$ /$1 break;
        root /var/www/filelancet/dist;
        try_files $uri /filelancet/index.html;
    }

    # FileLancetWeb 接口：挂在项目子路径下（与其他项目一致），去掉前缀后转发到后端 /api
    location /filelancet/api/ {
        proxy_pass http://127.0.0.1:8000/api/;
        proxy_http_version 1.1;

        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Port  $server_port;

        proxy_connect_timeout 10s;
        proxy_read_timeout    300s;
        proxy_send_timeout    300s;
        proxy_request_buffering off;
    }

    include /etc/nginx/snippets/trading-list.conf;

    # 其他路径按静态文件处理（不再跳转 /filelancet/）
    location / {
        root /var/www/artozi;
        try_files $uri =404;
    }
}
```

启用与检查：

```bash
sudo ln -sfn /etc/nginx/sites-available/artozi.com.conf /etc/nginx/sites-enabled/artozi.com.conf
sudo rm -f /etc/nginx/sites-enabled/filelancet.conf
sudo nginx -t
sudo systemctl reload nginx
```

要点：

- 前端固定在子路径 `/filelancet/`，按根路径部署会资源 404。
- 页脚与首页 `/` 现在都走站点静态目录 `/var/www/artozi`，不再把根路径 301 到 `/filelancet/`；80 端口除 ACME 外全部 301 到 HTTPS。
- 接口统一挂在 `/filelancet/api/`（与 `/trading/api/` 等站内项目一致），Nginx 去掉 `/filelancet` 前缀后转发到后端 `/api/`；根路径 `/api/` 已下线，只服务过本站前端，无其他项目或外部引用。
- 上传上限 105m，略高于后端 100MB，用于返回结构化 413。
- `/filelancet.conf` 是原 8080 配置，已从 `sites-enabled` 移除；文件保留用于回滚。

---

## 五、systemd 后端服务

文件：`/etc/systemd/system/filelancet-backend.service`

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
Environment=PYTHONUNBUFFERED=1

# 必须单 worker：文件索引保存在进程内存中，多 worker 会随机 404
ExecStart=/srv/filelancet/venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips 127.0.0.1

Restart=on-failure
RestartSec=3
TimeoutStopSec=20

NoNewPrivileges=true
ProtectSystem=full
ProtectHome=true
PrivateDevices=true

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now filelancet-backend
sudo systemctl status filelancet-backend --no-pager
```

---

## 六、环境变量与运行约束

`/etc/filelancet/backend.env` 当前包含四个键（值保持线上现状，不要随意改）：

```dotenv
FLL_MAX_UPLOAD_BYTES=104857600
FLL_ENABLE_URL_IMPORT=false
FLL_DATA_DIR=/var/lib/filelancet
FLL_TEMP_DIR=/tmp/filelancetweb
```

- `FLL_MAX_UPLOAD_BYTES`：单文件上限，默认 100MB。
- `FLL_ENABLE_URL_IMPORT`：URL 导入开关，公网部署必须保持关闭（`0`/`false`）。
- `FLL_DATA_DIR`：运行时持久数据目录（`stats.json`），固定在代码目录之外，整目录解包不会覆盖计数；目录需 `www-data:www-data 0750`。
- `FLL_TEMP_DIR`：上传会话临时目录。**必须显式设置**：代码默认值改成了项目内 `.tmp/tmp`（本地临时文件治理约定），而 `www-data` 对 `/srv/filelancet/app` 没有写权限，缺这个键会导致启动时 `TEMP_DIR.mkdir` 报 `PermissionError` 且服务反复重启失败。
- 前端也硬编码 100MB 上限；只改后端不会真正放开。
- 文件存储固定在 `/tmp/filelancetweb`，进程内存索引，**重启后旧文件 ID 全部失效**。
- 后端必须单 worker，不能扩成多 worker 或多实例。

临时文件清理：

```
# /etc/tmpfiles.d/filelancet.conf
d /tmp/filelancetweb 0750 www-data www-data 1d
```

```bash
sudo systemd-tmpfiles --create /etc/tmpfiles.d/filelancet.conf
systemctl status systemd-tmpfiles-clean.timer --no-pager
```

---

## 七、HTTPS 证书与续期

### 7.1 当前证书

```text
Certificate Name: artozi.com
Domains: artozi.com www.artozi.com
Key Type: ECDSA
Certificate Path: /etc/letsencrypt/live/artozi.com/fullchain.pem
Private Key Path: /etc/letsencrypt/live/artozi.com/privkey.pem
Expiry: 2027-03-01
```

### 7.2 首次签发方式（可复原）

80 端口引导配置启用后执行：

```bash
sudo certbot certonly --webroot -w /var/www/certbot \
  -d artozi.com -d www.artozi.com \
  --non-interactive --agree-tos \
  --register-unsafely-without-email
```

然后启用第四节正式的 80/443 配置。

### 7.3 续期配置

`/etc/letsencrypt/renewal/artozi.com.conf` 关键项：

```ini
account = f27411275e8a7ecf86c8c91ee974c12f
authenticator = webroot
webroot_path = /var/www/certbot,
server = https://acme-v02.api.letsencrypt.org/directory
key_type = ecdsa
[[webroot_map]]
artozi.com = /var/www/certbot
www.artozi.com = /var/www/certbot
```

对应 ACME 账号 URL：`https://acme-v02.api.letsencrypt.org/acme/acct/4067332941`。

续期自动执行：

```bash
systemctl list-timers certbot.timer
sudo certbot certificates
```

### 7.4 续期后自动 reload

`/etc/letsencrypt/renewal-hooks/deploy/reload-nginx.sh`：

```sh
#!/bin/sh
systemctl reload nginx
```

权限 `755`。续期成功后 nginx 自动加载新证书。

### 7.5 关于账号邮箱

2026-12-02 已执行：

```bash
sudo certbot update_account --account f27411275e8a7ecf86c8c91ee974c12f \
  --email jjzhang2000@hotmail.com --non-interactive
# → Your e-mail address was updated to jjzhang2000@hotmail.com.

sudo certbot show_account --account f27411275e8a7ecf86c8c91ee974c12f
# → Email contact: none
```

原因不是本机配置错误：**Let's Encrypt 已不再在订阅账号中保存邮箱地址，也不再发送证书到期邮件**。ACME 返回的账号对象中不再包含 `contact` 字段，因此 `certbot show_account` 显示 `none` 属预期行为。

影响与替代方案：

- 证书续期不依赖邮箱，`certbot.timer` + deploy hook 正常即可。
- 如需到期提醒，使用外部监控（UptimeRobot、Better Stack 等）检查 `https://artozi.com` 证书有效期，或自建脚本定期执行 `certbot certificates`。
- 不要期待 Let's Encrypt 发送到期邮件。

---

## 八、前端构建与发布

### 8.1 本地构建

```powershell
cd d:\Projects\FileLancetWeb\frontend
npm ci
npm run build
New-Item -ItemType Directory -Force ..\.tmp\pkg | Out-Null
tar -czf ..\.tmp\pkg\filelancet-dist-YYYYMMDD.tar.gz -C dist .
```

> 打包产物统一放在 `.tmp\pkg\`（已 gitignore），不要写 `%TEMP%` 或项目根目录。上传校验完成后关闭占用文件的进程，用非沙箱方式永久删除该文件（`[System.IO.File]::Delete($path)`），不要通过资源管理器或回收站删除。

当前线上产物（每次构建 hash 会变）：

```
dist/index.html                      600 B
dist/assets/index-BajPYi_S.js    419146 B
dist/assets/index-ueM9Puod.css    29732 B
dist/assets/material-symbols-outlined-u0_-x7pA.woff2  4248 B
dist/about.md                         522 B
dist/favicon-quick-reference.svg      577 B   # 当前引用，带版本文件名用于绕过 favicon 缓存
dist/favicon.svg                      577 B   # 过渡保留
dist/icons.svg                       5031 B
```

> Material Symbols（仅 `quick_reference` 子集）已自托管：源文件位于 `frontend/src/assets/fonts/material-symbols-outlined.woff2`，构建时由 Vite 输出到 `dist/assets/`，运行时不再请求 `fonts.googleapis.com` / `fonts.gstatic.com`。

### 8.2 上传与原子替换

```powershell
workbench upload .\.tmp\pkg\filelancet-dist-YYYYMMDD.tar.gz /tmp/filelancet-dist-YYYYMMDD.tar.gz `
  -i 0974f4e307e54fd9aa23dd73390fdf03 --region cn-shanghai
```

服务器上（不保留旧产物备份，`dist.old` 仅作替换瞬间的回滚点，线上验证通过后删除）：

```bash
sudo rm -rf /var/www/filelancet/dist.new
sudo mkdir -p /var/www/filelancet/dist.new
sudo tar -xzf /tmp/filelancet-dist-YYYYMMDD.tar.gz -C /var/www/filelancet/dist.new
sudo chmod -R a+rX /var/www/filelancet/dist.new
sudo rm -rf /var/www/filelancet/dist.old
sudo mv /var/www/filelancet/dist /var/www/filelancet/dist.old
sudo mv /var/www/filelancet/dist.new /var/www/filelancet/dist
sudo systemctl reload nginx
# 公网验证页面、静态资源与页脚均正常后再执行：
sudo rm -rf /var/www/filelancet/dist.old
```

> 当前服务器上没有 Node，前端一律本地构建后上传。服务器不保留前端产物备份，需要回滚时从每日全站备份恢复（见 12.5）。

### 8.3 页脚备案信息

页脚在 `frontend/src/pages/MainPage.tsx`，同时含 ICP 备案与公安备案，徽标走站点根路径：

```tsx
<footer className="mt-auto px-6 py-4 flex flex-wrap items-center justify-center gap-x-4 gap-y-2 text-xs text-faint border-t border-border">
  <span>© {new Date().getFullYear()} File Lancet</span>
  <a
    href="https://beian.miit.gov.cn/"
    target="_blank"
    rel="noopener noreferrer"
    className="hover:text-foreground transition-colors"
  >
    沪ICP备2026063802号-1
  </a>
  <a
    href="https://beian.mps.gov.cn/#/query/webSearch?code=31010702011005"
    target="_blank"
    rel="noopener noreferrer"
    className="inline-flex items-center gap-1 hover:text-foreground transition-colors"
  >
    <img src="/assets/police-badge.png" alt="公安备案" className="h-4 w-auto" />
    沪公网安备31010702011005号
  </a>
</footer>
```

要点：

- 页脚版权文案自 2026-12-18 构建起上线，年份取浏览器当前年份（`new Date().getFullYear()`）。
- ICP 备案号随 2026-12-02 构建上线；公安备案号（`沪公网安备31010702011005号`）随 2026-12-12 构建上线。
- 徽标**不在前端产物里**，由站点根路径提供：`/var/www/artozi/assets/police-badge.png`（11143 B，`location /` → `root /var/www/artozi`）。
- 因此 `img src` 必须写成站点根路径 `/assets/police-badge.png`。写成相对路径 `assets/...` 会被解析成 `/filelancet/assets/...`（那是 Vite 产物目录），直接 404。
- 前端部署在 `/filelancet/` 子路径，`vite base` 只改写构建期导入的资源，字符串里的绝对路径保持原样，无需特殊处理。

---

## 九、后端发布（仅在改后端时执行）

```powershell
# 必须排除运行时数据与缓存：本地 backend/data 若被打包会覆盖线上计数
tar -czf backend.tar.gz --exclude=./data --exclude=__pycache__ --exclude="*.pyc" -C backend .

# 上传前校验：必须没有任何输出
tar -tzf backend.tar.gz | Select-String -Pattern "^\./data/|__pycache__"

workbench upload .\backend.tar.gz /tmp/backend.tar.gz -i 0974f4e307e54fd9aa23dd73390fdf03 --region cn-shanghai
```

```bash
sudo cp -a /srv/filelancet/app/backend /root/filelancet-backend-backup-$(date +%Y%m%d)
sudo tar -xzf /tmp/backend.tar.gz -C /srv/filelancet/app/backend
sudo /srv/filelancet/venv/bin/pip install -r /srv/filelancet/app/backend/requirements.txt
sudo systemctl restart filelancet-backend
curl -s http://127.0.0.1:8000/api/health
```

不要修改 `/etc/filelancet/backend.env`，除非明确要调整上传上限或 URL 开关。

---

## 十、验证清单

### 10.1 服务器本机

```bash
sudo nginx -t
sudo systemctl is-active nginx filelancet-backend certbot.timer
sudo ss -lntp | grep -E ':22 |:80 |:443 |:8000 '
curl -s http://127.0.0.1:8000/api/health
curl -k -sS -o /dev/null -w '%{http_code}\n' --resolve artozi.com:443:127.0.0.1 https://artozi.com/filelancet/
curl -k -sS --resolve artozi.com:443:127.0.0.1 https://artozi.com/filelancet/api/health
```

预期：nginx/backend/timer 均为 active；监听 22、80、443、`127.0.0.1:8000`；health 返回 `{"status":"ok"}`；子路径 200。

### 10.2 公网

```bash
curl -I http://artozi.com/                 # 301 -> https://artozi.com/
curl -I https://artozi.com/                # 200（首页项目列表）
curl -I https://artozi.com/filelancet/     # 200
curl -I https://www.artozi.com/filelancet/ # 200
curl -s https://artozi.com/filelancet/api/health   # {"status":"ok"}
curl -o /dev/null -w '%{http_code}\n' https://artozi.com/api/health   # 404（旧根路径已下线）
```

8080 应不可达（超时/拒绝）；2026-12-02 已用加拿大、哈萨克斯坦、美国三个外部节点确认 `Connection timed out`。

---

## 十一、8080 关闭与防火墙

- Nginx 的 8080 站点已停用：`sites-enabled/filelancet.conf` 已移除，本机无 8080 监听。
- 轻量应用服务器控制台的 **TCP 8080 入站规则已删除**（2026-12-02）。
- 当前入站仅保留：22（SSH）、80（HTTP/ACME）、443（HTTPS）。
- SWAS 使用「防火墙」，**没有 ECS 安全组**；本机无 ufw/firewalld。

如需临时恢复 8080：

1. 服务器上：
   ```bash
   sudo ln -sfn /etc/nginx/sites-available/filelancet.conf /etc/nginx/sites-enabled/filelancet.conf
   sudo nginx -t && sudo systemctl reload nginx
   ```
2. 控制台 → 轻量应用服务器 → 实例 → 防火墙 → 新增 TCP 8080，源 `0.0.0.0/0`。

---

## 十二、备份与回滚

### 12.1 每日全站备份（systemd timer）

| 项 | 值 |
|---|---|
| 脚本 | `/usr/local/sbin/filelancet-backup.sh`（root:root，700） |
| 服务 | `/etc/systemd/system/filelancet-backup.service`（oneshot） |
| 定时器 | `/etc/systemd/system/filelancet-backup.timer`，每天 03:30（服务器时区 Asia/Shanghai），`Persistent=true` |
| 备份目录 | `/var/backups/filelancet`（root:root，700） |
| 文件名 | `filelancet-backup-YYYYmmdd-HHMMSS.tar.gz`（600） |
| 保留策略 | 只保留最近 3 份，成功生成新包后自动清理旧包 |
| 并发保护 | `flock`，重叠执行直接退出 |

备份范围：

- `/etc/nginx`
- `/etc/letsencrypt`（含 `live`、`archive`、`renewal`、`renewal-hooks`、账号）
- `/var/www/artozi`
- `/var/www/filelancet/dist`
- `/srv/filelancet`（后端代码；**排除 `venv`**）
- `/var/lib/filelancet`（站点计数等运行时持久数据）
- `/etc/filelancet`（含 `backend.env`）
- `/etc/systemd/system/filelancet-backend.service`
- `/etc/systemd/system/filelancet-backup.service` / `.timer`
- `/etc/tmpfiles.d/filelancet.conf`

排除项：`/srv/filelancet/venv`、`__pycache__`、`*.pyc`、`.pytest_cache`。

手动执行与检查：

```bash
sudo systemctl start filelancet-backup.service
sudo systemctl status filelancet-backup.service --no-pager
sudo journalctl -u filelancet-backup.service -n 30 --no-pager
sudo ls -lh /var/backups/filelancet
systemctl list-timers filelancet-backup.timer
```

> 备份包含 TLS 私钥和 `backend.env`，目录与压缩包均为 root-only，禁止放到共享目录或公开对象存储。

### 12.2 从每日备份恢复

1. 选择备份并检查内容：

   ```bash
   sudo tar -tzf /var/backups/filelancet/filelancet-backup-YYYYmmdd-HHMMSS.tar.gz | head
   ```

2. 停后端，避免恢复期间写入：

   ```bash
   sudo systemctl stop filelancet-backend
   ```

3. 解压到根目录（覆盖前建议先备份当前状态）：

   ```bash
   sudo tar -xzf /var/backups/filelancet/filelancet-backup-YYYYmmdd-HHMMSS.tar.gz -C /
   ```

4. **重建 venv**（备份未包含，约 85MB）：

   ```bash
   sudo rm -rf /srv/filelancet/venv
   sudo python3 -m venv /srv/filelancet/venv
   sudo /srv/filelancet/venv/bin/pip install -r /srv/filelancet/app/backend/requirements.txt
   sudo chown -R www-data:www-data /srv/filelancet/venv
   ```

5. 重建临时目录配置并重载：

   ```bash
   sudo systemd-tmpfiles --create /etc/tmpfiles.d/filelancet.conf
   sudo systemctl daemon-reload
   sudo systemctl enable --now filelancet-backend
   sudo nginx -t
   sudo systemctl reload nginx
   ```

6. 验证：

   ```bash
   curl -s http://127.0.0.1:8000/api/health
   curl -k -sS -o /dev/null -w '%{http_code}\n' --resolve artozi.com:443:127.0.0.1 https://artozi.com/filelancet/
   sudo certbot certificates
   systemctl is-active nginx filelancet-backend certbot.timer
   ```

> 恢复后确认 `/etc/letsencrypt` 权限未被放宽，`privkey.pem` 目标文件应为 `600 root:root`。

### 12.3 历史手工备份

| 路径 | 内容 |
|---|---|
| `/root/artozi-https-backup-20261201-2345/` | 改动前 nginx 配置、bootstrap、`filelancet.conf`、`nginx -T`、哈希（**已随 API 路径迁移清理**） |
| `/root/artozi.com.conf.bak*` | 历次 nginx 配置备份（**2026-12-17 已清理**，服务器不保留配置备份，回滚只走每日全站备份） |
| `/root/filelancet-frontend-backup-20261202/dist.before-icp` | 加 ICP 页脚前的前端产物（**已清理**，服务器不再保留前端产物备份） |
| `/var/www/filelancet/dist.old-20261202-icp` | 线上旧前端目录（**已清理**） |

### 12.4 回滚 HTTPS 到「仅 IP:8080」

```bash
sudo rm -f /etc/nginx/sites-enabled/artozi.com.conf
sudo cp /root/artozi-https-backup-20261201-2345/artozi.com.conf /etc/nginx/sites-available/
sudo cp /root/artozi-https-backup-20261201-2345/artozi.com-bootstrap.conf /etc/nginx/sites-available/
sudo ln -sfn /etc/nginx/sites-available/filelancet.conf /etc/nginx/sites-enabled/filelancet.conf
sudo nginx -t && sudo systemctl reload nginx
```

注意：8080 防火墙规则已删除，回滚后还需在控制台重新放行 8080 才能从公网访问。

### 12.5 回滚前端

服务器**不保留**前端产物备份（`dist.old` 类目录发布验证通过后即删除），回滚一律走每日全站备份：

```bash
sudo tar -tzf /var/backups/filelancet/filelancet-backup-YYYYmmdd-HHMMSS.tar.gz | grep 'var/www/filelancet/dist' | head
sudo tar -xzf /var/backups/filelancet/filelancet-backup-YYYYmmdd-HHMMSS.tar.gz \
  -C / var/www/filelancet/dist
sudo systemctl reload nginx
```

> 备份包内路径以 `/` 为根（成员为 `var/www/filelancet/dist/...`），解压即覆盖当前产物。建议先用 `systemctl start filelancet-backup.service` 生成一份当前状态备份再操作。

### 12.6 证书

证书文件保留不影响回滚；不要删除 `/etc/letsencrypt`，否则会丢失自动续期配置。

---

## 十三、运维注意事项

1. **页脚已含 ICP 备案与公安备案**（`沪ICP备2026063802号-1`、`沪公网安备31010702011005号`），均已上线；公安徽标取站点根路径 `/assets/police-badge.png`，来源是 `/var/www/artozi/assets/`，不在 `/var/www/filelancet/dist` 内，迁移或清理根站点静态目录时不要误删。
2. **Let's Encrypt 不再保存账号邮箱**，`update_account` 显示成功但 `show_account` 为 `none`，属平台行为；续期不受影响，到期提醒需外部监控。
3. 后端单 worker，重启后已上传文件 ID 失效，属预期。
4. 上传上限 100MB，Nginx 105m；匿名上传存在占盘风险，tmpfiles 每天清 1 天前文件。
5. URL 导入必须保持关闭。
6. 服务器无 Node、无 Docker；前端本地构建。
7. 内存 1.6 GiB，编译/大文件处理注意内存；已有 2 GiB swap。
8. SSH 22 保留，未改动。
9. 每天 03:30 自动全站备份到 `/var/backups/filelancet`，只保留最近 3 份；备份含 TLS 私钥与 `backend.env`，仅 root 可读。

---

## 十四、变更历史

| 日期 | 变更 |
|---|---|
| 2026-12-01 | 完成服务器盘点；签发 `artozi.com` + `www` 证书；启用 80/443；根路径 301 到 `/filelancet/` |
| 2026-12-02 | 页脚加入 ICP 备案号并部署；停用 nginx 8080；控制台删除 8080 防火墙规则 |
| 2026-12-02 | 执行 `certbot update_account` 设置联系邮箱；确认 Let's Encrypt 已不再保存账号邮箱 |
| 2026-12-02 | 按线上实际状态重写本文档 |
| 2026-12-12 | 增加每日 03:30 全站备份（systemd timer），保留最近 3 份；完成首次手动备份与恢复抽检 |
| 2026-12-12 | 页脚新增公安备案号与徽标（`沪公网安备31010702011005号`，徽标引用站点根路径 `/assets/police-badge.png`）并部署上线；本次前端替换未在服务器保留产物备份 |
| 2026-12-16 | 前端改为 artozi 风格深色主题；新增 Material Symbols `quick_reference` logo 与粉色 favicon；图标字体改为站内自托管，移除 Google Fonts 运行时依赖；重新构建部署，未在服务器保留产物备份 |
| 2026-12-16 | logo 放大到与标题两行文字等高（48px，垂直居中）；favicon 改用带版本的文件名 `favicon-quick-reference.svg` 以绕过浏览器 favicon 缓存；重新构建部署，未在服务器保留产物备份 |
| 2026-12-17 | 后端按 tree/list/bytes 三类结构重构（新增 `app/structure`、`bytes_view`、`exif_tags`，删除 `jpeg_structure.py`），新增 `/api/file/{id}/analysis` 与 `/api/file/{id}/structure`，移除 `/jpeg-structure` 与 `/detect-encoding`；前端改为按分析结果推导标签页。前后端必须同批发布（接口不兼容）。本次部署未在服务器保留前端与后端产物备份，`dist.old` 验证后即删除 |
| 2026-12-17 | 修复发布包误带本地 `backend/data/stats.json` 导致线上计数由 4 跳到 50：运行时数据目录迁至 `/var/lib/filelancet`（`FLL_DATA_DIR`），计数按真实值改回 4；后端打包命令排除 `data/`、`__pycache__`、`*.pyc` 并增加上传前校验；每日备份范围纳入 `/var/lib/filelancet` |
| 2026-12-17 | 仅前端发布：介绍框「Markdown」类别改名为「结构化文本」，JSON / XML / HTML / CSS / JS 从「纯文本」移入该类别（`frontend/public/about.md`）；按原子替换流程上线，验证后清理 `dist.old` 与上传包。本次 `workbench exec` 返回 `INSTANCE_LOGIN_FAILURE`，改用 `ssh aliyun`（root + `filelancet_ed25519`）执行服务器命令 |
| 2026-12-17 | 仅前端发布：修复切换 TXT 编码时左侧基础属性面板整体闪动（`handleEncodingChange` 不再置整页 `loading` 占位，只更新源文内容与字符数），产物 `index-DOs7q3LV.js` / `index-DFVL_T-v.css`；scp 上传后按原子替换上线，验证后清理 `dist.old` 与上传包 |
| 2026-12-17 | 大文件预览卡死修复（前后端同批发布）：`/api/file/{id}/text` 改为按行分页（`start`/`lines`），只解码当前页；新增 `/api/file/{id}/text/full` 仅供小文件 Markdown 预览；`/search` 命中上限 5000 并返回 `truncated`；所有阻塞型路由改为同步 `def` 走线程池。前端源文只渲染当前页并支持翻页/搜索定位，首屏只等第一页，`/stats` 后台加载，切编码只取首页。产物 `index-BHfZOGdk.js` / `index-BqZMuo8O.css`。线上 14MB 文本实测首页响应 49KB / 6ms（原为整篇 16MB / 120ms+）。验证通过后已删除 `dist.old`、后端备份与 `/tmp` 上传包，服务器不保留产物/版本备份 |
| 2026-12-17 | 接口路径迁移到 `/filelancet/api/`，与站内其他项目（`/trading/api/`）一致：Nginx 新增 `location /filelancet/api/` 去前缀反代到后端 `/api/`，删除根路径 `location /api/`；前端接口前缀改由 `import.meta.env.BASE_URL` 推导（`services/api.ts` 导出 `API_BASE_URL`，`ImageViewer` 去掉硬编码 `/api`），Vite 开发代理同步改为 `/filelancet/api`。迁移前核实：根 `/api` 只服务本站前端（nginx 全量配置仅此一处引用 8000，访问日志 223 条 `/api` 命中中 referer 均为 `https://artozi.com/filelancet/`，其余为自检 curl），无其他项目或外部依赖，故不保留别名、不做 301。按「先加新前缀 → 原子替换 `dist` → 删旧前缀」三阶段上线，零中断；产物 `index-Cg6ndulv.js` / `index-BqZMuo8O.css`。公网验证 `/filelancet/api/health` 200、`/api/health` 404、上传/元信息/分页文本/hex/stats/search/raw/stats 全部正常，页面统计计数与页脚备案正常。验证后已清理 `/root` 下 nginx 配置备份、`dist.old` 与 `/tmp` 上传包，服务器不保留配置与产物备份 |
| 2026-12-17 | 修复源文「搜索态下无法翻页」：原命中定位 effect 依赖当前页，手动翻页后会被拉回命中页；改为仅在显式切换命中项（新搜索 / 上一处 / 下一处）时置位自动翻页，手动翻页保留本页高亮但不再跳转；同时清空搜索框即退出搜索态并恢复普通浏览与翻页，不再提示「请输入搜索内容」，在途搜索响应按令牌丢弃。仅前端发布，产物 `index-BRqr2q2N.js` / `index-BqZMuo8O.css`；scp 上传后原子替换并 reload nginx，公网验证搜索定位、前后翻页、命中跳页、清空搜索与清空后翻页均正常，验证后清理 `dist.old` 与 `/tmp` 上传包 |
| 2026-12-17 | 仅前端发布：上传交互去掉「正在处理」提示浮层，改为上传期间「选择文件」按钮置灰禁用并显示「正在处理...」，完成后恢复；源文分页改为按实际渲染高度裁剪（软换行按视觉行计入），每页约 16 个视觉行、400px 面板内不出现滚动条，翻页按可见行推进、上一页回退到历史页起点，搜索定位以命中行为页起点。产物 `index-BUEFIpIt.js` / `index-BqZMuo8O.css`；workbench 上传后原子替换并 reload nginx，公网验证页面 200、新产物引用、`/filelancet/api/health` 与备案徽标正常，验证后清理 `dist.old` 与 `/tmp` 上传包 |
| 2026-12-17 | 仅前端发布：修正搜索态翻页语义。原「上一页」依赖访问历史，搜索命中跳页后会退回上一次手动翻页的位置；改为按当前可见首行取前一段数据块、由 `TextPreview` 从块末向前凑满一页（新增 `align="end"`），「下一页」从可见末行 +1 顺读，页面对齐方式与数据块同批更新以避免加载期间旧内容重排；搜索命中仍以命中行为页起点。产物 `index-CULI7BYB.js` / `index-BqZMuo8O.css`；workbench 上传后原子替换并 reload nginx，公网验证页面 200、新产物引用与 `/filelancet/api/health` 正常，验证后清理 `dist.old` 与 `/tmp` 上传包 |
| 2026-12-17 | 仅前端发布：源文工具栏布局调整。编码选择控件从标签栏右侧下移到搜索栏同一行右侧，搜索栏改为 `flex-1 min-w-0` 自适应缩短；搜索栏与编码栏字号由 `text-sm` 降为 `text-xs`，按钮由 `sm` 改 `xs`、内边距收紧，单行高度约 24–29px；翻页栏从源文框顶部移到底部（`border-t`，按钮 `icon-xs`、`py-0.5`），字号保持 `text-xs`。窄屏防挤压：工具栏不换行，输入框与提示文本可收缩，`sm` 以下隐藏「编码:」与「个匹配」文字；双列（640+640）布局的触发条件由「宽≥高」改为可视宽度 ≥1340px，宽度不足时改单列堆叠，避免横向溢出裁切。产物 `index-Tr4_31bn.js` / `index-CgeTawmt.css`；workbench 上传后原子替换并 reload nginx，本地 960px 宽实测无横向溢出、编码下拉与搜索同排、分页栏贴底，公网验证页面 200、新产物引用与 `/filelancet/api/health` 正常；经用户明确授权后删除 `dist.old`、`dist.old-prev-toolbar` 与 `/tmp` 上传包，服务器不保留产物/版本备份，清理后复验页面、静态资源与接口均正常 |
| 2026-12-17 | 仅前端发布：页首三行化——第一行标题改为「File Lancet」，第二行版本号 `v0.1.0` 不变，新增第三行正文字体项目简介「深入解析文件结构，查阅预览文件内容」；左侧 logo 由 48px 放大到 68px，与三行文字（28+20+20）总高一致并垂直居中。同批删除介绍框（about.md）首行的项目简介段落，只保留「支持的文件格式」与「免责声明」。产物 `index-nzLrwWVE.js` / `index-CgeTawmt.css`；workbench 上传后原子替换并 reload nginx，公网验证页面 200、页首三行与 logo 高度（实测图标 68px = 文字块 68px，上下边对齐）、about.md 首屏内容与 `/filelancet/api/health` 正常，验证后清理 `dist.old`、`/tmp` 上传包与本地构建包 |
| 2026-12-17 | 仅前端发布：介绍框（about.md）排版微调。① 「支持的文件格式」上方留白过大：`MarkdownBody` 新增 `className` 透传，`SiteIntro` 传入 `[&>*:first-child]:mt-0 [&>*:last-child]:mb-0`，去掉首个标题的 `mt-4` 与末段 `mb-2`，使上下留白与左右内边距一致（8+16=24px）。② 框内文字由继承 `foreground`（#f2f2f3）调暗一档为 `text-zinc-300`（约 #d4d4d8），正文与标题同步变暗但保持可读，底部累计计数仍为 `muted-foreground`。产物 `index-B3mBir7l.js` / `index-CH81CyAM.css`；workbench 上传后原子替换并 reload nginx，公网验证页面 200、新产物引用、`/filelancet/about.md` 与 `/filelancet/api/health` 正常，浏览器实测标题上方与左侧留白均为 24px、框内文字为浅灰；本次 `workbench exec` 再次返回 `INSTANCE_LOGIN_FAILURE`，清理与校验改用 `ssh aliyun`，验证后删除 `dist.old`、`/tmp` 上传包与本地构建包 |
| 2026-12-17 | 仅前端发布：取消独立的「基础属性」框，基础属性并入拖拽框。新增 `FileProperties.tsx`（`FileBaseProps` 只渲染属性名/属性值两列、无分组标题，`FileExifProps` 保留 EXIF 按 IFD 折叠分组），删除 `FileMetaInfo.tsx`；`FileDropZone` 新增 `details` 插槽，有属性时内部改为左右两栏（`w-1/3` 拖拽提示 + 选择文件按钮，`w-2/3` 属性表，分隔线为虚线、右侧最高 45vh 可滚动），未上传时保持单栏居中不留空洞；`MainPage` 把 `FileBaseProps` 作为 `details` 传入，EXIF 分组仅在图片文件的拖拽框下方单独成卡。产物 `index-DMTJ07s6.js` / `index-B_t7a6Nm.css`；本地 dev（含 `?layoutMock=1` 假数据）实测未上传单栏铺满、上传后左右实测 304.66px : 609.33px（约 1:2）、无「基础属性」标题；scp 上传后原子替换并 reload nginx，公网验证页面 200、新产物引用、`/filelancet/api/health` 与备案页脚正常，验证后删除服务器 `dist.old`、`/tmp` 上传包与本地构建包 |
| 2026-12-17 | 仅前端发布：介绍框（about.md）文字再降一档。`SiteIntro` 的 `MarkdownBody` className 由 `text-zinc-300` 改为 `text-xs text-zinc-400`，并用 `[&_h2]:text-sm [&_h3]:text-xs [&_li]:text-xs` 覆盖 Markdown 映射里标题/列表的固定字号（选择器为后代选择器，特异性 0,1,1 高于 `.text-base`/`.text-sm`）。产物 `index-ByJtrBUj.js` / `index-DftleTJX.css`；scp 上传后原子替换并 reload nginx，公网验证页面 200、新产物引用、`/filelancet/about.md` 与 `/filelancet/api/health` 正常，浏览器实测 h2 由 16px→14px、h3/li 由 14px→12px、颜色为 `oklch(0.705 0.015 286.067)`（zinc-400），验证后删除服务器 `dist.old`、`/tmp` 上传包与本地构建包 |
| 2026-12-17 | 仅前端发布：Hex 显示框布局对齐源文框。`MainPage` 的标签栏渲染条件由「多标签或列表结构」改为「有标签即渲染」，二进制文件因此也有顶部标签行，`bytes` 标签文案由「字节」改为「Hex」；`HexViewer` 改为单张卡片（表格内容 + 底部工具栏），地址栏与首页/上一页/下一页/末页按钮从顶部移到底部（`border-t`、`text-xs`、`icon-xs`、`py-0.5`），与源文框「顶部 tab 行 + 内容 + 底部翻页栏」结构一致，加载态也套用同一卡片样式。产物 `index-lLD7c8m1.js` / `index-e96uMGCr.css`；scp 上传后原子替换并 reload nginx，公网验证页面 200、新产物引用、`/filelancet/api/health` 正常，验证后删除 `dist.old`、`/tmp` 上传包与本地构建包 |
| 2026-12-17 | 仅前端发布：拖拽框高度改为跟随右侧属性区实际高度。`FileDropZone` 去掉左右两栏容器的 `min-h-[200px]`（该下限会让 6 行属性表（图片文件）下方空出约 35px），高度改由属性内容决定，保留右侧 `max-h-[45vh]` 滚动上限；未上传文件的空白态不变（仍为 `p-6` 单栏居中，实测 116px）。产物 `index-CZIG_DD_.js` / `index-DJBg-Hkz.css`；scp 上传后原子替换并 reload nginx，公网实测空白态 116px、TXT（8 行属性）209px、图片（6 行属性）169px 且右侧无滚动，页面 200、新产物引用与 `/filelancet/api/health` 正常，验证后删除 `dist.old`、`/tmp` 上传包与本地构建包 |
| 2026-12-17 | 仅前端发布：预览区 Tab 规则调整。`buildTabs` 改为对所有文件无条件追加 `bytes`（Hex）标签并固定排在最后，不再只对二进制文件提供；类型无法识别、没有其他可用标签时唯一标签即 Hex，默认停留 Hex 作为兜底。产物 `index-HNZrdhNG.js` / `index-DJBg-Hkz.css`；scp 上传后原子替换并 reload nginx，公网验证页面 200、新产物引用与 `/filelancet/api/health` 正常，验证后删除 `dist.old`、`/tmp` 上传包与本地构建包 |
| 2026-12-17 | 仅前端发布：修复「源文」切到「Hex」时拖拽框闪动。原因不是属性区被清空或重挂载（实测属性区 DOM 与尺寸全程不变、拖拽框 640×209 恒定），而是 `HexViewer` 数据未到时先渲染一张 `p-8` 的「加载中」矮卡片：该帧预览列高度由约 460px 跌到约 56px，整页高度 1089px → 900px（正好等于视口高）→ 1035px，滚动条随之出现又消失，居中的左右两栏因此横向抖动 5px 一帧，同排拖拽框看起来闪了一下。修法：`HexViewer` 去掉提前返回的加载卡片，首帧即渲染满 16 行占位表格（占位单元用不换行空格撑出行高，地址列加载中留空），加载提示并入底部工具栏，卡片高度与数据态/翻页态完全一致（grid 高度 862px 恒定）；另在 `index.css` 为 `html` 加 `scrollbar-gutter: stable`，兜住其他标签页（预览/结构加载态）同类的滚动条抖动。产物 `index-T6j61K28.js` / `index-C6wmnvoc.css`；scp 上传后原子替换并 reload nginx，公网逐帧实测拖拽框 rect 全程恒定（仅页面高度 1089→1035 的单次变化）、Hex 表格 16 行、翻页前后卡片等高，页面 200、新产物引用与 `/filelancet/api/health` 正常；`/tmp` 上传包与本地构建包已清理，经验证并获用户明确授权后删除 `dist.old`，服务器不保留产物/版本备份 |
| 2026-12-17 | 仅前端发布：Markdown 文件「预览」标签置首并默认选中，同时修复 MD 预览代码块换行失效。`MainPage` 的 `buildTabs` 对 `preview === "markdown"` 的文件先追加 `markdown`（标签文案「预览」），列表结构再追加 `source`，默认标签仍取 `tabs[0]`，因此 MD 打开即停在整体预览；`MarkdownPreview` 原以 `!className` 判断行内代码，导致无语言围栏代码块被当成行内代码渲染（`bg-muted px-1`、`white-space: normal`）而丢失换行，改为「有 `language-` 类或内容含换行」判定为代码块，并在 `<pre>` 与内部 `<code>` 显式加 `whitespace-pre`。产物 `index-DyvKj_Km.js` / `index-Dz82zCAL.css`；本地 dev 起后端 + 前端实测上传测试 MD：首标签为「预览」且带 `border-primary` 选中态，无语言代码块 `line one/line two/line three` 三行独占；workbench 上传后原子替换并 reload nginx，公网验证页面 200、新产物引用、`/filelancet/api/health` 正常，线上浏览器实测同样两项通过，验证后删除服务器 `dist.old`、`/tmp` 上传包与本地 `.tmp` 构建包 |
| 2026-12-17 | 仅前端发布：MD 预览代码块空格对齐修复（字体核对 + 中文等宽）。核查结论：围栏代码块与行内代码原本就落在等宽栈（Windows 实测 Consolas，ASCII 单元格 6.598px、i/M/空格同宽、无字距调整与合字），纯 ASCII 用空格对齐是精确的；真正错位来自中文——汉字 1em=12px ≈ 1.82 个单元格，中英混排表格每列逐行偏移（实测 `\|` 坐标 45/117.56/190.14/262.72 对 45/115.17/185.36/255.55，分别偏 2.39/4.78/7.17px）。修法：`index.css` 新增 `@theme --font-code`（优先 `Sarasa Mono SC` / `Sarasa Term SC` / `Noto Sans Mono CJK SC` / `Microsoft YaHei Mono` / `MS Gothic` / `NSimSun`，再回退 ui-monospace 与 Consolas），`MarkdownPreview` 的 `<pre>`、块内 `<code>` 与行内代码改用 `font-code`；其中块内 `<code>` 必须显式加类，因为 Tailwind 预置样式会给 `code` 单独指定默认等宽字体、不继承 `pre`（首轮只改 `pre` 时实测仍偏 2.39/4.78/7.17px）；行内代码同时加 `whitespace-pre-wrap`，保留多个空格。本机命中 MS Gothic（半角 6px、全角 12px），四行 `\|` 实测均为 45/111/177/243，偏差 0px。产物 `index-CAXvNCDP.js` / `index-B6hLen6E.css`；workbench 上传后原子替换并 reload nginx，公网验证页面 200、新产物引用、`/filelancet/api/health` 正常，线上浏览器复测偏差 0px，验证后删除服务器 `dist.old`、`/tmp` 上传包与本地 `.tmp` 构建包 |
| 2026-12-17 | 仅前端发布：按用户要求回退上一批等宽字体改动。删除 `index.css` 中新增的 `@theme --font-code`，`MarkdownPreview` 的 `<pre>`、块内 `<code>`、行内代码恢复为 `font-mono`（行内代码同时去掉 `whitespace-pre-wrap`）；保留此前两项修复：Markdown「预览」标签置首并默认选中（`buildTabs`）、代码块按「`language-` 类或内容含换行」判定且 `<pre>`/`<code>` 保留 `whitespace-pre`。回退后源码与上一版产物完全等价，构建 hash 回到 `index-DyvKj_Km.js` / `index-Dz82zCAL.css`；workbench 上传后原子替换并 reload nginx，公网验证页面 200、引用上述产物、`/filelancet/api/health` 正常，验证后删除服务器 `dist.old`、`/tmp` 上传包与本地 `.tmp` 构建包 |
| 2026-12-17 | 仅前端发布：页首三行文字各放大两个字号——标题「File Lancet」由 `text-lg/leading-7`（18/28）改为 `text-2xl/leading-8`（24/32），版本号 `v0.1.0` 与简介「深入解析文件结构，查阅预览文件内容」由 `text-xs/leading-5`（12/20）改为 `text-base/leading-6`（16/24）；左侧 `quick_reference` logo 由 68px 同步放大到 80px，与三行文字总高 32+24+24=80 一致并垂直居中。`py-2` 内边距与 `items-center` 居中方式不变，页首高度由约 92px 增至约 104px，上下留白比例与放大前一致。产物 `index-BvQwvdqR.js` / `index-BR5ooWTH.css`；本地 vite preview 与线上均实测图标 80×80 与文字块 80px 等高（top 均为 8px、中心均为 48px），三行字号 24/16/16；scp 上传后原子替换并 reload nginx，公网验证页面 200、新产物引用、`/filelancet/about.md` 与 `/filelancet/api/health` 正常、页脚备案号正常，验证后删除服务器 `dist.old`、`/tmp` 上传包与本地 `.tmp` 构建包 |
| 2026-12-18 | 仅前端发布：主页面由双栏（640+640 网格 + 下方 about 框）改为单列纵向布局，从上到下固定为「页首（logo + 版本号 + 简介）→ 拖拽框（含基础属性、图片 EXIF）→ 内容框（Tab 预览区）→ 支持列表框 → 免责声明框 → 版权与备案页脚」。要点：① 单列宽度取 `max-w-[960px]`，页首与内容区共用同一宽度，`MainPage` 删除 `isWide` 与 `MULTI_COLUMN_MIN_WIDTH` 及 resize 监听，不再有 `grid-cols-[640px_640px]`；② `SiteIntro` 拆分导出 `SupportFormats` 与 `Disclaimer` 两个独立框，`about.md` 只请求一次并按 `##` 二级标题取段，累计分析计数移入免责声明框（`text-xs`，数字 `text-base font-bold` 不变）；③ 预览框改为固定 520px 高（`PREVIEW_BOX_HEIGHT`），`TextPreview`/`HexViewer`/`MarkdownPreview`/`ImageViewer`/`StructureView` 全部改为 `h-full` + 内部弹性滚动，未上传占位与数据态等高，切换标签、加载态与翻页均不改变下方支持列表/免责声明/页脚位置；④ 页脚在原有 ICP 与公安备案链接、徽标前补充 `© {当年} File Lancet` 版权文案。`html` 的 `scrollbar-gutter: stable` 保持不变。产物 `index-C737aqj2.js` / `index-jGB3L2Hf.css`；本地 dev（后端 8000 + vite 5173）用 Playwright 实测：1440px 空态与 txt/md/jpg/bin 四种文件下四框同宽同左（928@251）、预览框恒 520、逐个标签 8 帧采样下方 top 恒为 856、翻页不变、900px 窄屏无横向滚动条（890/900）；workbench 上传后原子替换并 reload nginx，公网验证页面 200、引用新产物、`/filelancet/about.md` 与 `/filelancet/api/health` 200、公安徽标 `naturalWidth>0`、页脚版权与两个备案号齐全，公网上传 txt 复测标签切换与下方位置同样不动，验证后删除服务器 `dist.old` 与 `/tmp` 上传包、本地 `.tmp` 产物，服务器不保留产物/版本备份 |
| 2026-12-18 | 仅前端发布：单列宽度由 960px 收窄为 800px（内容区 768px），页首与所有框同宽同左；页首改为三列——左 `quick_reference` logo（80px 定宽）、中间三行标题整体左对齐、右侧累计计数器右对齐，容器用 `items-end` 让计数器底边与第三行（项目简介）底边对齐，即与简介同一基线；计数器由免责声明框移入页首（文案改为「累计分析 N 个文件」，数字仍 `text-base font-bold`），`MainPage` 直接请求 `/api/stats` 并订阅 `FILE_ANALYZED_EVENT` 刷新，`Disclaimer` 只渲染 about.md 原文、不再调用统计接口。产物 `index-BYqEUp5m.js` / `index-zDCMeSyC.css`；本地 dev 实测 1440px：四框 768@331、页首行高 96、logo 80×80 与内容左边界对齐、计数器右边界 1099 = 内容右边界、计数器与简介底边均为 88、免责声明框无计数器；txt/md/jpg/bin 四类文件逐标签 8 帧采样下方 top 恒定、预览框恒 520、900 与 1024 视口均无横向滚动条。workbench 上传后原子替换并 reload nginx，公网复测同上 12 项全部通过（页面 200、引用新产物、`/filelancet/api/health` 200），验证后删除服务器 `dist.old` 与 `/tmp` 上传包、本地 `.tmp` 产物，服务器不保留产物/版本备份 |
| 2026-12-18 | 仅前端发布：① 未上传文件时不再渲染内容框整块，只有拖拽框 + 支持列表 + 免责声明三块；`MainPage` 删除 `loading` 状态（占位「正在加载...」随内容框一起移除），预览框改为 `fileInfo && analysis` 成立后一次性插入，上传过渡 45 帧采样为 `3→4` 且不回退、页首 top 恒为 0；② 支持列表与免责声明框内边距由 24px（卡片 `p-2` + Markdown `p-4`）缩为 16px（`SECTION_CLASS` 加 `p-2`），缩小约 1/3；③ 拖拽框左右两栏 `w-1/3`/`w-2/3` 改为 `w-1/4`/`w-3/4`（实测 191:573）；④ Hex 地址列 `px-2` 改为 `pl-2 pr-6`，地址与字节值间距 16px → 33px（翻倍），表格仍 766px 不产生内横向滚动。产物 `index-MTub3NDa.js` / `index-Dhk-ORLs.css`；本地 dev 29/29 通过（1440px 四块 768 宽同左、预览框 520、txt/md/jpg/bin 逐标签 8 帧采样 top 恒定、900 视口 890/900 无横向滚动条），公网复测 22/22 通过（空态三块、介绍框内边距 8px、1:3 比例、逐标签无位移与无横向滚动条、Hex 间距 33px）；验证后删除服务器 `dist.old` 与 `/tmp` 上传包、本地 `.tmp` 产物，服务器不保留产物/版本备份 |
| 2026-12-18 | 仅前端发布：Hex 表间距与可读性修正。① 上一版把总间距全加在地址列右侧（`pr-6` + 字节列 `pl-2`），分割线偏向字节值一侧；本次改为地址列 `pr-4`、字节值列 `pl-4`，分割线两侧各 16px（总间距仍 33px），实测左右留白 17/17 像素级相等；② 字节值列由 `px-2` 改为 `pl-4 pr-1.5`、ASCII 列由 `px-2` 改为 `px-1.5`、地址列左侧由 `pl-2` 改为 `pl-1.5`，在总间距不变的前提下回收出「` - `」所需宽度：8/16 字节之间的单空格改为空格+连字符+空格；表格仍为 766px 整宽（列宽和 766 = 容器 766），ASCII 列 16 位完整显示、无内部横向滚动、页面无横向滚动条；③ 校验切换标签不影响版面：源文/Hex 切换 8 帧采样下方各块 top 恒为 113/317/849/1076。产物 `index-Dd-_tv6f.js` / `index-D1IM0y_v.css`；本地 dev 9/9、公网 10/10 全部通过（含页面 200、引用新产物、分割线对称、` - ` 分隔、ASCII 完整、无横向滚动）；验证后删除服务器 `dist.old` 与 `/tmp` 上传包（`/tmp/filelancetweb` 为 www-data 的运行时目录，保留）、本地 `.tmp` 产物，服务器不保留产物/版本备份 |
| 2026-12-18 | 仅前端发布：内容框高度按 Hex 单页行数推导 + 全部分页标签支持滚轮翻页。① 去掉硬编码的 `PREVIEW_BOX_HEIGHT=520`，改为在 `MainPage` 渲染一个不可见的「行高标尺」（`HEX_ROWS_PER_PAGE` 行 `font-mono text-sm` `<tr><td class="py-0.5">` + 与卡片底部同款工具栏），用 `useLayoutEffect` 实测表格高 384px、工具栏高 29px，内容区高度 = 384 + 29 + 2（卡片上下边框）= 415px，并在 `resize` 与 `document.fonts.ready` 后重新标定；Hex 卡片因此恰好容纳 16 行，实测表格底部与工具栏间距 0px、内部 `scrollHeight = clientHeight = 384`，无多余空白也无滚动条；② 其他分页标签沿用同一内容区高度（源文卡片 381px = 415 − 搜索栏 26 − 间距 8），`TextPreview` 增加 `ResizeObserver`，高度变化后按实际行高重算可见行数，实测每页 14 行、余量 14px < 行高 24px 且 `overflow: hidden` 不出现纵向滚动条；③ 新增 `lib/wheel-paging.ts`（原生 `passive: false` 监听 + ref 保存手势状态），源文与 Hex 支持滚轮翻页：向下翻下一页、向上翻上一页，同一手势（间隔 < 260ms）最多翻一页，首/末页不越界且不拦截页面滚动；手势状态放在 ref 中，避免翻页后重新绑定监听把同一次滚动当成新手势而连翻；④ 实测一次连发 3 个 wheel 事件只翻 1 页（Hex `0x0 → 0x100`、源文「第 1–14 行 → 第 15–28 行」），翻页前后内容框外各块 top 完全一致（`113/277/742/969`、`113/317/782/1009`），切换标签预览框高度恒定 453px，页面无横向滚动条。产物 `index-BJC89e6l.js` / `index-C9isqOcz.css`；本地 dev 19/19、公网 11/11 全部通过（含页面 200、引用新产物）；验证后删除服务器 `dist.old` 与 `/tmp` 上传包、本地 `.tmp` 产物，服务器不保留产物/版本备份 |
| 2026-12-18 | 修复合法 JSON 等纯文本被误报「扩展名与内容不符」（前后端同批构建，实际仅后端判定逻辑变更）：① 内容检测兜底新增结构化嗅探，能判定为 JSON / XML 时分别给出 `application/json` / `application/xml`（完整文件按解析结果，超过 8192 字节的超大文件按 `{`/`[`/`<` 结构特征），其余仍为 `text/plain`；② 「类型不符」判定由「MIME 主类型不同」改为语义配对，只在文本族与二进制族之间比较，`application/json`、`+json`/`+xml`、`image/svg+xml` 等文本型类型与 `text/plain` 兼容；PNG 改名 `.txt`、图片内容写成 `.yaml` 仍告警，PNG 改名 `.jpg` 这类同族格式差异仍保留；③ 新增纯文本扩展名固定映射（`csv`/`tsv`/`ts`/`yaml`/`yml`/`toml`/`jsonl`/`ndjson`/`jsonc`/`geojson`），修掉 `mimetypes` 在 Windows 上把 `.csv` 推成 `application/vnd.ms-excel`、`.ts` 推成 `video/vnd.dlna.mpeg-tts`，以及 `.yaml`/`.toml`/`.jsonl` 退化为 `application/octet-stream` 后提前返回、不参与比较的盲区；④ `registry` 的 `TEXT_FORMAT.detected_mimes` 增加 `application/json` / `application/xml`，避免内容检测升级后「JSON 改名成 .dat」退回字节视图；⑤ 新增 `backend/tests/test_file_type_detection.py`（11 项，`python -m unittest discover -s tests -v`）。前端产物无变化（`index-BJC89e6l.js` / `index-C9isqOcz.css`），后端按文档流程覆盖解包 + `pip install` + `restart`，前端按原子替换上线并 reload nginx。公网用真实 `package.json` 复核：MIME 与内容检测均为 `application/json`、`mismatch=false`，告警已消失；`csv`/`ts`/`svg`/`md` 与 70KB 大 JSON 均不告警，`yaml` 内放 PNG、PNG 改名 `.txt` 仍告警。验证后删除 `dist.old` 与 `/tmp` 上传包、本地 `.tmp` 产物，服务器不保留产物/版本备份 |
| 2026-12-18 | 前后端同批发布：JSON 文件新增「结构」Tab（插在「源文」之后、Hex 之前）。① 后端新增 `app/structure/adapters/json_tree.py`：mmap 只读映射 + 字节级扫描，按 JSON Pointer 逐层定位，子项游标「先产出名称/值起点、前进时才跳过该值」，一页默认 100 项（上限 500），只返回一层直接子项，不构造 Python 对象、不整篇 `json.loads`；单个子项跳过超过 80ms 探测预算即不再计算长度（显示「—」），保证「容器尾部是几十 MB 大值」时首屏也只付有上限成本；长字符串预览 200 字符、`value=1` 时按需返回完整值（上限 20 万字符）。② `registry` 新增 `JSON_FORMAT`（`kind=list` 保留源文分页 + `paged_builder` 提供结构，排在 `TEXT_FORMAT` 之前），`FormatSpec` 增加 `paged_builder`，`structure_available` 改由 `builder` 或 `paged_builder` 决定；`analysis_service.build_structure` 支持 pointer/offset/limit/want_value，`/api/file/{id}/structure` 增加 `path`/`offset`/`limit`/`value` 查询参数，`StructureResult` 增加 `path`/`has_more`/`next_offset`/`value`/`value_truncated`（非 JSON 格式忽略参数、响应字段取默认值）。③ 前端新增 `JsonStructureTree.tsx`：名称/索引、类型、大小、值四列，展开节点才请求下一层、页满显示「加载更多…」、长字符串点开才取完整值；缩进最多 8 层 ×12px，值列 `truncate`、展开值 `whitespace-pre-wrap break-all`，深层嵌套与超长值都不出横向滚动条；`StructureView` 在 `format=json` 时改用该组件。④ 新增 `backend/tests/test_json_structure.py`（9 项，`python -m unittest discover -s tests` 共 20 项通过）。本地 dev（后端 8000 + Vite 5173）实测：标签顺序 源文→结构→Hex 且默认源文；首层 13 项覆盖 object/array/string/number/boolean/null；展开 author、加载更多 100→200 项、600 字符完整值、30 层嵌套均正常；切换标签/展开/加载更多后下方区块 top 恒 799，结构框 750/750、页面 1430/1440、900px 视口 890/900 无横向滚动；15MB JSON 结构首屏 273–442ms（仅 2 个顶层键），大数组首批 100 项、加载更多 205–269ms；TXT 仍为 源文/Hex、JPEG 结构树 11 段正常（Playwright 26/27，唯一未过为既有 Base UI `nativeButton` 告警与 dev 下 `/assets/police-badge.png` 404）。发布：后端备份 → 覆盖解包 → `pip install` → `systemctl restart` → health ok；前端按原子替换上线并 reload nginx，产物 `index-DaouWbIv.js` / `index-BF7TgW8M.css`。公网最少确认：页面 200 且引用新产物、JS/CSS 200、`/filelancet/api/health` ok、`/structure` 对无效 id 返回 404、`about.md` 200，浏览器实测新 hash 加载、无 console 错误与 4xx、备案徽标 `naturalWidth=62`、页面无横向溢出（1430/1440）；验证后删除服务器 `dist.old`、`/root/filelancet-backend-backup-20261218` 与 `/tmp` 上传包、本地 `.tmp` 产物，服务器不保留产物/版本备份 |
| 2026-12-18 | 仅前端发布：① 有「结构」Tab 的文件把结构放到内容框最左并作为默认标签（`buildTabs` 先追加 `structure` 再追加 markdown/source/image，最后 Hex）；JSON 标签变为 结构→源文→Hex、JPEG 变为 结构→预览→Hex，默认都停在结构；无结构能力的文件保持原样（MD 仍 预览→源文→Hex 且默认预览，TXT 仍 源文→Hex）。② 结构视图改为保留挂载：结构面板在内容区内始终以绝对定位渲染（`inset-0`），切到其他标签时只加 `invisible pointer-events-none`，不卸载组件，因此展开层级、已加载的「加载更多」分页与内部滚动位置都保留；绝对定位使隐藏态与激活态高度一致（均为内容区高度），避免切换标签时高度变化触发 scrollTop 截断。`StructureView` 增加 `key={fileInfo.id}`，换文件时重建、不残留上一份文件的展开状态。本地 dev（后端 8000 + Vite 5173）实测：JSON 标签顺序 结构/源文/Hex、默认结构；展开 author + 加载更多到 200 项 + 滚动到 260px 后切到源文再切回，author 子项、200 项分页与 scrollTop=260 全部保留，两次采样 213 行一致；切换标签下方区块 top 恒 799、结构框高 415 不变、结构框 750/750 与 900px 视口 890/900 均无横向滚动；TXT/MD/JPEG 标签与默认项分别符合预期（JPEG 结构树 44 行、MD 仍默认预览）；Playwright 19/20（唯一未过为 dev 下 `/assets/police-badge.png` 404 的既有控制台提示，已确认无其他 404）。产物 `index-BphCygp4.js` / `index-BHQTc2Qv.css`；workbench 上传后原子替换并 reload nginx，公网验证页面 200 且引用新产物、JS/CSS 200、`/filelancet/api/health` 与 `about.md` 200；验证后删除服务器 `dist.old` 与 `/tmp` 上传包、本地 `.tmp` 产物，服务器不保留产物/版本备份 |
| 2026-12-19 | 前后端同批发布：修复 XML / HTML 结构首行恒为 `(text)` / 文本 / 3B 且无值——根因是文件开头的 UTF-8 BOM。① 复现：`EF BB BF` 后接声明的 XML 在文档级被 `_iter_children` 当成 `<` 之前的文本段（`bytes.strip()` 不去 BOM），产出 offset=0、长度 3 的 `text` 节点，解码为 U+FEFF（零宽）故「值」列为空；HTML 走同一扫描器同样复现；无 BOM、只有前导空白的文件不出现该行，元素内文本不受影响。② 修法：`markup_tree` 新增 `bom` 节点类型与 `_bom_descriptor`，`_document_children` 在文档级先判断 `EF BB BF`，单独产出 `BOM` 节点（offset 0、长度 3、描述「UTF-8 字节序标记（EF BB BF）」、不可展开、值为空），再从偏移 3 继续枚举；文档级纯空白文本节点仍不单独成行。前端 `LazyStructureTree` 的 `TYPE_LABELS` 增加 `bom: "BOM"`。③ 新增 `BomTest` 7 项（XML 带 BOM、BOM 后紧跟根元素、BOM 节点不可展开/值为空、带 BOM 时元素文本正常、无 BOM 仅前导空白不出文本行、HTML 带 BOM、HTML 前导空白），`python -m unittest discover -s tests` 共 51 项通过。④ 本地 dev（后端 8000 + Vite 5173）API 复核：bom-xml 首层为 BOM(3B)/xml/元素，bom-html 为 BOM(3B)/doctype/html；`/structure?path=/0` 返回 400「该节点没有子项」、`value=1` 返回空串；浏览器实测结构 Tab 三行 BOM / BOM / 3B，无 `(text)` 行。产物 `index-HtUYCVFW.js` / `index-BG9slAx9.css`。发布：后端备份 → 覆盖解包 → `pip install` → `systemctl restart` → health ok；前端原子替换并 reload nginx。公网最少确认页面 200 且引用新产物、JS/CSS 200、`/filelancet/api/health` ok、`/structure` 无效 id 返回 404。⑤ 本次未改 CSS 适配器：带 BOM 的样式表首个规则标签仍含不可见 U+FEFF（已在同日随后一条记录中修复）。服务器 `dist.old`、后端备份与 `/tmp` 上传包本次保留，待确认后清理 |
| 2026-12-19 | 前后端同批发布：XML / HTML / CSS 新增「结构」Tab（与 JSON 同一套惰性契约）。① 后端新增 `app/structure/adapters/lazy_common.py`（分页/预览/取值上限、`/0/2/1` 序号路径、统一节点构造）、`markup_tree.py`（XML/HTML：mmap 字节级标签扫描，元素 → 属性/文本/注释/子元素逐层展开；HTML 忽略大小写、空元素、script/style 原始文本、p/li 等可选闭合标签隐式闭合、EOF 未闭合、多余闭合标签跳过）、`css_tree.py`（样式表 → 规则块/at-rule → 声明，括号/字符串/注释内的 `;`/`{` 不参与切分，支持 CSS Nesting）；`registry` 新增 `XML_FORMAT` / `HTML_FORMAT` / `CSS_FORMAT`（排在 `TEXT_FORMAT` 之前，`kind=list` + `paged_builder`），`/structure` 的 `path/offset/limit/value` 对四种格式统一生效。② 关键性能设计：定位目标节点时不为命中层预先计算区间，只有需要跳过时才扫描；单个子元素扫描超过 80ms 预算即放弃长度但同时保留内容起点，因此「唯一根元素就是整篇 240 万字节」的 HTML 也能逐层点开（实测根 83ms、第二层 83ms、第三层 5ms）。③ 前端把 `JsonStructureTree` 抽成通用 `LazyStructureTree`（同时识别 `json_*` 与 `tree_*` extra，类型列按中文展示），`StructureView` 对 json/xml/html/css 统一走它；结构 Tab 仍置最左并默认选中，保留挂载逻辑不变。④ 新增 `backend/tests/test_markup_css_structure.py`（24 项：属性/文本/注释、分页、自闭合、未闭合 p 与 br、script 原始文本、大小写闭合、DOCTYPE、CDATA、CSS 嵌套与 @media、注释/字符串干扰、2 万节点大文件首屏），`python -m unittest discover -s tests` 共 44 项通过。⑤ 本地 dev（后端 8000 + Vite 5173，Playwright 复用固定 profile）22 项中 21 项通过：HTML/XML/CSS 均「结构/源文/Hex 且默认结构」，逐层展开 6→45、9→39、21→39 行，切走再回来行数与展开保留，内容框下方 top 恒 799、页面 1430/1440 无横向滚动；2.4MB HTML 首屏 308ms、body 分页 306 行 + 3 处「加载更多」；唯一未过为既有 Base UI `nativeButton` 告警与 dev 下 `/assets/police-badge.png` 404。⑥ 发布时发现线上启动失败：`config.TEMP_DIR` 默认值改为项目内 `.tmp/tmp` 后，`www-data` 对 `/srv/filelancet/app` 无写权限，`lifespan` 里 `TEMP_DIR.mkdir` 抛 `PermissionError` 导致服务反复重启；已在 `/etc/filelancet/backend.env` 增加 `FLL_TEMP_DIR=/tmp/filelancetweb`（与 `/etc/tmpfiles.d/filelancet.conf` 一致）并重建目录，恢复后 health ok。产物 `index-Bjw8aCNh.js` / `index-BG9slAx9.css`。公网最少确认：页面 200 且引用新产物、JS/CSS 200、`/filelancet/api/health` ok、`/structure` 无效 id 返回 404、`about.md` 200；验证后删除服务器 `dist.old`、`/root/filelancet-backend-backup-20261219` 与 `/tmp` 上传包、本地 `.tmp` 产物，服务器不保留产物/版本备份 |
| 2026-12-19 | 仅后端发布：CSS 结构适配器按同一规则处理文件开头的 UTF-8 BOM。① `css_tree` 新增 `bom` 节点类型与 `_bom_descriptor`，并新增 `_document_children`：顶层先判断 `EF BB BF`，单独产出 `BOM` 节点（偏移 0、长度 3、描述「UTF-8 字节序标记（EF BB BF）」、不可展开、值为空），再从偏移 3 枚举规则/声明；`_locate` 与 `build_result` 的根层枚举统一走它，带 BOM 样式表的首个选择器标签不再含 U+FEFF，后续节点偏移整体右移 3 字节。② 新增 4 项测试（CSS 带 BOM 首层为 BOM/规则且标签干净、BOM 后接 `@charset` 与 `@media`、BOM 节点无子项且值为空、无 BOM 首项仍从偏移 0 开始），`python -m unittest discover -s tests` 共 55 项通过。③ 本地 dev API 复核：`EF BB BF` + `@charset "utf-8";` + `.card, .panel:hover { color: #333 }` 首层为 BOM(3B) / @规则(16B) / 规则(38B)，规则标签为 `.card, .panel:hover` 且不含 U+FEFF，展开规则得 `color / #333`；同一内容去掉 BOM 后首项仍为 `@charset "utf-8"`、偏移从 0 开始；`/structure?path=/0` 返回 400、`value=1` 返回空串；浏览器实测结构 Tab 三行 BOM / BOM / 3B。④ 前端源码本轮无改动，重新构建产物仍为 `index-HtUYCVFW.js` / `index-BG9slAx9.css`（与线上一致），故只发布后端：备份（`/root/filelancet-backend-backup-20261219c`）→ 覆盖解包 → `pip install` → `systemctl restart` → health ok。公网最少确认：页面 200 且引用上述产物、`/filelancet/api/health` ok、`/structure` 无效 id 返回 404。⑤ 按要求暂不清理服务器旧备份（`dist.old`、`/root/filelancet-backend-backup-20261219b`/`c`）与 `/tmp` 上传包，待用户授权后处理 |
| 2026-12-19 | 前后端同批发布：JPEG / TIFF 结构改为与 JSON/XML/CSS 同一套惰性契约，并修掉越界崩溃与错配空树。① 后端重写 `adapters/jpeg.py`：`build_result(path, pointer, offset, limit, want_value)` 逐标记惰性出段，`/0/2/1` 定位、一页默认 100（上限 500）、`has_more`/`next_offset`/`value`/`value_truncated` 齐备；段层级为 段 →（SOS：Header + Data）/（DQT：每张量化表，8-bit 65B、16-bit 129B）/（APP1 EXIF → TIFF Header/IFD0/ExifIFD…）；熵数据扫描沿用「下一个非 RST/填充标记」但无标记时返回文件末尾（修正截断文件少算 1 字节），并受 80ms 单子项预算约束；段头不足、段长非法、段长越界一律产出 truncated 节点而非抛 `IndexError`，缺少 SOI 抛 `JpegStructureError(LazyStructureError)`。② `adapters/tiff.py` 改为描述符 + 惰性枚举，上下文带硬边界 `[base, limit)`：IFD/值偏移指向段外时不再读到相邻 JPEG 段（原实现只校验文件长度），越界条目标 truncated 并在描述里标「越界」，Value 子节点缺失；同时支持独立 TIFF 文件。③ `lazy_common` 增加 `node_from`（描述符 → 统一节点）、`resolve_value`（text / hexdump 取值）、`page_descriptors`（通用分页）与 `HEX_PREVIEW_BYTES`/`HEX_VALUE_MAX_BYTES`；`json_tree` 删除重复的分页/预览常量改从此处导入，`JsonStructureError` 改为继承 `LazyStructureError`。④ `registry` 新增 `TIFF_FORMAT`（`.tif/.tiff`，`image/tiff`）、`FormatSpec.signatures` 文件头签名，`JPEG_FORMAT` 扩展名补 `.jpe/.jfif`、改 `paged_builder`，删除已无用的 `builder` 字段；`match()` 在原有文本/二进制兜底之后增加「图片族内容检测优先于扩展名」：PNG 改名 `.jpg` 走 `image` 字节兜底，TIFF 内容命名 `.jpg` 按 TIFF 解析。⑤ `analysis_service` 只走 `paged_builder` 并在 `analyze` 时校验签名（`.jpg` 内是无法识别的乱码则 `structure_available=false`，不亮结构标签页），分页夹取集中在此；`/structure` 路由删除字面量 100/500，`LazyStructureError`/`ValueError` → 400 可读原因，其余异常统一 400「无法解析该文件的结构」，不再回显 Python 异常原文。⑥ 前端：`StructureView` 全部格式统一走 `LazyStructureTree`（删除 `StructureTree.tsx`），类型列补 `segment/table/header/ifd/entry/data` 中文名，新增「偏移」列（`0x` + 8 位十六进制），并渲染字节节点的 hexdump `preview`；表头与行固定列宽，切标签/展开/加载不改变框外布局。⑦ 测试：新增 `backend/tests/test_jpeg_structure.py`（32 项：段区间首尾相接并覆盖全文件、分页与 `MAX_PAGE_SIZE` 夹取、渐进式多 SOS、RST 与字节填充、EXIF 嵌套与越界指针、截断/段长非法/非 JPEG/空文件/路径不存在/容器取值、COM 与字节节点取值、PNG 改名与内容优先、20MB 大文件首屏上界），`python -m unittest discover -s tests` 共 99 项通过；`scripts/verify-round.ps1 -WithE2E` 单进程完成单测 + 构建 + 冒烟通过。⑧ 本地 dev API 回归 30 项（上传 photo.jpg / 渐进式 / 截断 / png-as.jpg / photo.tif / json / xml / css，逐项校验分析结果、首屏一层、分页续页、EXIF 展开、`value=1` 取值与 400 文案）全部通过。⑨ 发布：后端备份 `/root/filelancet-backend-backup-20261219-struct` → 覆盖解包 → `pip install` → `systemctl restart filelancet-backend` → health ok；前端 `dist` 原子替换并 reload nginx，产物 `index-BsfAo_Fp.js` / `index-BL_YSNSb.css`。公网以同一套 30 项回归复核全部通过（`/filelancet/api/health` 200、页面 200 且引用新产物、`/structure` 无效 id 404、PNG 改名 `.jpg` 返回 400「图片不支持结构解析」）；线上浏览器实测结构 Tab 为「名称/索引、类型、偏移、大小、值」五列，首行 `SOI`、类型列中文「段」、偏移 `0x00000000`。⑩ 经用户授权清理回滚物（逐个核对归属后删除）：`/var/www/filelancet/dist.old`（484K，`index.html` 含 File Lancet、含 `about.md`/`assets`）、`/root/filelancet-backend-backup-20261219b`~`e` 与 `-struct`（各约 512–540K，内含 `app/structure/adapters/{jpeg,tiff,json_tree,lazy_common,…}.py`、`pyproject.toml`、`requirements.txt`）、`/tmp/filelancet-dist-20261219.tar.gz`、`/tmp/filelancet-dist-20261219-bom.tar.gz`、`/tmp/backend-filelancet-20261219.tar.gz`、`/tmp/backend-filelancet-20261219b.tar.gz`（解包清单为 `about.md`/`assets` 或 `app/`+`requirements.txt`）。保留：`/tmp/filelancetweb`（`www-data` 运行时目录，`FLL_TEMP_DIR` 指向它）、`/root/trading_list_phase1_backup.tar.gz`（他项目）、`/root/artozi_enable_https.sh`、`/root/.swas` 等非本项目文件。清理后复验：nginx 与 filelancet-backend 均 active、公网页面 200 且引用 `index-BsfAo_Fp.js`/`index-BL_YSNSb.css`、`/filelancet/api/health` 200、`about.md` 200，磁盘使用 18%；本地 `.tmp/tmp` 样例与脚本已按清理约定永久删除 |
| 2026-12-19 | 仅前端发布：主页面新增「问题反馈」框（Bug Report），位于「支持的文件格式」之前，顺序变为 问题反馈 → 支持的文件格式 → 免责声明 → 页脚版权与备案。① `SiteIntro` 新增 `BugReport`：复用 `MarkdownBody` + `SECTION_CLASS`，与相邻两框同一卡片、内边距与 `text-xs text-zinc-400` 次级文字体系、h2 同为 `text-sm`；正文为「如果发现任何问题，请发送邮件至 artozi@outlook.com 提交错误，尽量详细地描述发现的问题，如果可能的话附上对应的文件」，邮箱为 `mailto:artozi@outlook.com` 链接。② `MainPage` 以 `fileInfo` 控制显隐：无文件时加 `invisible` + `aria-hidden="true"`，保留占位高度，上传后显示时不推动下方各框（与 `scrollbar-gutter: stable`、Hex/结构面板「首帧即满高」「invisible 保留高度」的既有布局稳定性做法一致）。③ `MarkdownPreview` 的链接渲染对 `mailto:` 不再加 `target="_blank"`（否则会新开空白标签页）。产物 `index-DLCXY2U2.js` / `index-BL_YSNSb.css`（CSS hash 未变，无新增类）。④ 本地 dev（后端 8000 + Vite 5173）Playwright 设 800×900 实测：无文件时问题反馈框 `visibility:hidden` 且仍占位（top 241、高 86.5），有文件时三框均为 `758@16` 同左同宽、与上方拖拽框同为 `758@16`、相邻间距均为 12px、显隐前后「支持的文件格式→免责声明」相对位移不变，顺序与 mailto（`target=null`）正确，13/13 通过。⑤ 发布：本地 `npm run build` → `.tmp\pkg` 打包 → `workbench upload` → `workbench exec` 原子替换（`dist.new` 解包、`dist.old` 暂存、`mv` 到位、`systemctl reload nginx`）一次成功；后续 `workbench exec` 查询再次返回 `INSTANCE_LOGIN_FAILURE`，改用 `ssh aliyun` 完成核对与清理。⑥ 公网验证：页面 200 且引用 `index-DLCXY2U2.js`、新 JS/CSS 200、旧 `index-BsfAo_Fp.js` 404、`/filelancet/api/health` ok；线上浏览器 800px 复测问题反馈框已挂载且默认隐藏、顺序正确、与相邻框同左同宽、mailto 正常，5/5 通过。⑦ 清理回滚物（逐个核对归属后删除）：`/var/www/filelancet/dist.old`（480K，`index.html` 含 File Lancet、引用 `index-BsfAo_Fp.js`）、`/tmp/filelancet-dist-20261219.tar.gz`、`/tmp/backend-20261219.tar.gz`、`/tmp/backend-20261219-bom.tar.gz`、`/tmp/backend-20261219-cssbom.tar.gz`（解包清单为 `about.md`/`assets` 或 `app/`+`pyproject.toml`+`requirements.txt`）；保留 `/tmp/filelancetweb`（`www-data` 运行时目录）及 `/tmp`、`/root` 下非本项目文件。清理后复验页面 200 且引用新产物、health ok、nginx 与 filelancet-backend 均 active；本地临时脚本、样例与截图用 `scripts\clean-tmp.ps1` 在沙箱外永久删除，服务器不保留产物/版本备份 |
| 2026-12-19 | 仅前端发布：按用户要求把「问题反馈」框改为无文件时完全收起、不占位。① `BugReport` 去掉 `hidden` 入参与 `invisible` 保留高度的做法，改为 `MainPage` 中 `{fileInfo && <BugReport />}` 条件渲染：无文件时 DOM 中不存在，拖拽框与「支持的文件格式」直接相邻（间距 12px），页面不再留空白占位；② 上传后与预览框同批插入（`setFileInfo`/`setAnalysis` 在同一批更新，内容框高度已在挂载时标定），过渡只发生一次下移、无来回跳动。产物 `index-Ou-5jIJD.js` / `index-BL_YSNSb.css`（CSS 无新增类，hash 未变）。③ 本地 dev（后端 8000 + Vite 5173）Playwright 800×900 实测：收起态无「问题反馈」h2、拖拽框 116px 高 + 12px 间距后支持格式框 top=241；上传后三框均为 `758@16` 同左同宽、相邻间距均 12px、顺序为 问题反馈 → 支持的文件格式 → 免责声明、mailto `target=null`；上传过渡逐帧采样页脚 top 为 `851→1226.5→1266.5`（一次性下移，无回退），13/13 通过。④ 发布：构建 → 打包 → `workbench upload` → `workbench exec` 原子替换并 reload nginx；公网页面 200 且引用新产物、旧 `index-DLCXY2U2.js` 404、`/filelancet/api/health` ok；线上 800px 实测无文件时框不存在、拖拽框与支持格式框间距 12px，4/4 通过。⑤ 清理回滚物（核对归属后删除）：`/var/www/filelancet/dist.old`（480K，`index.html` 含 File Lancet、引用 `index-DLCXY2U2.js`）、`/tmp/filelancet-dist-20261219.tar.gz`（`about.md`/`assets`）；保留 `/tmp/filelancetweb`（`www-data` 运行时目录）及非本项目文件。清理后复验页面 200、新 JS 200、health ok、nginx 与 filelancet-backend 均 active；本地 `.tmp` 用 `scripts\clean-tmp.ps1` 在沙箱外清理，服务器不保留产物/版本备份 |
| 2026-12-19 | 前后端同批发布：PNG / GIF 新增「结构」Tab（与 JPEG/TIFF 同一套惰性契约）。① 新增 `app/structure/adapters/png.py`：签名 → 块表逐块产出（Signature / IHDR / PLTE / IDAT / tEXt / zTXt / iTXt / tIME / gAMA / cHRM / iCCP / IEND …）；IHDR 展开 7 个字段，PLTE 展开颜色项，连续 IDAT 聚合成一个节点（块数与总字节数，展开后逐个列出再下钻 Data/CRC），文本块描述给出预览、`value=1` 按块内格式解压取全文，CRC 只做可选校验（>256KB 或探测预算耗尽即跳过，失败仅写「CRC 错误」不拒绝解析）。② 新增 `app/structure/adapters/gif.py`：GIF87a/89a 头 → 逻辑屏幕描述符 → 全局调色板 → 扩展（GCE 延迟/处置/透明色、NETSCAPE2.0 循环次数、注释文本、Plain Text）→ 逐块 Image（局部调色板 + Image Data）→ Trailer；Image Data 聚合子块（LZW 最小码长、子块数、总字节数，展开后逐个列出）。③ `registry` 新增 `PNG_FORMAT` / `GIF_FORMAT`（`detected_mimes` + `signatures`，内容优先于扩展名：GIF 内容命名 `.png` 按 GIF 解析，PNG 内容命名 `.jpg` 按 PNG 解析），`IMAGE_EXTS` 补 `gif`；`lazy_common` 抽出 `ProbeDeadline`/`paced` 供新适配器复用。④ 前端 `LazyStructureTree` 的 `TYPE_LABELS` 补 `signature/chunk/field/color/crc/screen/palette/image/image-data/subblock/extension/application/trailer` 中文名，无新组件；`about.md` 的「图片」补 PNG、GIF。⑤ 测试：新增 `backend/tests/test_png_gif_structure.py` 36 项（良构 PNG/GIF、多帧 GIF、文本块、截断、块长越界、CRC 错误仅标记、非 PNG/GIF 内容命名对应扩展名、分页与 value、20MB PNG 与 5MB GIF 首屏上界），并同步更新两项旧断言（PNG 扩展名现在命中 `png` 格式、PNG 改名 `.jpg` 按 PNG 解析）；`python -m unittest discover -s tests` 135 项通过，`scripts/verify-round.ps1 -WithE2E` 单进程完成单测 + 构建 + 冒烟通过。⑥ 本地 API 冒烟：上传 PNG/GIF 后 `format`/`structure_available`/`preview` 正常，PNG 首层 `Signature/IHDR/tEXt/IDAT/IEND`、IHDR 7 字段、tEXt 取值 `FileLancet`，GIF 首层 7 块。⑦ 发布：后端备份 → 覆盖解包 → `pip install` → `systemctl restart filelancet-backend` → health ok；前端原子替换并 reload nginx，产物 `index-Bodu6U_v.js`（416910 B）/ `index-BL_YSNSb.css`（about.md 515 B）。公网最少确认：页面 200 且引用新产物、JS/CSS 200、`/filelancet/api/health` ok、`about.md`「图片」含 PNG/GIF、`/structure` 无效 id 404；线上用真实 PNG/GIF 走「上传 → 分析 → 首层结构 → 展开 IHDR → value 取值」全链路通过。⑧ 清理回滚物（逐个核对归属后删除）：`/var/www/filelancet/dist.old`（`index.html` 引用 `index-Ou-5jIJD.js`）、`/root/filelancet-backend-backup-20261219-pnggif`（内含前一版 `app/structure/adapters/*.py`）、`/tmp/filelancet-dist-20261219.tar.gz`、`/tmp/backend-20261219.tar.gz`、`/tmp/prod_png_gif_check.py`；保留 `/tmp/filelancetweb`（`www-data` 运行时目录）与 `/tmp`、`/root` 下非本项目文件（`app.js`、`trading_list_phase1_backup.tar.gz`、`.swas` 等）。本次 `workbench exec` 中途返回 `INSTANCE_LOGIN_FAILURE`，改用 `ssh aliyun` 完成核对、清理与复验（nginx 与 filelancet-backend 均 active）；本地 `.tmp` 用 `scripts\clean-tmp.ps1` 在沙箱外清理，服务器不保留产物/版本备份 |
| 2026-12-19 | 前后端同批发布：统一 hexdump 行格式 + 结构字节节点 1K 截断。① `bytes_view` 成为唯一实现：`format_hexdump(data, offset)` 输出「地址列 8 位小写十六进制 + 每行 16 字节（前 8/后 8 用 ` - ` 分隔）+ `\|` 起、左右各一空格的 ASCII 列、行末不加闭合 `\|`」，行宽固定 80 列；地址按 16 字节对齐，非对齐起点（结构树字节节点）在首行留等宽空位，同一偏移在 Hex 与结构两处列位置完全一致；`format_range` 地址取绝对偏移，超限以 ` …` 收尾；`read_hex` 新增 `dump` 字段（`HexData` 模型与前端类型同步）。② Hex Tab `HexViewer` 改为直接渲染后端 `dump`（去掉前端拼装与地址/ASCII 分列），行结构为 `div.whitespace-pre`；`MainPage` 行高标尺同步改成同样的行结构，预览框高度推导不变。③ 结构树 `LazyStructureTree` 的字节预览改 `whitespace-pre`（保持列对齐），字节节点的取值块也用 `whitespace-pre` 并提示「仅显示前 1K」；字节节点（Data / CRC / 子块 / Tag/Value / 字段）统一走 `lazy_common.hex_descriptor`：预览与取值都夹在 1K（1024 字节）内，超出不返回不渲染，描述保留真实总长度并补「仅显示前 1K」，预览末行以 ` …` 收尾；GIF 子块节点描述改为与节点区间一致（含 1 字节长度前缀）。④ 测试：新增 `backend/tests/test_bytes_view.py`（行骨架、地址对齐、非对齐起点列位置、1K 边界、`read_hex.dump`、PNG Data 节点 1024/1025/4096 边界），JPEG 补 `test_large_data_preview_capped_at_1k`；`python -m unittest discover -s tests` 全部通过，`scripts\verify-round.ps1 -WithE2E` 单进程完成单测 + 构建 + 冒烟通过。⑤ 本地逐格式确认（dev 5173 + 后端 8000，Playwright）：jpeg/png/gif/tiff 结构页字节节点预览与 Hex Tab 逐字节、逐列一致且无横向滚动；xml/html/css/json 结构正常渲染、无字节预览、无横向滚动；1K 边界用 exact1k / over1k / huge 三组 fixture 验证（正好 1024 不提示、1025 与 561978 B 均只显示 1024 字节并提示、GIF 子块 256 B 不触发）。⑥ 发布：后端备份 → 覆盖解包 → `pip install` → `systemctl restart filelancet-backend` → health ok；前端原子替换并 reload nginx，产物 `index-5pwqdxJ3.js`（416277 B）/ `index-DyBznzJz.css`（28746 B）。公网最少确认：页面 200、JS/CSS 200、health ok、`/structure` 无效 id 404；线上用 PNG 与 JPEG 对比 `/hex` 的 `dump` 与结构预览（24 + 73 字节逐列一致，无失败）。⑦ 清理回滚物（核对归属后删除）：`/var/www/filelancet/dist.old`（`index.html` 引用 `index-Bodu6U_v.js`）、`/root/filelancet-backend-backup-20261219-hex`、`/tmp/filelancet-dist-20261219-hex.tar.gz`、`/tmp/backend-20261219-hex.tar.gz`、`/tmp/prod_hex_check.py`；保留 `/tmp/filelancetweb` 与非本项目文件；清理后复验 nginx 与 filelancet-backend 均 active、页面 200、JS 200、health ok；本地 `.tmp` 用 `scripts\clean-tmp.ps1` 在沙箱外清理 |
| 2026-12-20 | 仅前端发布：属性区统一收进拖拽框右栏并按类别单列。① 删除拖拽框下方独立的 EXIF 卡片，`FileProperties.tsx` 由 `FileBaseProps` + `FileExifProps` 合并为单一 `FileProps`：基础属性 → 图片属性（IFD Image）→ EXIF（IFD Exif）→ GPS 属性 / Interop 属性等其他 IFD，按此顺序单列排布，类别间用 `divide-y` 一条 1px 横线分隔、末类别不留尾线；类别标题沿用原 IFD 分组标题样式（`text-xs font-medium` + `muted-foreground`，悬停转 `foreground`），EXIF 各 IFD 仍可点击折叠/展开，无数据的类别不渲染。② IFD 名到类别的映射为 Image→「图片属性」、Exif→「EXIF」、其余→「XX 属性」；基础属性内仍承载行数/字符数与 MD5/SHA256 复制按钮。③ 右栏保留 `max-h-[45vh]` 与 `overflow-y: auto` 内部滚动，拖拽框高度继续随内容自适应（实测 JPEG 409 / PNG 174 / TXT 214px，右栏 405/170/210px）。④ `MainPage` 把 EXIF 与 meta/analysis 同批 `setState`，属性区一次成型，不再出现拖拽框二次长高。产物 `index-CRN-JGAc.js`（416392 B）/ `index-cLIOydEJ.css`（29145 B）。⑤ 本地 dev 与公网各 31/31 通过（800×900，带 EXIF 的 JPEG / 带 ICC 与文本块的 PNG / 普通 TXT）：类别顺序、分隔线条数、45vh 上限与内滚、拖拽框自适应、无横向溢出（页面 790/800、右栏 566/566）、上传过渡单向且左边界与 scrollWidth 恒定、切标签时属性区与下方区域不位移（页脚 top 1524 恒等）、EXIF 折叠往返行数 25→19→25。⑥ 发布：`npm run build` → `.tmp\pkg` 打包 → scp 上传 → 服务器 `dist.new` 解包 + `dist.old` 暂存 + `mv` 原子替换 + `systemctl reload nginx`；公网确认页面 200 且引用新产物、新 JS/CSS 200、旧 `index-5pwqdxJ3.js` 404、`/filelancet/api/health` ok、`about.md` 200。⑦ 清理回滚物（核对归属后删除）：`/var/www/filelancet/dist.old`（480K，`index.html` 引用 `index-5pwqdxJ3.js`）、`/tmp/filelancet-dist-20261220.tar.gz`；保留 `/tmp/filelancetweb`（`www-data` 运行时目录）与 `/tmp`、`/root` 下非本项目文件（`trading_*`、`app.js`、`.swas` 等）；清理后 nginx 与 filelancet-backend 均 active、页面 200、health ok、磁盘 18%；本地 `.tmp` 用 `scripts\clean-tmp.ps1` 在沙箱外清理，服务器不保留产物/版本备份 |
| 2026-12-20 | 仅前端发布：属性区折叠与视觉调整。① 「基础属性」也改为可折叠类别，与图片属性/EXIF/其他 IFD 一致（`Category` 去掉静态标题分支，全部走同一条标题按钮），默认展开、点击收起；折叠状态按类别 key 记录，切换文件时随 `FileProps` 的 `key={fileInfo.id}` 重置。② 全部类别标题颜色由 `muted-foreground` 改为正文色 `foreground`（实测 `rgb(242,242,243)`，与属性值同色系），去掉原来的 hover 变色。③ 删除类别之间的横线（去掉根容器的 `divide-y divide-border`），改由标题与上下 `py-2` 间距区分（实测相邻类别标题与上一类别末行间距 18px）。④ 折叠不再改变外框高度：`FileProps` 用 `useLayoutEffect` 记录「全展开」时的高度，作为根容器 `min-height: min(<记录高度>px, calc(45vh - 1.5rem))`（扣掉右栏 `py-3` 的 24px，与 `max-h-[45vh]` 对齐），折叠只隐藏行、拖拽框与下方区域纹丝不动；拖拽框高度仍按内容自适应（JPEG 409 / PNG 174 / TXT 214px），右栏仍为 405px 上限 + 内部滚动。产物 `index-K0AG9hur.js`（416440 B）/ `index-Y7G4-Cj3.css`（28711 B）。⑤ 本地 dev 与公网各 30/30 通过（800×900，带 EXIF 的 JPEG / 带 ICC 与文本块的 PNG / 普通 TXT）：类别顺序不变、四类均有折叠按钮、标题 `rgb(242,242,243)`、类别容器边框全为 0、相邻类别间距 18px、标签/值配色不变（muted / foreground）、右栏 405px 内滚可用；逐类别折叠再展开时行数如 6→0→6、7→0→7、4→0→4，拖拽框高度、右栏高度、支持格式框 top、页脚 top、`document.scrollHeight` 与页面 `scrollWidth` 全程恒定。⑥ 发布：`npm run build` → `.tmp\pkg` 打包 → scp 上传 → 服务器 `dist.new` 解包 + `dist.old` 暂存 + `mv` 原子替换 + `systemctl reload nginx`；公网确认页面 200 且引用新产物、新 JS/CSS 200、旧 `index-CRN-JGAc.js` 404、`/filelancet/api/health` ok、`about.md` 200。⑦ 清理回滚物（核对归属后删除）：`/var/www/filelancet/dist.old`（480K，`index.html` 引用 `index-CRN-JGAc.js`）、`/tmp/filelancet-dist-20261220b.tar.gz`；保留 `/tmp/filelancetweb`（`www-data` 运行时目录）与 `/tmp`、`/root` 下非本项目文件；清理后 nginx 与 filelancet-backend 均 active、页面 200、health ok、磁盘 18%；本地 `.tmp` 用 `scripts\clean-tmp.ps1` 在沙箱外清理，服务器不保留产物/版本备份 |
| 2026-12-20 | 仅前端发布：属性区高度改为随内容收缩。① 去掉上一版「折叠时用全展开高度兜住外框」的 `min-height: min(<记录高度>, calc(45vh - 1.5rem))` 方案（`FileProperties` 删除 `useLayoutEffect`/`ref`/`expandedHeight`），某类别收起后拖拽框高度相应变矮。② 下限取「未上传文件时」的空白态高度：`FileDropZone` 在 `details` 为空时用 `useLayoutEffect` + `document.fonts.ready` 量出虚线框自身高度（实测 116px）存为 `emptyHeight`，有文件后作为虚线框 `minHeight`，空白态本身不新增任何样式、观感不变。③ 上限维持现状：右栏仍 `max-h-[45vh]`（800×900 下 405px）+ `overflow-y: auto`，内容超出时出现内部滚动条、降到上限内即消失。④ 产物 `index-CpDBDa5d.js`（416412 B）/ `index-Y7G4-Cj3.css`（28711 B，CSS 未变）。⑤ 本地 dev 与公网各 26/26 通过（800×900，带 EXIF 的 JPEG / 带 ICC 与文本块的 PNG / 普通 TXT）：空白态 116px 作基准；JPEG 展开 409px，逐类别折叠 409→409→380→238→156（前两步内容仍超 405 上限故高度不变，之后连续变矮），末态 156px ≥ 116px（4 个折叠标题自身高约 156px）；PNG 174→116、TXT 214→116，均恰好停在下限；折叠全程逐帧采样（53/13/14 帧）最小高度均不低于下限、无瞬态越界；逐类别展开只增不减并回到初始高度；页面 `scrollWidth` 790/800、右栏 566/566 全程无横向滚动；超上限时 `panel=405px` 且 `scrollHeight>clientHeight` 出滚动条、末态滚回上限内后滚动条消失；切换标签时框高与页脚 top 恒定。⑥ 发布：`npm run build` → `.tmp\pkg` 打包 → scp 上传 → 服务器 `dist.new` 解包 + `dist.old` 暂存 + `mv` 原子替换 + `systemctl reload nginx`；公网确认页面 200 且引用新产物、新 JS/CSS 200、旧 `index-K0AG9hur.js` 404、`/filelancet/api/health` ok。⑦ 清理回滚物（核对归属后删除）：`/var/www/filelancet/dist.old`（480K，`index.html` 引用 `index-K0AG9hur.js`）、`/tmp/filelancet-dist-20261220c.tar.gz`；保留 `/tmp/filelancetweb`（`www-data` 运行时目录）与 `/tmp`、`/root` 下非本项目文件；清理后 nginx 与 filelancet-backend 均 active、页面 200、health ok、磁盘 18%；本地 `.tmp` 用 `scripts\clean-tmp.ps1` 在沙箱外清理，服务器不保留产物/版本备份 |
| 2026-12-21 | 前后端同批发布：TIFF 独立结构解析补全（与 PNG/GIF/JPEG 同一套惰性契约）。① `adapters/tiff.py` 支持独立 `.tif/.tiff`：字节序 II/MM 自动切换，多页 IFD 链按 IFD0 / IFD1 … 逐页列出（子 IFD 先展开），Exif/GPS/Interop 指针继续下钻；条目展开为 Tag（标签名 · 类型 × 数量）与 Value 字节节点，值预览最多 8 项 / 200 字符、`value=1` 取完整值；条带 StripOffsets/StripByteCounts 与瓦片 TileOffsets/TileByteCounts 按配套字节数切成 `strip` / `tile` 字节节点（hexdump 1K 上限），偏移数组过长时随条目子项分页。② 复用 `lazy_common` 的 `page_descriptors` / `paced` / `node_from` / `hex_descriptor` 与 80ms 单子项预算；IFD 摘要给出尺寸、压缩方式与条带/瓦片数；条带/瓦片偏移按索引惰性读取，长数组不展开成列表。③ 容错：IFD 偏移越界、IFD 头截断、值指针越界、非法 Tag 类型、循环/重复 IFD 指针均产出 truncated 节点（或抛 `TiffStructureError`），不再出现原生越界异常；BigTIFF（魔数 43）明确报「暂不支持」。④ `registry` 无需改动即满足 `.tif/.tiff` + `image/tiff` 与内容优先（TIFF 内容命名 `.jpg` 仍按 TIFF 解析）；`about.md` 的「图片」补 TIFF；前端 `LazyStructureTree` 的 `TYPE_LABELS` 补 `tiff` / `strip` / `tile`。⑤ 新增 `backend/tests/test_tiff_structure.py` 28 项（单页/多页、大小端、Exif 子 IFD、条带/瓦片、长偏移数组分页、截断/越界/非法类型/循环指针、非 TIFF 命名 `.tif`、根与条目分页、20MB 首屏上界），并更新 JPEG 越界 EXIF 断言为截断节点；`python -m unittest discover -s tests` 177 项通过，`scripts\verify-round.ps1 -WithE2E` 单进程完成单测 + 构建 + 冒烟通过。⑥ 发布：后端经三次覆盖（最终包 `backend-20261221c.tar.gz`，补齐长数组惰性读取与完整值元素上限），每次覆盖前均备份，`pip install` 后 `systemctl restart filelancet-backend`，health ok；前端 workbench 上传后 `dist.new` 解包 + `dist.old` 暂存 + `mv` 原子替换 + `systemctl reload nginx`，产物 `index-D_qO_6LN.js`（416453 B）/ `index-Y7G4-Cj3.css`（28711 B）。⑦ 公网最少确认：页面 200 且引用新产物、新 JS/CSS 200、`about.md` 200 且含 TIFF、`/filelancet/api/health` ok、`/structure` 无效 id 404；线上真实上传双页 TIFF，`format=tiff`、`structure_available=true`、首层 `TIFF Header / IFD0 / IFD1`，IFD1 摘要「3 个条目 · 320 × 240 · 未压缩」。⑧ 清理（核对归属后删除）：`/var/www/filelancet/dist.old`（480K）、`/root/filelancet-backend-backup-20261221-tiff` / `-tiff2` / `-tiff3`、`/tmp/filelancet-dist-20261221.tar.gz`、`/tmp/backend-20261221.tar.gz` / `b.tar.gz` / `c.tar.gz`；保留 `/tmp/filelancetweb`（`www-data` 运行时目录）与 `/tmp`、`/root` 下非项目文件。清理后 nginx 与 filelancet-backend 均 active、health ok、磁盘 18%；本地 `scripts\clean-tmp.ps1` 在沙箱外清理（回收站差值 0） |
| 2026-12-21 | 前后端同批发布：属性区大段字节属性（XMP / ICC / MakerNote）深入解析。① 新增 `app/services/meta_detail.py`：`build_detail` 按 XMPPacket(700) / InterColorProfile(34675) / MakerNote(37500) 分发，返回 `{kind,title,summary,note,nodes}`；XMP 复用 `markup_tree`（新增公共入口 `scan_children`）展开命名空间声明、根节点、属性、`rdf:Bag/Seq/Alt` 数组项与文本；ICC 按 128 字节头 + Tag 表 + Tag 数据解析大小/版本/设备类别/色彩空间/PCS/创建时间/平台/渲染意图/创建者/白点（含色度 xy）/Profile ID，tag 按 text/desc/mluc/XYZ/curv/para/sf32/mft/mAB 给文本或数值摘要，另给 `wtpt` 与 Gamma（sRGB 样本 rTRC 参数曲线 2.40）；MakerNote 先按厂商标识判断布局（Nikon Type 3 内嵌 TIFF 头、Olympus、Panasonic、FUJIFILM、Sony、Apple、Samsung），已知布局按 IFD 展开（标签名 + 类型化值，越界偏移只标偏移），无标识时仅 Make 为 Canon 时按裸 IFD 解析，否则只给厂商猜测 + 原始字节。② 体积与降级：节点数 ≤160、深度 ≤8、单值 ≤1K 字符，原始字节节点同样 1K 截断；`image_service._safe_detail` 单点兜底，解析异常只让该属性退回原始字节，`/exif` 与其他属性不受影响；JPEG 的 ICC 在 APP2 段、没有对应 EXIF 标签时从 `img.info["icc_profile"]` 补一条 Image 属性；普通字节属性的 hex 预览也统一 1K 截断。③ 前端 `FileProperties.tsx`：有 detail 的行在值前加「解析」开关，展开内容压在下一行（`colSpan=2`）的节点树（默认展开前 3 层）；首次展开时按当前高度锁住属性区（`openDetails` 归零或切换类别时解除），只在属性区内部滚动；标签/值统一 `break-all`。④ 测试：新增 `backend/tests/test_meta_detail.py` 19 项（XMP 树/裁剪/节点预算/畸形输入，ICC 头部与 tag 表/越界/截断/预算，MakerNote Nikon 大小端/Apple/Canon 裸 IFD/未知降级/截断/1K，`extract_exif` 与 `/exif` 接口、解析抛错降级），`python -m unittest discover -s tests` 196 项通过（`scripts\verify-round.ps1` 单进程完成单测 + 构建）。⑤ 本地 dev（后端 8000 + Vite 5173）Playwright 9/9：上传含 XMP+ICC+Nikon MakerNote 的 JPEG 后三项均可展开（XMP 命名空间 `adobe:ns:meta/`、ICC Gamma 与 rXYZ、MakerNote `NIKON D850`），展开前后拖拽框 405px 与预览标签栏 top 534 恒定、收起后回到原状，页面 1430/1440、属性区两处滚动容器 573/573 与 541/541 均无横向滚动；截图 `.screenshots/props-detail.png`。⑥ 发布：前端 `npm run build`（`index-BapF-1s_.js` 418753 B / `index-a7n7fTk7.css` 29583 B）→ `.tmp\pkg` 打包 → `workbench upload` → `dist.new` 解包 + `dist.old` 暂存 + `mv` 原子替换 + `reload nginx`；后端 `backend-20261221.tar.gz`（排除 `data/`、`__pycache__`、`*.pyc`、`.tmp/`，上传前校验无命中）→ 备份 `/root/filelancet-backend-backup-20261221-1448` → 覆盖解包 → `pip install` → `systemctl restart filelancet-backend` → health ok。⑦ 公网最少确认：页面 200 且引用 `index-BapF-1s_.js`；公网以同一 JPEG 走上传 + `/filelancet/api/file/{id}/exif`，700/34675/37500 分别返回 `detail.kind=xmp/icc/makernote`（XMP `x:xmpmeta` 树、ICC「mntr（显示器）/RGB/XYZ/感知/Gamma 2.40」、MakerNote「Nikon · 内嵌 TIFF 头 · 大端 · 0x0001 Version=NIKON D850 · 0x0002 ISO=200」）。⑧ 清理：删除服务器 `/var/www/filelancet/dist.old`、`/tmp/filelancet-dist-20261221.tar.gz`、`/tmp/backend-20261221.tar.gz`、后端备份 `/root/filelancet-backend-backup-20261221-1448`（`/tmp` 下 `trading_*.tar.gz` 为他项目文件，保留）；清理后 nginx 与 filelancet-backend 均 active、health ok、磁盘 18%；本地 `.tmp` 用 `scripts\clean-tmp.ps1` 在沙箱外清理，服务器不保留产物/版本备份 |
| 2026-12-21（第三轮） | 前后端同批发布：属性区解析展开细节调整。① 值列只显示字节数：`image_service` 对可展开属性统一用 `_format_size`（1024 进制一位小数，如 `1018 B`）作为 `value`，不再输出截断内容；ICC（APP2 补录）条目同步。② 展开面板去掉重复属性名的标题行，`ExifDetail` 精简为 `{kind, note, nodes}`（后端 schema、前端类型、测试同步）。③ 展开内容末尾不再附「原始字节」节点，MakerNote 未识别时只保留「厂商猜测 + 说明」，原始字节仅在解析失败时回到值列（仍 1K 截断）。④ XMP 跳过首尾 `<?xpacket ...?>` 处理指令节点（注释/DOCTYPE/CDATA 保留）。⑤ ICC 改为平铺两列：头部字段与 tag 行同级，前端 `IccTable` 用 `grid-cols-[max-content_minmax(0,1fr)]` 渲染，名称列右对齐、值列左对齐、跨行对齐；9 个 s15Fixed16（`chad`）压成单行 3×3 文本，`mluc` 语言标记并入值文本，不再有嵌套子节点。⑥ 前端 `PropRow` 值列改为 `flex`：字节数在左、「解析 + 箭头」在行末右对齐（实测右侧留白 0px）。⑦ 测试：`test_meta_detail` 19 项同步更新（xpacket 不出现、无原始字节节点、ICC 平铺无子节点、值列为字节数），`python -m unittest discover -s tests` 196 项通过（`scripts\verify-round.ps1` 单进程完成单测 + 构建）。⑧ 本地 dev（8000 + 5173）Playwright 13/13：值列 `1018 B`、行末「解析」右留白 0px、展开面板不含 `XMLPacket`/处理指令/原始字节、XMP 命名空间可见、ICC 两列对齐（labelRights 693 全等、valueLefts 705 全等、25 行、含 rXYZ）、MakerNote 含 `NIKON D850` 且无原始字节、展开前后拖拽框 405px 与预览 top 534 恒定、页面 1430/1440 与属性区 573/573、541/541 无横向滚动；截图 `.screenshots/props-detail.png`。⑨ 发布：前端 `npm run build`（`index-BajPYi_S.js` 419146 B / `index-ueM9Puod.css` 29732 B）→ `dist.new` 解包 + `dist.old` 暂存 + `mv` 原子替换 + `reload nginx`；后端 `backend-20261221b.tar.gz`（同样排除 `data/`、`__pycache__`、`*.pyc`、`.tmp/`，上传前校验无命中）→ 备份 → 覆盖解包 → `pip install` → `systemctl restart filelancet-backend` → health ok。⑩ 公网最少确认：页面 200 且引用 `index-BajPYi_S.js`；公网以同一 JPEG 走上传 + `/filelancet/api/file/{id}/exif`，700/34675/37500 的 `value` 均为字节数、`detail` 为 `{kind,note,nodes}`（XMP 首节点 `x:xmpmeta`、ICC 平铺 25 行、MakerNote `0x0001 Version=NIKON D850`），且均无 `title`/`summary`/原始字节节点。⑪ 清理：删除服务器 `dist.old`、上传包与后端备份（`/tmp` 下 `trading_*.tar.gz` 为他项目文件，保留）；清理后 nginx 与 filelancet-backend active、health ok；本地 `.tmp` 用 `scripts\clean-tmp.ps1` 在沙箱外清理，服务器不保留产物/版本备份 |
