.PHONY: up down logs test lint format

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f

test:
	docker compose run --rm web pytest

lint:
	ruff check .
	mypy .

format:
	ruff format .
	ruff check --fix .
