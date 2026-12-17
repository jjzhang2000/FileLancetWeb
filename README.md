# FileLancetWeb

基于 Web 的文件预览与分析工具。支持上传/拖拽导入文件（URL 导入默认关闭），为 TXT 文件提供编码检测、文本统计和搜索高亮，为二进制文件提供 Hex 视图和哈希校验，为图片文件提供预览、EXIF 属性解析与 JPEG 二进制结构树。

详情参见 [需求文档](.trae/documents/requirements.md) 和 [设计文档](.trae/documents/design.md)。

## 快速开始

```bash
# 安装依赖
cd backend && pip install -r requirements.txt
cd ../frontend && npm install

# 启动开发环境
# 终端 1
cd backend && python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# 终端 2
cd frontend && npm run dev
```

Windows 用户可直接双击 `run.bat`，自动启动前后端并打开浏览器。

访问 `http://localhost:5173/filelancet/`

## URL 导入（默认关闭）

出于 SSRF 风险考虑，URL 导入功能默认关闭，`POST /filelancet/api/file/url` 会直接返回 `403 URL_IMPORT_DISABLED`，不会发起任何出站请求。

如需启用，设置环境变量后重启后端：

```bash
export FLL_ENABLE_URL_IMPORT=1
```

启用前请自行补充 SSRF 防护（目标域名白名单、内网/环回地址拦截、重定向校验等），并注意该下载路径当前会将响应体整体读入内存。

## 生产部署

### 前端

```bash
cd frontend
npm run build          # 产出 dist/
```

构建产物固定部署在 `/filelancet/` 子路径下（`vite.config.ts` 中 `base: '/filelancet/'`），需把 `dist/` 映射到该路径，并把 `/filelancet/api/` 反向代理到后端 `/api`。前端接口前缀由 `import.meta.env.BASE_URL` 推导，无需硬编码。若希望部署在根路径，需先把 `base` 改成 `'/'` 再重新构建。

**Nginx 示例：**

```nginx
server {
    listen 80;
    server_name your-domain.com;

    location = / {
        return 302 /filelancet/;
    }

    location /filelancet/ {
        alias /path/to/frontend/dist/;
        try_files $uri $uri/ /filelancet/index.html;
    }

    # 去掉 /filelancet 前缀后转给后端 /api
    location /filelancet/api/ {
        proxy_pass http://127.0.0.1:8000/api/;
        proxy_set_header Host $host;
    }
}
```

完整的服务器部署、备案与加固清单见 [部署文档](.trae/documents/deployment.md)。

### 后端

```bash
cd backend
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

建议使用 systemd（Linux）或 NSSM（Windows）将 uvicorn 注册为系统服务，确保进程持续运行。

## 技术栈

React 19 + TypeScript + Tailwind CSS + Base UI | Python FastAPI + chardet + Pillow

## 项目结构

```
frontend/          # React 前端
backend/           # FastAPI 后端
.trae/documents/   # 需求与设计文档
run.bat            # Windows 一键启动
```
