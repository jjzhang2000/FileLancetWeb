# FileLancetWeb 生产部署记录（artozi.com）

> 更新时间：2026-12-26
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

    location ~ ^/filelancet/about\.(zh|en)\.md$ {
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

`/etc/filelancet/backend.env` 当前包含三个键（值保持线上现状，不要随意改）：

```dotenv
FLL_MAX_UPLOAD_BYTES=104857600
FLL_DATA_DIR=/var/lib/filelancet
FLL_TEMP_DIR=/tmp/filelancetweb
```

- `FLL_MAX_UPLOAD_BYTES`：单文件上限，默认 100MB。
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
dist/index.html                      600 B   # sha256 e0bf71a5212f5c9f…
dist/assets/index-CsFm9xjn.js    453160 B   # sha256 ad74766b450397a0…
dist/assets/index-B5Q0brEV.css    34696 B   # sha256 ed8ff295a6d94e5b…
dist/assets/material-symbols-outlined-u0_-x7pA.woff2  4248 B
dist/about.zh.md                     615 B   # sha256 f2d74fbadbd7fc58…
dist/about.en.md                     693 B   # sha256 006546c6a1c29445…（缺失时前端回退 about.zh.md）
dist/favicon-quick-reference.svg      577 B   # 当前引用，带版本文件名用于绕过 favicon 缓存
dist/favicon.svg                      577 B   # 过渡保留
dist/icons.svg                       5031 B
```

> 数据节点框 E2E（`frontend/e2e/node-box.mjs`）用 `vite preview` 提供产物，所以 `vite.config.ts` 的 `preview.proxy` 与 `server.proxy` 共用同一份 `/filelancet/api → 127.0.0.1:8000` 反代配置；本地跑该项 E2E 需先启动后端，再执行 `npm run e2e:node-box -- http://localhost:4173/filelancet/`。

> 国际化相关 E2E：中文脚本一律以 `?lang=zh` 打开（持久 profile 里可能残留手选语言），并给浏览器上下文固定 `locale: 'zh-CN'`；英文冒烟 `npm run e2e:i18n` 用 `?lang=en` 走「首页 → 上传 → 切 Tab → 搜索 → 节点框」，并验证切换器与 `<html lang>`。两者都并入 `scripts/verify-round.ps1 -WithE2E`。

> EPUB 书籍预览 E2E（`frontend/e2e/epub-preview.mjs`）同样用 `vite preview` 提供产物：先启动后端，再执行 `npm run e2e:epub-preview -- http://localhost:4173/filelancet/`。脚本会在 `.tmp/fixtures/epub-preview` 下现场生成一本含大图/多图/长段落/连续段落/多级标题/粗斜体/有序无序列表/引用/代码块/表格/图注 + toc.ncx + nav.xhtml 的多章电子书，断言 Tab 顺序与默认选中、整页分页、滚轮一次一页、跨章续页、首页/末页边界、无内部与横向滚动、切 Tab 不位移；排版部分读取计算样式断言标题逐级递减（h1 24 > h2 20.8 > h3 18.4 > h4 16.8 > 正文 14）、强调/列表/引用/代码/表格/图注样式生效且行内语义未被降级，并断言无 h1~h6 的书也能出层级（`<p class="title1">` → h2、整段加粗短段落 → h4、`<p class="tz">` → `p.epub-caption` 且字号小于正文、居中）；并在 1440×1000 / 1024×820 / 760×720 三种视口下逐页体检「不可分割单元」分页（段落/标题/列表项/图片不跨页、行盒不跨列、无空白页、大图等比缩进一页、页数随页宽减小而增加），逐页截图存到 `.screenshots/epub-pages/<视口>/`，排版样张存到 `.screenshots/epub-typography-1/2.png`。该脚本也可直接指向公网地址做发布后复核。

> PDF 书籍预览 E2E（`frontend/e2e/pdf-preview.mjs`）同样先启动后端再执行 `npm run e2e:pdf-preview -- http://localhost:4173/filelancet/`：脚本在 `.tmp/fixtures/pdf-preview` 下现场构造 3 页 PDF（经典 xref 表）并上传，断言 Tab 顺序与默认选中、首屏页码、页面图片按内容框实测尺寸等比展示且不出框、预览与结构卡片同高、下一页/上一页不位移页脚与卡片、滚轮一次一页且同手势不连翻、首页/末页与首末页禁用、结构树根层 8 个节点并逐层展开页面树到 MediaBox、切 Tab 与切回预览均无横向滚动；截图存到 `.screenshots/pdf-preview.png`。该脚本也可直接指向公网地址做发布后复核（上传文件仅数 KB）。

> BMP / PSD 结构 E2E（`frontend/e2e/bmp-psd-structure.mjs`）同样先启动后端再执行 `npm run e2e:bmp-psd -- http://localhost:4173/filelancet/`：脚本在 `.tmp/fixtures/bmp-psd` 下现场构造 8 位带 4 色调色板的 BMP 与含 2 个图像资源 + 1 个图层（3 通道）的 PSD 并上传，断言图片格式默认停在结构 Tab、根层节点齐全（BMP：File Header / DIB Header / Color Table / Pixel Data；PSD：File Header / Color Mode Data / Image Resources / Layer and Mask Information / Image Data）、逐层展开到字段/颜色项/资源 ID（含中文说明）/图层与通道、页面与结构框内均无横向滚动、展开不改变结构框高度、切到预览/Hex 再切回结构页脚与页面高度不位移且展开层级保留；截图存到 `.screenshots/structure-bmp.png` 与 `.screenshots/structure-psd.png`。`scripts\verify-round.ps1 -WithE2E` 会在同一个进程内探测/临时拉起 `127.0.0.1:8000` 后端与 `4173` preview，依次跑冒烟、节点框、EPUB 预览、PDF 预览与本项。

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

不要修改 `/etc/filelancet/backend.env`，除非明确要调整上传上限。

> `requirements.txt` 已加入 `pypdfium2`（PDF 按页渲染，PDFium 绑定，Apache-2.0 / BSD-3-Clause）；上面这条 `pip install` 会装上对应平台的 wheel。若依赖缺失，`/pdf` 与 `/pdf/page` 返回可读 400（「未安装 PDF 渲染组件」），其余功能不受影响。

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
5. 服务器无 Node、无 Docker；前端本地构建。
6. 内存 1.6 GiB，编译/大文件处理注意内存；已有 2 GiB swap。
7. SSH 22 保留，未改动。
8. 每天 03:30 自动全站备份到 `/var/backups/filelancet`，只保留最近 3 份；备份含 TLS 私钥与 `backend.env`，仅 root 可读。
9. PDF 预览由后端 PDFium 按页渲染，单次只渲染当前页、进程内串行执行（PDFium 非线程安全）；渲染组件随 venv 依赖安装，不需要系统级 PDF 工具。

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
| 2026-12-27 | 中英双语（国际化）前后端同批发布：新增 `frontend/src/i18n`（`zh.ts` 唯一键源、`en.ts` 以 `Messages` 类型约束漏译）与 `LocaleSwitcher`（页首右列、与计数同行），语言优先级 `?lang=` > localStorage 手选 > 浏览器探测（`zh` 前缀即中文）> 英文，同步 `<html lang>`/标题，数字统一 `Intl.NumberFormat`；后端新增 `app/i18n.py`（`Catalog`/`Msg`/`MessageError`），结构节点与提示在中文之外同时下发 `label_en`/`description_en`/`note_en`/`value_en`/`format_label_en`，错误 detail 统一 `{code,message,message_en,params}`；13 个适配器与 EXIF/EPUB/PDF 视图共约 1100 条深层说明与术语双语化（中文措辞逐字未变，原 248 条中文断言保留，新增 `tests/test_i18n.py` 守住英文侧）；`about.md` 拆为 `about.zh.md` / `about.en.md`，nginx 改为 `^/filelancet/about\.(zh|en)\.md$` 正则；e2e 五个中文脚本固定 `locale:'zh-CN'` 且 URL 带 `?lang=zh`，新增英文冒烟 `npm run e2e:i18n`。产物 `index-CsFm9xjn.js` / `index-B5Q0brEV.css`；本地 `verify-round.ps1 -WithE2E` 全绿（后端 419 用例 + 6 个 e2e），workbench 上传后原子替换并 reload nginx、备份并覆盖后端后重启 `filelancet-backend`；公网复验页面/静态资源/`api/health`/`about.zh.md`/`about.en.md` 均 200，英文冒烟脚本直连公网 14 项断言全部通过（含中英切换与 `<html lang>`），验证后清理 `dist.old`、后端备份、`/tmp` 上传包与本地构建包 |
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
| 2026-12-24 | 前后端同批发布：新增 ZIP 压缩包结构（「压缩文件」类别）。① 后端新增 `app/structure/adapters/zip_tree.py`：EOCD（66 KB 回退窗口）+ 中央目录为条目来源（一次顺序扫描拿到名称/CRC/压缩方式/压缩与原始大小/本地头偏移，不靠本地头链、不整体解压），根层为 Signature + 中央目录 + 中央目录结束记录，中央目录下逐条条目按 `offset/limit` 分页、条目下再展开本地文件头/数据区（1K hexdump）/文本类条目的按需解压文本（预览 200 字符，`value=1` 取全文）；复用 `lazy_common` 的 `paged_builder`/`make_node`/`hex_descriptor`/80ms 预算/`LazyStructureError`，节点 `extra` 用 `tree_*` 体系。② 防住 Zip64（定位记录 + 0x0001 扩展字段）、条目数超多、越界偏移、CRC 不符、加密条目、损坏中央目录：全部降级为截断节点或可读说明，不抛原生异常；单条目解压输入 ≤8 MB、输出 ≤256 KB，不做整包解压。③ `registry` 新增 `ZIP_FORMAT`（`.zip`，`application/zip` / `application/x-zip-compressed` / `application/x-zip`，共用 `SIGNATURES`），`match()` 增加「ZIP 内容优先于扩展名」，`frontend/public/about.md` 新增「压缩文件 → ZIP」类别，`LazyStructureTree` 的 `TYPE_LABELS` 补 ZIP / 中央目录 / 记录 / 目录 / 本地文件头。④ 新增 `backend/tests/test_zip_structure.py`（23 项：良构多条目、目录条目、150 条目分页与 `has_more`/`next_offset`、文本与 hexdump 取值、空 zip、加密、越界偏移、CRC 不符、损坏中央目录、EOCD 缺失、Zip64、非 ZIP、路径/容器取值报错、20000 条目大包首屏 <3 s、注册表内容优先且其他格式不变）。⑤ 本地 dev Playwright 8/8 通过（结构 Tab 默认选中、根层三行、展开中央目录与条目、页面与结构区均无横向滚动、切 Hex 再切回 Tab 与内容区位置不变、展开层级保留）。发布：前端 `index-Cn_ET8p4.js` 原子替换 + reload nginx，后端覆盖解包 + `systemctl restart`（本次未单独留备份，回滚点取随后 EPUB 发布前创建的 `/root/filelancet-backend-backup-20261224-epub`，内容即 ZIP 版后端）；公网用真实 zip 复核 upload/analysis（`format=zip`、`structure_available=true`）/structure 三层与条目标述正常。
| 2026-12-24 | 前后端同批发布：在「压缩文件」之上新增「书籍」类别与 EPUB 结构。① 后端新增 `app/structure/adapters/epub.py`：容器层直接复用 `zip_tree`（EOCD/中央目录/条目分页/条目数据字节节点/按需解压/1K 截断/全部容错一致），语义层按需解析 `META-INF/container.xml` → OPF 的 metadata/manifest/spine/guide + toc.ncx 或 nav.xhtml 的章节层级（href 按 OPF 目录解析、去锚点、百分号解码）；根层为 Signature + mimetype + 中央目录 + 书籍结构 + EOCD，mimetype 校验 `application/epub+zip` 并提示「是否首个条目 / 是否存储」。② 体积与容错：条目索引 ≤2 万条且 1.2 s 独立预算、单 XML 解压 ≤512 KB、元数据 ≤120 / 清单 ≤300 / 阅读顺序 ≤500 / 指南 ≤60 / 目录 ≤300 项与 ≤4 层，超出标注截断；container.xml 缺失或非法、OPF 不在包内或非法、导航缺失都降级为可读说明节点，语义层异常被整体兜住，容器层仍可用。③ `registry` 新增 `EPUB_FORMAT`（`.epub`、`application/epub+zip`），`match()` 里 EPUB 判定排在 ZIP 之前（两者共用 ZIP 签名），内容检测优先于扩展名；`about.md` 新增「书籍 → EPUB」，`TYPE_LABELS` 补 EPUB / 容器 / OPF 引用 / 元数据 / 清单 / 阅读顺序 / 指南 / 目录 / 章节 / 资源 / 顺序项 / 指南项。④ 新增 `backend/tests/test_epub_structure.py`（30 项：良构解析、mimetype 校验与取值、五章节 spine、NCX 与 nav.xhtml 两种目录层级、元数据/清单/指南、条目分页与 entry 文本取值、非 ZIP、缺 mimetype、mimetype 值错、加密 mimetype、container/OPF 缺失或非法、导航缺失、路径与容器取值报错、20050 条目大包首屏 <3 s 且索引截断、注册表优先级与纯 zip 改名 `.epub` 归 ZIP）。⑤ `scripts\verify-round.ps1 -WithE2E` 一轮通过（全量单测 + 构建 + 冒烟）。⑥ 本地 dev Playwright 10/10 通过：书籍结构展开出 container.xml/元数据/清单/阅读顺序/指南/目录，元数据书名、5 个 spine 项、目录嵌套「小节 2.1」均可展开；页面与结构区无横向滚动，切 Hex 再切回 Tab 与内容区位置不变、展开层级保留；唯一既有噪音为 Base UI `nativeButton` 告警与 dev 下 `/assets/police-badge.png` 404。⑦ 发布：前端原子替换（`dist/about.md` 565 B 含「书籍」）、后端覆盖解包 + `systemctl restart`（本次未改 `requirements.txt`，跳过 `pip install`），公网复核 `format=epub`、`structure_available=true`、根层五项、mimetype「媒体类型校验通过」、`/structure?path=/3` 六段、`/3/3` 五个 spine、`/3/5` 五个章节均正常；验证后删除服务器 `dist.old`、`/tmp` 上传包与本地 `.tmp` 产物，服务器保留后端备份 `/root/filelancet-backend-backup-20261224-epub` 供回滚。⑧ 回滚点随发布确认后按项目规矩清理（2026-12-25）：逐个核对归属后删除 `/root/filelancet-backend-backup-20261224-epub`（968K，内含 `app/main.py`、`app/routers/file_router.py`、`app/structure/adapters/`、`app/services/`、`app/models/`）与上一轮 `cp` 参数缺失误建的重复目录 `/root/filelancet-backend-backup-`（880K，同为本项目后端，适配器止于 `png/tiff`，无 `zip_tree.py`/`epub.py`）；删除前后服务均正常（`filelancet-backend` 与 `nginx` active、`/api/health` ok、公网页面 200）。复查：`/root` 下已无 filelancet 相关条目，`/var/www/filelancet` 只剩 `dist`，`/tmp` 只剩运行时目录 `filelancetweb`（`FLL_TEMP_DIR`）与本项目无关的文件（`trading_*`、`app.py`、`screening.py`、`*.log`、systemd 私有目录等），磁盘使用 18%。
| 2026-12-25 | 前后端同批发布：节点框「解压结构」地址改为与 Hex 同一基准。① 后端：`node_view.node_structure` 在返回前把解压内容里的相对偏移统一换算成「节点数据起始偏移 + 相对偏移」，`root` 与 `inner` 下钻都带基准；deflate 条目为参照值（字节在文件中不连续，界面不提供跳转），stored 条目即真实位置。② 前端：结构树与节点框的偏移列统一 `0x` + 8 位小写十六进制，与 Hex 地址列同口径。③ 验证：后端 266 个单测通过（新增偏移换算与 stored 真实位置用例），前端构建通过，Playwright 节点框 E2E 全部断言 PASS（解压结构首行 = 节点基准、`html` = 基准 + 相对偏移、Hex 基准一致）。④ 发布：产物 `index-IfdfXCQT.js` / `index-CIeXv3cM.css`；公网验证页面 200、EPUB 节点基准 693 (0x000002b5) → 解压结构 `xml@693 / html@732`、inner 下钻 732、jpg `SOI@1048` 与基准一致、分页子项 784 仍带基准、越界 path 400；测试上传文件已删除并把 `stats.json` 还原为 140，服务器删除 `dist.old`、`/root` 后端备份与 `/tmp` 上传包，本地清理 `.tmp` 临时产物与截图。未 git commit |
| 2026-12-25 | 前后端同批发布：节点框四点调整。① 布局：节点框改由 MainPage 挂在固定内容框之后，结构框不再缩小（保持原高度），节点框高度与结构框一致（行高 × 16 + 工具栏），页面随开关向下生长；切 Tab / 翻页不位移、无横向滚动。② Tab 顺序改为 预览 / 解压结构 / Hex，默认选中第一个可用 Tab（无预览时退到解压结构 / Hex）。③ EPUB 书籍结构里的资源引用节点（章节 / 清单 / 阅读顺序 / 指南 / OPF 引用）在适配器里直接接到被引用条目数据区，html 节点也能直接进节点框；文本嗅探改为 ≥16 字节 + UTF-8 合法 + 可打印 ASCII ≥85%，修掉 JPEG 扫描数据被误判为文本而多出预览 Tab。④ 验证：后端 264 个单测通过（新增语义节点进节点框的用例），前端构建通过，Playwright 节点框 E2E 42 项断言全 PASS（含默认预览、同高不缩水、翻页不位移、目录章节进节点框）。⑤ 发布：产物 `index-Co5GXidy.js` / `index-CIeXv3cM.css`；公网验证页面 200、EPUB 数据节点无 preview 只有 tree_data、/node 能力 image/jpeg + jpeg、Hex 分页 0/256、preview 返回 image/jpeg 160 B、解压结构为 jpeg 树、清单 item(ch1) 与目录章节均为 html 预览 + html 结构、越界与非法解压 400；测试上传文件已删除并把 `stats.json` 还原为 140，服务器删除 `dist.old`、`/root` 后端备份与 `/tmp` 上传包，本地清理 `.tmp` 临时产物与截图。未 git commit |
| 2026-12-25 | 前后端同批发布：结构树数据节点改为独立「节点框」。① 后端：全部数据类节点（ZIP/EPUB 条目数据、PNG 块数据、JPEG 扫描数据、TIFF Tag/Value/条带/瓦片、GIF 子块）不再下发 1K preview / value，只给偏移与大小并在 `extra.tree_data` 标注；新增 `app/structure/node_view.py` 与 4 个接口：`/node`（区间与能力）、`/node/hex`（按节点分页 256 B，地址列取文件绝对偏移、复用 `format_hexdump`）、`/node/preview`（图片按 image/* 原样返回、文本/HTML 解码，图片 ≤8 MB、文本 ≤256 KB）、`/node/structure`（压缩条目按需解压 ≤4 MB 后复用现有适配器，支持 path/inner/offset/limit/value，临时文件用完即删）。② 容错与预算：读取一律夹在节点区间内；加密条目、压缩输入 >8 MB、声明解压后 >4 MB、损坏 deflate、格式不支持、越界 path 均降级为可读 400。③ 前端：数据节点行可点击（只显示偏移与大小），点击在结构框下方插入 `NodeViewPanel`（结构框 `flex-[2]` / 节点框 `flex-[3]`，固定内容区总高不变），Tab 按能力出现 Hex / 预览 / 解压结构，HTML 预览用空 sandbox iframe，Hex 每页 16 行、切 Tab 与翻页不位移、再次点击或关闭按钮收起；`LazyStructureTree` 加载函数改为 props 注入，解压结构复用同一棵树。④ 验证：后端 261 个单测通过（新增 `tests/test_node_view.py` 覆盖越界、加密、超大解压、非压缩条目、非图片降级），前端构建通过，Playwright 新增 `e2e/node-box.mjs` 在含内嵌 jpg 与 xhtml 的 EPUB 及 PNG/JPEG 上验证三 Tab 表现与布局稳定性。⑤ 发布：产物 `index-DVwIAyhB.js` / `index-D03c9jV9.css`，前端原子替换、后端覆盖并按 requirements 安装后重启；公网验证页面 200、EPUB 数据节点无 preview 只有 tree_data、`/node` 能力为 image/jpeg + jpeg、hex 地址对齐（0x380 起）、preview 返回 image/jpeg 160 B、解压结构为 jpeg 树、xhtml 预览 html 与结构树、越界 path 与非法解压均 400；测试上传文件已删除并把 `stats.json` 计数还原为 139，服务器删除 `dist.old`、`/root` 后端备份与 `/tmp` 上传包，本地清理 `.tmp` 临时产物与截图，服务器不留旧版本备份。未 git commit |
| 2026-12-25 | 仅前端发布：修复结构树字节节点「收起态预览 + 展开态取值」重复渲染。根因：`LazyStructureTree` 无条件渲染 `node.preview`（与展开状态无关），而字节节点一旦超过 1K（`tree_truncated=true`）又可展开，展开后 `value` 再渲染一份同样的 hexdump，EPUB 里内嵌 jpg 的「数据」节点因此出现两段 1K。修法：收起态不渲染任何 hexdump，只留行内摘要（后端描述已含总长度与「仅显示前 1K」）；展开态只渲染一个 `<pre>`，完整值未到时先用同一节点的 `preview` 顶位、到达后只渲染 `value`；任何含 `preview` 的节点都可展开（≤1K 的小字节节点也有了唯一查看入口，不再内联预览）。全仓同类模式排查：`LazyStructureTree` 一并修正（唯一真实重复）；`FileProperties` 的 XMP/ICC/MakerNote 值列只显示字节数、展开显示解析树，非重复；`TextPreview` 每页只渲染当前页行，非重复；`HexViewer` 的十六进制与 ASCII 同属一行 dump，非重复；文本/JSON 节点的行内 200 字符预览与展开全文属「摘要→全文」有意设计，保留。验证：本地 dev 用含内嵌 jpg 的 EPUB 与纯 JPEG 各做「展开/收起/再展开」，36 项断言全部通过——收起态无 `<pre>`、展开后恰好 1 段（5275 字符）、同一文本在面板内只出现 1 次、收起复原、再展开内容逐字符一致；页面与结构区无横向滚动，展开前后 Tab 与面板 rect 不变，切 Hex 再切回不位移。`scripts\verify-round.ps1 -WithE2E` 一轮通过（全量单测 + 构建 + 冒烟）。发布：前端原子替换 + reload nginx，产物 `index-U-wkmTiN.js` / `index-ueM9Puod.css`；公网复核页面 200 且 `index.html` 引用新产物、JS/CSS 200、`/filelancet/api/health` ok，公网上传含内嵌 jpg 的 EPUB 复核 cover.jpg 条目子项为「本地文件头（无 preview）+ 数据（有 preview）」，`value=1` 返回 5264 字符单份 hexdump（`value_truncated=true`）。验证后删除服务器 `dist.old` 与 `/tmp` 上传包、本地 `.tmp` 产物（回收站差值 0），服务器不保留产物/版本备份。 |
| 2026-12-25 | 前后端同批发布：修 EPUB 预览「线上无排版差异」，根因是**真实电子书被判成 ZIP、根本没有预览 Tab**。定位过程与数据：把 `D:\Projects\zhidu\test\Vibe Coding AI Bian Cheng Wan Q - Tan Xing Xing.epub`（995199 B，15 章）上传公网，`/analysis` 返回 `{"format":"zip","preview":null}`、标签栏只有「结构,Hex」，`/epub` 直接 `400 ZIP 压缩包不是 EPUB`——`.epub-flow` 样式没有节点可落；再看该书包结构：`mimetype` 条目排在 `META-INF/container.xml` 之后且以 deflate 存储（`META-INF/container.xml` offset 0、`mimetype` offset 233、method 8），文件头只能认出 `application/zip`，`registry.match` 命中 ZIP 的 `detected_mimes` 分支后直接返回 ZIP，扩展名与 OCF 都不再看。修法：新增 `registry.match_path`（`match` 之后若判定为 ZIP 再用 `epub.looks_like_epub` 嗅探 OCF：存在 `META-INF/container.xml` 或 `mimetype` 内容为 `application/epub+zip`，命中改判 EPUB，普通 ZIP 不变），`analysis_service.analyze` 与 `file_router._epub_path` 一律改走它；不用「扩展名 .epub 就按 EPUB」的捷径，避免把真正的普通压缩包误判。回归：新增 `test_epub_with_hidden_mimetype_still_epub`（container.xml 在前 + mimetype 压缩在末尾 → 仍是 EPUB/有预览），并把两处「普通 ZIP 命名成 .epub」用例改成真正的无 OCF 标记压缩包（原用例本身含 container.xml，按新语义就该是 EPUB），全量 303 项单测通过。发布：后端 `backend.tar.gz` 覆盖解包 + `systemctl restart filelancet-backend`；前端 `npm run build`（`index-CNPM3jcf.js` 433132 B / `index-BsqWCTqW.css` 34465 B）→ `dist.new`/`dist.old` 原子替换 + `reload nginx`。公网实测（同一本真实电子书，1440×1000）：标签为「预览,结构,Hex」，`.epub-flow` 相关规则加载 46 条，实测 `h2 20.8px/600/lh27.04`、`h3 18.4px/600/lh23.92`、`p 14px/400/lh24.5`、`strong 14px/600`、`li 14px/400 + disc`、`blockquote 左边线 3px + 文字色 rgb(161,161,170)`、`code 12.6px 等宽 + 底色 rgba(127,127,127,.14)`，与站点正文字体一致；截图 `.screenshots/live-typography.png`。E2E 直连公网全部断言 PASS（标题 24 > 20.8 > 18.4 > 16.8 > 14、三视口分页 8/8/10 页、无跨页无空白页）。清理：删除服务器 `dist.old`、`/tmp/backend.tar.gz`、`/tmp/filelancet-dist-20261225d.tar.gz` 与本次 6 个测试上传文件，`stats.json` 由 160 还原为 153；本地 `.tmp\pkg`、探针脚本与 `.tmp\browser\probe` 程序化删除，`.tmp` 用 `scripts\clean-tmp.ps1` 在沙箱外清理（回收站差值 0）。附注：本轮期间有另一个会话在同一工作树并行构建/发布 `frontend/dist`（产物哈希与我的构建不一致过），最后统一以本工作树 `npm run build` 的产物重新发布并即时复核；未 git commit |
| 2026-12-26 | 前后端同批发布：修复节点框「普通字节节点预览越过节点区间」的解析错误（现场文件 `D:\OneDrive\Books\Calibre Portable\Calibre Library\《经理人》杂志\简单管理——最有效的101个管理工具 (2341)\cover.jpg`，221214 B，第二个 DQT 的「表 1」Data 在 0x005e、长度 64 B）。根因：`app/structure/node_view.py` 的 `_payload` 在非压缩、非 PDF 流分支按 `node.offset + limit` 切片，`limit` 用的是预览上限（文本 256 KB / 图片 8 MB），完全没有夹 `node.length`，所以从节点起点一直读到文件末尾（实测返回 209596 字符 / 400180 B）；DQT 表切分与长度本身正确（DQT 段 69 B、表 65 B、Data 64 B），`_head_bytes`/`/node/hex` 一直是夹在节点区间内的，前端只是照着超长 text 渲染，因此现象只出现在预览。修法：该分支改为 `node.offset + min(node.length, limit)`，`node.length` 成为硬边界（图片分支同样受益，不会把后续段当图片数据带上）。回归：新增 `JpegDqtNodeViewTest`（构造 DQT 表 64 B + 4 KB COM 段的 JPEG，断言 `/1/0/0` 的 length=64、preview 文本 UTF-8 字节数正好 64 且等于表内容、truncated=false、Hex 请求 256 B 也只返回 64 B），`scripts\verify-round.ps1 -WithE2E` 一轮通过（全量单测 + 前端构建 + 冒烟/节点框/EPUB/PDF/BMP-PSD E2E，回收站增量 0）。发布：后端排除 `data/`、`__pycache__`、`*.pyc` 打包覆盖解包 + `pip install` + `systemctl restart filelancet-backend`；前端产物与并行会话已发布的 `index-CqtubgeA.js`（434515 B）/ `index-CU6QCVqS.css`（34553 B）同 hash，按 `dist.new`/`dist.old` 原子替换 + `reload nginx`。公网最少确认：上传该 cover.jpg 后 `/node?path=/3/0/0` 返回 offset=94、length=64、preview=text，`/node/preview` 返回 64 字符 / 64 B、truncated=false，`/node/hex` total_size=64、bytes=64；页面 200 且引用新产物，JS/CSS 与 `/filelancet/api/health` 均 200。清理：删除服务器 `dist.old`、`/root/filelancet-backend-backup-20261226a`、`/tmp` 两个上传包与本轮测试上传 `c2a571337c10.jpg`（未动另一会话的 `filelancet-backend-backup-20261226`）；本地 `.tmp` 用 `scripts\clean-tmp.ps1` 在沙箱外清理（5 项 / 3.5 MB，回收站 6123 → 6123，差值 0）。未 git commit |
| 2026-12-26 | 前后端同批发布：关闭节点框「字节嗅探决定是否给预览」。① 判据：`tree_data` 新增显式 `preview`（text/html/image）+ `mime`，由适配器按条目名/资源用途写入——`adapters/lazy_common.py` 新增 `IMAGE_SUFFIX_MIMES`/`HTML_SUFFIXES`/`TEXT_SUFFIX_MIMES` 与 `declared_preview(name)`，`data_descriptor` 支持 preview/mime；`zip_tree.data_meta` 对 ZIP/EPUB 条目按扩展名声明（`mimetype` 按规范文本），因此 EPUB 章节 xhtml 仍是 html、JPEG/PNG 条目仍是 image；JPEG APP1 XMP、PSD 资源 0x0424 XMP、TIFF tag 700 XMP 显式声明 text/application+xml；PDF 流继续按用途命名（content.txt / metadata.xml / image.jpg）判断；`node_view._preview_capability` 删除 `_looks_like_text` 与后缀嗅探，只认 `tree_data.preview`、PDF 流声明与明确的图片签名（内嵌缩略图兜底）；DQT/扫描数据/条带/块/子块/图层通道等无类型字节节点只剩 Hex（及适用的解压结构）。② 回归：`JpegDqtNodeViewTest` 改为同一 DQT 段两张表，断言 `/1/0/0` 与 `/1/1/0` 的 `preview` 均为 None、`/node/preview` 均 400、Hex 仍各 64 B；现有 ZIP 文本条目、EPUB 章节、图片条目预览用例全部保留；全量 384 项单测通过。③ 验证：`scripts\verify-round.ps1 -WithE2E` 一轮通过（全量单测 + 构建 + 冒烟/节点框/EPUB/PDF/BMP-PSD E2E，回收站增量 0）。④ 发布：前端产物未变（`index-CqtubgeA.js` 434515 B / `index-CU6QCVqS.css` 34553 B），仍按 `dist.new`/`dist.old` 原子替换 + `reload nginx`；后端排除 `data/`、`__pycache__`、`*.pyc` 打包覆盖解包 + `pip install` + `systemctl restart filelancet-backend`。⑤ 公网最少确认（上传真实 cover.jpg 与 fixture EPUB/ZIP）：cover.jpg 的 `/2/0/0`（表 0）与 `/3/0/0`（表 1）均为 `length=64`、`preview=null`，`/node/preview` 均 400；EPUB 章节 `/2/3/1` 仍为 `html/application/xhtml+xml`，图片条目 `/2/4/1` 仍 200 `image/jpeg` 160 B；ZIP `hello.txt` 仍为 `text/plain` 且内容可见。⑥ 清理：删除服务器 `dist.old`、`/root/filelancet-backend-backup-20261226b`、`/tmp` 两个上传包与本轮 3 个测试上传（`b7f5a22082cd.jpg` / `d1a769496abf.epub` / `1a0a0b42c567.zip`，未动另一会话的 `filelancet-backend-backup-20261226`）；本地 `.tmp` 用 `scripts\clean-tmp.ps1` 在沙箱外清理（回收站差值 0）。未 git commit |
| 2026-12-25 | 仅前端发布：修复 EPUB 预览正文「全是最基础正文样式、没有层级」。原因两条：① 净化按安全策略丢弃了书内 `<style>`、`style` 属性与 `class`（不能执行书目样式，也无法把书目类名安全映射到站内样式），书里的排版信息全部丢失；② 站内 `.epub-flow` 的兜底样式太浅——h1 仅 1.15rem、h2 1.05rem、h3–h6 全是 1rem（正文 14px），且 Tailwind Preflight 已把 h1–h6 的字号/字重、ul/ol 的符号与缩进、p/blockquote/pre 的间距全部清零，strong/em/code/figure/figcaption/caption 也没有任何规则，于是只剩 14px 的裸正文。修法：重写 `.epub-flow` 作用域排版（不动书内样式、不影响站点其他区域）——h1 1.5rem / h2 1.3rem / h3 1.15rem / h4 1.05rem / h5 1rem / h6 0.95rem，字重 600、行高 1.3、上下间距 1.1em/0.5em；p 段距 0.75em、行高 1.75；strong/b 600（强于正文 400）、em/i/cite/var 斜体、u 下划线、s 删除线、small/sub/sup/q/abbr；ul/ol 缩进 1.5em、disc/decimal（嵌套 circle/square）、li 间距与 marker 弱化、dt/dd；blockquote 左 3px 竖线 + 弱化文字色；pre/code/kbd/samp 系统等宽 + 底色 + 圆角（块级代码边框 + 换行不产生横向滚动）；table 边框 + 表头底色 + 单元格内边距 + caption；figure/figcaption 居中弱化图注；hr；图片 max-width 100% 居中。字体族不覆盖，沿用站点正文字体，只给 code/pre 用系统等宽，避免书目自带字体跳变；章节首个块去掉顶部外边距，避免页首留白。行内语义（b/i/em/strong/u/s/code）本来就保留在白名单里，本轮补了后端回归用例确保不被降级。验证：后端新增 `test_inline_semantics_are_preserved`（30 项通过，断言 22 个语义/结构标签都在、`<style`/`style=`/`<script` 一个不留）；E2E 增加排版断言并全部 PASS——标题字号逐级递减 24 > 20.8 > 18.4 > 16.8 > 14、一级标题是正文 1.71 倍、标题字重 600、strong/b 600 > 400、em/i italic、u/s 下划线/删除线、ul=disc ol=decimal 缩进 21px、引用左竖线 3px 且文字色弱化、pre/code 等宽 + 底色、th/td 边框 1px、图注居中 11.9px、图片 max-width 100%、分隔线 1px，同时原有三视口「不可分割单元」分页体检（无跨页/无空白页/大图缩放/页数随页宽变化 8→10 页）继续通过；排版样张逐页截图 `.screenshots/epub-typography-1/2.png` 人工复核层级清晰、间距协调。发布：`npm run build`（`index-cSixoBWz.js` 432379 B / `index-BsqWCTqW.css` 34465 B）→ `.tmp\pkg` 打包 → `workbench upload` → `dist.new` 解包 + `dist.old` 暂存 + `mv` 原子替换 + `reload nginx`；后端仅测试文件变更，未重新发布。公网确认：页面 200 且引用新产物、`/filelancet/api/health` ok，并用同一 E2E 直连 `https://artozi.com/filelancet/` 全部断言 PASS（含排版断言与三视口分页体检）。清理：删除服务器 `/var/www/filelancet/dist.old`、本轮上传包 `/tmp/filelancet-dist-20261225c.tar.gz`、测试上传文件 `8cc2d63598a8.epub`，`stats.json` 由 144 还原为 143（只回退本轮那一次上传）；本地 `.tmp\pkg` 程序化删除、`.tmp` 用 `scripts\clean-tmp.ps1` 在沙箱外清理（回收站差值 0）；其他会话的 `/tmp` 文件与历史上传未动；未 git commit |
| 2026-12-25 | 仅前端发布：EPUB 预览改为按内容框实际宽高做「不可分割单元」分页。① 原实现是单列连续正文 + `translateY(-页码×页高)`，会把段落、图片、行从中间劈到两页；现改为「列宽=页宽、容器高=页高」的多列容器（`column-fill: auto`，容器宽度留足 2048 个列位，浏览器只创建正文用到的列），断列即分页，列数即页数，翻页只是 `translateX(-页码×页宽)`。② `p / li / dt / dd / h1-h6 / pre / blockquote / figure / figcaption / table / tr / img / svg / hr` 一律 `break-inside: avoid`，整块留在同一页；标题再加 `break-after: avoid` 防止落在页脚。③ 降级：单块高于一页时由浏览器按行/按块续排（超长段落按行跨页、行盒完整不切字），大图 `max-height: calc(页高 - 1.5rem)` + `max-width: 100%` 等比缩到一页内，不会出现整块被裁掉或空白页。④ 页宽/页高全部取内容框实测 `clientWidth/clientHeight`（无写死尺寸），页数用各元素 `clientRects` 的最大右边界除以页宽得出（多列下元素会拆成多个列片段，范围盒不可用）；`ResizeObserver`（rAF 合并）随内容框尺寸重算，并在图片 load/error 结算与 `document.fonts.ready` 之后再标定一次。⑤ 既有行为不变：滚轮一次手势一页、跨章续页、上一页回到上一章末页、首页/末页与首末页禁用、切 Tab/改尺寸不移动页面无关区域。⑥ 验证：`npm run e2e:epub-preview` 扩充为多章真实电子书（600×800 大图 + 两张插图 + 连续段落 + 单段超一页 + 标题 + 列表 + ncx + nav.xhtml），在 1440×1000 / 1024×820 / 760×720 三种视口逐页体检——段落/标题/列表项/图片的 `clientRects` 只有一段（超长段落除外）、行盒不跨列也不超页高、每列都有内容、大图缩进一页且保持 3:4、页宽 734→684px 时页数 8→10，并逐页截图到 `.screenshots/epub-pages/<视口>/`（各 8 张）人工复核；本机全量断言通过后发布。⑦ 发布：`npm run build`（`index-CbbEXfv5.js` 432379 B / `index-CCYjonZi.css` 32399 B）→ `.tmp\pkg` 打包 → `workbench upload` → `dist.new` 解包 + `dist.old` 暂存 + `mv` 原子替换 + `reload nginx`；后端本轮无改动，未重新发布。⑧ 公网确认：页面 200 且 `index.html` 引用新产物、`/filelancet/api/health` ok；用同一 E2E 脚本直连 `https://artozi.com/filelancet/` 跑完整套断言全部 PASS（含三视口分页体检与逐页截图）。⑨ 清理：删除服务器 `/var/www/filelancet/dist.old` 与本轮上传包 `/tmp/filelancet-dist-20261225b.tar.gz`、测试上传文件 `820fe640080c.epub`，`stats.json` 计数由 142 还原为 141（只回退本轮那一次上传；17:51 另有他人上传一条不回退）；本地 `.tmp\pkg` 用 `[System.IO.Directory]::Delete` 删除、`.tmp` 用 `scripts\clean-tmp.ps1` 在沙箱外清理（回收站差值 0）。服务器上 `/tmp/filelancet-dist-20261225e.tar.gz`、`/tmp/filelancet-backend-20261225e.tar.gz` 及 `/tmp/filelancetweb` 下历史上传文件不是本轮产物，未动；未 git commit |
| 2026-12-25 | 前后端同批发布：EPUB 新增「预览」Tab（按阅读顺序整页分页阅读）。① 后端新增 `app/structure/epub_book.py` 与三个接口：`/epub` 按 OPF spine 串起章节表（`linear="no"` 跳过、单次 ≤500 章、标题优先 toc.ncx / nav.xhtml 再退章节 `<title>`）、`/epub/chapter` 返回白名单净化后的 HTML、`/epub/resource` 按包内路径按需解压内嵌图片（只服务 jpg/png/gif/bmp/webp/svg）。② 安全与体积：净化只保留排版类标签与属性，script/style/link/iframe/object/form/video 整棵丢弃，`style` 与全部 `on*` 丢弃、`<a>` 降级为 `<span>`、`javascript:`/`url(`/`data:text/html` 属性值丢弃；`<img src>` 按「章节所在目录 + 相对路径」解析成 `data-epub-path`（复用结构层 `_resolve_href`，含 `..` 与百分号解码），外链与缺失给 `data-epub-missing` 占位；单章解压 ≤1 MB、输出 HTML ≤1 MB、图片 ≤8 MB，spine 声明总量 >64 MB 只提示「按需读取当前章节」，每次请求只解一章、从不整书解压；EPUB2 的 `&nbsp;` 等命名实体先换数字实体再解析，解析失败按纯文本兜底并提示。③ 前端新增 `EpubPreview`：`/analysis` 的 `preview` 增加 `epub`，`buildTabs` 把预览置首并默认选中（EPUB 标签为 预览/结构/Hex）；正文按内容框实测高度整页分页（内容框 `overflow: hidden` + `translateY(-页码×页高)`），复用 `lib/wheel-paging.ts` 一次手势一页，本章末页继续翻进入下一章第一页、上一页回到上一章末页，首页/末页按章节表两端定位，翻页栏与 Hex 同构（首页/上一页/下一页/末页 + 页码与章节指示），等图片解码完成后再定页数。④ 测试：新增 `backend/tests/test_epub_book.py` 29 项（spine 串接顺序、linear="no" 跳过、NCX 与 nav.xhtml 两种标题来源、图片跨目录解析、缺失占位、脚本/样式/事件/链接剥离、命名实体、超大章节与超长 HTML 降级、图片资源与超限拒绝、非 ZIP / 缺 container / 缺 spine、分析能力判定），全量单测 296 项通过；新增 `frontend/e2e/epub-preview.mjs`（`npm run e2e:epub-preview`）在含内嵌 PNG、toc.ncx 与 nav.xhtml 的三章电子书上 36 项断言全 PASS。⑤ 发布：前端 `npm run build`（`index-DsQmxBzZ.js` 431851 B / `index-CeHe6tFf.css` 31799 B）→ `.tmp\pkg` 打包 → `workbench upload` → `dist.new` 解包 + `dist.old` 暂存 + `mv` 原子替换 + `reload nginx`；后端 `backend.tar.gz`（排除 `data/`、`__pycache__`、`*.pyc`、`.tmp/`，上传前校验无命中）→ 覆盖解包 → `systemctl restart filelancet-backend`；本次未改 `requirements.txt`，跳过 `pip install`，未在服务器保留后端备份。⑥ 公网最少确认：页面 200 且 `index.html` 引用 `index-DsQmxBzZ.js`、`/filelancet/api/health` ok；公网上传同一本三章 EPUB，`/analysis` 返回 `preview="epub"`、`/epub` 三章按 spine 顺序且标题为「第一章 起 / 第二章 承 / 第三章 结」、`/epub/chapter?index=0` 返回含 `data-epub-path="OEBPS/images/cover.png"` 的净化 HTML、`/epub/resource` 返回 `image/png` 74 B。⑦ 清理：删除服务器 `/var/www/filelancet/dist.old`、`/tmp/filelancet-dist-20261225.tar.gz`、`/tmp/backend.tar.gz` 与测试上传文件 `3c56467a16c9.epub`，`stats.json` 计数由 141 还原为 140；保留 `/tmp/filelancetweb` 下历史运行时上传文件与 `/tmp`、`/root` 下非本项目文件；清理后 nginx 与 filelancet-backend 均 active、health ok、磁盘 18%、`/var/www/filelancet` 只剩 `dist`；本地 `.tmp\pkg` 用 `[System.IO.Directory]::Delete` 删除、`.tmp` 用 `scripts\clean-tmp.ps1` 在沙箱外清理（回收站差值 0），服务器不保留本项目旧版本备份。未 git commit |
| 2026-12-25 | 前后端同批发布：EPUB 语义文档节点绑定（与 jpg 节点并列的 OPF / container.xml / ncx / nav.xhtml）。① 后端 `adapters/epub.py`：container.xml 分区与目录分区（toc.ncx / nav.xhtml 文档自身）经 `_bind_entry` 接到条目数据区（`extra.tree_data`）；`_resource_attach` 去掉「有子项就跳过」的判断，带子项的文档/章节也可绑定；聚合分区（书籍结构 / 元数据 / 清单 / 阅读顺序 / 指南）保持容器语义。② 前端 `LazyStructureTree`：数据节点也可展开——点行开节点框、点箭头就地展开（箭头 `stopPropagation`），树行、展开子树与节点框不在同一处重复渲染同一份数据。③ 验证：后端 267 项单测通过（新增 container.xml / 目录文档进节点框、嵌套 navPoint 章节用例），前端 tsc + build 通过；`node-box.mjs` 的 EPUB fixture 增加 `nav.xhtml` 与 `<guide>`，逐项点击 container.xml（文本预览 + XML 解压结构 + Hex 基准 0x6e）、OPF（0x14b）、清单 nav.xhtml（html 预览 / html 结构）、指南 reference、目录文档（ncx XML）与目录章节，并断言「开节点框不改变结构树行数」、无横向滚动、切 Tab 不位移。④ 发布：产物 `index-BrMfzx8A.js`（427518 B）/ `index-OyvHJifX.css`（30274 B）；后端打包排除 `data/`、`__pycache__`、`*.pyc` 后覆盖解包 + `pip install` + `systemctl restart filelancet-backend`。⑤ 公网最少确认：页面 200 且引用 `index-BrMfzx8A.js`、JS/CSS 200、`/filelancet/api/health` ok；上传含 container.xml / OPF / toc.ncx / nav.xhtml / 指南 / 内嵌 xhtml 与 jpg 的 EPUB 后逐个语义节点返回——container.xml text+xml（0x0000006e）、OPF text+xml（0x0000014b）、清单 nav html+html（0x000005f9）且预览含「第一章」、指南 cover html（0x000002eb）、目录 text+xml（0x000004fe，解压结构首行与节点起点一致）、目录章节 html+html（0x000002eb）。⑥ 清理：删除测试上传文件、把 `stats.json` 由 146 还原为 140；服务器删除 `dist.old`、`/root/filelancet-backend-backup-20261225` 与 `/tmp` 两个上传包（`/var/www/filelancet` 只剩 `dist`），本地 `.tmp` 用 `scripts\clean-tmp.ps1` 在沙箱外清理。未 git commit |
| 2026-12-25 | 前后端同批发布：结构树删除内联「解压文本」。① 后端 `adapters/zip_tree.py`：条目子项只保留「本地文件头 + 数据」，删除文本类条目的「解压文本」节点及其列条目时的解压调用（含 200 字符预览、`value=1` 全文、加密/超限/损坏三类说明节点），同时移除只为它服务的 `_is_text_name`、`_TEXT_SUFFIXES`、`zip_text` 取值分支与两个未用常量；`entry_text` 仍保留供 EPUB 语义层与书籍预览复用，节点框接口按条目解压参数读取同样内容，行为不变。② 前端无源码改动（`LazyStructureTree` 的取值渲染仍服务于 JSON/XML/CSS 文本节点），结构树因此不再出现解压文本行或空占位，收起/展开与「一份数据只渲染一次」一致。③ 验证：后端 296 项单测通过（更新 zip/epub 条目子项断言为「本地文件头 + 数据」、mimetype 与 container.xml 内容改由 `/node/preview` 校验且解压结构仍为 xml）；前端 tsc + build 通过；`node-box.mjs` 新增「文本条目不再内联解压文本 / 结构树不渲染解压后文本」断言与 ZIP 文本条目段（子项仅两项、节点框 预览+Hex、内容只在预览出现、节点框与结构框同高），EPUB/PNG/JPEG/ZIP 全量断言 PASS。④ 发布：前端产物 `index-CbbEXfv5.js`（432379 B）/ `index-CCYjonZi.css`（32399 B）与本工作区上一轮构建一致，按原子替换复核上线；后端打包排除 `data/`、`__pycache__`、`*.pyc` 后覆盖解包 + `pip install` + `systemctl restart filelancet-backend`。⑤ 公网最少确认：页面 200 且引用 `index-CbbEXfv5.js`；上传 ZIP（hello.txt）后条目子项为「本地文件头\|数据」、树里无「解压文本」、`/node` 预览 text 且内容可见、结构为 null；上传 EPUB 后条目子项同样两项，container.xml 仍为 text+xml、目录文档预览含 navMap。⑥ 清理：删除本轮 2 个测试上传文件，`stats.json` 由 143 修正为 141（保留 17:51 他人真实上传的 1 条）；服务器删除 `dist.old`、`/root` 后端备份与 `/tmp` 两个上传包，`/var/www/filelancet` 只剩 `dist`，nginx 与 filelancet-backend 均 active；本地 `.tmp` 用 `scripts\clean-tmp.ps1` 在沙箱外清理（回收站差值 0）。未 git commit |
| 2026-12-25 | 前后端同批发布：节点框 HTML 预览的相对资源解析。① 后端：`adapters/epub.py` 的 `_resolve_href` 统一去掉查询串与锚点（书籍预览与节点框共用同一套解析，`..` 仍折回包根，不会越出压缩包）；`epub_book.py` 的净化器新增 `image_renderer` 钩子并抽出 `_render_markup`，书籍章节与节点框共用同一套白名单；新增 `node_image_renderer` / `render_node_html`——`<img>` 以当前条目所在目录为基准解析（百分号解码、`./` 与 `..`、`/` 视为包根），包内图片输出 `data-node-path`，缺失/非图片/超 8 MB/`http(s)` 外链/`data:` 一律换成 `<span data-node-missing>` 可读占位（如「资源不存在：images/x.jpg」），不发外部请求；`node_preview` 对 `.html/.xhtml/.svg` 走净化 + 资源改写，文本预览其余行为不变。② 新增 `GET /file/{id}/node/resource?path=`：只服务图片扩展名、单图 ≤8 MB、按包内路径精确查中央目录、外链直接拒绝，返回 `Cache-Control: private, max-age=600`；前端 `api.ts` 新增 `nodeResourceURL`，`NodeViewPanel` 用 DOMParser 把 `data-node-path` 换成绝对直链并注入基础排版（图片 `max-width:100%`、长串可断行、占位橙色小字），iframe 内不再出现断链图标与横向滚动。③ 测试：后端新增 EPUB 资源解析用例（同级、`../`、`./`+查询串+锚点、URL 编码空格、原始中文+空格、缺失、超限 8 MB、非图片、外链占位、脚本/样式/链接剥离、资源接口越界/外链/非图片拒绝）与 ZIP 内 HTML 解析用例，全量单测 302 项通过；`node-box.mjs` 的 EPUB fixture 增加同级图、`../` 上级图、URL 编码中文空格图、缺失图、外链图与 nav.xhtml 内嵌图，逐个断言显示/占位、iframe 与页面均无横向滚动、nav 相对链接降级，本地与公网两次 E2E 全 PASS；`e2e:epub-preview` 全 PASS（确认 `_resolve_href` 与净化重构未影响书籍预览）。④ 发布：前端 `npm run build`（`index-CNPM3jcf.js` 433132 B / `index-BsqWCTqW.css` 34465 B）按原子替换上线；后端排除 `data/`、`__pycache__`、`*.pyc` 打包后覆盖解包 + `pip install` + `systemctl restart filelancet-backend`。⑤ 公网确认：页面 200 且引用 `index-CNPM3jcf.js`、`/filelancet/api/health` ok；上传含各类图片的 EPUB 后 `/node/preview` 返回 `data-node-path`（cover.jpg / shared/parent.png / 中文+空格 png）与「资源不存在 / 外链图片不加载」占位，三个 `/node/resource` 均 200 且带 `private, max-age=600`，缺失与外链均 400；公网 E2E 全部断言 PASS。⑥ 清理（经用户明确确认）：删除服务器 `/var/www/filelancet/dist.old`、`/root/filelancet-backend-backup-20261225f`、`/tmp/filelancet-dist-20261225f.tar.gz`、`/tmp/filelancet-backend-20261225f.tar.gz` 与本轮 6 个测试上传文件（删除前核对归属与时间，未动他人上传）；复验 `/var/www/filelancet` 只剩 `dist`、nginx 与 filelancet-backend 均 active、公网页面 200 且引用 `index-CNPM3jcf.js`、JS/CSS 与 `/filelancet/api/health` 均 200；本地在沙箱外执行 `scripts\clean-tmp.ps1`（删除 `.tmp` 下 2 项、约 0.3 MB，回收站 8602 → 8602，差值 0）。未 git commit |
| 2026-12-25 | 前后端同批发布：修复真实电子书（《编程之美》，20 章 5.5 MB）在预览 Tab 里「所有文字同一字号、看不出层级」。① 该书 XHTML 完全没有 h1~h6（`p` 3161 / `sub` 893 / `img` 363 / `div` 141，标题 0 个），层级只写在 class 上：`p.title3`=第1章(1.3em)、`p.title10`=游戏之乐(1.5em)、`p.title2`=1.1(1.5em)、`p.subtitle3`=分析与解法(1.2em)、`p.bt`=表题(1.1em)、`p.tz`=图注(0.85em)，净化丢 class 后全部退化成普通段落；② 后端 `epub_book.py` 新增 class→语义标签映射：解析包内样式表与章节 `<style>` 的 `.类名{font-size}`（单表 ≤256 KB、最多 16 个），只对 title/subtitle/head/contents/chapter/part/bt/note/tz 类按字号分档（≥1.6em→h2、≥1.35em→h3、≥1.15em→h4、≥1.02em→h5），样式表明确小字号的类不再按类名猜；无字号信息时退回类名规则（titleN→1+N 夹在 2~4、subtitle*→h4、contentsN→h3、bt/note→h4）；图注类换 `p.epub-caption`，整段加粗 ≤40 字的短段落升 h4；不执行也不写回任何书内样式；③ 前端 `.epub-flow` 补 `p.epub-caption`（0.85em 居中弱化）；④ 该章实测：`h3` 游戏之乐/2.1 求二进制数中1的个数 18.4px/600、`h4` 第2章/分析与解法 16.8px/600、`h5` 表题 16px/600、正文 14px/400、加粗前缀「我：」14px/600、图注 11.9px 居中；全书净化后 h2 10 / h3 66 / h4 288 / h5 15；⑤ 后端 307 项单测通过，公网 `https://artozi.com/filelancet/` 跑通 EPUB 预览 E2E（三视口分页体检 + 排版断言 + class 驱动层级断言），验证后清理 `dist.old`、上传包与本轮测试上传文件并回退计数 |
| 2026-12-25 | 前后端同批发布：新增 PDF「书籍」格式（结构 + 逐页预览）。① 注册表：新增 `PDF_FORMAT`（ext pdf、mimes/detected `application/pdf`、签名 `%PDF`、`paged_builder=pdf.build_result`、`pdf_book_preview`），排在 EPUB 之后 ZIP 之前；`FormatSpec` 新增 `pdf_book_preview`；`match` 内容检测 `application/pdf` 优先于扩展名，扩展名 `.pdf` 但内容为文本族时跳过 PDF 交给文本格式（可读降级）；`Analysis.preview` 增加 `pdf`，签名匹配时 `preview=pdf`。② 结构：新增 `adapters/pdf.py` 手写容错解析（startxref → 经典 xref 表 / xref 流 + `/Prev` 链（≤32 层、环检测）→ trailer → 间接对象 → 对象流 → `/Root → /Pages → /Kids` 页面树），xref 不可用时按 `N G obj` 扫描兜底（≤2 万对象 / 1.2 秒），对象流 Flate ≤2 MB / ≤5000 项；根层固定 8 项（Signature / 交叉引用表 / Trailer / 对象 / 对象流 / 页面树 / 加密 / 文件尾）；流数据节点打 `tree_data`（`pdf_stream` 含偏移、过滤器、解码方式、声明大小），树里不内联 hexdump；截断、xref 损坏、偏移越界、加密、非 PDF / 空文件都降级为可读说明或 truncated 节点。③ 节点框：`node_view` 新增 `pdf_stream` 分支（Flate 按需解压、DCT/JPX 图片直出、XMP 元数据按 XML 出结构、内容流按文本预览，加密与不支持的过滤器给可读说明），ZIP 条目路径保持不变。④ 预览：新增 `pdf_book.py` + `GET /pdf`（书名 / 页数 / 加密 / 提示）与 `GET /pdf/page?index=&width=`（PDFium 渲染 PNG，页宽 120–1600、单页渲染、进程内串行）；前端新增 `PdfPreview`（内容框实测宽度请求、contain 居中、滚轮一次一页、四按钮翻页栏、相邻页预取、与结构框同高的固定卡片），`MainPage` 增加 pdf Tab（预览置首并默认选中），`types` / `api` 同步；`about.md` 书籍分类加入 PDF。⑤ 测试：后端新增 `tests/test_pdf_structure.py`（根层顺序、xref 与对象分页、嵌套页面树、xref 流 + ObjStm、加密、截断、xref 损坏扫描、非 PDF / 文本降级、5000 对象首屏 <3s），全量 328 项通过；前端新增 `e2e/pdf-preview.mjs`（3 页 PDF：Tab 顺序与默认项、页面按内容框实测尺寸、翻页不位移、滚轮一次一页、首末页禁用、页面树逐层展开、无横向滚动），本地与公网 PASS。⑥ 发布：前端 `index-DySGOsGj.js`（436917 B）/ `index-BsZqGkbm.css`（34589 B）原子替换 + reload nginx；后端排除 `data/`、`__pycache__`、`*.pyc` 覆盖解包 + `pip install -r requirements.txt`（新增 `pypdfium2`）+ `systemctl restart filelancet-backend`。⑦ 公网确认：页面 200 且引用新 JS、`/filelancet/api/health` ok；上传 2 页小 PDF 后 `/analysis` 为 `pdf` / `preview=pdf`、`/pdf` 返回 2 页、`/pdf/page` 返回 PNG、`/structure` 返回根层。⑧ 清理：删除服务器 `dist.old`、`/root/filelancet-backend-backup-20261225`、`/tmp` 两个上传包与本轮测试 PDF，本地用 `scripts\clean-tmp.ps1` 在沙箱外清理（回收站差值 0）。未 git commit |
| 2026-12-26 | 前后端同批发布：BMP 与 PSD 结构解析。① 后端新增 `app/structure/adapters/bmp.py`（文件头 / DIB 头各版本 / 位域掩码 / 调色板 / 像素数据，1·4·8·16·24·32 位与 RLE 描述、BI_RGB 行对齐换算）与 `adapters/psd.py`（文件头 / 颜色模式数据 / 图像资源逐 ID 说明 / 图层与蒙版含图层记录与通道数据 / 图像数据，PSB 只解析 26 字节头并给「暂不支持」可读节点），均复用 `lazy_common` 的 `paged_builder`、`make_node`、`hex_descriptor`、80ms 探测预算与 `LazyStructureError`，大块只给偏移+大小并打 `tree_data`；② 注册表登记 `bmp`（ext `bmp/dib`，签名 `BM`）与 `psd`（ext `psd/psb`，签名 `8BPS`），`detected_mimes` 让内容检测优先于扩展名，`IMAGE_EXTS` 补齐 `bmp/psd/psb`；③ 前端 `LazyStructureTree` 的 `TYPE_LABELS` 补齐 `bmp/dib/bit-masks/pixel-data/trailing/psd/psb/color-mode-data/image-resources/resource/layer-mask/layer-info/layer/channel/global-mask/additional-info`，未新增树组件；④ `about.md` 图片分类重排为 `JPG / JPEG / PNG / GIF / BMP` 与 `TIFF / PSD` 两行；⑤ 新增后端单测 `tests/test_bmp_psd_structure.py`（良构/分页/嵌套/截断/越界/命名错配/大文件首屏，含 12MB BMP 与 16MB PSD fixture）与前端 `e2e/bmp-psd-structure.mjs`（结构 Tab 默认选中、逐层展开、无横向滚动、切 Tab 不位移），`scripts\verify-round.ps1 -WithE2E` 改为单进程内探测/临时拉起 8000 后端 + 4173 preview 后跑两套 E2E；本轮单测 374/374 通过，构建产物 `index-DpjSxxD1.js` / `index-BsZqGkbm.css`；⑥ 部署沿用原子替换（`dist.new` → `dist.old` → `dist` + `reload nginx`）与后端覆盖解包 + `pip install -r` + `restart`；⑦ 公网复测：`/api/file/upload` 上传 200 字节级 BMP/PSD 各一个，`/analysis` 返回 `format=bmp/psd` 且 `structure_available=true`，`/structure` 返回 BMP 文件头/DIB 头/调色板/像素数据与 PSD 文件头/颜色模式/图像资源/图层与蒙版/图像数据根层；⑧ 清理：删除服务器 `dist.old`、`/root` 下遗留的 `filelancet-backend-backup-*` 回滚目录、`/tmp` 两个上传包与本轮上传的 BMP/PSD 测试文件，本地 `scripts\clean-tmp.ps1` 沙箱外清理（回收站差值 0）。未 git commit |
| 2026-12-26 | 仅后端发布：PSB（8BPS 版本 2）完整结构解析，替换原来的「26 字节头 + 暂不支持」降级。① `adapters/psd.py` 内按版本分路（不复制适配器）：`_length_width()` 决定长度字段 4/8 字节，图层与蒙版段长度、Layer Info 长度、图层 extra data 长度、通道数据长度、蒙版与混合范围长度、附加信息块长度在 PSB 下按 8 字节读，颜色模式段/图像资源段/Global Layer Mask 段仍为 4 字节，图像数据 RLE 行字节数由 2 字节变 4 字节；② 文件头 Version 字段体现版本上限（PSD `1（PSD）· 上限 30000 px / 8000 图层`、PSB `2（PSB 大文件）· 上限 300000 px / 30000 图层`），PSB 根节点类型为 `psb`（前端已有该类型中文名，无需改前端）；③ 单测补 PSB 用例（良构逐层展开、64 位长度字段、RLE 4 字节行表、截断、段长越界、命名错配、与同内容 PSD 的整树结构一致性对比），本轮单测 383/383 通过，`verify-round.ps1 -WithE2E` 的构建产物仍是 `index-DpjSxxD1.js` / `index-BsZqGkbm.css`（前端无改动，未重发前端）；④ 部署：后端覆盖解包 + `pip install -r` + `restart filelancet-backend`，`curl /api/health` 返回 `{"status":"ok"}`；⑤ 公网复测：240 B PSB 上传后 `/analysis` 返回 `format=psd`、`structure_available=true`，`/structure` 根层 5 段边界正确（26 / 30 / 34 / 90 / 226），`/3` 展开出 Layer Info（1 个图层）与 Global Layer Mask，`/3/0/0` 展开出 边界 / 混合模式 / 通道 0~2（213 / 216 / 219 各 3 B）/ luni（5 B），说明 8 字节长度字段被正确读取；⑥ 清理：删除服务器 `/root/filelancet-backend-backup`、`/tmp/backend.tar.gz` 与本轮上传的 PSB 临时文件，本地 `scripts\clean-tmp.ps1` 沙箱外清理（回收站差值 0）。未 git commit |
| 2026-12-26 | 仅前端发布：支持列表「图片」分类补上 PSB，`about.md` 第二行改为 `TIFF / PSD / PSB`（`TIFF / PSD` 起单独一行、` / ` 分隔的写法不变），`dist/about.md` 583 B → 589 B；仅文案改动，构建产物 hash 不变（`index-DpjSxxD1.js` / `index-BsZqGkbm.css`），仍按原子替换（`dist.new` → `dist.old` → `dist` + `reload nginx`）上线；公网确认页面 200、首页引用 `index-DpjSxxD1.js`、`/about.md` 200 且内容含 `TIFF / PSD / PSB`；验证后删除服务器 `dist.old` 与 `/tmp` 上传包，本地 `scripts\clean-tmp.ps1` 沙箱外清理（回收站差值 0）。未 git commit |
| 2026-12-26 | 前后端同批发布：整体代码整理（对外行为不变）。① 后端新增 `lazy_common.build_tree_result` 统一入口，9 个惰性适配器（BMP/GIF/JPEG/PNG/PSD/TIFF/ZIP/EPUB/PDF）只保留签名校验、子项枚举与可选根摘要/取值；空文件判定、路径定位、`offset/limit` 分页、节点构造与结果装配集中一处。② 字节序读取、data/field/palette/leaf/section 描述符、BOM 描述符、CSS/XML 未闭合块分页、`join_text` 收敛到 `lazy_common`；删除各适配器重复的 `_read_*`、`_data_descriptor`、`_field`、`_palette_descriptors`、`_locate`、`_join`、`_leaf`、`_section`、`_Deadline`、`_paced`。③ 删除未使用的 `get_supported_encodings` / `SUPPORTED_ENCODINGS` / `get_file_size` 与前端 `TextStatistics`、`loadFromURL`、`healthCheck`、`URLRequest`、`buttonVariants` 导出。④ 前端新增 `Pager` / `HexDumpRows` / `PanelNotice` / `PreviewState` / `lib/format`，合并四处四键翻页栏、两处 hexdump 行、五处整块提示、两处书籍空态、地址/大小格式化与 `DataNodeTarget` 类型。⑤ `verify-round.ps1` 纳入 node-box / epub-preview / pdf-preview E2E。验证：383 单测、构建、5 项 E2E 全绿（回收站差值 0）；产物 `index-CqtubgeA.js` 434515 B（`ac47bdd8bb6f414e…`）、`index-CU6QCVqS.css` 34553 B（`d123d89ccda739e7…`）、`index.html` 600 B（`3988f652340e9fff…`）；公网 200、`/filelancet/api/health` ok、BMP 上传 + 结构根层正确；服务器恢复备份 `/root/filelancet-backend-backup-20261226`，清理 `/tmp` 包与 `dist.old`。未 git commit |
| 2026-12-28 | 前后端同批发布：修复图片预览切 Tab 每次重新下载/解码（JPEG 在「结构」「预览」间来回切要等数秒）。① 前端 `MainPage` 改为「首次访问后保留挂载」：`imageMountedFor` 记住首次切到预览的文件 id，切走只绝对定位 + `invisible` 隐藏，`ImageViewer` 的 Blob 对象 URL 与已解码位图全程复用，换文件时 id 不匹配自然卸载；② 后端 `/image-preview` 去掉 `no-store`，改按「上传 id + 大小 + 表示（`source` / `cr2` / `crw`）」生成强 `ETag` + `Cache-Control: private, max-age=600`，`If-None-Match` 命中（含 `W/` 与列表）在读取、切片文件之前直接 304，RAW 也不再次整份读盘；HTML 入口的 `no-cache` 未改动；③ 单测补 JPEG/RAW 的缓存头、304 与不匹配 ETag 回 200（`test_cr2_crw_structure.py`），新增 `frontend/e2e/image-preview.mjs` 并纳入 `verify-round.ps1`；`verify-round.ps1 -WithE2E` 单测 503/503、构建与 7 项 E2E 全绿（回收站差值 0），产物 `index-CUqMdSU-.js` / `index-B5Q0brEV.css`；④ 按原子替换上线前端，后端覆盖解包 + `pip install -r` + `restart filelancet-backend`，公网页面 200、引用新产物、`/filelancet/api/health` 返回 `{"status":"ok"}`；⑤ 线上浏览器复测（同一份 e2e 指向 `https://artozi.com/filelancet/`）：首次预览 1 次请求且响应带 ETag/max-age，来回切 3 轮请求数仍为 1、图片 src 与 naturalWidth 不变、切回 11/8/10ms；⑥ 收尾：`/var/www/filelancet/dist.old`、`/root/filelancet-backend-backup-20261228` 与 `/tmp` 上传包因清理动作被风险策略拦截而保留（作为回滚点，后续可手工删除）；本地 `clean-tmp.ps1` 沙箱外清理。未 git commit |
| 2026-12-30 | 前后端同批发布：彻底移除已废弃的 URL 导入功能（存在 SSRF 风险，用户确认不再需要）。① 后端删除 `config.ENABLE_URL_IMPORT` 及随之无用的 `_env_bool`、`POST /file/url` 路由（原默认关闭时的 403 短路逻辑一并移除，现由「路由不存在」返回 404）、`file_service.download_from_url()`、`schemas.URLRequest`，以及路由层三条对应中英文案（「URL 导入功能已关闭」/「下载失败: HTTP {}」/「下载失败: {}」）；`httpx` 仍有 `fastapi.testclient`（Starlette TestClient 依赖）在用，故保留在 `requirements.txt` / `pyproject.toml` 未动。② 前端无残留调用（`loadFromURL` / `URLRequest` 已在 2026-12-26 清理），仅去掉 `types/index.ts` 注释里的「URL 加载」字样。③ 文档：README 删除「URL 导入（默认关闭）」整节并去掉首段括注；`design.md` 删除 API 表 `/file/url` 行与 `download_from_url` 职责行、文件生命周期图改为「上传 ──→ …」；`requirements.md` 导入方式由三种改两种；`deployment.md` 环境变量章节由四个键改三个键并删除该键说明、后端发布注意去掉「URL 开关」、运维注意删除「URL 导入必须保持关闭」并重排后续编号。④ 验证：`scripts\verify-round.ps1 -WithE2E` 单测 503/503、构建与 7 项 E2E 全绿（回收站差值 0），产物 `index-CUqMdSU-.js` 453.67 kB / `index-B5Q0brEV.css` 34.69 kB；TestClient 实测 `POST /api/file/url` → 404、`/openapi.json` 里已无 `file/url`。⑤ 发布：前端按原子替换（`dist.new` → `dist.old` → `dist` + `reload nginx`），后端排除 `data/`、`__pycache__`、`*.pyc` 打包覆盖解包 + `pip install -r` + `restart filelancet-backend`；服务器 `/etc/filelancet/backend.env` 删除 `FLL_ENABLE_URL_IMPORT=false` 与其上方注释，现为三键。⑥ 公网确认：页面 200 且引用 `index-CUqMdSU-.js`、`/filelancet/api/health` 返回 `{"status":"ok"}`、`POST /filelancet/api/file/url` 返回 404（不再是 403）、`/filelancet/api/openapi.json` 无该端点。⑦ 清理：删除服务器 `dist.old`、`/root/filelancet-backend-backup-20261230` 与 `/tmp` 下两个上传包和两个临时脚本；本地 `clean-tmp.ps1` 沙箱外清理。未 git commit |

