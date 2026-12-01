RUN ?= 1

.PHONY: build run-fifo run-cancel run-admission down

build:
	docker compose build engine

run-fifo: build
	bash ./run-experiment.sh fifo "$(RUN)"

run-cancel: build
	bash ./run-experiment.sh cancel "$(RUN)"

run-admission: build
	bash ./run-experiment.sh admission "$(RUN)"

down:
	docker compose --profile client down --remove-orphans
