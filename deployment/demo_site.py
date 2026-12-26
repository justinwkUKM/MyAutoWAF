"""The private corner shop. It has no knowledge of firewall decisions."""
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/")
def home():
    return FileResponse("shop.html")


@app.get("/products/{product_id}")
def product(product_id: int):
    return {"site": "shop.test", "product_id": product_id, "name": "Oak mug"}


@app.get("/demo/available")
def available():
    return {"stock": "available"}


@app.get("/demo/missing")
def missing():
    return JSONResponse({"stock": "unknown"}, status_code=404)
