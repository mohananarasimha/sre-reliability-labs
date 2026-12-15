RUN ?= 1
MS ?= 150

.PHONY: run down

run:
	bash ./run-experiment.sh "$(RUN)" "$(MS)"

down:
	docker compose --profile client -f ../05-retry-storm-metastability/docker-compose.yml down --remove-orphans
