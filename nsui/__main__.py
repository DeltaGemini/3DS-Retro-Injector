import uvicorn

from nsui.config import settings

if __name__ == "__main__":
    uvicorn.run("nsui.web:app", host=settings.host, port=settings.port, log_level="info")
