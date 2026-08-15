import uvicorn
from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from src.api.routes import api_router

app = FastAPI(title="AI-Code-Documentation", version="1.0.0")
app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/ingest_test.html", include_in_schema=False)
def ingest_test_page():
    """
    Serve the manual test page over http:// instead of file://.

    Opening it directly as a file:// page makes fetch() calls to this API
    cross-origin from a null origin, which some browsers kill/reload the page
    on. Serving it from here puts it on the same origin as the API, so the
    exact same file at frontend/ingest_test.html just works when visited at
    http://127.0.0.1:8000/ingest_test.html instead of double-clicked.
    """
    return FileResponse("frontend/ingest_test.html")

@app.get("/health", status_code=status.HTTP_200_OK)
def health():
    return {
        "successMessage": "Health check successful.",
        "statusCode": status.HTTP_200_OK,
        "data": {"status": "ok"}
    }


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)