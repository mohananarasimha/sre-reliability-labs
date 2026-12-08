RUN ?= 1

.PHONY: run down

run:
	bash ./run-experiment.sh "$(RUN)"

down:
	docker compose --profile client -f ../05-retry-storm-metastability/docker-compose.yml down --remove-orphans
