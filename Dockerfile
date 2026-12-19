ARG BASE_IMAGE=agent-runtime-base:dev
FROM ${BASE_IMAGE}
USER 0
COPY --chown=1001:0 pyproject.toml agent.yaml /app/
COPY --chown=1001:0 src /app/src
RUN pip install --no-cache-dir --constraint /opt/agent-runtime/constraints.txt /app \
 && agent-runtime check --config /app/agent.yaml \
 && chmod -R g=u /app
USER 1001
ENV AGENT_CONFIG_PATH=/app/agent.yaml
# ENTRYPOINT/CMD inherited from base: agent-runtime serve
