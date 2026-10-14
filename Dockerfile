# groundmodel calculation service.  Build context: the groundmodel/ folder.
#   docker build -t cutfill-engine .
FROM python:3.11-slim
WORKDIR /srv
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .
EXPOSE 8765
# The stdlib server needs nothing extra. For FastAPI/uvicorn instead:  pip install ".[api]"  and
# CMD ["uvicorn", "groundmodel.api:app", "--host", "0.0.0.0", "--port", "8765"]
CMD ["python", "-m", "groundmodel", "serve", "--host", "0.0.0.0", "--port", "8765"]
