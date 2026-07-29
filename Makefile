.PHONY: install run test test-integration migrate seed lint format typecheck generate-openapi load-test up down

install:
	pip install -e ".[dev]"

run:
	uvicorn app.main:app --host 0.0.0.0 --port 8080 --reload

test:
	pytest tests/unit -q

test-integration:
	RUN_INTEGRATION=1 DATABASE_URL=postgresql://root@localhost:26257/catalog?sslmode=disable REDIS_URL=redis://localhost:6379/0 pytest tests/integration -q -m integration

migrate:
	python scripts/migrate.py

seed:
	python scripts/seed.py --count 1000

lint:
	ruff check .

format:
	ruff format .

typecheck:
	mypy app

generate-openapi:
	python scripts/generate_openapi.py

load-test:
	python scripts/load_test.py

up:
	docker compose -f deploy/docker-compose.yml up --build -d

down:
	docker compose -f deploy/docker-compose.yml down -v
