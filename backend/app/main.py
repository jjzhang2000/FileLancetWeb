"""FileLancetWeb backend entry point."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import TEMP_DIR
from app.routers import file_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动时创建临时目录
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    yield
    # 关闭时不需要清理（系统临时目录会自动处理）


app = FastAPI(title="FileLancetWeb", version="0.1.0", lifespan=lifespan)

# CORS 配置
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(file_router.router, prefix="/api")


@app.get("/api/health")
async def health():
    return {"status": "ok"}
