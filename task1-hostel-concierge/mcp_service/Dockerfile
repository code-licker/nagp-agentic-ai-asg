FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir "mcp>=1.12,<2" "pydantic>=2.10,<3" "pyjwt>=2.8,<3" "uvicorn>=0.34,<1" "starlette>=0.40"

COPY mock-data /app/mock-data
COPY mcp_service /app/mcp_service

ENV HOSTEL_DATA_DIR=/app/mock-data
ENV MCP_HOST=0.0.0.0
ENV MCP_PORT=9000

EXPOSE 9000

CMD ["python", "-m", "mcp_service"]
