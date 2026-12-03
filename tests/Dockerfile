# Unmodified official Hermes; dependencies selected by its committed lock.
FROM python:3.14-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates build-essential
RUN git clone --depth 1 --branch v0.23.3 https://github.com/NousResearch/hermes-agent.git /opt/hermes \
    && test "$(git -C /opt/hermes rev-parse HEAD)" = caafe5389ae585ef77387a962aee05b1bcf17029
WORKDIR /opt/hermes
ENV HERMES_RUNTIME_DIR=/opt/hermes/tools
RUN python -m pm.build_env --source /opt/hermes --export-requirements /opt/requirements.txt --cache /opt/hermes/uv-cache \
    && python -m pm.build_env --source /opt/hermes --requirements /opt/requirements.txt \
       --lock /opt/hermes/uv.lock --out /opt/runtime --cache /opt/hermes/uv-cache \
    && ln -s /opt/runtime /opt/hermes/.venv
RUN chown -R 65532:65532 /opt/hermes
ENV PATH="/opt/runtime/bin:$PATH" \
    PYTHONPATH=/opt/hermes PYTHONDONTWRITEBYTECODE=1 \
    HOME=/scratch HERMES_HOME=/scratch/hermes TMPDIR=/scratch \
    XDG_CACHE_HOME=/scratch/cache
USER 65532:65532
WORKDIR /source
CMD ["bash", "/source/scripts/verify.sh"]
