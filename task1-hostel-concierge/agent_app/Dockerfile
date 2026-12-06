FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir \
    "fastapi>=0.115,<1" \
    "httpx>=0.28,<1" \
    "langchain>=1,<2" \
    "langchain-google-genai>=2,<5" \
    "langchain-mcp-adapters>=0.3,<0.5" \
    "langgraph>=1.0,<2" \
    "langgraph-checkpoint-sqlite>=3,<4" \
    "mcp>=1.12,<2" \
    "pydantic>=2.10,<3" \
    "pyjwt>=2.8,<3" \
    "python-dotenv>=1.0,<2" \
    "rich>=13.9,<16" \
    "uvicorn>=0.34,<1"

COPY agent_app /app/agent_app

ENV PYTHONPATH=/app/agent_app
ENV HOSTEL_MEMORY_DB_PATH=/data/hostel_concierge.sqlite3

EXPOSE 8000

CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000"]
