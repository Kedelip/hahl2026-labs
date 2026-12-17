#!/bin/sh
# Naive start script used only by Dockerfile.simple.
# The shell stays PID 1 and does not forward signals to the child process,
# so `docker stop` waits for the grace period and then kills the container.
echo "Starting application..."
python -m app
